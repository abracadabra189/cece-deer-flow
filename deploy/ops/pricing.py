"""Token pricing for the operations console.

Prices are CNY per million tokens. Rules are keyed by a model-name prefix:

- DeepSeek-V4.1-Flash is billed in two windows, evaluated in the deployment
  timezone (default Asia/Shanghai): idle 22:00-08:00 (1 / 4 / 0.02) and peak
  08:00-22:00 (2 / 8 / 0.04) for input / output / cache-hit input.
- Qwen3.8-Flash has one flat rate: input 0.8, output 2.7, cache-hit input 0.1,
  and explicit 5-minute cache creation 1.25.
- Qwen4-Max has one flat rate: input 10, output 30, cache-hit input (implicit
  or explicit) 0.5, explicit 5-minute cache creation 12.5, and explicit 1-hour
  cache creation 20.

The run's start time decides the DeepSeek window; a run crossing the boundary is
not split. ``cache_read_tokens`` is part of ``input_tokens`` in LangChain's usage
metadata, so the cache-hit share is subtracted from the full-price input.
``cache_creation_tokens`` is optional: stored usage currently records only
``cache_read_tokens``, so the creation rate applies once that field is present.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Rate:
    input: float
    output: float
    cache_read: float
    cache_creation: float = 0.0
    cache_creation_1h: float = 0.0


PRICE_RULES: dict[str, dict[str, Rate]] = {
    "deepseek-v4.1-flash": {
        "idle": Rate(1.0, 4.0, 0.02),
        "peak": Rate(2.0, 8.0, 0.04),
    },
    "qwen3.8-flash": {
        "flat": Rate(0.8, 2.7, 0.1, 1.25),
    },
    "qwen4-max": {
        "flat": Rate(10.0, 30.0, 0.5, 12.5, 20.0),
    },
}


@dataclass(frozen=True)
class CostEstimate:
    total: float
    complete: bool
    idle: bool
    detail: str


def token_family_totals(row: dict[str, Any]) -> dict[str, int]:
    """Attribute a run's total to model families without inflating the recorded total."""
    def family(model: str) -> str:
        name = model.lower()
        if "deepseek" in name:
            return "deepseek"
        if "qwen" in name:
            return "qwen"
        if "glm" in name:
            return "glm"
        return "other" if name and name != "unknown" else "unknown"

    total = max(int(row.get("total_tokens") or 0), 0)
    if not total:
        return {}
    buckets = row.get("token_usage_by_model")
    if not buckets or not isinstance(buckets, dict):
        return {family(str(row.get("model_name") or "")): total}

    families: dict[str, int] = {}
    for model, usage in buckets.items():
        if not isinstance(usage, dict):
            continue
        tokens = _count(usage, "total_tokens") or (_count(usage, "input_tokens") + _count(usage, "output_tokens"))
        if tokens:
            key = family(str(model))
            families[key] = families.get(key, 0) + tokens
    accounted = sum(families.values())
    if accounted > total:
        return {"unknown": total}
    if accounted < total:
        families["unknown"] = families.get("unknown", 0) + total - accounted
    return families


def is_idle(created_at: Any, tz: ZoneInfo) -> bool:
    if not isinstance(created_at, datetime):
        return False
    local = created_at.astimezone(tz)
    return local.hour >= 22 or local.hour < 8


def _rates_for(model: str) -> dict[str, Rate] | None:
    key = (model or "").lower()
    for prefix, rates in PRICE_RULES.items():
        if key.startswith(prefix):
            return rates
    return None


def _rate_for(model: str, created_at: Any, tz: ZoneInfo) -> tuple[Rate, str] | None:
    rates = _rates_for(model)
    if rates is None:
        return None
    if "flat" in rates:
        return rates["flat"], "flat"
    mode = "idle" if is_idle(created_at, tz) else "peak"
    return rates[mode], mode


def _count(usage: dict[str, Any], key: str) -> int:
    try:
        return max(int(usage.get(key) or 0), 0)
    except (TypeError, ValueError):
        return 0


def _cache_creation_split(usage: dict[str, Any], remaining_input: int) -> tuple[int, int]:
    """Return ``(creation_5m, creation_1h)`` clamped to ``remaining_input``."""
    nested = usage.get("cache_creation") if isinstance(usage.get("cache_creation"), dict) else {}
    raw_1h = _count(usage, "cache_creation_1h_tokens") or _count(nested, "ephemeral_1h_input_tokens")
    raw_5m = _count(usage, "cache_creation_5m_tokens") or _count(nested, "ephemeral_5m_input_tokens")
    raw_total = _count(usage, "cache_creation_tokens") or _count(usage, "cache_creation_input_tokens")
    if raw_5m == 0 and raw_total > raw_1h:
        raw_5m = raw_total - raw_1h
    creation_1h = min(raw_1h, max(remaining_input, 0))
    creation_5m = min(raw_5m, max(remaining_input - creation_1h, 0))
    return creation_5m, creation_1h


