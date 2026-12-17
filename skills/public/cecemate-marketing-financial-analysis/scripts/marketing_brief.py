"""Deterministic financial normalization, indicator calculation, 8-dim & 16-item
3-chain pre-scan, 9-category material catalog, and compact editorial_input.json
generator for cecemate-marketing-financial-analysis.

Python 3.10 compatible.
"""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from build_flow_graph import cash_graph, profit_graph  # noqa: E402
from normalize_financials import INSTANT_FIELDS, SUPPORTED_FIELDS  # noqa: E402

EDITORIAL_INPUT_MAX_BYTES = 16 * 1024


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val).strip().replace(",", "").replace("，", "").replace("%", "")
    if not text or text in {"-", "--", "—", "N/A", "无", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _parse_amount_yi(val: Any) -> float | None:
    """Parse Chinese amount string (亿元/万元/元) to 亿元."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("，", "")
    if not s or s in {"-", "--", "—", "无"}:
        return None
    mult = 1.0
    if s.endswith("亿元"):
        s = s[:-2]
    elif s.endswith("亿"):
        s = s[:-1]
    elif s.endswith("万元"):
        s = s[:-2]
        mult = 1e-4
    elif s.endswith("万"):
        s = s[:-1]
        mult = 1e-4
    elif s.endswith("元"):
        s = s[:-1]
        mult = 1e-8
    num = _safe_float(s)
    return round(num * mult, 4) if num is not None else None


def _parse_ratio_decimal(val: Any) -> float | None:
    """Parse percentage string like '58.32%' or '0.5832' into decimal ratio (e.g. 0.5832)."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("，", "")
    if not s or s in {"-", "--", "—", "无"}:
        return None
    is_pct = s.endswith("%")
    if is_pct:
        s = s[:-1]
    num = _safe_float(s)
    if num is None:
        return None
    return round(num / 100.0, 6) if is_pct else round(num, 6)


def _period_sort_key(p: str) -> tuple[int, int, str]:
    m = re.match(r"^(\d{4})", str(p))
    yr = int(m.group(1)) if m else 0
    if re.fullmatch(r"\d{4}", str(p)):
        sub = 12
    elif re.fullmatch(r"\d{4}-(\d{2})-(\d{2})", str(p)):
        sub = int(str(p)[5:7])
    elif "Q" in str(p):
        qs = re.findall(r"Q([1-4])", str(p))
        sub = int(qs[-1]) * 3 if qs else 0
    else:
        sub = 0
    return (yr, sub, str(p))


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _extract_public_ratios(finance_report: dict[str, Any]) -> dict[str, dict[str, float]]:
    """Extract annual ratio/amount map from MCP get_enterprise_finance_report.

    Supports both live MCP series shape:
      [{"指标名称": "营业收入", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 12.5}]}]
    and flat row-per-year shape:
      [{"年份": "2024", "营业收入": "12.5亿元", ...}]
    """
    out: dict[str, dict[str, float]] = {}
    rows = finance_report.get("财务指标")
    if not isinstance(rows, list):
        return out
    amount_keys = {"营业收入", "净利润", "总资产", "净资产", "总负债"}
    ratio_keys = {"营收同比", "净利同比", "资产负债率"}
    mult_keys = {"流动比率", "速动比率"}
    for row in rows:
        if not isinstance(row, dict):
            continue
        # Live MCP series format
        ind_name = str(row.get("指标名称") or "").strip()
        if ind_name and isinstance(row.get("数据"), list):
            unit = str(row.get("单位") or "").strip()
            for pt in row["数据"]:
                if not isinstance(pt, dict):
                    continue
                yr_raw = str(pt.get("报告年度") or pt.get("年份") or "").strip()
                m = re.search(r"(\d{4})", yr_raw)
                if not m:
                    continue
                period = m.group(1)
                raw_val = pt.get("值")
                if raw_val is None:
                    continue
                bucket = out.setdefault(period, {})
                if ind_name in amount_keys:
                    v = _parse_amount_yi(f"{raw_val}{unit}" if unit else raw_val)
                    if v is not None:
                        bucket[ind_name] = v
                elif ind_name in ratio_keys:
                    v = _parse_ratio_decimal(f"{raw_val}%" if unit == "%" else raw_val)
                    if v is not None:
                        bucket[ind_name] = v
                elif ind_name in mult_keys:
                    v = _safe_float(raw_val)
                    if v is not None:
                        bucket[ind_name] = round(v, 4)
            continue

        # Flat row-per-year format
        yr = str(row.get("年份") or row.get("年度") or row.get("报告期") or "").strip()
        m = re.search(r"(\d{4})", yr)
        if not m:
            continue
        period = m.group(1)
        bucket = out.setdefault(period, {})
        for k in amount_keys:
            v = _parse_amount_yi(row.get(k))
            if v is not None:
                bucket[k] = v
        for k in ratio_keys:
            v = _parse_ratio_decimal(row.get(k))
            if v is not None:
                bucket[k] = v
        for k in mult_keys:
            v = _safe_float(row.get(k))
            if v is not None:
                bucket[k] = round(v, 4)
    return out


def _detect_dual_source_conflicts(
    user_records: list[dict[str, Any]],
    public_records: list[dict[str, Any]],
    *,
    prefer_hydc: bool = False,
) -> list[dict[str, Any]]:
    """Compare strictly matching (period, field, scope) core items between user upload and public data (>1% diff)."""
    if not user_records or not public_records:
        return []
    unit_mult = {"元": 1e-4, "万元": 1.0, "亿元": 1e4}
    core_fields = {"revenue", "net_profit", "operating_cash_flow", "total_assets", "total_liabilities", "total_equity"}

    def to_wan(rec: dict[str, Any]) -> float | None:
        v = _safe_float(rec.get("value"))
        if v is None:
            return None
        return v * unit_mult.get(str(rec.get("unit") or "万元"), 1.0)

    def norm_key(rec: dict[str, Any]) -> tuple[str, str, str] | None:
        f = str(rec.get("field") or "")
        if f not in core_fields:
            return None
        p = str(rec.get("period") or "").strip()
        if not p:
            return None
        if f in INSTANT_FIELDS and re.fullmatch(r"\d{4}", p):
            p = f"{p}-12-31"
        sc = str(rec.get("scope") or "consolidated")
        return p, f, sc

    user_map: dict[tuple[str, str, str], tuple[float, dict[str, Any]]] = {}
    for r in user_records:
        k = norm_key(r)
        if k is None:
            continue
        w = to_wan(r)
        if w is not None and k not in user_map:
            user_map[k] = (w, r)

    conflicts: list[dict[str, Any]] = []
    seen_pub: set[tuple[str, str, str]] = set()
    for r in public_records:
        k = norm_key(r)
        if k is None or k not in user_map or k in seen_pub:
            continue
        seen_pub.add(k)
        pub_w = to_wan(r)
        if pub_w is None:
            continue
        usr_w, usr_rec = user_map[k]
        denom = max(abs(usr_w), abs(pub_w), 1e-6)
        rel_diff = abs(usr_w - pub_w) / denom
        if rel_diff > 0.01:
            unit_hint = ""
            if usr_w != 0 and pub_w != 0:
                ratio = max(abs(usr_w), abs(pub_w)) / min(abs(usr_w), abs(pub_w))
                for factor in (10, 1000, 10000):
                    if abs(ratio - factor) / factor <= 0.02:
                        unit_hint = f"疑似约{factor}倍单位量级差"
                        break
            period_str, f, _ = k
            conflicts.append(
                {
                    "type": "dual_source_conflict",
                    "item": f"{period_str} {usr_rec.get('original_label') or f}",
                    "field": f,
                    "period": period_str,
                    "year": period_str[:4],
                    "user_value_wan": round(usr_w, 2),
                    "public_value_wan": round(pub_w, 2),
                    "relative_diff_pct": round(rel_diff * 100.0, 2),
                    "user_source": usr_rec.get("source_location"),
                    "public_source": r.get("source_location"),
                    "primary_source": "hydc" if prefer_hydc else "user_upload",
                    **({"unit_factor_hint": unit_hint} if unit_hint else {}),
                    "resolution": (
                        "主计算优先采用HYDC公开三表口径，差异事实已留痕，由AI结合业务语境判断是否影响结论、是否告知或判为无法判断"
                        if prefer_hydc
                        else "计算默认采用用户上传口径，公开财报差异已留痕待首访核实"
                    ),
                }
            )
    return conflicts


def _merge_records_for_normalization(
    user_records: list[dict[str, Any]],
    public_records: list[dict[str, Any]],
    *,
    hydc_records: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Build conflict-free record list for normalize_financials.py.

    Priority:
    - When HYDC full statements exist: HYDC > user upload (fills uncovered periods/fields) > MCP summary.
    - When HYDC is absent (e.g. non-listed company): user upload > MCP summary.
    """
    merged: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()

    def _clean(rec: dict[str, Any]) -> dict[str, Any] | None:
        field = str(rec.get("field") or "")
        if field not in SUPPORTED_FIELDS:
            return None
        period = str(rec.get("period") or "")
        period_type = "instant" if field in INSTANT_FIELDS else "duration"
        if period_type == "instant" and re.fullmatch(r"\d{4}", period):
            period = f"{period}-12-31"
        unit = str(rec.get("unit") or "万元")
        if unit not in {"元", "万元", "亿元", "%", "ratio"}:
            return None
        item = dict(rec)
        item["period"] = period
        item["period_type"] = period_type
        item["scope"] = rec.get("scope") or "consolidated"
        item["currency"] = "CNY"
        item["source_type"] = rec.get("source_type") or "user_upload"
        item["source_location"] = rec.get("source_location") or "用户上传报表"
        return item

    def _append_batch(batch: list[dict[str, Any]]) -> None:
        for r in batch:
            c = _clean(r)
            if not c:
                continue
            k = (c["field"], c["period"], c["scope"])
            if k in seen_keys:
                continue
            seen_keys.add(k)
            merged.append(c)

    if hydc_records:
        _append_batch(hydc_records)
        _append_batch(user_records)
        _append_batch(public_records)
    else:
        _append_batch(user_records)
        _append_batch(public_records)

    return merged


def _run_calculation_pipeline(
    work_dir: Path,
    scope: dict[str, Any],
    records: list[dict[str, Any]],
    conflicts: list[dict[str, Any]],
    source_inventory: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run normalize_financials.py and calculate_indicators.py in-process via subprocess."""
    raw_input = {
        "schema_version": "1.0",
        "company": {
            "name": scope["company_name"],
            "company_id": scope.get("credit_code") or "",
        },
        "scenario": "marketing_screen",
        "records": records,
        "source_inventory": source_inventory,
        "conflicts": conflicts,
        "data_gaps": [],
    }
    raw_path = work_dir / "raw_input.json"
    norm_path = work_dir / "normalized.json"
    metrics_path = work_dir / "metrics.json"
    _write_json(raw_path, raw_input)

    norm_proc = subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "normalize_financials.py"), "--input", str(raw_path), "--output", str(norm_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if norm_path.exists():
        normalized = json.loads(norm_path.read_text(encoding="utf-8"))
    else:
        normalized = {
            "schema_version": "1.0",
            "company": raw_input["company"],
            "scenario": "marketing_screen",
            "records": [],
            "conflicts": conflicts,
            "normalization": {"status": "failed", "errors": [norm_proc.stderr or "normalize_financials failed"], "warnings": []},
        }
        _write_json(norm_path, normalized)

    subprocess.run(
        [sys.executable, str(SCRIPTS_DIR / "calculate_indicators.py"), "--input", str(norm_path), "--output", str(metrics_path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if metrics_path.exists():
        metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    else:
        metrics = {
            "schema_version": "1.0",
            "company": raw_input["company"],
            "scenario": "marketing_screen",
            "source_inventory": source_inventory,
            "conflicts": conflicts,
            "data_gaps": [],
            "normalized_records": [],
            "metrics": [],
            "not_calculable": [],
            "warnings": [],
        }
        _write_json(metrics_path, metrics)
    return normalized, metrics


def _period_display_label(period: str) -> str:
    p = str(period or "").strip()
    if re.fullmatch(r"\d{4}", p):
        return f"{p} 年报"
    m_cum = re.fullmatch(r"(\d{4})Q1-Q([2-4])", p)
    if m_cum:
        names = {"2": "中报", "3": "三季报", "4": "年报"}
        return f"{m_cum.group(1)} {names[m_cum.group(2)]}"
    m_q = re.fullmatch(r"(\d{4})Q([1-4])", p)
    if m_q:
        names = {"1": "一季报", "2": "二季度", "3": "三季度", "4": "四季度"}
        return f"{m_q.group(1)} {names[m_q.group(2)]}"
    return p


def _parse_period_meta(period: str) -> tuple[str, int, str, str, str] | None:
    """Return (year, quarter_num, mode, report_kind, basis) for report-interactions.js."""
    p = str(period or "").strip()
    if re.fullmatch(r"\d{4}", p):
        return p, 4, "report", "年报", "年度累计"
    m_iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", p)
    if m_iso:
        yr, mo = m_iso.group(1), int(m_iso.group(2))
        q_map = {3: (1, "一季报"), 6: (2, "中报"), 9: (3, "三季报"), 12: (4, "年报")}
        q, kind = q_map.get(mo, (4, "期末时点"))
        return yr, q, "report", kind, "期末时点"
    m_cum = re.fullmatch(r"(\d{4})Q1-Q([2-4])", p)
    if m_cum:
        yr, q = m_cum.group(1), int(m_cum.group(2))
        kind = {2: "中报", 3: "三季报", 4: "年报"}[q]
        return yr, q, "report", kind, f"{kind}累计"
    m_q = re.fullmatch(r"(\d{4})Q([1-4])", p)
    if m_q:
        yr, q = m_q.group(1), int(m_q.group(2))
        if q == 1:
            return yr, 1, "report", "一季报", "一季报"
        return yr, q, "quarter", f"第{q}季度", "单季度"
    return None


def _build_flow_data(normalized: dict[str, Any]) -> dict[str, Any]:
    """Compute profit & cash sankey flows per period (in 亿元) matching report-interactions.js."""
    records = normalized.get("records", [])
    by_period: dict[str, dict[str, Decimal]] = {}
    for r in records:
        if r.get("unit") != "万元":
            continue
        p = str(r.get("period") or "")
        f = str(r.get("field") or "")
        ev = r.get("exact_value")
        if p and f and ev is not None:
            by_period.setdefault(p, {})[f] = Decimal(str(ev)) / Decimal("10000")

    def val_fn(period: str, field: str) -> Decimal | None:
        return by_period.get(period, {}).get(field)

    def sum_fn(period: str, fields: list[str]) -> Decimal:
        total = Decimal("0")
        bucket = by_period.get(period, {})
        for f in fields:
            if f in bucket:
                total += bucket[f]
        return total

    flow_by_period: dict[str, Any] = {}
    periods = sorted(by_period.keys(), key=_period_sort_key)
    for p in periods:
        pg = profit_graph(val_fn, sum_fn, p)
        cg = cash_graph(val_fn, sum_fn, p)
        if pg or cg:
            label = _period_display_label(p)
            rev_v = val_fn(p, "revenue")
            np_v = val_fn(p, "net_profit")
            ocf_v = val_fn(p, "operating_cash_flow")
            icf_v = val_fn(p, "investing_cash_flow")
            fcf_v = val_fn(p, "financing_cash_flow")
            profit_entry = (
                {
                    "graph": pg,
                    "scope_text": f"{label} 合并口径利润表拆解（单位：亿元），未单列项目保留在勾稽差额。",
                    "reading": (
                        f"{label} 营业收入 {float(rev_v):,.2f} 亿元，净利润 {float(np_v):,.2f} 亿元。"
                        if rev_v is not None and np_v is not None
                        else f"{label} 利润流向拆解。"
                    ),
                }
                if pg
                else None
            )
            cash_entry = (
                {
                    "graph": cg,
                    "scope_text": f"{label} 合并口径现金流量表拆解（单位：亿元），负值以反向流表示。",
                    "reading": (
                        f"{label} 经营/投资/筹资现金流净额分别为 {float(ocf_v):,.2f} / {float(icf_v):,.2f} / {float(fcf_v):,.2f} 亿元。"
                        if ocf_v is not None and icf_v is not None and fcf_v is not None
                        else f"{label} 现金流向拆解。"
                    ),
                }
                if cg
                else None
            )
            flow_by_period[p] = {
                "label": label,
                "profit": profit_entry,
                "cash": cash_entry,
            }
    order = sorted(flow_by_period.keys(), key=_period_sort_key)
    latest_profit = next(
        (flow_by_period[p]["profit"]["graph"] for p in reversed(order) if flow_by_period[p].get("profit")),
        None,
    )
    latest_cash = next(
        (flow_by_period[p]["cash"]["graph"] for p in reversed(order) if flow_by_period[p].get("cash")),
        None,
    )
    return {
        "profit_sankey": latest_profit,
        "cash_sankey": latest_cash,
        "flow_by_period": flow_by_period,
        "flow_period_order": order,
    }


def _collect_field_series_yi(normalized: dict[str, Any], field: str) -> dict[str, float]:
    """Return period -> value in 亿元 for a normalized record field."""
    out: dict[str, float] = {}
    for r in normalized.get("records", []):
        if r.get("field") != field or r.get("unit") != "万元":
            continue
        v = _safe_float(r.get("value"))
        if v is not None:
            p = str(r.get("period") or "")
            out[p] = round(v / 10000.0, 4)
    return dict(sorted(out.items(), key=lambda kv: _period_sort_key(kv[0])))


_METRIC_ID_ALIASES: dict[str, set[str]] = {
    "debt_to_asset_ratio": {"debt_to_assets", "debt_to_asset_ratio"},
    "debt_to_assets": {"debt_to_assets", "debt_to_asset_ratio"},
    "cash_to_revenue_ratio": {"cash_received_to_revenue", "cash_to_revenue_ratio"},
    "cash_received_to_revenue": {"cash_received_to_revenue", "cash_to_revenue_ratio"},
    "ar_turnover_days": {"receivable_turnover_days", "ar_turnover_days"},
    "receivable_turnover_days": {"receivable_turnover_days", "ar_turnover_days"},
}


def _collect_metric_series(metrics: dict[str, Any], metric_id: str) -> dict[str, float]:
    out: dict[str, float] = {}
    accepted = _METRIC_ID_ALIASES.get(metric_id, {metric_id})
    for m in metrics.get("metrics", []):
        if m.get("metric_id") not in accepted:
            continue
        v = _safe_float(m.get("value"))
        if v is not None:
            out[str(m.get("period") or "")] = round(v, 6)
    return dict(sorted(out.items(), key=lambda kv: _period_sort_key(kv[0])))


def _compute_ocf_to_net_profit(ocf: dict[str, float], np_: dict[str, float]) -> dict[str, float]:
    """Compute net-profit cash ratio (OCF / Net Profit) for overlapping positive-profit periods."""
    out: dict[str, float] = {}
    for p, ocf_val in ocf.items():
        np_val = np_.get(p)
        if np_val is not None and np_val > 0:
            out[p] = round(ocf_val / np_val, 4)
    return dict(sorted(out.items(), key=lambda kv: _period_sort_key(kv[0])))


def _find_comparable_period_pair(series: dict[str, float]) -> tuple[str, float, str, float] | None:
    """Return the latest comparable (prev_period, prev_val, curr_period, curr_val) pair.

    Avoids comparing an interim cumulative period (e.g. 2026Q1-Q3, 9 months) against a full
    annual period (e.g. 2025, 12 months). Prefers same-period YoY for the latest interim period,
    otherwise falls back to the latest two full annual periods.
    """
    if len(series) < 2:
        return None
    ordered = sorted(series.items(), key=lambda kv: _period_sort_key(kv[0]))
    curr_p, curr_v = ordered[-1]
    m_interim = re.fullmatch(r"(\d{4})(Q1(?:-Q[2-4])?|Q[2-4])", curr_p)
    if m_interim:
        prev_yoy = f"{int(m_interim.group(1)) - 1}{m_interim.group(2)}"
        if prev_yoy in series:
            return prev_yoy, series[prev_yoy], curr_p, curr_v
    annuals = [(p, v) for p, v in ordered if re.fullmatch(r"\d{4}", p)]
    if len(annuals) >= 2:
        (p1, v1), (p2, v2) = annuals[-2], annuals[-1]
        return p1, v1, p2, v2
    return None


def _derive_single_quarter_series(series: dict[str, float]) -> dict[str, tuple[float, str]]:
    """Derive single-quarter flow values (YYYYQ1..YYYYQ4) from cumulative HYDC/upload series.

    Returns { 'YYYYQ1': (val, 'original'), 'YYYYQ2': (val, 'derived'), ... }.
    """
    out: dict[str, tuple[float, str]] = {}
    by_year: dict[str, dict[str, float]] = {}
    for p, val in series.items():
        if re.fullmatch(r"\d{4}", p):
            by_year.setdefault(p, {})["FY"] = val
        elif m_cum := re.fullmatch(r"(\d{4})Q1-Q([2-4])", p):
            yr, q = m_cum.group(1), m_cum.group(2)
            by_year.setdefault(yr, {})[f"C{q}"] = val
            if q == "4":
                by_year[yr]["FY"] = val
        elif m_q := re.fullmatch(r"(\d{4})Q([1-4])", p):
            yr, q = m_q.group(1), m_q.group(2)
            by_year.setdefault(yr, {})[f"Q{q}"] = val
            if q == "1":
                by_year[yr]["C1"] = val

    for yr in sorted(by_year):
        bucket = by_year[yr]
        if "Q1" in bucket:
            out[f"{yr}Q1"] = (round(bucket["Q1"], 4), "original")
        if "Q2" in bucket:
            out[f"{yr}Q2"] = (round(bucket["Q2"], 4), "original")
        elif "C2" in bucket and "C1" in bucket:
            out[f"{yr}Q2"] = (round(bucket["C2"] - bucket["C1"], 4), "derived")
        if "Q3" in bucket:
            out[f"{yr}Q3"] = (round(bucket["Q3"], 4), "original")
        elif "C3" in bucket and "C2" in bucket:
            out[f"{yr}Q3"] = (round(bucket["C3"] - bucket["C2"], 4), "derived")
        if "Q4" in bucket:
            out[f"{yr}Q4"] = (round(bucket["Q4"], 4), "original")
        elif "FY" in bucket and "C3" in bucket:
            out[f"{yr}Q4"] = (round(bucket["FY"] - bucket["C3"], 4), "derived")
    return dict(sorted(out.items(), key=lambda kv: _period_sort_key(kv[0])))


def _compact_summary_periods(series: dict[str, float]) -> dict[str, float]:
    """Keep <=6 key periods (annuals + latest interim + prior-year YoY interim) for summary tables."""
    if len(series) <= 6:
        return series
    ordered = sorted(series.items(), key=lambda kv: _period_sort_key(kv[0]))
    keys_set = {p for p, _ in ordered}
    keep: set[str] = set()
    annuals = [p for p, _ in ordered if re.fullmatch(r"\d{4}(?:-12-31)?", p)]
    for p in annuals[-4:]:
        keep.add(p)
    latest_p = ordered[-1][0]
    keep.add(latest_p)
    # Include same-period prior-year YoY comparable for interim latest period
    if m_cum := re.fullmatch(r"(\d{4})(Q1(?:-Q[2-4])?|Q[2-4])", latest_p):
        prev_yoy = f"{int(m_cum.group(1)) - 1}{m_cum.group(2)}"
        if prev_yoy in keys_set:
            keep.add(prev_yoy)
    elif m_iso := re.fullmatch(r"(\d{4})-(\d{2}-\d{2})", latest_p):
        if m_iso.group(2) != "12-31":
            prev_yoy = f"{int(m_iso.group(1)) - 1}-{m_iso.group(2)}"
            if prev_yoy in keys_set:
                keep.add(prev_yoy)
    return {p: v for p, v in ordered if p in keep}


def _select_editorial_financial_series(chart_series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select up to 6 key rows (latest 4 annuals + latest interim + YoY interim) for editorial_input."""
    if len(chart_series) <= 6:
        return list(chart_series)
    by_p = {str(r["period"]): r for r in chart_series}
    annuals = [str(r["period"]) for r in chart_series if re.fullmatch(r"\d{4}", str(r["period"]))]
    keep: set[str] = set(annuals[-4:])
    latest_p = str(chart_series[-1]["period"])
    keep.add(latest_p)
    if m_cum := re.fullmatch(r"(\d{4})(Q1(?:-Q[2-4])?|Q[2-4])", latest_p):
        prev_yoy = f"{int(m_cum.group(1)) - 1}{m_cum.group(2)}"
        if prev_yoy in by_p:
            keep.add(prev_yoy)
    return [r for r in chart_series if str(r["period"]) in keep]


def _build_chart_series(
    normalized: dict[str, Any],
    metrics: dict[str, Any],
    public_ratios: dict[str, dict[str, float]],
    *,
    is_fin_inst: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build ANALYSIS_JSON chart_series & metric_catalog for interactive charts."""
    rev = _collect_field_series_yi(normalized, "revenue")
    cost = _collect_field_series_yi(normalized, "operating_cost")
    np_ = _collect_field_series_yi(normalized, "net_profit")
    ocf = _collect_field_series_yi(normalized, "operating_cash_flow")
    ta = _collect_field_series_yi(normalized, "total_assets")
    tl = _collect_field_series_yi(normalized, "total_liabilities")
    dar = _collect_metric_series(metrics, "debt_to_asset_ratio")
    cr = _collect_metric_series(metrics, "current_ratio")
    gm = _collect_metric_series(metrics, "gross_margin")
    nm = _collect_metric_series(metrics, "net_margin")

    # Align by year or period label
    periods_set = set(rev) | set(np_) | set(ocf) | set(public_ratios)
    for p in list(ta.keys()):
        yr = p[:4] if re.fullmatch(r"\d{4}-12-31", p) else p
        periods_set.add(yr)
    periods = sorted(periods_set, key=_period_sort_key)

    def lookup_instant(series: dict[str, float], p: str) -> float | None:
        if p in series:
            return series[p]
        if f"{p}-12-31" in series:
            return series[f"{p}-12-31"]
        m_cum = re.fullmatch(r"(\d{4})Q1-Q([2-4])", p)
        if m_cum:
            end_md = {"2": "06-30", "3": "09-30", "4": "12-31"}[m_cum.group(2)]
            return series.get(f"{m_cum.group(1)}-{end_md}")
        m_q1 = re.fullmatch(r"(\d{4})Q1", p)
        if m_q1:
            return series.get(f"{m_q1.group(1)}-03-31")
        return None

    # Deduplicate periods where both "2026Q1-Q3" and "2026-09-30" exist (merge into duration key)
    filtered_periods: list[str] = []
    duration_dates: set[str] = set()
    for p in periods:
        m_cum = re.fullmatch(r"(\d{4})Q1-Q([2-4])", p)
        if m_cum:
            end_md = {"2": "06-30", "3": "09-30", "4": "12-31"}[m_cum.group(2)]
            duration_dates.add(f"{m_cum.group(1)}-{end_md}")
        elif re.fullmatch(r"\d{4}Q1", p):
            duration_dates.add(f"{p[:4]}-03-31")
    for p in periods:
        if p in duration_dates:
            continue
        filtered_periods.append(p)

    chart_series: list[dict[str, Any]] = []
    for p in filtered_periods:
        pr = public_ratios.get(p, {})
        cr_val = lookup_instant(cr, p) if lookup_instant(cr, p) is not None else pr.get("流动比率")
        if is_fin_inst and isinstance(cr_val, (int, float)) and cr_val <= 0:
            cr_val = None
        row: dict[str, Any] = {
            "period": p,
            "revenue": rev.get(p, pr.get("营业收入")),
            "net_profit": np_.get(p, pr.get("净利润")),
            "operating_cash_flow": ocf.get(p),
            "total_assets": lookup_instant(ta, p) if lookup_instant(ta, p) is not None else pr.get("总资产"),
            "total_liabilities": lookup_instant(tl, p) if lookup_instant(tl, p) is not None else pr.get("总负债"),
            "debt_to_asset_ratio": lookup_instant(dar, p) if lookup_instant(dar, p) is not None else pr.get("资产负债率"),
            "current_ratio": cr_val,
            "gross_margin": gm.get(p),
            "net_margin": nm.get(p),
        }
        if row["net_margin"] is None and row["revenue"] and row["net_profit"] is not None:
            row["net_margin"] = round(row["net_profit"] / row["revenue"], 6)
        chart_series.append(row)

    metric_specs = [
        ("revenue", "营业收入", "亿元", "亿元", "盈利", "original", "合并口径营业收入变化趋势，观察主营规模扩张节奏。"),
        ("net_profit", "净利润", "亿元", "亿元", "盈利", "original", "合并口径净利润变化趋势，需结合经营现金流验证盈利质量。"),
        ("operating_cash_flow", "经营现金流净额", "亿元", "亿元", "现金流", "original", "经营活动产生的现金流量净额，衡量主业真实造血能力。"),
        ("gross_margin", "毛利率", "ratio", "%", "盈利", "derived", "反映产品定价权与成本传导能力，需关注异常波动。"),
        ("net_margin", "净利率", "ratio", "%", "盈利", "derived", "衡量单位营收的最终留存利润水平。"),
        ("debt_to_asset_ratio", "资产负债率", "ratio", "%", "偿债", "derived", "总负债占总资产比例，衡量长期财务杠杆水平。"),
        ("current_ratio", "流动比率", "倍", "倍", "偿债", "derived", "流动资产对流动负债覆盖倍数，衡量短期偿付安全垫。"),
        ("total_assets", "总资产", "亿元", "亿元", "偿债", "original", "期末资产总规模变化趋势。"),
    ]

    # Derive single-quarter flow metrics (Q1/Q2/Q3/Q4) from cumulative quarterly statements
    q_rev = _derive_single_quarter_series(rev)
    q_cost = _derive_single_quarter_series(cost)
    q_np = _derive_single_quarter_series(np_)
    q_ocf = _derive_single_quarter_series(ocf)
    q_gm: dict[str, tuple[float, str]] = {}
    q_nm: dict[str, tuple[float, str]] = {}
    for qp, (rv, _) in q_rev.items():
        if rv > 0:
            if qp in q_cost:
                q_gm[qp] = (round((rv - q_cost[qp][0]) / rv, 6), "derived")
            if qp in q_np:
                q_nm[qp] = (round(q_np[qp][0] / rv, 6), "derived")
    flow_quarter_maps: dict[str, dict[str, tuple[float, str]]] = {
        "revenue": q_rev,
        "net_profit": q_np,
        "operating_cash_flow": q_ocf,
        "gross_margin": q_gm,
        "net_margin": q_nm,
    }
    has_quarterly_data = bool(q_rev or q_np or q_ocf) or any(
        not re.fullmatch(r"\d{4}", str(r["period"])) for r in chart_series
    )

    metric_catalog: list[dict[str, Any]] = []
    for key, name, unit, display_unit, group, origin, scope_text in metric_specs:
        period_series: dict[str, dict[str, Any]] = {}
        values_list: list[dict[str, Any]] = []
        valid_points: list[tuple[str, float]] = []
        is_flow_metric = key in flow_quarter_maps
        for row in chart_series:
            p = str(row["period"])
            val = row.get(key)
            meta = _parse_period_meta(p)
            if meta is None:
                continue
            yr, q_num, mode, report_kind, basis = meta
            pt = {
                "period": p,
                "year": yr,
                "quarter": q_num,
                "mode": mode,
                "report_kind": report_kind,
                "basis": basis,
                "value": val,
                "value_origin": origin if val is not None else "missing",
            }
            period_series[f"{mode}:{p}"] = pt
            values_list.append(pt)
            if isinstance(val, (int, float)):
                valid_points.append((p, float(val)))
            if has_quarterly_data and not is_flow_metric and val is not None:
                qp = f"{yr}Q{q_num}"
                period_series[f"quarter:{qp}"] = {
                    "period": qp,
                    "year": yr,
                    "quarter": q_num,
                    "mode": "quarter",
                    "report_kind": f"第{q_num}季度",
                    "basis": "季末时点",
                    "value": val,
                    "value_origin": origin,
                }
        if has_quarterly_data and is_flow_metric:
            for qp, (qval, qorig) in flow_quarter_maps[key].items():
                m_qp = re.fullmatch(r"(\d{4})Q([1-4])", qp)
                if not m_qp:
                    continue
                yr, q_num = m_qp.group(1), int(m_qp.group(2))
                period_series[f"quarter:{qp}"] = {
                    "period": qp,
                    "year": yr,
                    "quarter": q_num,
                    "mode": "quarter",
                    "report_kind": f"第{q_num}季度",
                    "basis": "单季度" if qorig == "original" else "单季度（累计拆分）",
                    "value": qval,
                    "value_origin": qorig,
                }
        if valid_points:
            lp, lv = valid_points[-1]
            fmt_lv = f"{lv * 100:.2f}%" if unit == "ratio" else f"{lv:,.2f} {display_unit}"
            reading = f"最新一期（{_period_display_label(lp)}）{name}为 {fmt_lv}；共覆盖 {len(valid_points)} 个可比期间。"
        elif key == "current_ratio" and is_fin_inst:
            reading = "当前为金融机构口径，不适用一般工商企业流动比率，保留不可计算，不补零。"
        else:
            reading = f"当前资料缺少{name}所需字段，保留不可计算，不补零。"
        metric_catalog.append(
            {
                "id": key,
                "key": key,
                "name": name,
                "label": name,
                "unit": unit,
                "display_unit": display_unit,
                "group": group,
                "scope_text": scope_text,
                "reading": reading,
                "period_type_label": "报告期",
                "period_series": period_series,
                "values": values_list,
            }
        )
    return chart_series, metric_catalog


def _build_statement_tables(normalized: dict[str, Any]) -> dict[str, Any]:
    """Build statementTables (bs/is/cf) in 亿元 for build_indicator_workbook.py."""
    by_field: dict[str, dict[str, float]] = {}
    for r in normalized.get("records", []):
        if r.get("unit") != "万元":
            continue
        f = str(r.get("field") or "")
        p = str(r.get("period") or "")
        v = _safe_float(r.get("value"))
        if f and p and v is not None:
            by_field.setdefault(f, {})[p] = round(v / 10000.0, 2)

    def make_table(spec: list[tuple[str, str, bool]]) -> dict[str, Any]:
        periods = sorted({p for f, _, _ in spec for p in by_field.get(f, {})}, key=_period_sort_key)
        rows = []
        for f, label, is_key in spec:
            if f not in by_field:
                continue
            rows.append(
                {
                    "label": label,
                    "key": is_key,
                    "values": [by_field[f].get(p) for p in periods],
                }
            )
        return {"unit": "亿元", "periods": periods, "rows": rows}

    bs_spec = [
        ("cash", "货币资金", True),
        ("accounts_receivable", "应收账款", True),
        ("inventory", "存货", True),
        ("current_assets", "流动资产合计", False),
        ("fixed_assets", "固定资产", False),
        ("total_assets", "资产总计", True),
        ("short_term_borrowings", "短期借款", True),
        ("accounts_payable", "应付账款", False),
        ("current_liabilities", "流动负债合计", False),
        ("long_term_borrowings", "长期借款", True),
        ("total_liabilities", "负债合计", True),
        ("total_equity", "所有者权益合计", True),
    ]
    is_spec = [
        ("revenue", "营业收入", True),
        ("operating_cost", "营业成本", False),
        ("selling_expense", "销售费用", False),
        ("admin_expense", "管理费用", False),
        ("rd_expense", "研发费用", False),
        ("finance_expense", "财务费用", False),
        ("operating_profit", "营业利润", True),
        ("net_profit", "净利润", True),
    ]
    cf_spec = [
        ("cash_received_from_sales", "销售商品、提供劳务收到的现金", False),
        ("operating_cash_flow", "经营活动产生的现金流量净额", True),
        ("capital_expenditure", "购建固定资产等支付的现金", False),
        ("investing_cash_flow", "投资活动产生的现金流量净额", True),
        ("financing_cash_flow", "筹资活动产生的现金流量净额", True),
    ]
    return {
        "bs": make_table(bs_spec),
        "is": make_table(is_spec),
        "cf": make_table(cf_spec),
    }


def _is_financial_institution(company_name: str, basic: dict[str, Any] | None) -> bool:
    """Detect commercial banks / insurers / securities / trusts where industrial leverage & current ratio do not apply."""
    ind = ""
    if isinstance(basic, dict):
        ind = str(basic.get("行业代码中文") or basic.get("所属行业") or basic.get("行业") or "")
    blob = f"{company_name} {ind}"
    return any(
        kw in blob
        for kw in ("商业银行", "农村商业银行", "银行股份", "证券股份", "保险股份", "信托", "金融租赁", "消费金融", "货币金融服务", "资本市场服务", "保险业")
    ) or (company_name.endswith("银行") or "银行有限公司" in company_name)


def _extract_main_business_breakdown(finance_report: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract top-5 current-year main business segments from get_enterprise_finance_report."""
    raw = finance_report.get("主营构成-当年") or finance_report.get("主营构成")
    if isinstance(raw, dict):
        items = raw.get("按产品") or raw.get("按行业") or raw.get("明细") or []
    elif isinstance(raw, list):
        items = raw
    else:
        items = []
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        compact = {
            k: v
            for k, v in it.items()
            if k in ("分类", "主营构成", "项目名称", "产品名称", "行业名称", "主营收入", "营业收入", "收入占比", "主营利润", "毛利率", "报告期")
            and v not in (None, "")
        }
        if compact:
            out.append(compact)
        if len(out) >= 5:
            break
    return out


def _build_financial_analysis(
    normalized: dict[str, Any],
    metrics: dict[str, Any],
    public_ratios: dict[str, dict[str, float]],
    data_mode: str,
    source_desc: str,
    *,
    is_fin_inst: bool = False,
    has_full_public_statements: bool = False,
) -> list[dict[str, Any]]:
    """Build strict 4-dimension financialAnalysis array matching render_marketing_template.py."""
    cr = _collect_metric_series(metrics, "current_ratio")
    qr = _collect_metric_series(metrics, "quick_ratio")
    dar = _collect_metric_series(metrics, "debt_to_asset_ratio")
    gm = _collect_metric_series(metrics, "gross_margin")
    nm = _collect_metric_series(metrics, "net_margin")
    rev = _collect_field_series_yi(normalized, "revenue")
    np_ = _collect_field_series_yi(normalized, "net_profit")
    ta = _collect_field_series_yi(normalized, "total_assets")
    tl = _collect_field_series_yi(normalized, "total_liabilities")
    te = _collect_field_series_yi(normalized, "total_equity")
    ocf = _collect_field_series_yi(normalized, "operating_cash_flow")
    icf = _collect_field_series_yi(normalized, "investing_cash_flow")
    fcf = _collect_field_series_yi(normalized, "financing_cash_flow")
    ar = _collect_field_series_yi(normalized, "accounts_receivable")
    inv = _collect_field_series_yi(normalized, "inventory")
    cash_rev = _collect_metric_series(metrics, "cash_to_revenue_ratio")
    ocf_np = _collect_metric_series(metrics, "ocf_to_net_profit_ratio") or _compute_ocf_to_net_profit(ocf, np_)

    def _instant_key(period_str: str) -> str:
        return f"{period_str}-12-31" if re.fullmatch(r"\d{4}", period_str) else period_str

    # Backfill from public_ratios using normalized instant period keys to avoid duplicating YYYY & YYYY-12-31
    if not cr:
        cr = {_instant_key(p): v["流动比率"] for p, v in sorted(public_ratios.items()) if "流动比率" in v}
    if not qr:
        qr = {_instant_key(p): v["速动比率"] for p, v in sorted(public_ratios.items()) if "速动比率" in v}
    if is_fin_inst:
        cr = {p: val for p, val in cr.items() if val > 0}
        qr = {p: val for p, val in qr.items() if val > 0}
    for p, v in sorted(public_ratios.items()):
        if "资产负债率" in v:
            ik = _instant_key(p)
            if ik not in dar:
                dar[ik] = v["资产负债率"]
    dar = dict(sorted(dar.items(), key=lambda kv: _period_sort_key(kv[0])))
    if not rev:
        rev = {p: v["营业收入"] for p, v in sorted(public_ratios.items()) if "营业收入" in v}
    if not np_:
        np_ = {p: v["净利润"] for p, v in sorted(public_ratios.items()) if "净利润" in v}
    if not nm and rev and np_:
        nm = {p: round(np_[p] / rev[p], 6) for p in rev if p in np_ and rev[p]}

    rev_yoy = {p: v["营收同比"] for p, v in sorted(public_ratios.items()) if "营收同比" in v}
    np_yoy = {p: v["净利同比"] for p, v in sorted(public_ratios.items()) if "净利同比" in v}

    short_rows: list[dict[str, Any]] = []
    if cr:
        short_rows.append(
            {
                "name": "流动比率",
                "periodType": "instant",
                "valueType": "multiple",
                "values": cr,
                "note": "衡量流动资产对流动负债的覆盖倍数；需结合受限资金与存货变现核实。",
            }
        )
    if qr:
        short_rows.append(
            {
                "name": "速动比率",
                "periodType": "instant",
                "valueType": "multiple",
                "values": qr,
                "note": "剔除存货后的短期偿债覆盖；需核对应收账款账龄与可回收性。",
            }
        )
    if not short_rows:
        short_rows.append(
            {
                "name": "短期偿债指标",
                "periodType": "instant",
                "valueType": "text",
                "text": (
                    "不适用（金融企业无一般工商企业流动／速动比率口径，需核查流动性覆盖率 LCR 与净稳定资金比例 NSFR）"
                    if is_fin_inst
                    else "缺失（原表未提供流动资产、流动负债及货币资金明细）"
                ),
                "note": (
                    "商业银行等金融机构资产负债结构以存贷款及同业往来为主，短期流动性应以监管 LCR/NSFR 与同业负债占比评估。"
                    if is_fin_inst
                    else "需补充完整资产负债表及货币资金受限明细后方可评估短期周转安全垫。"
                ),
            }
        )

    long_rows: list[dict[str, Any]] = []
    if dar:
        long_rows.append(
            {
                "name": "资产负债率",
                "periodType": "instant",
                "valueType": "ratio",
                "display": "percent",
                "values": dar,
                "note": "衡量整体财务杠杆水平；需穿透区分有息债务与经营性应付。",
            }
        )
    if ta:
        long_rows.append(
            {
                "name": "总资产",
                "periodType": "instant",
                "valueType": "amount",
                "values": ta,
                "note": "期末资产总规模。",
            }
        )
    if tl:
        long_rows.append(
            {
                "name": "总负债",
                "periodType": "instant",
                "valueType": "amount",
                "values": tl,
                "note": "期末负债总规模；不含表外担保与隐性债务。",
            }
        )
    if te:
        long_rows.append(
            {
                "name": "净资产",
                "periodType": "instant",
                "valueType": "amount",
                "values": te,
                "note": "期末所有者权益合计。",
            }
        )
    if not long_rows:
        long_rows.append(
            {
                "name": "长期偿债与杠杆指标",
                "periodType": "instant",
                "valueType": "text",
                "text": "缺失（未取得资产负债表总资产、总负债及有息债务数据）",
                "note": "需补充完整资产负债表及借款明细后方可评估长期杠杆与期限结构。",
            }
        )

    # Solvency judgment
    latest_dar = list(dar.values())[-1] if dar else None
    latest_cr = list(cr.values())[-1] if cr else None
    if is_fin_inst:
        short_judge = "金融企业不适用一般工商企业流动／速动比率口径，短期流动性须核查流动性覆盖率（LCR）、净稳定资金比例（NSFR）及同业负债占比。"
        long_judge = (
            f"最新一期资产负债率 {latest_dar * 100:.2f}%，系金融机构以吸收存款与同业负债为主的正常经营属性；长期偿付能力须核查核心一级资本充足率、资本充足率及拨备覆盖率。"
            if latest_dar is not None
            else "缺少金融监管资本充足率与拨备指标，长期偿付能力暂无法判断。"
        )
        solvency_judge = (
            f"该主体为金融机构，最新资产负债率 {latest_dar * 100:.2f}% 属高杠杆经营常态，不适用工业企业流动比率及 70% 杠杆警戒线；须补充审计报告核查资本充足率、不良率、拨备覆盖率与流动性覆盖率。"
            if latest_dar is not None
            else "现有资料缺少金融监管核心指标（资本充足率、不良率、拨备覆盖率、LCR），偿债能力暂无法判断。"
        )
    else:
        short_judge = (
            f"最新一期流动比率 {latest_cr:.2f} 倍"
            + ("，短期流动性覆盖偏紧，需优先核实受限资金与到期债务衔接。" if latest_cr < 1.2 else "，表观流动性尚可，仍需核实受限资金与应收变现质量。")
            if latest_cr is not None
            else "缺少流动资产与短期有息债务明细，短期偿债安全垫暂无法判断。"
        )
        long_judge = (
            f"最新一期资产负债率 {latest_dar * 100:.2f}%"
            + ("，杠杆偏高，需穿透有息债务期限与表外担保。" if latest_dar >= 0.7 else "，整体杠杆处于可观察区间，需核实有息负债占比与表外义务。")
            if latest_dar is not None
            else "缺少资产负债率与长期债务明细，长期偿债结构暂无法判断。"
        )
        solvency_judge = (
            f"最新资产负债率 {latest_dar * 100:.2f}%"
            + (f"、流动比率 {latest_cr:.2f} 倍" if latest_cr is not None else "")
            + "；公开或简表口径未穿透有息债务到期分布与表外担保，首访须补齐融资明细与征信。"
            if latest_dar is not None
            else "现有资料未提供完整资产负债表，偿债能力暂无法形成完整判断，须先补三表与融资明细。"
        )

    # Profitability
    profit_rows: list[dict[str, Any]] = []
    if rev:
        profit_rows.append({"name": "营业收入", "periodType": "duration", "valueType": "amount", "values": rev, "note": "主营与整体营收规模变动趋势。"})
    if rev_yoy:
        profit_rows.append({"name": "营收同比", "periodType": "duration", "valueType": "ratio", "display": "percent", "values": rev_yoy, "note": "公开财报口径营业收入同比增速。"})
    if np_:
        profit_rows.append({"name": "净利润", "periodType": "duration", "valueType": "amount", "values": np_, "note": "含非经常性损益影响，需核对扣非净利润。"})
    if np_yoy:
        profit_rows.append({"name": "净利同比", "periodType": "duration", "valueType": "ratio", "display": "percent", "values": np_yoy, "note": "公开财报口径净利润同比增速。"})
    if gm:
        profit_rows.append({"name": "毛利率", "periodType": "duration", "valueType": "ratio", "display": "percent", "values": gm, "note": "核心产品或服务盈利空间。"})
    if nm:
        profit_rows.append({"name": "净利率", "periodType": "duration", "valueType": "ratio", "display": "percent", "values": nm, "note": "净利润占营业收入比例；需排除补助与处置损益干扰。"})
    if not profit_rows:
        profit_rows.append(
            {
                "name": "盈利能力核心指标",
                "periodType": "duration",
                "valueType": "text",
                "text": "缺失（未取得利润表营业收入与净利润数据）",
                "note": "需补充近三年及最新一期利润表与纳税申报表进行盈利质量核查。",
            }
        )

    latest_rev = list(rev.values())[-1] if rev else None
    latest_np = list(np_.values())[-1] if np_ else None
    latest_nm = list(nm.values())[-1] if nm else None
    if latest_rev is not None and latest_np is not None:
        profit_judge = (
            f"最新一期营业收入 {latest_rev:,.2f} 亿元、净利润 {latest_np:,.2f} 亿元"
            + (f"（净利率 {latest_nm * 100:.2f}%）" if latest_nm is not None else "")
            + ("，盈利承压或亏损，须核实主业毛利下滑原因及持续经营能力。" if latest_np < 0 else "，需进一步核实毛利率构成、扣非净利润及政府补助占比。")
        )
    else:
        profit_judge = "缺少利润表核心收入与利润数据，盈利质量与可持续性暂无法判断。"

    # Operations
    ops_rows: list[dict[str, Any]] = []
    ar_days = _collect_metric_series(metrics, "ar_turnover_days")
    inv_days = _collect_metric_series(metrics, "inventory_turnover_days")
    if ar:
        ops_rows.append({"name": "应收账款", "periodType": "instant", "valueType": "amount", "values": ar, "note": "需结合账龄分布与前五大欠款方集中度核查。"})
    if inv:
        ops_rows.append({"name": "存货", "periodType": "instant", "valueType": "amount", "values": inv, "note": "需结合库龄、订单覆盖与跌价准备核查。"})
    if ar_days:
        ops_rows.append({"name": "应收账款周转天数", "periodType": "duration", "valueType": "days", "values": ar_days, "note": "反映销售回款周期。"})
    if inv_days:
        ops_rows.append({"name": "存货周转天数", "periodType": "duration", "valueType": "days", "values": inv_days, "note": "反映存货去化效率。"})
    # Total asset turnover if rev & ta overlap
    tat: dict[str, float] = {}
    for p, r_val in rev.items():
        ta_val = ta.get(p) or ta.get(f"{p}-12-31")
        if ta_val and ta_val > 0:
            tat[p] = round(r_val / ta_val, 4)
    if tat:
        ops_rows.append({"name": "总资产周转率（期末口径）", "periodType": "duration", "valueType": "multiple", "values": tat, "note": "营业收入/期末总资产，仅作粗口径参考；精确周转需补应收、存货与应付明细。"})
    if not ar and not inv:
        ops_rows.append(
            {
                "name": "应收／存货／应付周转明细",
                "periodType": "duration",
                "valueType": "text",
                "text": "缺失（未提供应收账款、存货、应付账款及营业成本明细）",
                "note": "公开简报不含应收与存货余额，营运资金占用与账期匹配须补三表及往来明细。",
            }
        )
    ops_judge = (
        "已基于上传报表计算应收／存货规模与周转，但账龄、库龄及在手订单覆盖仍须首访核实。"
        if (ar or inv)
        else "当前仅见宏观营收与总资产口径，缺少应收账款、存货与应付明细，营运资金占用与回款周期暂无法判断。"
    )

    # Cashflow
    cf_rows: list[dict[str, Any]] = []
    if ocf:
        cf_rows.append({"name": "经营活动现金流量净额", "periodType": "duration", "valueType": "amount", "values": ocf, "note": "衡量主业造血与第一还款来源。"})
    if icf:
        cf_rows.append({"name": "投资活动现金流量净额", "periodType": "duration", "valueType": "amount", "values": icf, "note": "反映资本开支与对外投资资金消耗。"})
    if fcf:
        cf_rows.append({"name": "筹资活动现金流量净额", "periodType": "duration", "valueType": "amount", "values": fcf, "note": "反映外部融资净流入或净偿还压力。"})
    if cash_rev:
        cf_rows.append({"name": "销售商品收现比", "periodType": "duration", "valueType": "ratio", "display": "percent", "values": cash_rev, "note": "销售收现/营业收入，检验收入含金量。"})
    if ocf_np:
        cf_rows.append({"name": "净现比（经营现金流／净利润）", "periodType": "duration", "valueType": "multiple", "values": ocf_np, "note": "检验利润现金转化质量。"})
    if not cf_rows:
        cf_rows.append(
            {
                "name": "现金流量表核心指标",
                "periodType": "duration",
                "valueType": "text",
                "text": "缺失（当前资料未提供现金流量表，经营／投资／筹资现金流净额不可计算）",
                "note": "未提供现金流量表不推定现金恶化，但第一还款来源与利润收现能力必须先补现金流量表及银行流水后判断。",
            }
        )
    latest_ocf = list(ocf.values())[-1] if ocf else None
    cf_judge = (
        f"最新一期经营活动现金流量净额 {latest_ocf:,.2f} 亿元"
        + ("，经营净流出，需重点核实回款节奏与营运资金垫付原因。" if latest_ocf < 0 else "，经营现金流为正，仍需核对银行流水与受限资金扣减后的可支配现金。")
        if latest_ocf is not None
        else "当前缺少现金流量表及银行流水，利润现金转化与第一还款来源暂无法判断，不推定现金流恶化。"
    )

    mode_note = (
        "用户上传报表＋行业洞察交叉核验"
        if data_mode == "dual_source"
        else (
            "用户上传报表口径"
            if data_mode == "upload_only"
            else ("行业洞察公开完整三表口径" if has_full_public_statements else "行业洞察公开年度指标口径")
        )
    )
    def _compact_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row.get("values"), dict) and len(row["values"]) > 6:
                copied = dict(row)
                copied["values"] = _compact_summary_periods(row["values"])
                out.append(copied)
            else:
                out.append(row)
        return out

    return [
        {
            "id": "solvency",
            "title": "偿债能力",
            "scope": f"按{mode_note}评估短期流动性安全垫与长期财务杠杆结构。",
            "judgment": solvency_judge,
            "sections": [
                {"id": "short_term", "title": "短期偿债能力", "judgment": short_judge, "rows": _compact_rows(short_rows)},
                {"id": "long_term", "title": "长期偿债能力", "judgment": long_judge, "rows": _compact_rows(long_rows)},
            ],
            "verify": "核实受限货币资金、短期/长期有息借款到期日分布、银行授信实际提用及表外对外担保。",
            "source": source_desc,
        },
        {
            "id": "profitability",
            "title": "盈利能力",
            "scope": f"按{mode_note}评估营收增长、利润规模与盈利可持续性。",
            "judgment": profit_judge,
            "rows": _compact_rows(profit_rows),
            "verify": "核实分业务毛利率、扣非净利润、政府补助与非经常性损益占比，以及纳税申报表口径一致性。",
            "source": source_desc,
        },
        {
            "id": "operations",
            "title": "营运能力",
            "scope": f"按{mode_note}评估资产周转效率、上下游账期与营运资金占用。",
            "judgment": ops_judge,
            "rows": _compact_rows(ops_rows),
            "verify": "核实应收账款前五大欠款方与账龄、存货库龄与在手订单覆盖率、主要供应商应付账期。",
            "source": source_desc,
        },
        {
            "id": "cashflow",
            "title": "现金流状况",
            "scope": f"按{mode_note}评估利润现金转化、资本开支与第一还款来源。",
            "judgment": cf_judge,
            "rows": _compact_rows(cf_rows),
            "verify": "核实近三年及最新一期完整现金流量表、近12个月主要银行对公账户流水及票据贴现情况。",
            "source": source_desc,
        },
    ]


def _is_supply_chain_concentration_credible(
    sc_data: dict[str, Any],
    cust_top5: float | None,
    rev: dict[str, float],
) -> tuple[bool, str]:
    """Validate whether MCP supply-chain customer concentration is credible vs tiny-sample distortion."""
    if cust_top5 is None:
        return False, ""
    cust_list = sc_data.get("客户") if isinstance(sc_data.get("客户"), list) else []
    latest_rev_yi = list(rev.values())[-1] if rev else 0.0
    if not cust_list:
        return True, ""
    if len(cust_list) <= 2 and cust_top5 >= 0.95:
        return (
            False,
            f"公开供应链仅披露 {len(cust_list)} 家客户即合计占比 {cust_top5 * 100:.1f}%，属抽样口径残缺",
        )
    if latest_rev_yi <= 0:
        return True, ""
    total_yi = 0.0
    parsed_amt_cnt = 0
    for item in cust_list:
        if not isinstance(item, dict):
            continue
        raw_amt = item.get("金额（万元）") if item.get("金额（万元）") not in (None, "") else item.get("金额")
        num = _safe_float(raw_amt)
        if num is not None and num > 0:
            parsed_amt_cnt += 1
            # MCP supply_chain amounts are in 万元
            total_yi += num / 10000.0
    if parsed_amt_cnt > 0:
        coverage_ratio = total_yi / latest_rev_yi
        if coverage_ratio < 0.01:
            return (
                False,
                f"公开供应链仅抓取到 {len(cust_list)} 条客户记录（合计约 {total_yi:,.4f} 亿元，不足最新一期营收 {latest_rev_yi:,.2f} 亿元的 1%），属抽样口径残缺",
            )
        if len(cust_list) == 1 and cust_top5 >= 0.95 and coverage_ratio < 0.05:
            return (
                False,
                f"公开供应链仅抓取到 1 条客户记录（约 {total_yi:,.4f} 亿元），推算占比 {cust_top5 * 100:.1f}% 属口径残缺",
            )
    return True, ""


def _build_eight_dim_risks(
    bundle: dict[str, Any],
    normalized: dict[str, Any],
    metrics: dict[str, Any],
    public_ratios: dict[str, dict[str, float]],
    conflicts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministic 8-dimension pre-scan matching render_marketing_template.validate_fields."""
    scope = bundle["scope"]
    data_mode = scope["data_mode"]
    risk_data = bundle.get("risk") or {}
    sc_data = bundle.get("supply_chain") or {}
    cl_data = bundle.get("credit_line") or {}
    note_period, latest_notes = _select_latest_hydc_notes(bundle.get("hydc_notes"))
    rev = _collect_field_series_yi(normalized, "revenue") or {p: v["营业收入"] for p, v in sorted(public_ratios.items()) if "营业收入" in v}
    np_ = _collect_field_series_yi(normalized, "net_profit") or {p: v["净利润"] for p, v in sorted(public_ratios.items()) if "净利润" in v}
    dar = _collect_metric_series(metrics, "debt_to_asset_ratio") or {p: v["资产负债率"] for p, v in sorted(public_ratios.items()) if "资产负债率" in v}
    cr = _collect_metric_series(metrics, "current_ratio") or {p: v["流动比率"] for p, v in sorted(public_ratios.items()) if "流动比率" in v}
    ocf = _collect_field_series_yi(normalized, "operating_cash_flow")
    ar = _collect_field_series_yi(normalized, "accounts_receivable")
    inv = _collect_field_series_yi(normalized, "inventory")

    risks: list[dict[str, Any]] = []

    # 1. data dimension
    if conflicts and not scope.get("has_full_public_statements"):
        c0 = conflicts[0]
        risks.append(
            {
                "id": "data-dual-source-conflict",
                "dimension": "data",
                "kind": "identified",
                "level": "red",
                "conclusionStatus": "priority",
                "title": "上传报表与公开财报存在口径差异",
                "conclusion": f"共发现 {len(conflicts)} 项跨源差异（如 {c0['item']} 差异 {c0['relative_diff_pct']}%），须先确认报表版本与合并范围。",
                "marketingImpact": "口径未对齐前不推进内部立项，先以核对审计报告与合并范围为主。",
                "changeCondition": "取得盖章审计报告及附注说明差异源于追溯重述、母公司/合并口径或未审快报。",
                "fact": f"{c0['item']}：用户口径 {c0['user_value_wan']} 万元 vs 公开财报 {c0['public_value_wan']} 万元（相对差异 {c0['relative_diff_pct']}%）。",
                "verify": "核对报表是否为合并口径、是否经过审计及是否存在会计政策追溯调整。",
                "sourceRefs": ["资料质量排查·双源交叉校验"],
                "summary": True,
            }
        )
    elif data_mode == "limited_no_financials" or (data_mode == "public_only" and not scope.get("has_full_public_statements")):
        risks.append(
            {
                "id": "data-missing-three-statements",
                "dimension": "data",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "缺少完整审计三表及附注",
                "conclusion": "当前仅掌握行业洞察公开年度摘要或工商外围信息，缺少完整资产负债表、利润表、现金流量表及附注，暂无法完成全面财务核查。",
                "marketingImpact": "营销分级不得评为A，首访以获取近三年审计报告及最新一期未审三表为首要目标。",
                "changeCondition": "客户补充近三年审计报告（含附注）及最近一期完整三表与纳税申报表。",
                "missing": "近三年完整审计三表（资产负债表、利润表、现金流量表）及附注",
                "blockedJudgment": "资产质量穿透、营运资金周期与第一还款来源现金流判断",
                "unlock": "可完成完整四维指标重算、三链造假排查与授信切口筛选",
                "sourceRefs": ["资料质量排查·基础三表完整性"],
                "summary": True,
            }
        )
    elif latest_notes and (scope.get("has_full_public_statements") or data_mode in ("dual_source", "upload_only")):
        risks.append(
            {
                "id": "data-full-statements-normal",
                "dimension": "data",
                "kind": "identified",
                "level": "green",
                "conclusionStatus": "normal",
                "title": "公开完整三表及关键附注已齐备",
                "conclusion": f"已取得多期合并资产负债表、利润表、现金流量表及 {note_period} 关键科目附注，报表勾稽完整且未见双源冲突，基础财务数据可支撑营销前评估。",
                "marketingImpact": "财务底数清晰，可直接进入业务切口与深度访谈准备。",
                "changeCondition": "如后续核对盖章审计报告发现非标审计意见、重大追溯重述或税会显著背离，需重估资料可靠性。",
                "fact": f"已覆盖多期完整三表及 {note_period} 附注，双源交叉核验无重大冲突。",
                "verify": "首访常规核验审计报告签章页、审计意见类型及近一年纳税申报表口径一致性。",
                "sourceRefs": ["资料质量排查·三表完整性与附注核验"],
                "summary": False,
            }
        )
    else:
        risks.append(
            {
                "id": "data-audit-notes-pending",
                "dimension": "data",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "报表审计意见与附注明细待核",
                "conclusion": "已取得财务报表数据，但尚未核验审计报告意见类型、会计师事务所及完整科目附注，报表口径可靠性待确认。",
                "marketingImpact": "首访同步核实审计报告签章页与关键科目附注，避免基于未审口径误判。",
                "changeCondition": "取得带签章审计报告全文及近一年增值税/所得税纳税申报表。",
                "missing": "审计报告正文及科目附注、纳税申报表",
                "blockedJudgment": "报表真实性、关联交易披露完整性及税会差异判断",
                "unlock": "可确认财务数据口径可靠性并解除资料质量疑点",
                "sourceRefs": ["资料质量排查·审计与附注核验"],
                "summary": False,
            }
        )

    # 2. assets dimension
    risk_total = int(risk_data.get("风险总数") or 0)
    judicial_cnt = int((risk_data.get("分类计数") or {}).get("司法风险") or 0)
    if judicial_cnt > 0 or risk_total >= 10:
        risks.append(
            {
                "id": "assets-judicial-encumbrance",
                "dimension": "assets",
                "kind": "identified",
                "level": "red" if judicial_cnt >= 5 else "yellow",
                "conclusionStatus": "priority" if judicial_cnt >= 5 else "attention",
                "title": "存在公开司法或经营风险线索",
                "conclusion": f"行业洞察显示企业存在公开风险记录 {risk_total} 条（其中司法风险 {judicial_cnt} 条），需核查是否涉及资产查封、冻结或涉诉赔付。",
                "marketingImpact": "影响资产安全边界与内部风险协同，须先核实未决诉讼金额与核心资产权属状态。",
                "changeCondition": "核实涉诉案件已结案、标的小额或仅系常规应收催收，且核心资产无查封冻结。",
                "fact": f"行业洞察风险统计：总计 {risk_total} 条，司法风险 {judicial_cnt} 条。",
                "verify": "核查未决诉讼清单、执行标的情况及货币资金/固定资产受限明细。",
                "sourceRefs": ["资产质量排查·司法与受限核查"],
                "summary": True,
            }
        )
    else:
        risks.append(
            {
                "id": "assets-restricted-cash-pending",
                "dimension": "assets",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "货币资金受限与应收存货变现质量待核",
                "conclusion": "缺少货币资金受限明细、应收账款账龄及存货库龄资料，暂无法判断账面资产真实可变现水平。",
                "marketingImpact": "不直接将账面资产规模视作可抵质押或流动性安全垫。",
                "changeCondition": "补充货币资金受限说明、应收账龄表、存货明细及核心不动产/设备权属清单。",
                "missing": "货币资金受限明细、应收账款账龄表及存货库龄结构",
                "blockedJudgment": "真实可动用资金规模及流动资产变现减值风险判断",
                "unlock": "可准确评估短期偿债真实覆盖倍数与资产质量",
                "sourceRefs": ["资产质量排查·受限与减值核查"],
                "summary": False,
            }
        )

    # 3. operations dimension
    if not ar and not inv:
        risks.append(
            {
                "id": "operations-working-capital-pending",
                "dimension": "operations",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "营运资金占用与回款周期缺明细",
                "conclusion": "未取得应收账款、存货及应付账款余额与周转明细，无法判断收入增长是否伴随垫资扩张。",
                "marketingImpact": "首访先核上下游账期与回款节奏，不预设流贷或供应链融资需求。",
                "changeCondition": "补充完整资产负债表往来科目、前五大应收/应付明细及在手订单清单。",
                "missing": "应收账款、存货、应付账款明细及上下游结算账期",
                "blockedJudgment": "营运资金周转效率与垫资压力判断",
                "unlock": "可识别结算、票据或供应链金融切口",
                "sourceRefs": ["营运质量排查·往来与周转核查"],
                "summary": True,
            }
        )
    else:
        ar_aging_note = latest_notes.get("ar_aging") or {}
        inv_note = latest_notes.get("inventory_breakdown") or {}
        note_bits: list[str] = []
        if ar_aging_note and ar_aging_note.get("合计"):
            tot_ar = ar_aging_note["合计"]
            lt1 = ar_aging_note.get("1年以内(含1年)") or ar_aging_note.get("1年以内")
            if lt1 is not None and tot_ar > 0:
                note_bits.append(f"{note_period}附注应收账款 {tot_ar:,.2f} 亿元（1年以内占 {lt1 / tot_ar * 100:.1f}%）")
        if inv_note and inv_note.get("合计"):
            tot_inv = inv_note["合计"]
            fg = inv_note.get("库存商品")
            if fg is not None and tot_inv > 0:
                note_bits.append(f"存货 {tot_inv:,.2f} 亿元（库存商品占 {fg / tot_inv * 100:.1f}%）")
        if note_bits:
            risks.append(
                {
                    "id": "operations-working-capital-normal",
                    "dimension": "operations",
                    "kind": "identified",
                    "level": "green",
                    "conclusionStatus": "normal",
                    "title": "应收账龄与存货构成未见明显异常",
                    "conclusion": f"公开附注已披露{'；'.join(note_bits)}，基础账龄与存货结构清晰，未见明显坏账积压或营运异常信号。",
                    "marketingImpact": "营运底数清晰，首访可围绕上下游账期与结算便利切入沟通。",
                    "changeCondition": "如后续核实前五大欠款方集中逾期、存货库龄老化或无订单支撑，需调降营运评价。",
                    "fact": "；".join(note_bits) + "。",
                    "verify": "首访常规核实前五大欠款方回款节奏、存货库龄及在手订单覆盖率。",
                    "sourceRefs": ["营运质量排查·账龄与存货构成核查"],
                    "summary": False,
                }
            )
        else:
            risks.append(
                {
                    "id": "operations-order-aging-pending",
                    "dimension": "operations",
                    "kind": "pending",
                    "level": "gray",
                    "conclusionStatus": "unknown",
                    "title": "应收账龄与存货订单覆盖率待核",
                    "conclusion": "已掌握应收／存货总额，但缺乏账龄结构、逾期占比及存货对应在手订单明细，营运闭环真实性待确认。",
                    "marketingImpact": "先核实回款周期与备货节奏，再判断是否切入周转类或订单结算类服务。",
                    "changeCondition": "客户补充应收账龄表、前五大欠款方及在手合同台账。",
                    "missing": "应收账款账龄表、前五大欠款方清单及在手订单台账",
                    "blockedJudgment": "应收坏账风险与存货滞销风险判断",
                    "unlock": "可确认营运资金真实周转天数与安全边界",
                    "sourceRefs": ["营运质量排查·账龄与订单核查"],
                    "summary": False,
                }
            )

    # 4. debt dimension
    latest_dar = list(dar.values())[-1] if dar else None
    latest_cr = list(cr.values())[-1] if cr else None
    cl_rows = cl_data.get("列表") or cl_data.get("授信记录") or cl_data.get("records") or []
    is_fin_inst = _is_financial_institution(scope["company_name"], bundle.get("basic"))
    if is_fin_inst:
        risks.append(
            {
                "id": "debt-bank-regulatory-pending",
                "dimension": "debt",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "金融监管核心指标（资本充足率／不良率／LCR）待核",
                "conclusion": "金融企业资产负债率偏高属存贷款经营属性，不适用一般工商杠杆警戒线；但公开摘要缺失资本充足率、不良贷款率、拨备覆盖率及流动性覆盖率，真实偿付缓冲暂无法判断。",
                "marketingImpact": "同业或机构合作沟通须先核实最新监管评级与资本充足水平，不以工业杠杆指标替代。",
                "changeCondition": "补充最新年度及季末审计报告中关于资本充足率、资产质量五级分类及流动性监管指标披露。",
                "missing": "资本充足率、核心一级资本充足率、不良贷款率、拨备覆盖率及流动性覆盖率（LCR）",
                "blockedJudgment": "金融机构真实资本安全垫、资产质量与流动性合规边界判断",
                "unlock": "可准确评估同业授信或机构合作风险边界",
                "sourceRefs": ["偿债能力排查·金融主体监管指标核查"],
                "summary": True,
            }
        )
    elif latest_dar is not None and (latest_dar >= 0.70 or (latest_cr is not None and latest_cr < 1.2)):
        fact_parts = [f"最新资产负债率 {latest_dar * 100:.2f}%"]
        if latest_cr is not None:
            fact_parts.append(f"流动比率 {latest_cr:.2f} 倍")
        if isinstance(cl_rows, list) and cl_rows:
            fact_parts.append(f"公开银行授信披露 {len(cl_rows)} 条")
        risks.append(
            {
                "id": "debt-high-leverage-pressure",
                "dimension": "debt",
                "kind": "identified",
                "level": "red" if latest_dar >= 0.75 else "yellow",
                "conclusionStatus": "priority" if latest_dar >= 0.75 else "attention",
                "title": "资产负债率偏高或短期流动性偏紧",
                "conclusion": f"{'，'.join(fact_parts)}，需重点核查有息负债到期集中度、授信续作及表外担保风险。",
                "marketingImpact": "在未厘清有息负债明细与征信前，不承诺任何授信额度、期限或融资置换方案。",
                "changeCondition": "核实高负债主要由预收/合同负债或长期低息项目贷构成，且授信未使用额度充足。",
                "fact": "；".join(fact_parts) + "。",
                "verify": "核实有息负债清单（银行借款、债券、租赁、非标）、到期日分布、企业征信及对外担保。",
                "sourceRefs": ["偿债能力排查·杠杆与期限核查"],
                "summary": True,
            }
        )
    elif latest_dar is not None:
        fact_parts = [f"最新资产负债率 {latest_dar * 100:.2f}%"]
        if latest_cr is not None:
            fact_parts.append(f"流动比率 {latest_cr:.2f} 倍")
        risks.append(
            {
                "id": "debt-leverage-normal",
                "dimension": "debt",
                "kind": "identified",
                "level": "green",
                "conclusionStatus": "normal",
                "title": "资产负债率与短期流动性处于安全区间",
                "conclusion": f"{'，'.join(fact_parts)}，表观财务杠杆可控、短期流动性安全垫充足，未见明显偿债承压信号。",
                "marketingImpact": "偿债底数较稳健，可结合结算、现金管理及结构性融资需求展开沟通。",
                "changeCondition": "如后续征信或明细披露存在大额表外对外担保、受限资金过高或短期集中兑付缺口，需重估偿债风险。",
                "fact": "；".join(fact_parts) + "。",
                "verify": "首访常规核对授权后企业征信报告、对外担保清单及分机构有息负债到期分布。",
                "sourceRefs": ["偿债能力排查·杠杆与流动性核查"],
                "summary": False,
            }
        )
    else:
        risks.append(
            {
                "id": "debt-schedule-guarantee-pending",
                "dimension": "debt",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "有息负债到期结构与表外担保待核",
                "conclusion": "尚未取得分机构有息负债到期表、企业征信报告及对外担保清单，债务全貌与隐性义务暂无法判断。",
                "marketingImpact": "首访仅了解现有合作银行与融资结构，不作额度或期限承诺。",
                "changeCondition": "客户补充融资明细台账、对外担保清单并依法授权查询企业征信报告。",
                "missing": "有息负债明细表、对外担保清单及授权后企业征信报告",
                "blockedJudgment": "真实债务负担、短期集中兑付压力及表外或有负债判断",
                "unlock": "可形成完整的偿债期限匹配与风险边界评估",
                "sourceRefs": ["偿债能力排查·债务穿透与表外核查"],
                "summary": False,
            }
        )

    # 5. profit dimension
    rev_vals = list(rev.values())
    np_vals = list(np_.values())
    profit_alert = False
    comparable_np = _find_comparable_period_pair(np_)
    if np_vals and np_vals[-1] < 0:
        profit_alert = True
        p_title = "最新一期净利润为负"
        p_fact = f"最新期间净利润 {np_vals[-1]:,.2f} 亿元，营业收入 {rev_vals[-1]:,.2f} 亿元。" if rev_vals else f"最新期间净利润 {np_vals[-1]:,.2f} 亿元。"
    elif comparable_np is not None:
        prev_p, prev_v, curr_p, curr_v = comparable_np
        if prev_v > 0 and (curr_v - prev_v) / abs(prev_v) <= -0.25:
            profit_alert = True
            chg = (curr_v - prev_v) / abs(prev_v) * 100.0
            p_title = "净利润同比大幅下滑"
            p_fact = f"净利润由 {prev_p} 的 {prev_v:,.2f} 亿元降至 {curr_p} 的 {curr_v:,.2f} 亿元（同口径变动 {chg:.1f}%）。"
        else:
            p_title = ""
            p_fact = ""
    else:
        p_title = ""
        p_fact = ""

    if profit_alert:
        risks.append(
            {
                "id": "profit-decline-or-loss",
                "dimension": "profit",
                "kind": "identified",
                "level": "red" if (np_vals and np_vals[-1] < 0) else "yellow",
                "conclusionStatus": "priority" if (np_vals and np_vals[-1] < 0) else "attention",
                "title": p_title,
                "conclusion": f"{p_fact}需核查系行业周期下行、毛利率压缩、费用刚性还是大额减值所致。",
                "marketingImpact": "盈利承压时降低主动授信推进优先级，先核实主业造血与止亏拐点证据。",
                "changeCondition": "核实亏损或下滑源于一次性非经常项或阶段性投入，且最新订单与毛利已企稳修复。",
                "fact": p_fact,
                "verify": "核查分业务毛利率变化、扣非净利润、研发/销售费用率及资产减值明细。",
                "sourceRefs": ["盈利质量排查·利润变动核查"],
                "summary": True,
            }
        )
    elif np_vals and np_vals[-1] > 0:
        gm_s = _collect_metric_series(metrics, "gross_margin")
        nm_s = _collect_metric_series(metrics, "net_margin")
        p_bits = [f"最新一期净利润 {np_vals[-1]:,.2f} 亿元"]
        if rev_vals:
            p_bits.insert(0, f"营业收入 {rev_vals[-1]:,.2f} 亿元")
        if gm_s:
            p_bits.append(f"毛利率 {list(gm_s.values())[-1] * 100:.2f}%")
        if nm_s:
            p_bits.append(f"净利率 {list(nm_s.values())[-1] * 100:.2f}%")
        risks.append(
            {
                "id": "profit-quality-normal",
                "dimension": "profit",
                "kind": "identified",
                "level": "green",
                "conclusionStatus": "normal",
                "title": "盈利规模与利润率走势平稳",
                "conclusion": f"{'，'.join(p_bits)}，同口径未见净利润大幅下滑或亏损，盈利底盘相对稳健。",
                "marketingImpact": "主业具备持续盈利基础，首访可围绕业务扩张与结算服务切入。",
                "changeCondition": "如后续核实利润高度依赖一次性非经常性损益、大额政府补助或关联定价调节，需下调盈利质量评价。",
                "fact": "；".join(p_bits) + "。",
                "verify": "首访常规核对审计报告税后扣非净利润、分产品毛利构成及近一年纳税申报表。",
                "sourceRefs": ["盈利质量排查·盈利稳定性核查"],
                "summary": False,
            }
        )
    else:
        risks.append(
            {
                "id": "profit-nonrecurring-pending",
                "dimension": "profit",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "扣非盈利与主业毛利构成待核",
                "conclusion": "现有资料未拆解扣非净利润、政府补助、投资收益及关联定价影响，利润可持续性暂无法完全确认。",
                "marketingImpact": "首访围绕主营产品毛利、订单定价与成本传导核实盈利质量。",
                "changeCondition": "补充利润表附注、分产品收入成本明细及近一年纳税申报表。",
                "missing": "利润表附注、分业务毛利明细及扣非净利润拆解",
                "blockedJudgment": "主业持续盈利能力与非经常性损益依赖度判断",
                "unlock": "可确认利润增长是否来自可持续主营业务",
                "sourceRefs": ["盈利质量排查·扣非与补助核查"],
                "summary": False,
            }
        )

    # 6. cashflow dimension
    ocf_vals = list(ocf.values())
    if ocf_vals and ocf_vals[-1] < 0:
        risks.append(
            {
                "id": "cashflow-operating-negative",
                "dimension": "cashflow",
                "kind": "identified",
                "level": "red",
                "conclusionStatus": "priority",
                "title": "经营活动现金流量净额为负",
                "conclusion": f"最新一期经营现金流净额 {ocf_vals[-1]:,.2f} 亿元，主业回款未能覆盖经营流出，第一还款来源承压。",
                "marketingImpact": "重点核实垫资原因与回款节点，未见明确回款闭环前审慎评估资金类介入。",
                "changeCondition": "核实系季节性备货或大项目阶段性垫资，且期后银行流水显示大额回款已到账。",
                "fact": f"最新一期经营活动现金流量净额 {ocf_vals[-1]:,.2f} 亿元。",
                "verify": "核对近12个月银行对公流水、期后应收回款及票据贴现入账情况。",
                "sourceRefs": ["现金流排查·经营净现金流核查"],
                "summary": True,
            }
        )
    elif ocf_vals:
        ocf_np_s = _compute_ocf_to_net_profit(ocf, np_)
        np_ratio_str = f"，最新净现比 {list(ocf_np_s.values())[-1]:.2f} 倍" if ocf_np_s else ""
        risks.append(
            {
                "id": "cashflow-operating-positive",
                "dimension": "cashflow",
                "kind": "identified",
                "level": "green",
                "conclusionStatus": "normal",
                "title": "经营活动现金流为正，主业造血正常",
                "conclusion": f"已取得 {len(ocf_vals)} 期现金流量表，最新一期经营活动现金流量净额 {ocf_vals[-1]:,.2f} 亿元{np_ratio_str}，主业现金流入保持正向，第一还款来源基础较稳。",
                "marketingImpact": "具备正向经营现金流沉淀，适合围绕对公结算归集与现金管理方案切入。",
                "changeCondition": "如后续核对银行对公流水与账面现金流显著背离，或货币资金大比例受限，需重估现金流质量。",
                "fact": f"覆盖 {len(ocf_vals)} 期现金流量表，最新一期经营活动现金流量净额 {ocf_vals[-1]:,.2f} 亿元{np_ratio_str}。",
                "verify": "首访常规核对近12个月主要结算行对公流水汇总及货币资金受限明细。",
                "sourceRefs": ["现金流排查·经营现金流核查"],
                "summary": False,
            }
        )
    else:
        risks.append(
            {
                "id": "cashflow-statement-pending",
                "dimension": "cashflow",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "现金流量表及银行流水缺失",
                "conclusion": "未取得完整现金流量表或近12个月主要银行对公账户流水，利润现金转化与第一还款来源暂无法判断（不推定现金恶化）。",
                "marketingImpact": "将现金流量表与对公结算流水列为首访优先补件项，同步观察结算账户切入机会。",
                "changeCondition": "客户补充近三年及最新一期现金流量表及近12个月主要结算行流水汇总。",
                "missing": "近三年及最新一期现金流量表、近12个月主要银行对公流水",
                "blockedJudgment": "利润收现质量、自由现金流及第一还款来源稳定性判断",
                "unlock": "可验证真实回款能力并判断是否具备结算及现金管理合作空间",
                "sourceRefs": ["现金流排查·收现与流水核查"],
                "summary": True,
            }
        )

    # 7. customer dimension
    conc = sc_data.get("集中度") if isinstance(sc_data.get("集中度"), dict) else {}
    cust_top5 = _parse_ratio_decimal(conc.get("客户前五大占比"))
    supp_top5 = _parse_ratio_decimal(conc.get("供应商前五大占比"))
    cust_credible, cust_incredible_reason = _is_supply_chain_concentration_credible(sc_data, cust_top5, rev)
    eff_cust_top5 = cust_top5 if cust_credible else None
    if (eff_cust_top5 is not None and eff_cust_top5 >= 0.50) or (supp_top5 is not None and supp_top5 >= 0.50):
        parts = []
        if eff_cust_top5 is not None:
            parts.append(f"前五大客户占比 {eff_cust_top5 * 100:.1f}%")
        if supp_top5 is not None:
            parts.append(f"前五大供应商占比 {supp_top5 * 100:.1f}%")
        risks.append(
            {
                "id": "customer-supply-chain-concentration",
                "dimension": "customer",
                "kind": "identified",
                "level": "yellow",
                "conclusionStatus": "attention",
                "title": "上下游客户或供应商集中度偏高",
                "conclusion": f"行业洞察供应链数据显示{'、'.join(parts)}，需关注大客户依赖、议价权及账期变动风险。",
                "marketingImpact": "可围绕核心大客户结算与供应链协同切入访谈，同时核实单一客户流失冲击。",
                "changeCondition": "核实核心客户为长期稳定龙头且回款纪律良好，或新客户拓展已分散集中度。",
                "fact": "；".join(parts) + "。",
                "verify": "核实前五大客户/供应商近三年变动、合同续签周期、结算方式及是否存在关联关系。",
                "sourceRefs": ["客户与模式排查·供应链集中度核查"],
                "summary": True,
            }
        )
    else:
        pending_conc = (
            f"{cust_incredible_reason}，暂无法据此判断真实客户集中度，须以审计附注前五大客户销售额及在手订单核实。"
            if cust_incredible_reason
            else "尚未取得最新前五大客户/供应商交易明细及在手订单台账，业务模式稳定性与议价权待访谈确认。"
        )
        risks.append(
            {
                "id": "customer-order-pipeline-pending",
                "dimension": "customer",
                "kind": "pending",
                "level": "gray",
                "conclusionStatus": "unknown",
                "title": "核心客户稳定性与在手订单待核",
                "conclusion": pending_conc,
                "marketingImpact": "首访优先了解客户结构、定价机制与结算方式，不预设具体信贷产品。",
                "changeCondition": "客户补充近两年主要客户/供应商清单及在手订单统计。",
                "missing": "近两年主要客户/供应商销售采购明细及在手订单台账",
                "blockedJudgment": "客户集中度、订单持续性及收付款闭环判断",
                "unlock": "可确定行业经营切口与供应链金融匹配度",
                "sourceRefs": ["客户与模式排查·订单与结算核查"],
                "summary": False,
            }
        )

    # 8. expansion dimension
    risks.append(
        {
            "id": "expansion-capex-site-pending",
            "dimension": "expansion",
            "kind": "pending",
            "level": "gray",
            "conclusionStatus": "unknown",
            "title": "资本开支计划与现场经营事实待核",
            "conclusion": "尚未获取拟建/在建项目预算、资金来源安排及现场走访记录，扩张节奏与主业挤占风险暂无法判断。",
            "marketingImpact": "仅在现场核实真实产能利用率与项目审批进展后，再讨论项目资金安排。",
            "changeCondition": "完成企业现场走访并取得在建/拟建项目立项、总投资预算及自筹资金证明。",
            "missing": "在建/拟建项目预算与资金来源说明、现场走访及产能核查记录",
            "blockedJudgment": "资本开支资金缺口、短贷长用风险及主业挤占判断",
            "unlock": "可确认是否存在真实项目融资或中长期资金合作切口",
            "sourceRefs": ["扩张与现场排查·资本开支与现场核查"],
            "summary": False,
        }
    )

    # Ensure summary caps (<=5 per kind)
    for kind in ("identified", "pending"):
        cnt = 0
        for r in risks:
            if r["kind"] == kind and r.get("summary"):
                cnt += 1
                if cnt > 5:
                    r["summary"] = False
    return risks


def _select_latest_hydc_notes(hydc_notes: dict[str, Any] | None) -> tuple[str | None, dict[str, dict[str, float]]]:
    """Select the richest/latest period from HYDC notes (preferring latest full annual report)."""
    if not isinstance(hydc_notes, dict) or not hydc_notes:
        return None, {}
    annual_keys = sorted((k for k in hydc_notes if re.fullmatch(r"\d{4}", str(k)) and hydc_notes.get(k)), key=_period_sort_key)
    if annual_keys:
        p = annual_keys[-1]
        return str(p), hydc_notes[p]
    all_keys = sorted((k for k in hydc_notes if hydc_notes.get(k)), key=_period_sort_key)
    if not all_keys:
        return None, {}
    p = all_keys[-1]
    return str(p), hydc_notes[p]


def _build_fraud_scans(
    bundle: dict[str, Any],
    normalized: dict[str, Any],
    metrics: dict[str, Any],
    public_ratios: dict[str, dict[str, float]],
) -> dict[str, Any]:
    """Deterministic 16-item 3-chain fraud pre-scan (revenue 6, profit 5, debt 5)."""
    rev = _collect_field_series_yi(normalized, "revenue") or {p: v["营业收入"] for p, v in sorted(public_ratios.items()) if "营业收入" in v}
    np_ = _collect_field_series_yi(normalized, "net_profit") or {p: v["净利润"] for p, v in sorted(public_ratios.items()) if "净利润" in v}
    ocf = _collect_field_series_yi(normalized, "operating_cash_flow")
    ar = _collect_field_series_yi(normalized, "accounts_receivable")
    cash_rev = _collect_metric_series(metrics, "cash_to_revenue_ratio")
    ocf_np = _collect_metric_series(metrics, "ocf_to_net_profit_ratio") or _compute_ocf_to_net_profit(ocf, np_)
    dar = _collect_metric_series(metrics, "debt_to_asset_ratio") or {p: v["资产负债率"] for p, v in sorted(public_ratios.items()) if "资产负债率" in v}
    sc_data = bundle.get("supply_chain") or {}
    conc = sc_data.get("集中度") if isinstance(sc_data.get("集中度"), dict) else {}
    cust_top5 = _parse_ratio_decimal(conc.get("客户前五大占比"))
    risk_data = bundle.get("risk") or {}
    judicial_cnt = int((risk_data.get("分类计数") or {}).get("司法风险") or 0)

    def make_unknown(ident: str, title: str, scan: str, reason: str, alt: str, mats: str) -> dict[str, Any]:
        return {
            "id": ident,
            "title": title,
            "scan": scan,
            "status": "unknown",
            "conclusion": f"因缺少关键明细资料，当前无法判断（{reason}）。",
            "evidence": reason,
            "alternative": alt,
            "materials": mats,
        }

    # Revenue chain (6 items)
    rev_scans: list[dict[str, Any]] = []
    # R1: 收入与收现匹配
    if cash_rev:
        last_p, last_v = list(cash_rev.items())[-1]
        is_att = last_v < 0.85
        rev_scans.append(
            {
                "id": "fraud-rev-cash-match",
                "title": "收入与销售收现匹配度",
                "scan": "比对销售商品提供劳务收到的现金与营业收入（收现比），识别无现金支撑的收入确认。",
                "status": "attention" if is_att else "clear",
                "conclusion": f"{last_p} 销售收现比 {last_v * 100:.2f}%，{'偏低，需核实赊销扩大、票据背书或收入提前确认情况。' if is_att else '处于合理区间，未见明显收现背离异常信号。'}",
                "evidence": f"{last_p} 销售收现比 = {last_v * 100:.2f}%。",
                "alternative": "大额银行承兑汇票背书转让未走现金流、项目制里程碑收款滞后。",
                "materials": "现金流量表附注、应收票据背书台账及主要客户回款流水。",
            }
        )
    else:
        rev_scans.append(
            make_unknown(
                "fraud-rev-cash-match",
                "收入与销售收现匹配度",
                "比对销售商品提供劳务收到的现金与营业收入，识别无现金支撑的收入确认。",
                "未提供现金流量表“销售商品、提供劳务收到的现金”科目",
                "大额票据背书或跨期收款节奏差异",
                "近三年及最新一期现金流量表、银行对公回款流水",
            )
        )

    # R2: 收入与应收变动背离
    if len(rev) >= 2 and len(ar) >= 2:
        r_vals = list(rev.values())
        a_vals = list(ar.values())
        r_g = (r_vals[-1] - r_vals[-2]) / abs(r_vals[-2]) if r_vals[-2] else 0.0
        a_g = (a_vals[-1] - a_vals[-2]) / abs(a_vals[-2]) if a_vals[-2] else 0.0
        is_att = (a_g - r_g) > 0.20
        rev_scans.append(
            {
                "id": "fraud-rev-ar-divergence",
                "title": "收入增速与应收账款增速背离",
                "scan": "比较应收账款增速与营业收入增速，识别放宽信用政策压货或虚增收入线索。",
                "status": "attention" if is_att else "clear",
                "conclusion": f"最新一期营收变动 {r_g * 100:.1f}%、应收账款变动 {a_g * 100:.1f}%，{'应收增速显著快于营收，需核查账龄与期后回款。' if is_att else '两者变动基本匹配，未见明显压货异常信号。'}",
                "evidence": f"营收由 {r_vals[-2]:,.2f} 亿元变至 {r_vals[-1]:,.2f} 亿元；应收由 {a_vals[-2]:,.2f} 亿元变至 {a_vals[-1]:,.2f} 亿元。",
                "alternative": "年末集中交付导致时点应收偏高、大客户结算周期季节性延长。",
                "materials": "应收账款账龄表、前五大欠款方明细及期后回款凭证。",
            }
        )
    else:
        rev_scans.append(
            make_unknown(
                "fraud-rev-ar-divergence",
                "收入增速与应收账款增速背离",
                "比较应收账款增速与营业收入增速，识别放宽信用政策压货或虚增收入线索。",
                "缺少连续两期应收账款余额明细",
                "年末集中开票或阶段性大客户账期拉长",
                "连续两期资产负债表、应收账款明细及账龄表",
            )
        )

    # R3: 客户集中与关联交易穿透
    cust_credible, cust_incredible_reason = _is_supply_chain_concentration_credible(sc_data, cust_top5, rev)
    if cust_credible and cust_top5 is not None and cust_top5 >= 0.50:
        rev_scans.append(
            {
                "id": "fraud-rev-customer-related",
                "title": "大客户集中与疑似关联交易穿透",
                "scan": "结合前五大客户集中度及股权图谱，排查关联方虚构交易或循环贸易风险。",
                "status": "attention",
                "conclusion": f"前五大客户占比达 {cust_top5 * 100:.1f}%，客户高度集中，须核实大客户是否为关联方及交易定价公允性。",
                "evidence": f"行业洞察供应链披露前五大客户占比 {cust_top5 * 100:.1f}%。",
                "alternative": "所处细分行业下游天然集中（如整车厂、大型央国企或头部互联网客户）。",
                "materials": "前五大客户名称、销售合同、物流签收单及关联方声明。",
            }
        )
    else:
        rev_scans.append(
            make_unknown(
                "fraud-rev-customer-related",
                "大客户集中与疑似关联交易穿透",
                "结合前五大客户集中度及股权图谱，排查关联方虚构交易或循环贸易风险。",
                cust_incredible_reason or "缺少带金额的前五大客户销售明细与关联方交易附注",
                "行业下游集中度本身较高或面向分散终端客户",
                "前五大客户销售明细、销售合同及审计报告关联方附注",
            )
        )

    # R4: 税务与开票口径互证
    rev_scans.append(
        make_unknown(
            "fraud-rev-tax-invoice",
            "财报收入与增值税开票／纳税申报互证",
            "比对财务报表营业收入与增值税纳税申报表应税销售额，识别体外循环或虚报收入。",
            "未提供近一年增值税及企业所得税纳税申报表",
            "免税收入、出口退税口径差异或开票与确认收入时间性差异",
            "近三年及最近一期增值税纳税申报表、所得税汇算清缴表",
        )
    )
    # R5: 季度分布与期末突击确认
    q_rev_map = _derive_single_quarter_series(rev)
    full_q_years = sorted(
        {
            p[:4]
            for p in q_rev_map
            if all(f"{p[:4]}Q{q}" in q_rev_map for q in (1, 2, 3, 4))
            and rev.get(p[:4], 0) > 0
        }
    )
    if full_q_years:
        q_yr = full_q_years[-1]
        ann_rev = rev[q_yr]
        q_vals = [q_rev_map[f"{q_yr}Q{q}"][0] for q in (1, 2, 3, 4)]
        q4_share = q_vals[3] / ann_rev
        is_q4_spike = q4_share >= 0.45
        dist_text = " / ".join(f"Q{i + 1} {v:,.2f}亿({v / ann_rev * 100:.1f}%)" for i, v in enumerate(q_vals))
        rev_scans.append(
            {
                "id": "fraud-rev-quarter-spike",
                "title": "单季收入分布与期末突击确认",
                "scan": "排查四季度或期末单月收入异常冲高及次年期初大额退货冲回线索。",
                "status": "attention" if is_q4_spike else "clear",
                "conclusion": (
                    f"{q_yr}年四季度单季收入占比达 {q4_share * 100:.1f}%，显著高于均衡水平，须核查期末集中确认收入及次年期初退货冲回情况。"
                    if is_q4_spike
                    else f"{q_yr}年四季度单季收入占比 {q4_share * 100:.1f}%，各季度分布相对平稳，未见明显期末突击冲高信号（仍建议首访抽查次年期初退货记录）。"
                ),
                "evidence": f"{q_yr}年拆分单季营收：{dist_text}。",
                "alternative": "行业存在显著年底集中验收、工程结算或季节性旺季特征。",
                "materials": "近两年分月收入明细、四季度大额验收单及次年1-2月退货冲回记录。",
            }
        )
    else:
        rev_scans.append(
            make_unknown(
                "fraud-rev-quarter-spike",
                "单季收入分布与期末突击确认",
                "排查四季度或期末单月收入异常冲高及次年期初大额退货冲回线索。",
                "缺少分季度／分月收入明细及期后退货记录",
                "行业存在显著年底集中验收或季节性旺季特征",
                "近两年分季度/分月收入明细、验收单及次年1-2月退货冲回记录",
            )
        )
    # R6: 产能／物流／水电等非财务互证
    rev_scans.append(
        make_unknown(
            "fraud-rev-physical-match",
            "营收规模与产能、能耗及物流单据互证",
            "比对营收增长与员工人数、用电用水、运费及现场开工情况，识别无实物支撑的收入。",
            "缺少现场走访记录、水电能耗、薪酬人数及物流发货台账",
            "高附加值轻资产业务或外协加工模式导致能耗与营收非线形",
            "近一年水电费账单、社保参保人数、物流发货单及现场走访记录",
        )
    )

    # Profit chain (5 items)
    profit_scans: list[dict[str, Any]] = []
    # P1: 利润与经营现金流背离
    if ocf_np:
        last_p, last_v = list(ocf_np.items())[-1]
        is_att = last_v < 0.7
        profit_scans.append(
            {
                "id": "fraud-profit-ocf-gap",
                "title": "净利润与经营现金流背离",
                "scan": "核查净现比（经营现金流净额/净利润），识别账面盈利但缺乏现金流支撑的利润。",
                "status": "attention" if is_att else "clear",
                "conclusion": f"{last_p} 净现比 {last_v:.2f} 倍，{'偏低，需核实利润是否沉淀在应收、存货或非经常收益中。' if is_att else '利润现金转化正常，未见明显背离信号。'}",
                "evidence": f"{last_p} 净现比 = {last_v:.2f} 倍。",
                "alternative": "业务高速扩张期营运资金备货垫付，或大额折旧摊销/公允价值变动影响。",
                "materials": "现金流量表补充资料（净利润调节为经营现金流明细）。",
            }
        )
    else:
        profit_scans.append(
            make_unknown(
                "fraud-profit-ocf-gap",
                "净利润与经营现金流背离",
                "核查净现比（经营现金流净额/净利润），识别账面盈利但缺乏现金流支撑的利润。",
                "未提供现金流量表经营活动现金流量净额",
                "高速扩张阶段性备货或项目制收款错期",
                "近三年及最新一期现金流量表及补充资料",
            )
        )

    # P2: 毛利率与盈利异常波动
    gm = _collect_metric_series(metrics, "gross_margin")
    nm = _collect_metric_series(metrics, "net_margin")
    comp_gm = _find_comparable_period_pair(gm)
    comp_nm = _find_comparable_period_pair(nm)
    gm_drop = (comp_gm[3] - comp_gm[1]) if comp_gm else None
    nm_drop = (comp_nm[3] - comp_nm[1]) if comp_nm else None
    if len(np_) >= 2 and list(np_.values())[-1] < 0:
        gm_str = f"；毛利率最新 {list(gm.values())[-1] * 100:.2f}%" if gm else ""
        profit_scans.append(
            {
                "id": "fraud-profit-margin-anomaly",
                "title": "盈利能力异常下滑或亏损",
                "scan": "监测毛利率、净利率及净利润同比波动，识别成本结转异常或主业失血。",
                "status": "attention",
                "conclusion": f"最新一期净利润 {list(np_.values())[-1]:,.2f} 亿元呈亏损状态{gm_str}，须核实系真实经营恶化还是大额一次性减值。",
                "evidence": f"多期净利润：{', '.join(f'{k}:{v:,.2f}亿' for k, v in _compact_summary_periods(np_).items())}。",
                "alternative": "行业周期低谷、研发高投入期或一次性资产减值出清。",
                "materials": "分产品收入成本明细表、存货跌价及减值测算底稿。",
            }
        )
    elif (gm_drop is not None and gm_drop <= -0.05) or (nm_drop is not None and nm_drop <= -0.05):
        ev_bits = []
        if comp_gm:
            ev_bits.append(f"毛利率由 {comp_gm[0]} 的 {comp_gm[1] * 100:.2f}% 变至 {comp_gm[2]} 的 {comp_gm[3] * 100:.2f}%")
        if comp_nm:
            ev_bits.append(f"净利率由 {comp_nm[0]} 的 {comp_nm[1] * 100:.2f}% 变至 {comp_nm[2]} 的 {comp_nm[3] * 100:.2f}%")
        profit_scans.append(
            {
                "id": "fraud-profit-margin-anomaly",
                "title": "毛利率与净利率显著下滑",
                "scan": "监测毛利率、净利率及净利润同比波动，识别成本结转异常或主业盈利压缩。",
                "status": "attention",
                "conclusion": f"{'；'.join(ev_bits)}，盈利空间同口径明显收窄，须核实价格竞争、成本上行或会计估计变动。",
                "evidence": "；".join(ev_bits) + "。",
                "alternative": "行业周期波动、产品结构调整或原材料价格阶段性上行。",
                "materials": "分产品收入成本明细表、原材料采购均价及成本核算方法说明。",
            }
        )
    elif len(gm) >= 2 or len(nm) >= 2:
        ev_bits = []
        if gm:
            gm_c = _compact_summary_periods(gm)
            ev_bits.append("毛利率：" + "、".join(f"{k} {v * 100:.2f}%" for k, v in gm_c.items()))
        if nm:
            nm_c = _compact_summary_periods(nm)
            ev_bits.append("净利率：" + "、".join(f"{k} {v * 100:.2f}%" for k, v in nm_c.items()))
        profit_scans.append(
            {
                "id": "fraud-profit-margin-anomaly",
                "title": "毛利率与成本结转异常波动",
                "scan": "监测毛利率、净利率及成本结构变化，识别少结转成本或存货挂账调节利润。",
                "status": "clear",
                "conclusion": "多期毛利率与净利率走势相对平稳，同口径未见大幅骤降或异常失真信号（首访可常规复核分产品毛利构成）。",
                "evidence": "；".join(ev_bits) + "。",
                "alternative": "产品结构升级、原材料价格周期波动或规模效应。",
                "materials": "分产品收入成本明细及成本核算方法说明。",
            }
        )
    else:
        profit_scans.append(
            make_unknown(
                "fraud-profit-margin-anomaly",
                "毛利率与成本结转异常波动",
                "监测毛利率及分产品成本结构变化，识别少结转成本或存货挂账调节利润。",
                "缺少分产品营业成本明细及同业可比毛利口径",
                "产品结构升级、原材料价格周期波动或规模效应",
                "分产品收入成本明细、原材料采购均价及成本核算方法说明",
            )
        )

    note_period, latest_notes = _select_latest_hydc_notes(bundle.get("hydc_notes"))

    # P3: 费用资本化与期间费用压降
    rd_note = latest_notes.get("rd_expenditure_breakdown") or {}
    fin_note = latest_notes.get("finance_expense_breakdown") or {}
    p3_ev_parts: list[str] = []
    rd_total = rd_note.get("合计")
    rd_exp = rd_note.get("其中:费用化研发支出") or rd_note.get("费用化研发支出")
    int_cap = fin_note.get("利息资本化")
    if rd_total is not None and rd_exp is not None and rd_total > 0:
        cap_amt = max(0.0, round(rd_total - rd_exp, 4))
        cap_ratio = cap_amt / rd_total
        p3_ev_parts.append(f"{note_period}年报附注研发支出合计 {rd_total:,.2f} 亿元、费用化 {rd_exp:,.2f} 亿元（推算资本化占比 {cap_ratio * 100:.1f}%）")
    elif rd_total is not None:
        p3_ev_parts.append(f"{note_period}年报附注研发支出合计 {rd_total:,.2f} 亿元")
    if int_cap is not None:
        p3_ev_parts.append(f"财务费用附注利息资本化 {int_cap:,.2f} 亿元")
    if p3_ev_parts:
        is_high_cap = (
            rd_total is not None
            and rd_exp is not None
            and rd_total > 0
            and (rd_total - rd_exp) / rd_total >= 0.30
        )
        profit_scans.append(
            {
                "id": "fraud-profit-expense-cap",
                "title": "期间费用压降与研发／在建工程资本化",
                "scan": "排查研发支出过度资本化、利息资本化或费用体外代付以虚增当期利润。",
                "status": "attention" if is_high_cap else "clear",
                "conclusion": (
                    f"附注显示研发资本化比例偏高（{'；'.join(p3_ev_parts)}），须核实资本化时点与在建工程转固标准。"
                    if is_high_cap
                    else f"公开财务附注已披露研发支出与利息资本化构成（{'；'.join(p3_ev_parts)}），未见明显过度资本化信号，首访可结合加计扣除台账复核。"
                ),
                "evidence": "；".join(p3_ev_parts) + "。",
                "alternative": "大型项目确处开发阶段或新产线建设期内合理资本化。",
                "materials": "研发费用加计扣除台账、开发支出明细及在建工程转固台账。",
            }
        )
    else:
        profit_scans.append(
            make_unknown(
                "fraud-profit-expense-cap",
                "期间费用压降与研发／在建工程资本化",
                "排查研发支出过度资本化、利息资本化或费用体外代付以虚增当期利润。",
                "未提供研发支出资本化明细、在建工程转固进度及费用附注",
                "大型项目确处开发阶段或新产线建设期内合理资本化",
                "研发费用加计扣除台账、开发支出明细及在建工程明细",
            )
        )
    # P4: 非经常性损益与政府补助依赖（优先用已取利润表非经营科目做报表口径初筛）
    pbt_s = _collect_field_series_yi(normalized, "profit_before_tax")
    other_inc_s = _collect_field_series_yi(normalized, "other_income_government_grant_mainly")
    inv_inc_s = _collect_field_series_yi(normalized, "investment_income")
    fv_chg_s = _collect_field_series_yi(normalized, "fair_value_change")
    disp_inc_s = _collect_field_series_yi(normalized, "asset_disposal_income")
    non_op_inc_s = _collect_field_series_yi(normalized, "non_operating_income")
    non_op_exp_s = _collect_field_series_yi(normalized, "non_operating_expense")
    p4_period = next((p for p in reversed(list(pbt_s.keys())) if re.fullmatch(r"\d{4}", p)), None) or (
        list(pbt_s.keys())[-1] if pbt_s else None
    )
    p4_items: list[tuple[str, float]] = []
    if p4_period is not None and pbt_s.get(p4_period, 0) != 0:
        for lbl, series_map, sign in (
            ("其他收益（含政府补助）", other_inc_s, 1.0),
            ("投资收益", inv_inc_s, 1.0),
            ("公允价值变动收益", fv_chg_s, 1.0),
            ("资产处置收益", disp_inc_s, 1.0),
            ("营业外收入", non_op_inc_s, 1.0),
            ("营业外支出", non_op_exp_s, -1.0),
        ):
            if p4_period in series_map:
                p4_items.append((lbl, sign * series_map[p4_period]))
    if p4_period is not None and p4_items:
        pbt_v = pbt_s[p4_period]
        nonrec_net = sum(v for _, v in p4_items)
        nonrec_ratio = abs(nonrec_net) / abs(pbt_v)
        is_nonrec_high = nonrec_ratio >= 0.30
        detail_bits = "、".join(f"{lbl} {v:,.2f}亿元" for lbl, v in p4_items if abs(v) >= 0.01) or "各项金额均低于0.01亿元"
        profit_scans.append(
            {
                "id": "fraud-profit-nonrecurring",
                "title": "非经常性损益与政府补助占比",
                "scan": "核查扣非净利润、政府补助、投资收益及资产处置损益对利润的贡献度。",
                "status": "attention" if is_nonrec_high else "clear",
                "conclusion": (
                    f"{p4_period} 利润表广义非经营项目合计净额 {nonrec_net:,.2f} 亿元，相当于利润总额 {pbt_v:,.2f} 亿元的 {nonrec_ratio * 100:.1f}%，对利润贡献偏高，须以审计报告扣非净利润明细复核主业真实盈利。"
                    if is_nonrec_high
                    else f"{p4_period} 利润表广义非经营项目合计净额 {nonrec_net:,.2f} 亿元（占利润总额 {nonrec_ratio * 100:.1f}%），主业盈利占比主导，未见明显依赖补助或一次性损益信号（首访可常规核对税后扣非明细）。"
                ),
                "evidence": f"{p4_period} 报表科目口径初筛（非严格税后扣非）：{detail_bits}；同期利润总额 {pbt_v:,.2f} 亿元。",
                "alternative": "符合国家产业政策的持续性软件退税、常规财政贴息或联营合资板块稳定投资收益。",
                "materials": "审计报告非经常性损益附注、其他收益/营业外收入明细。",
            }
        )
    else:
        profit_scans.append(
            make_unknown(
                "fraud-profit-nonrecurring",
                "非经常性损益与政府补助占比",
                "核查扣非净利润、政府补助、投资收益及资产处置损益对利润的贡献度。",
                "未提供非经常性损益明细表及政府补助附注",
                "符合国家产业政策的持续性税收返还或常规财政贴息",
                "审计报告非经常性损益附注、其他收益/营业外收入明细",
            )
        )
    # P5: 减值计提充分性
    ar_aging = latest_notes.get("ar_aging") or {}
    cf_ind = latest_notes.get("cf_indirect_notes") or {}
    ar_total = ar_aging.get("合计")
    ar_gt1 = sum(
        v
        for k, v in ar_aging.items()
        if k != "合计" and any(tok in k for tok in ("1至2年", "2至3年", "3年以上", "1年以上", "2年以上"))
    )
    gt1_ratio = (ar_gt1 / ar_total) if (ar_total and ar_total > 0) else None
    p5_ev_parts: list[str] = []
    if ar_total is not None and gt1_ratio is not None:
        p5_ev_parts.append(f"{note_period}附注应收账款账面余额 {ar_total:,.2f} 亿元，其中1年以上 {ar_gt1:,.2f} 亿元（占比 {gt1_ratio * 100:.2f}%）")
    if "资产减值准备" in cf_ind:
        p5_ev_parts.append(f"现金流附注资产减值准备 {cf_ind['资产减值准备']:,.2f} 亿元")
    if "信用减值损失" in cf_ind:
        p5_ev_parts.append(f"信用减值损失 {cf_ind['信用减值损失']:,.2f} 亿元")
    if p5_ev_parts:
        is_aging_warn = gt1_ratio is not None and gt1_ratio >= 0.20
        profit_scans.append(
            {
                "id": "fraud-profit-impairment",
                "title": "应收、存货及商誉减值计提充分性",
                "scan": "排查坏账准备、存货跌价及商誉减值计提是否明显低于账龄/库龄风险水平。",
                "status": "attention" if is_aging_warn else "clear",
                "conclusion": (
                    f"1年以上长账龄应收占比较高（{'；'.join(p5_ev_parts)}），须重点核查坏账计提比例与期后回款。"
                    if is_aging_warn
                    else f"公开附注已披露应收账龄及减值准备（{'；'.join(p5_ev_parts)}），长账龄占比可控，仍须首访核对存货库龄与跌价测试口径。"
                ),
                "evidence": "；".join(p5_ev_parts) + "。",
                "alternative": "核心客户资信优良、质保金跨期结算或存货为通用大宗商品。",
                "materials": "坏账准备计提政策、存货库龄及商誉减值测试底稿。",
            }
        )
    else:
        profit_scans.append(
            make_unknown(
                "fraud-profit-impairment",
                "应收、存货及商誉减值计提充分性",
                "排查坏账准备、存货跌价及商誉减值计提是否明显低于账龄/库龄风险水平。",
                "未提供坏账准备计提政策、账龄迁移率及存货跌价测试底稿",
                "核心客户资信极佳或存货为通用大宗商品且价格上行",
                "信用减值与资产减值明细表、应收账龄及商誉减值测试报告",
            )
        )

    # Debt chain (5 items)
    debt_scans: list[dict[str, Any]] = []
    # D1: 存贷双高与受限资金
    cash_note = latest_notes.get("cash_breakdown") or {}
    if cash_note and ("其他货币资金" in cash_note or "银行存款" in cash_note):
        c_tot = cash_note.get("合计")
        c_other = cash_note.get("其他货币资金")
        c_bank = cash_note.get("银行存款")
        other_ratio = (c_other / c_tot) if (c_tot and c_tot > 0 and c_other is not None) else None
        ev_parts = [f"{note_period}附注货币资金构成："]
        if c_bank is not None:
            ev_parts.append(f"银行存款 {c_bank:,.2f} 亿元")
        if c_other is not None:
            ev_parts.append(
                f"其他货币资金 {c_other:,.2f} 亿元" + (f"（占 {other_ratio * 100:.2f}%）" if other_ratio is not None else "")
            )
        is_restricted_warn = other_ratio is not None and other_ratio >= 0.25
        debt_scans.append(
            {
                "id": "fraud-debt-cash-borrowing",
                "title": "存贷双高与货币资金受限排查",
                "scan": "比对账面货币资金与有息负债规模及利息收益率，识别大额受限资金或资金被关联方占用。",
                "status": "attention" if is_restricted_warn else "clear",
                "conclusion": (
                    f"其他货币资金占比偏高（{'、'.join(ev_parts[1:])}），须重点核实票据保证金、质押存单等受限原因与可动用现金余额。"
                    if is_restricted_warn
                    else f"公开附注已披露货币资金结构（{'、'.join(ev_parts[1:])}），其他货币资金占比可控，首访仍须核对受限明细及银行对账单。"
                ),
                "evidence": ev_parts[0] + "、".join(ev_parts[1:]) + "。",
                "alternative": "票据保证金、外币留存或集团资金归集导致其他货币资金并存。",
                "materials": "货币资金受限明细表、定期存单质押清单及银行存款函证/对账单。",
            }
        )
    else:
        debt_scans.append(
            make_unknown(
                "fraud-debt-cash-borrowing",
                "存贷双高与货币资金受限排查",
                "比对账面货币资金与有息负债规模及利息收益率，识别大额受限资金或资金被关联方占用。",
                "未提供货币资金受限明细、利息收入及分项有息借款余额",
                "票据保证金、外币留存或集团资金归集导致账面资金与借款并存",
                "货币资金受限明细表、定期存单质押清单及银行存款函证/对账单",
            )
        )
    # D2: 表外担保与隐性债务
    if judicial_cnt > 0:
        debt_scans.append(
            {
                "id": "fraud-debt-offbalance",
                "title": "对外担保、涉诉及表外隐性债务",
                "scan": "结合企业征信、司法涉诉及附注，排查未入账对外担保、明股实债及诉讼或有负债。",
                "status": "attention",
                "conclusion": f"行业洞察披露司法风险 {judicial_cnt} 条，须核查是否存在未披露担保代偿、借款纠纷或查封冻结。",
                "evidence": f"行业洞察司法风险记录 {judicial_cnt} 条。",
                "alternative": "常规商业合同纠纷、知识产权诉讼或作为原告追索货款。",
                "materials": "企业征信报告（授权后）、对外担保清单及未决诉讼进展说明。",
            }
        )
    else:
        debt_scans.append(
            make_unknown(
                "fraud-debt-offbalance",
                "对外担保与表外隐性债务排查",
                "结合企业征信、司法涉诉及附注，排查未入账对外担保、明股实债及表外融资。",
                "未取得授权后企业征信报告及对外担保清单",
                "无对外担保或仅对合并范围内子公司提供担保",
                "授权后企业征信报告、对外担保台账及合并范围说明",
            )
        )
    # D3: 短期债务集中到期与杠杆压力（结合资产负债表有息负债与货币资金实数初筛）
    latest_dar = list(dar.values())[-1] if dar else None
    is_fin_inst = _is_financial_institution(bundle["scope"]["company_name"], bundle.get("basic"))
    ta_s = _collect_field_series_yi(normalized, "total_assets")
    cash_s = _collect_field_series_yi(normalized, "cash")
    st_s = _collect_field_series_yi(normalized, "short_term_borrowings")
    curr_lt_s = _collect_field_series_yi(normalized, "current_portion_long_term_debt")
    lt_s = _collect_field_series_yi(normalized, "long_term_borrowings")
    bonds_s = _collect_field_series_yi(normalized, "bonds_payable")
    latest_bs_p = list(ta_s.keys())[-1] if ta_s else None
    if (not is_fin_inst) and latest_bs_p and latest_bs_p in cash_s and ta_s[latest_bs_p] > 0:
        ta_v = ta_s[latest_bs_p]
        cash_v = cash_s[latest_bs_p]
        st_v = st_s.get(latest_bs_p, 0.0)
        curr_lt_v = curr_lt_s.get(latest_bs_p, 0.0)
        lt_v = lt_s.get(latest_bs_p, 0.0)
        bonds_v = bonds_s.get(latest_bs_p, 0.0)
        short_ibd = round(st_v + curr_lt_v, 4)
        total_ibd = round(short_ibd + lt_v + bonds_v, 4)
        ibd_ratio = total_ibd / ta_v
        short_to_cash = (short_ibd / cash_v) if cash_v > 0 else (999.0 if short_ibd > 0 else 0.0)
        is_cliff_warn = (latest_dar is not None and latest_dar >= 0.70) or short_to_cash >= 0.80 or ibd_ratio >= 0.35
        debt_scans.append(
            {
                "id": "fraud-debt-maturity-cliff",
                "title": "高杠杆与短期集中到期压力" if is_cliff_warn else "有息负债到期集中度与续贷依赖",
                "scan": "排查有息负债占总资产比例、短期有息债务对货币资金的覆盖及续贷依赖风险。",
                "status": "attention" if is_cliff_warn else "clear",
                "conclusion": (
                    f"{latest_bs_p} 账面有息负债合计 {total_ibd:,.2f} 亿元（占总资产 {ibd_ratio * 100:.2f}%），短期有息负债 {short_ibd:,.2f} 亿元与货币资金 {cash_v:,.2f} 亿元比值 {short_to_cash:.2f} 倍，须核查未来12个月集中到期安排与续贷能力。"
                    if is_cliff_warn
                    else (
                        f"{latest_bs_p} 账面几乎无公开有息借款（有息负债合计 {total_ibd:,.2f} 亿元，占总资产 {ibd_ratio * 100:.2f}%），货币资金 {cash_v:,.2f} 亿元充裕，集中到期兑付压力极低（首访仅需以征信复核表外融资）。"
                        if total_ibd < 0.01 or ibd_ratio < 0.03
                        else f"{latest_bs_p} 账面有息负债合计 {total_ibd:,.2f} 亿元（占总资产 {ibd_ratio * 100:.2f}%），短期有息负债 {short_ibd:,.2f} 亿元远低于货币资金 {cash_v:,.2f} 亿元，表观短期到期压力可控（仍需核对受限资金与分机构到期日）。"
                    )
                ),
                "evidence": f"{latest_bs_p} 短期借款 {st_v:,.2f} 亿、一年内到期非流动负债 {curr_lt_v:,.2f} 亿、长期借款 {lt_v:,.2f} 亿、应付债券 {bonds_v:,.2f} 亿；货币资金 {cash_v:,.2f} 亿，总资产 {ta_v:,.2f} 亿。",
                "alternative": "高负债由大额合同负债（预收款）、应付账款或低息长期政策性借款构成。",
                "materials": "分机构有息负债到期日表、银行授信合同及授权后企业征信报告。",
            }
        )
    elif (not is_fin_inst) and latest_dar is not None and latest_dar >= 0.70:
        debt_scans.append(
            {
                "id": "fraud-debt-maturity-cliff",
                "title": "高杠杆与短期集中到期压力",
                "scan": "排查高资产负债率下短债占比、授信续作依赖及过桥倒贷风险。",
                "status": "attention",
                "conclusion": f"最新资产负债率 {latest_dar * 100:.2f}%，财务杠杆偏高，须核查未来12个月到期有息债务与续贷安排。",
                "evidence": f"最新资产负债率 {latest_dar * 100:.2f}%。",
                "alternative": "高负债由大额合同负债（预收款）或低息长期政策性借款构成。",
                "materials": "分机构有息负债到期日表、银行授信合同及最新额度使用台账。",
            }
        )
    else:
        debt_scans.append(
            make_unknown(
                "fraud-debt-maturity-cliff",
                "有息负债到期集中度与续贷依赖",
                "排查未来12个月到期有息负债结构、短贷长用及过桥倒贷风险。",
                "缺少分机构有息负债到期日分布与银行授信提用明细",
                "债务期限以中长期项目贷为主且未使用授信充裕",
                "有息负债到期日明细表、银行授信协议及近12个月还本付息记录",
            )
        )
    # D4: 其他应收款／其他应付款大额挂账（结合余额占总资产比例与 HYDC 附注账龄初筛）
    oar_s = _collect_field_series_yi(normalized, "other_receivables")
    oap_s = _collect_field_series_yi(normalized, "other_payables")
    oar_aging = latest_notes.get("other_ar_aging") or {}
    if latest_bs_p and ta_s.get(latest_bs_p, 0) > 0 and (latest_bs_p in oar_s or latest_bs_p in oap_s):
        ta_v = ta_s[latest_bs_p]
        oar_v = oar_s.get(latest_bs_p, 0.0)
        oap_v = oap_s.get(latest_bs_p, 0.0)
        oar_ratio = oar_v / ta_v
        oap_ratio = oap_v / ta_v
        oar_tot_note = oar_aging.get("合计")
        oar_gt3 = sum(
            v
            for k, v in oar_aging.items()
            if k != "合计" and any(tok in k for tok in ("3年以上", "3至4年", "4至5年", "5年以上"))
        )
        oar_gt3_ratio = (oar_gt3 / oar_tot_note) if (oar_tot_note and oar_tot_note > 0 and oar_gt3 > 0) else None
        is_oar_warn = oar_ratio >= 0.05 or oap_ratio >= 0.08 or (oar_gt3_ratio is not None and oar_gt3_ratio >= 0.30)
        ev_d4 = [
            f"{latest_bs_p} 其他应收款 {oar_v:,.2f} 亿元（占总资产 {oar_ratio * 100:.2f}%）",
            f"其他应付款 {oap_v:,.2f} 亿元（占总资产 {oap_ratio * 100:.2f}%）",
        ]
        if oar_gt3_ratio is not None:
            ev_d4.append(f"{note_period}附注其他应收款3年以上长账龄 {oar_gt3:,.2f} 亿元（占 {oar_gt3_ratio * 100:.1f}%）")
        debt_scans.append(
            {
                "id": "fraud-debt-other-ar-ap",
                "title": "其他应收款／其他应付款关联占用排查",
                "scan": "核查大额其他应收/应付款余额占比、长账龄挂账及对手方性质，识别资金占用或关联拆借。",
                "status": "attention" if is_oar_warn else "clear",
                "conclusion": (
                    f"其他应收/应付款占总资产偏高或存在显著长账龄挂账（{'；'.join(ev_d4)}），须重点核实前五大对手方性质、是否涉及关联方资金占用及坏账计提充分性。"
                    if is_oar_warn
                    else f"其他应收/应付款占总资产比例较低且未见突出长账龄挂账（{'；'.join(ev_d4)}），关联资金占用风险可控（首访可常规核对前五大对手方明细）。"
                ),
                "evidence": "；".join(ev_d4) + "。",
                "alternative": "正常押金保证金、员工备用金、工程/渠道保证金或合并内正常往来。",
                "materials": "其他应收款/其他应付款前五大对手方明细表（含性质、账龄、是否关联方）。",
            }
        )
    else:
        debt_scans.append(
            make_unknown(
                "fraud-debt-other-ar-ap",
                "其他应收款／其他应付款关联占用排查",
                "核查大额其他应收/应付款对手方性质，识别股东抽逃资金、关联方拆借或民间借贷挂账。",
                "未提供其他应收款与其他应付款前五大对手方明细",
                "正常押金保证金、员工备用金或合并内正常往来",
                "其他应收款/其他应付款明细表（含对手方、性质、账龄）",
            )
        )
    # D5: 资产抵质押与股权质押风险
    debt_scans.append(
        make_unknown(
            "fraud-debt-pledge",
            "核心资产抵质押与控股股东股权质押",
            "排查核心不动产、设备、应收账款及实控人股权高比例质押带来的控制权与再融资风险。",
            "未取得核心资产抵质押台账及完整质押融资合同",
            "低比例常规项目抵押且现金流覆盖充足",
            "抵质押资产清单、动产融资统一登记查询记录及股权质押明细",
        )
    )

    return {
        "revenue": {
            "title": "营收端｜收入真实性与回款闭环（6项）",
            "purpose": "核查收入增长是否有真实交易、现金流、税务及实物单据支撑。",
            "scans": rev_scans,
        },
        "profit": {
            "title": "利润端｜盈利质量与调节空间（5项）",
            "purpose": "核查利润是否来自可持续主业，排除费用资本化、减值不足与非经常项干扰。",
            "scans": profit_scans,
        },
        "debt": {
            "title": "负债端｜隐性债务、受限资金与到期压力（5项）",
            "purpose": "核查表内外真实债务负担、受限货币资金及关联方资金占用。",
            "scans": debt_scans,
        },
    }


def _build_material_catalog(
    bundle: dict[str, Any],
    conflicts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Build 9-category materialCatalog matching render_marketing_template.validate_material_catalog."""
    scope = bundle["scope"]
    data_mode = scope["data_mode"]
    mcp_status = bundle.get("mcp_status") or {}
    basic = bundle.get("basic") or {}
    sc = bundle.get("supply_chain") or {}
    cl = bundle.get("credit_line") or {}
    risk = bundle.get("risk") or {}
    upload_inv = bundle.get("upload_inventory") or []
    upload_names = "、".join(u.get("name", "上传文件") for u in upload_inv if u.get("status") == "parsed") or "用户提供报表"

    has_basic = mcp_status.get("basic") == "ok"
    has_sc = mcp_status.get("supply_chain") == "ok" and bool(sc.get("客户") or sc.get("供应商"))
    has_cl = mcp_status.get("credit_line") == "ok" and bool(cl)
    has_risk = mcp_status.get("risk") == "ok"
    has_upload = data_mode in ("dual_source", "upload_only")
    has_full_public = bool(scope.get("has_full_public_statements"))
    note_period, latest_notes = _select_latest_hydc_notes(bundle.get("hydc_notes"))
    has_asset_notes = bool(
        latest_notes.get("cash_breakdown") or latest_notes.get("ar_aging") or latest_notes.get("inventory_breakdown")
    )

    catalog: list[dict[str, Any]] = [
        {
            "id": "mat-gov-01",
            "category": "主体与治理",
            "material": "工商登记、股权穿透及实控人结构",
            "materialType": "基础主体资料",
            "priority": "low" if has_basic else "medium",
            "priorityReason": "已通过行业洞察获取工商与股权公开信息，首访复核近期未变更即可。" if has_basic else "主体基础信息缺失，须核验主体存续与实控人背景。",
            "purpose": "确认授信/营销主体合法存续、股权结构及实际控制人背景。",
            "owner": "企业董办／财务负责人",
            "timing": "首访核对",
            "lookFor": "实控人变更、股权质押、历史沿革与核心管理层稳定性",
            "stage": "当场要",
            "coverage": "covered" if has_basic else "unknown",
            "acquisitionChannel": "industry_insight" if has_basic else "customer",
            "sourceLabel": "行业洞察·get_enterprise_basic/shareholders/controller" if has_basic else "客户提供·营业执照与章程",
            "evidence": f"已取得工商基础信息（信用代码 {scope.get('credit_code') or '待补'}，状态 {basic.get('经营状态') or '已查'}）。" if has_basic else "",
            "remainingGap": "公开工商已覆盖，首访核对最新公司章程及实控人近期有无变更计划。" if has_basic else "需补充营业执照、最新章程及股权架构图。",
        },
        {
            "id": "mat-ops-01",
            "category": "经营与订单",
            "material": "前五大客户／供应商明细及在手订单台账",
            "materialType": "业务经营资料",
            "priority": "high" if not has_sc else "medium",
            "priorityReason": "缺少上下游交易明细与订单空白，直接影响营运资金与回款判断。",
            "purpose": "验证主营业务真实性、客户集中度及上下游账期匹配情况。",
            "owner": "企业业务／销售负责人",
            "timing": "首访当场要",
            "lookFor": "前五大客户占比、合同续签周期、账期及在手订单覆盖率",
            "stage": "当场要",
            "coverage": "partial" if has_sc else "missing",
            "acquisitionChannel": "hybrid" if has_sc else "customer",
            "sourceLabel": "行业洞察·get_enterprise_supply_chain＋客户提供" if has_sc else "客户提供·上下游清单与订单台账",
            "evidence": f"行业洞察已披露部分上下游集中度信息（客户前五占比 {((sc.get('集中度') or {}).get('客户前五大占比') or '待核')}）。" if has_sc else "",
            "remainingGap": "需补充近两年完整前五大客户/供应商交易金额、结算账期及最新在手订单台账。",
        },
        {
            "id": "mat-fin-01",
            "category": "财务与税务",
            "material": "近三年审计报告（含附注）及最新一期完整三表",
            "materialType": "核心财务报表",
            "priority": "high" if (conflicts or not (has_upload or has_full_public)) else "medium",
            "priorityReason": (
                "存在跨源口径差异或缺少完整三表及附注，属于核心缺失项，决定营销评级上限。"
                if (conflicts or not (has_upload or has_full_public))
                else "已取得完整财务三表主表，首访需核验审计报告签章页与关键科目附注。"
            ),
            "purpose": "夯实四维财务分析口径，完成三表勾稽与核心指标重算。",
            "owner": "企业财务总监／主办会计",
            "timing": "首访优先要",
            "lookFor": "审计意见类型、合并范围、扣非利润及关键科目附注",
            "stage": "当场要",
            "coverage": "partial" if (has_upload or has_full_public) else "missing",
            "acquisitionChannel": "user_upload" if has_upload else ("hybrid" if has_full_public else "customer"),
            "sourceLabel": (
                f"用户上传·{upload_names}"
                if has_upload
                else ("行业洞察·HYDC公开三表＋客户提供" if has_full_public else "客户提供·审计报告与完整三表")
            ),
            "evidence": (
                f"已解析用户上传文件（{upload_names}），但审计签章页与完整科目附注仍待补齐。"
                if has_upload
                else ("已通过行业洞察（HYDC）取得近三年及最新一期公开合并三表，但审计签章页与完整附注明细仍待核验。" if has_full_public else "")
            ),
            "remainingGap": (
                f"需核实与公开财报的 {len(conflicts)} 项口径差异并补充审计报告附注及近一年纳税申报表。"
                if conflicts
                else (
                    "需补充审计报告正文、科目附注及近一年增值税/所得税纳税申报表。"
                    if has_upload
                    else (
                        "公开三表主表已覆盖，首访仅需核对审计报告签章页、关键科目附注及近一年纳税申报表。"
                        if has_full_public
                        else "需补充近三年审计报告（含资产负债表、利润表、现金流量表及附注）及最新一期未审三表。"
                    )
                )
            ),
        },
        {
            "id": "mat-fund-01",
            "category": "资金与债务",
            "material": "近12个月主要银行流水、有息负债到期表及征信授权",
            "materialType": "资金与融资资料",
            "priority": "high",
            "priorityReason": "缺少现金流与有息负债到期明细空白，无法核实第一还款来源与续贷压力。",
            "purpose": "核验真实经营回款、受限资金比例及未来12个月还本付息压力。",
            "owner": "企业资金部／财务总监",
            "timing": "首访沟通，后续补件",
            "lookFor": "月均对公回款、短债到期分布、授信未使用额度及对外担保",
            "stage": "授权后查",
            "coverage": "partial" if has_cl else "missing",
            "acquisitionChannel": "hybrid" if has_cl else "authorized",
            "sourceLabel": "行业洞察·get_enterprise_credit_line＋授权查询" if has_cl else "依法授权查询·企业征信＋客户提供流水",
            "evidence": "行业洞察已获取公开银行授信披露记录，但未覆盖全部非公开借款与实际余额。" if has_cl else "",
            "remainingGap": "需补充近12个月主要银行对公流水、分机构有息负债到期表，并依法授权查询企业征信报告。",
        },
        {
            "id": "mat-asset-01",
            "category": "资产与担保",
            "material": "货币资金受限明细、应收账龄、存货库龄及抵质押清单",
            "materialType": "资产质量资料",
            "priority": "medium",
            "priorityReason": "资产变现与受限情况未穿透，影响短期偿债真实覆盖判断。",
            "purpose": "识别受限资金、坏账减值及核心资产抵质押负担。",
            "owner": "企业财务部",
            "timing": "后续补件",
            "lookFor": "保证金/冻结资金占比、1年以上应收账龄、滞销存货及核心不动产抵押状态",
            "stage": "后续补",
            "coverage": "partial" if has_asset_notes else "missing",
            "acquisitionChannel": "hybrid" if has_asset_notes else "customer",
            "sourceLabel": "行业洞察·HYDC财务附注＋客户提供" if has_asset_notes else "客户提供·资产明细与抵质押台账",
            "evidence": (
                f"已通过行业洞察（HYDC）取得 {note_period} 期财务附注（含货币资金结构、应收账龄或存货构成），但具体受限原因与抵质押权属仍待核实。"
                if has_asset_notes
                else ""
            ),
            "remainingGap": (
                "公开附注已覆盖基础结构，仍需补充货币资金受限原因明细、存货库龄及核心资产抵质押清单。"
                if has_asset_notes
                else "需补充货币资金受限说明、应收账龄表、存货库龄及抵质押资产清单。"
            ),
        },
        {
            "id": "mat-rel-01",
            "category": "关联方与交易",
            "material": "关联方清单、关联交易定价及大额其他往来明细",
            "materialType": "关联排查资料",
            "priority": "medium",
            "priorityReason": "关联方往来与资金占用线索待核，避免体外循环或资金抽逃风险。",
            "purpose": "排查关联销售/采购公允性及其他应收/应付款关联资金占用。",
            "owner": "企业财务部／董办",
            "timing": "后续补件",
            "lookFor": "前五大其他应收/应付款对手方、关联交易占比及定价依据",
            "stage": "后续补",
            "coverage": "missing",
            "acquisitionChannel": "customer",
            "sourceLabel": "客户提供·关联方与往来明细",
            "evidence": "",
            "remainingGap": "需补充关联方名录、关联交易明细及其他应收/应付款前五大挂账说明。",
        },
        {
            "id": "mat-exp-01",
            "category": "项目与扩张",
            "material": "在建／拟建项目预算、审批文件及资金来源安排",
            "materialType": "资本开支资料",
            "priority": "low",
            "priorityReason": "作为扩张期资金需求与短贷长用风险的常规核查项。",
            "purpose": "核实资本开支规模、建设进度及是否存在挤压主营流动资金风险。",
            "owner": "企业项目部／财务总监",
            "timing": "后续补件",
            "lookFor": "项目总投、已投金额、剩余资金缺口及自筹比例",
            "stage": "后续补",
            "coverage": "missing",
            "acquisitionChannel": "customer",
            "sourceLabel": "客户提供·项目立项与投资预算",
            "evidence": "",
            "remainingGap": "如未来12个月有扩产或并购计划，需补充项目可行性研究、审批及资金来源测算。",
        },
        {
            "id": "mat-law-01",
            "category": "法律与合规",
            "material": "涉诉清单、行政处罚及对外担保说明",
            "materialType": "合规风险资料",
            "priority": "high" if int((risk.get("分类计数") or {}).get("司法风险") or 0) > 0 else "low",
            "priorityReason": "存在公开司法异常线索，须核实涉诉标的与资产查封风险。" if int((risk.get("分类计数") or {}).get("司法风险") or 0) > 0 else "公开渠道未见重大异常，首访常规复核即可。",
            "purpose": "排除重大未决诉讼、失信被执行及表外担保代偿风险。",
            "owner": "企业法务／董办",
            "timing": "首访核对",
            "lookFor": "未决诉讼标的额、执行冻结状态及对外担保合同",
            "stage": "当场要",
            "coverage": "partial" if has_risk else "unknown",
            "acquisitionChannel": "hybrid" if has_risk else "customer",
            "sourceLabel": "行业洞察·get_enterprise_risk＋企业法务确认" if has_risk else "客户提供·涉诉与担保声明",
            "evidence": f"行业洞察已筛查公开风险 {int(risk.get('风险总数') or 0)} 条（司法风险 {int((risk.get('分类计数') or {}).get('司法风险') or 0)} 条）。" if has_risk else "",
            "remainingGap": "需企业法务确认未决诉讼最新进展、赔付敞口及全部表外对外担保台账。",
        },
        {
            "id": "mat-site-01",
            "category": "现场与互证",
            "material": "现场走访记录、产能开工、水电能耗及物流单据抽查",
            "materialType": "现场交叉验证",
            "priority": "medium",
            "priorityReason": "非财务实物证据缺失，须通过现场走访与报表规模交叉互证。",
            "purpose": "验证企业真实生产经营状态、存货实物与员工规模是否匹配报表。",
            "owner": "客户经理现场核查",
            "timing": "首访现场完成",
            "lookFor": "产线开工率、仓库货物周转、近12个月水电费及社保人数",
            "stage": "当场要",
            "coverage": "missing",
            "acquisitionChannel": "customer",
            "sourceLabel": "客户经理现场核查＋企业配合",
            "evidence": "",
            "remainingGap": "首访同步安排经营场所/厂区现场查看，并抽查近3个月水电账单与发货单据。",
        },
    ]
    return catalog


def _default_rating(
    data_mode: str,
    risks: list[dict[str, Any]],
) -> str:
    """Conservative default rating: public_only/limited_no_financials NEVER gets A."""
    if data_mode == "limited_no_financials":
        return "D"
    red_count = sum(1 for r in risks if r["kind"] == "identified" and r["level"] == "red")
    if red_count >= 2:
        return "C"
    if data_mode == "public_only":
        return "C" if red_count >= 1 else "B"
    return "C" if red_count >= 1 else "B"


def _default_questions(
    company_name: str,
    data_mode: str,
    *,
    has_full_public_statements: bool = False,
) -> dict[str, list[dict[str, str]]]:
    return {
        "破冰": [
            {
                "question": f"{company_name}今年核心业务板块的订单节奏与去年相比有哪些主要变化？",
                "listen": "听主营需求景气度、大客户结构变化及价格传导能力。",
            },
            {
                "question": "目前公司上下游结算主要采用现款、账期还是票据，账期大概在什么区间？",
                "listen": "听收付款周期错配情况，识别结算与现金管理切口。",
            },
            {
                "question": "未来12个月公司在产能、研发或新市场拓展上有哪些重点投入计划？",
                "listen": "听资本开支节奏与资金自筹安排，判断是否存在真实资金需求。",
            },
        ],
        "深入": [
            {
                "question": "近两年核心产品毛利率和期间费用率变动的主要驱动因素是什么？",
                "listen": "听成本传导能力、研发/销售投入刚性及非经常损益占比。",
            },
            {
                "question": "目前前五大客户的合作年限与回款纪律如何，是否有单一客户集中度偏高的压力？",
                "listen": "听大客户依赖度、议价权及应收账款逾期风险。",
            },
            {
                "question": "公司现有的银行授信额度、主要合作银行及未来12个月到期融资结构是怎样的？",
                "listen": "听有息负债期限结构、续贷压力及现有金融服务痛点。",
            },
            {
                "question": "经营活动现金流与账面净利润之间是否存在季节性或项目制收款错期？",
                "listen": "听利润现金转化真实原因及主要结算行回款沉淀情况。",
            },
        ],
        "验证": [
            {
                "question": (
                    "公开合并三表已初步梳理，本次首访能否协助核对审计报告签章页、关键科目附注及近一年纳税申报表？"
                    if (data_mode == "public_only" and has_full_public_statements)
                    else (
                        "本次首访能否协助提供近三年审计报告（含附注）及最新一期完整三表，便于我们准确梳理财务画像？"
                        if data_mode in ("public_only", "limited_no_financials")
                        else "上传报表与公开口径或附注细节能否对照审计报告及近一年纳税申报表做一次口径核对？"
                    )
                ),
                "listen": "听企业资料配合度、财务规范性及报表口径一致性。",
            },
            {
                "question": "账面货币资金中受限保证金或定期质押占比大概多少，是否有对外担保或未决涉诉？",
                "listen": "听真实可动用流动性安全垫与表外或有负债情况。",
            },
            {
                "question": "如果后续推进深入合作，公司是否方便安排核心生产/经营场地走访并补充主要银行流水汇总？",
                "listen": "听现场经营透明度及客户进一步推进合作的真实意愿。",
            },
        ],
    }


def _cap_editorial_input(payload: dict[str, Any], max_bytes: int = EDITORIAL_INPUT_MAX_BYTES) -> dict[str, Any]:
    """Ensure editorial_input.json never exceeds max_bytes (16KB)."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(raw) <= max_bytes:
        return payload
    trimmed = dict(payload)
    for list_key in ("announcements", "opinions", "credit_lines", "supply_chain_top", "conflicts", "user_evidence_notes"):
        if isinstance(trimmed.get(list_key), list) and len(trimmed[list_key]) > 3:
            trimmed[list_key] = trimmed[list_key][:3]
            if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= max_bytes:
                return trimmed
    if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > max_bytes:
        trimmed.pop("user_evidence_notes", None)
        if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= max_bytes:
            return trimmed
    if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > max_bytes:
        trimmed.pop("financial_notes_summary", None)
        if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= max_bytes:
            return trimmed
    for list_key in ("announcements", "opinions", "credit_lines", "supply_chain_top"):
        if list_key in trimmed:
            trimmed[list_key] = []
            if len(json.dumps(trimmed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) <= max_bytes:
                return trimmed
    return trimmed


def build_materials(work_dir: Path, bundle: dict[str, Any]) -> dict[str, Any]:
    """Generate normalized/metrics/flow/base_fields/editorial_input/editorial.template in work_dir."""
    scope = bundle["scope"]
    company_name = scope["company_name"]
    data_mode = scope["data_mode"]
    user_records = bundle.get("user_records") or []
    public_records = bundle.get("public_records") or []
    finance_report = bundle.get("finance_report") or {}
    public_ratios = _extract_public_ratios(finance_report)

    hydc_records = bundle.get("hydc_records") or []
    prefer_hydc = bool(hydc_records)
    conflicts = _detect_dual_source_conflicts(user_records, public_records, prefer_hydc=prefer_hydc)
    merged_records = _merge_records_for_normalization(user_records, public_records, hydc_records=hydc_records)

    source_inventory: list[dict[str, Any]] = []
    for u in bundle.get("upload_inventory") or []:
        source_inventory.append(
            {
                "type": "user_upload",
                "name": u.get("name") or u.get("source"),
                "status": u.get("status"),
                "records": u.get("record_count", 0),
                **({"note": u["note"]} if u.get("note") else {}),
            }
        )
    if hydc_records:
        source_inventory.append({"type": "industry_insight", "name": "行业洞察·HYDC公开三表", "status": "ok", "records": len(hydc_records)})
    mcp_only_count = max(0, len(public_records) - len(hydc_records))
    if mcp_only_count > 0 or (not hydc_records and public_records):
        source_inventory.append({"type": "industry_insight", "name": "行业洞察·get_enterprise_finance_report", "status": "ok", "records": mcp_only_count or len(public_records)})

    normalized, metrics = _run_calculation_pipeline(work_dir, scope, merged_records, conflicts, source_inventory)
    flow = _build_flow_data(normalized)
    _write_json(work_dir / "flow.json", flow)

    is_fin_inst = _is_financial_institution(company_name, bundle.get("basic"))
    chart_series, metric_catalog = _build_chart_series(normalized, metrics, public_ratios, is_fin_inst=is_fin_inst)
    statement_tables = _build_statement_tables(normalized)

    has_full_public = bool(scope.get("has_full_public_statements"))
    has_full_statements = data_mode in ("dual_source", "upload_only") or has_full_public
    public_statement_source = str(scope.get("public_statement_source") or ("hydc_full_statements" if has_full_public else ("mcp_summary_only" if public_records else "none")))

    periods_all = [row["period"] for row in chart_series]
    data_period = f"{periods_all[0]}—{periods_all[-1]}" if len(periods_all) >= 2 else (periods_all[0] if periods_all else "未取得财报期间")
    scope_label = "合并口径（公开财报／上传报表）" if data_mode != "limited_no_financials" else "公开工商外围口径"
    if data_mode == "public_only":
        audit_status = (
            "公开披露完整三表（审计签章页与完整附注待核）"
            if has_full_public
            else "公开披露年度摘要（未见完整审计报告附注）"
        )
    elif data_mode in ("dual_source", "upload_only"):
        audit_status = "用户提供报表（审计意见待核）"
    else:
        audit_status = "未取得财务报表"
    upload_files_str = "、".join(u.get("name", "") for u in (bundle.get("upload_inventory") or []) if u.get("status") == "parsed")
    source_file = (
        upload_files_str
        if upload_files_str
        else ("行业洞察公开完整三表（HYDC）" if has_full_public else "行业洞察公开数据（未上传企业三表）")
    )
    source_desc = (
        f"用户上传（{upload_files_str}）＋行业洞察交叉核验"
        if (upload_files_str and public_records)
        else (
            f"用户上传（{upload_files_str}）"
            if upload_files_str
            else ("行业洞察·HYDC公开三表＋企业MCP接口" if has_full_public else "行业洞察·get_enterprise_finance_report 等公开接口")
        )
    )

    financial_analysis = _build_financial_analysis(
        normalized,
        metrics,
        public_ratios,
        data_mode,
        source_desc,
        is_fin_inst=is_fin_inst,
        has_full_public_statements=has_full_public,
    )
    risks = _build_eight_dim_risks(bundle, normalized, metrics, public_ratios, conflicts)
    fraud_scans = _build_fraud_scans(bundle, normalized, metrics, public_ratios)
    material_catalog = _build_material_catalog(bundle, conflicts)
    default_rating = _default_rating(data_mode, risks)
    questions = _default_questions(company_name, data_mode, has_full_public_statements=has_full_public)

    first_id = next((r["title"] for r in risks if r["kind"] == "identified" and r.get("summary")), "财务口径或风险线索待核")
    first_pd = next((r["title"] for r in risks if r["kind"] == "pending" and r.get("summary")), "完整三表与现金流质量")
    first_miss = next((r["missing"] for r in risks if r["kind"] == "pending" and r.get("summary")), "完整审计三表及银行流水")
    rating_action_map = {"A": "建议首访，可推进立项", "B": "建议首访，暂不立项", "C": "暂缓营销，先补资料", "D": "信息过少，暂难判断"}
    default_decision = (
        "现有资料缺少完整财务报表与现金流数据，暂难形成营销优先级与偿债判断，建议先按清单补齐基础三表与流水后再推进。"
        if default_rating == "D"
        else f"已识别{first_id}，且{first_pd}因缺{first_miss}待定，{rating_action_map[default_rating]}。"
    )

    materials_short = [
        {"stage": item["stage"], "material": item["material"], "purpose": item["purpose"]}
        for item in material_catalog
        if item["coverage"] != "covered"
    ][:6]

    base_fields: dict[str, Any] = {
        "enterprise": company_name,
        "creditCode": scope.get("credit_code") or "",
        "dataMode": data_mode,
        "hasFullStatements": has_full_statements,
        "publicStatementSource": public_statement_source,
        "dataPeriod": data_period,
        "scope": scope_label,
        "auditStatus": audit_status,
        "sourceFile": source_file,
        "rating": default_rating,
        "decisionReason": {"decision": default_decision},
        "financialAnalysis": financial_analysis,
        "risks": risks,
        "fraudScans": fraud_scans,
        "materialCatalog": material_catalog,
        "materials": materials_short,
        "statementTables": statement_tables,
        "visitSteps": {
            "talk": "先围绕主营业务订单变化、上下游结算账期与现有银行合作痛点展开沟通。",
            "verify": "重点核实完整审计三表、现金流回款质量、有息负债到期分布及公开风险线索。",
            "decide": "补齐关键财务与流水资料并解除核心疑点后，再决定是否推进内部立项与方案定制。",
        },
        "directions": [
            {
                "change": "存在多期营收与上下游结算需求线索" if periods_all else "公开资料暂缺完整财务数据",
                "ask": "了解主要客户/供应商结算方式、账期痛点及对公账户归集情况。",
                "afterConfirm": "确认真实结算场景与回款闭环后，再讨论结算便利、现金管理或供应链协同方案。",
                "materials": "近12个月主要银行对公流水、前五大客户/供应商结算明细。",
            }
        ],
        "questions": questions,
        "chart_series": chart_series,
        "metric_catalog": metric_catalog,
        "flow_by_period": flow["flow_by_period"],
        "flow_period_order": flow["flow_period_order"],
        "profit_sankey": flow["profit_sankey"],
        "cash_sankey": flow["cash_sankey"],
    }
    _write_json(work_dir / "base_fields.json", base_fields)

    # Compact editorial_input.json (<= 16KB)
    basic = bundle.get("basic") or {}
    sc = bundle.get("supply_chain") or {}
    risk_data = bundle.get("risk") or {}
    cl_data = bundle.get("credit_line") or {}
    cr_data = bundle.get("credit_rating") or {}
    ann_data = bundle.get("announcement") or {}
    op_data = bundle.get("opinion") or {}

    note_period, latest_notes = _select_latest_hydc_notes(bundle.get("hydc_notes"))
    notes_summary = {"period": note_period, **latest_notes} if latest_notes else {}
    user_notes = bundle.get("user_notes") or []
    upload_inv_compact = [
        {
            "name": u.get("name") or u.get("source"),
            "status": u.get("status"),
            "records": u.get("record_count", 0),
            **({"note": u["note"]} if u.get("note") else {}),
        }
        for u in (bundle.get("upload_inventory") or [])
    ]

    editorial_input: dict[str, Any] = {
        "company": {
            "name": company_name,
            "credit_code": scope.get("credit_code") or "",
            "status": basic.get("经营状态") or "",
            "industry": basic.get("行业代码中文") or basic.get("所属行业") or basic.get("行业") or "",
            "is_financial_institution": is_fin_inst,
            "reg_capital": basic.get("注册资本") or "",
            "established": basic.get("成立日期") or "",
            "data_mode": data_mode,
            "has_full_statements": has_full_statements,
            "has_hydc_notes": bool(latest_notes),
            "public_statement_source": public_statement_source,
            "primary_statement_source": "hydc" if prefer_hydc else ("user_upload" if user_records else "mcp_summary"),
            "data_period": data_period,
            "rating_cap": "D" if data_mode == "limited_no_financials" else ("A" if has_full_statements else "B"),
            **({"upload_inventory": upload_inv_compact} if upload_inv_compact else {}),
        },
        "financial_series": _select_editorial_financial_series(chart_series),
        **({"financial_notes_summary": notes_summary} if notes_summary else {}),
        **({"user_evidence_notes": user_notes[:8]} if user_notes else {}),
        "main_business_breakdown": _extract_main_business_breakdown(finance_report),
        "conflicts": conflicts[:5],
        "supply_chain_summary": {
            "concentration": sc.get("集中度") if isinstance(sc.get("集中度"), dict) else {},
            "top_customers": (sc.get("客户") or [])[:3] if isinstance(sc.get("客户"), list) else [],
            "top_suppliers": (sc.get("供应商") or [])[:3] if isinstance(sc.get("供应商"), list) else [],
        },
        "credit_and_risk": {
            "risk_total": risk_data.get("风险总数"),
            "risk_counts": risk_data.get("分类计数"),
            "credit_rating": cr_data,
            "credit_line_count": len(cl_data.get("列表") or cl_data.get("授信记录") or []) if isinstance(cl_data, dict) else 0,
        },
        "announcements": (ann_data.get("公告列表") or ann_data.get("列表") or [])[:3] if isinstance(ann_data, dict) else [],
        "opinions": (op_data.get("舆情列表") or op_data.get("列表") or [])[:3] if isinstance(op_data, dict) else [],
        "baseline_summary": {
            "default_rating": default_rating,
            "financial_judgments": {d["id"]: d["judgment"] for d in financial_analysis},
            "identified_risks": [
                {"id": r["id"], "dimension": r["dimension"], "level": r["level"], "title": r["title"], "fact": r["fact"]}
                for r in risks
                if r["kind"] == "identified"
            ],
            "pending_risks": [
                {"id": r["id"], "dimension": r["dimension"], "title": r["title"], "missing": r["missing"]}
                for r in risks
                if r["kind"] == "pending"
            ],
            "fraud_attention": [
                {"id": s["id"], "title": s["title"], "evidence": s["evidence"]}
                for g in fraud_scans.values()
                for s in g["scans"]
                if s["status"] == "attention"
            ],
        },
        "rules": {
            "forbid_rating_A_when_missing_full_statements": not has_full_statements,
            "no_credit_commitment_or_pricing": True,
            "no_markdown_bold": True,
            "prefer_hydc_over_user_when_both_exist": bool(prefer_hydc and user_records),
            "ai_judges_dual_source_conflict_impact": bool(prefer_hydc and user_records and conflicts),
        },
        "override_schema": {
            "decisionReason": {"decision": "一句话完整营销结论（<=80字，直接展示）"},
            "risk_overrides": {"<risk_id>": {"title": "可选", "conclusion": "可选", "marketingImpact": "可选", "changeCondition": "可选", "fact": "可选", "verify": "可选"}},
            "fraud_overrides": {"<scan_id>": {"conclusion": "可选（status=unknown须含无法判断）", "evidence": "可选", "alternative": "可选", "materials": "可选"}},
        },
    }
    editorial_input = _cap_editorial_input(editorial_input)
    _write_json(work_dir / "editorial_input.json", editorial_input)

    editorial_template: dict[str, Any] = {
        "rating": default_rating,
        "decisionReason": base_fields["decisionReason"],
        "financial_judgments": {
            "solvency": financial_analysis[0]["judgment"],
            "solvency_short": financial_analysis[0]["sections"][0]["judgment"],
            "solvency_long": financial_analysis[0]["sections"][1]["judgment"],
            "profitability": financial_analysis[1]["judgment"],
            "operations": financial_analysis[2]["judgment"],
            "cashflow": financial_analysis[3]["judgment"],
        },
        "risk_overrides": {},
        "fraud_overrides": {},
        "visitSteps": base_fields["visitSteps"],
        "directions": base_fields["directions"],
        "questions": questions,
    }
    _write_json(work_dir / "editorial.template.json", editorial_template)

    return {
        "base_fields": "base_fields.json",
        "editorial_input": "editorial_input.json",
        "editorial_template": "editorial.template.json",
        "metrics": "metrics.json",
        "normalized": "normalized.json",
        "flow": "flow.json",
        "editorial_input_bytes": len(json.dumps(editorial_input, ensure_ascii=False).encode("utf-8")),
    }
