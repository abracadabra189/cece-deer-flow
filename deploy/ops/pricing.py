"""Token pricing for the operations console.

Prices are CNY per million tokens. DeepSeek-V4.1-Flash is billed in two
windows, both evaluated in the deployment timezone (default Asia/Shanghai):

- idle: 22:00–08:00, input 1, output 4, cache-hit input 0.02
- peak: 08:00–22:00, input 2, output 8, cache-hit input 0.04

The run's start time decides the window; a run crossing the boundary is not
split. ``cache_read_tokens`` is part of ``input_tokens`` in LangChain's usage
metadata, so the cache-hit share is subtracted from the full-price input.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

PRICE_RULES: dict[str, dict[str, tuple[float, float, float]]] = {
    "deepseek-v4.1-flash": {
        "idle": (1.0, 4.0, 0.02),
        "peak": (2.0, 8.0, 0.04),
    },
}


@dataclass(frozen=True)
class CostEstimate:
    total: float
    complete: bool
    idle: bool
    detail: str


def is_idle(created_at: Any, tz: ZoneInfo) -> bool:
    if not isinstance(created_at, datetime):
        return False
    local = created_at.astimezone(tz)
    return local.hour >= 22 or local.hour < 8


def _rule_for(model: str) -> dict[str, tuple[float, float, float]] | None:
    key = (model or "").lower()
    for prefix, rule in PRICE_RULES.items():
        if key.startswith(prefix):
            return rule
    return None


def estimate_run_cost(row: dict[str, Any], tz: ZoneInfo) -> CostEstimate:
    idle = is_idle(row.get("created_at"), tz)
    mode = "idle" if idle else "peak"
    buckets = row.get("token_usage_by_model") or {}
    total = 0.0
    miss_total = cache_total = output_total = 0
    unpriced: set[str] = set()

    if isinstance(buckets, dict) and buckets:
        for model, usage in buckets.items():
            if not isinstance(usage, dict):
                continue
            rule = _rule_for(str(model))
            input_tokens = max(int(usage.get("input_tokens") or 0), 0)
            output_tokens = max(int(usage.get("output_tokens") or 0), 0)
            cache_tokens = min(max(int(usage.get("cache_read_tokens") or 0), 0), input_tokens)
            if rule is None:
                if input_tokens or output_tokens:
                    unpriced.add(str(model))
                continue
            miss = input_tokens - cache_tokens
            rate_in, rate_out, rate_cache = rule[mode]
            total += miss / 1_000_000 * rate_in
            total += cache_tokens / 1_000_000 * rate_cache
            total += output_tokens / 1_000_000 * rate_out
            miss_total += miss
            cache_total += cache_tokens
            output_total += output_tokens
    else:
        model = str(row.get("model_name") or "")
        rule = _rule_for(model)
        input_tokens = max(int(row.get("total_input_tokens") or 0), 0)
        output_tokens = max(int(row.get("total_output_tokens") or 0), 0)
        if not input_tokens:
            input_tokens = max(int(row.get("total_tokens") or 0) - output_tokens, 0)
        if rule is None:
            if input_tokens or output_tokens:
                unpriced.add(model or "unknown")
        else:
            rate_in, rate_out, _rate_cache = rule[mode]
            total += input_tokens / 1_000_000 * rate_in
            total += output_tokens / 1_000_000 * rate_out
            miss_total += input_tokens
            output_total += output_tokens

    complete = not unpriced
    detail = f"{'闲时' if idle else '忙时'} · 输入 {miss_total / 1_000_000:.3f}M · 缓存 {cache_total / 1_000_000:.3f}M · 输出 {output_total / 1_000_000:.3f}M"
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