def _price_usage(
    model: str,
    usage: Any,
    created_at: Any,
    tz: ZoneInfo,
) -> tuple[float, bool, int, int, int, int]:
    """Return ``(cost, priced, miss, cache_read, cache_creation, output)``."""
    if not isinstance(usage, dict):
        return 0.0, False, 0, 0, 0, 0
    rate_info = _rate_for(model, created_at, tz)
    if rate_info is None:
        return 0.0, False, 0, 0, 0, 0
    rate, _ = rate_info
    input_tokens = _count(usage, "input_tokens")
    output_tokens = _count(usage, "output_tokens")
    cache_read = min(_count(usage, "cache_read_tokens"), input_tokens)
    creation_5m, creation_1h = _cache_creation_split(usage, input_tokens - cache_read)
    cache_creation = creation_5m + creation_1h
    miss = input_tokens - cache_read - cache_creation
    rate_1h = rate.cache_creation_1h or rate.cache_creation
    total = (
        miss / 1_000_000 * rate.input
        + cache_read / 1_000_000 * rate.cache_read
        + creation_5m / 1_000_000 * rate.cache_creation
        + creation_1h / 1_000_000 * rate_1h
        + output_tokens / 1_000_000 * rate.output
    )
    return total, True, miss, cache_read, cache_creation, output_tokens


def estimate_usage_cost(
    model: str,
    usage: Any,
    created_at: Any,
    tz: ZoneInfo,
) -> tuple[float, bool]:
    """Price one model's usage bucket; ``priced=False`` means no rule matched."""
    cost, priced, *_rest = _price_usage(model, usage, created_at, tz)
    return cost, priced


def estimate_run_cost(row: dict[str, Any], tz: ZoneInfo) -> CostEstimate:
    created_at = row.get("created_at")
    idle = is_idle(created_at, tz)
    buckets = row.get("token_usage_by_model") or {}
    total = 0.0
    miss_total = cache_total = cache_creation_total = output_total = 0
    unpriced: set[str] = set()
    modes: set[str] = set()

    if isinstance(buckets, dict) and buckets:
        for model, usage in buckets.items():
            if not isinstance(usage, dict):
                continue
            rate_info = _rate_for(str(model), created_at, tz)
            if rate_info is None:
                if _count(usage, "input_tokens") or _count(usage, "output_tokens"):
                    unpriced.add(str(model))
                continue
            modes.add(rate_info[1])
            cost, _priced, miss, cache_read, cache_creation, output = _price_usage(str(model), usage, created_at, tz)
            total += cost
            miss_total += miss
            cache_total += cache_read
            cache_creation_total += cache_creation
            output_total += output
    else:
        model = str(row.get("model_name") or "")
        rate_info = _rate_for(model, created_at, tz)
        input_tokens = max(int(row.get("total_input_tokens") or 0), 0)
        output_tokens = max(int(row.get("total_output_tokens") or 0), 0)
        if not input_tokens:
            input_tokens = max(int(row.get("total_tokens") or 0) - output_tokens, 0)
        if rate_info is None:
            if input_tokens or output_tokens:
                unpriced.add(model or "unknown")
        else:
            rate, mode = rate_info
            modes.add(mode)
            total += input_tokens / 1_000_000 * rate.input
            total += output_tokens / 1_000_000 * rate.output
            miss_total += input_tokens
            output_total += output_tokens

    complete = not unpriced
    window = "统一价" if modes == {"flat"} else ("闲时" if idle else "忙时")
    detail = f"{window} · 输入 {miss_total / 1_000_000:.3f}M · 缓存 {cache_total / 1_000_000:.3f}M"
    if cache_creation_total:
        detail += f" · 缓存创建 {cache_creation_total / 1_000_000:.3f}M"
    detail += f" · 输出 {output_total / 1_000_000:.3f}M"
    if unpriced:
        detail += f" · 未定价：{', '.join(sorted(unpriced))}"
    if complete and total == 0 and (miss_total or cache_total or output_total):
        detail += " · 价格规则未命中"
    return CostEstimate(total=round(total, 6), complete=complete, idle=idle, detail=detail)


def fmt_cost(estimate: CostEstimate) -> str:
    if estimate.total <= 0:
        return "—" if not estimate.complete else "¥0"
    prefix = "≥" if not estimate.complete else ""
    if estimate.total >= 100:
        return f"{prefix}¥{estimate.total:.1f}"
    if estimate.total >= 1:
        return f"{prefix}¥{estimate.total:.2f}"
    if estimate.total >= 0.01:
        return f"{prefix}¥{estimate.total:.3f}"
    return f"{prefix}<¥0.01"
