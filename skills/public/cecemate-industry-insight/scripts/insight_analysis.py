"""补充分析的确定性派生层：只对采集材料与可选补充数据做计算，不生成任何新事实。

《地区产业洞察报告-补充分析建议》要求的每一项分析都在这里落成可复算的结构：
综合评分与六维解读、同层级城市对标、产业范畴与战略定位、产业规模与结构、
注册资本/经营年限分位与累计占比、区域集中度（CR3/CR5/HHI）、龙头企业画像、
专利总量与类型结构及复合增长率、专利名称关键词趋势、研报观点、融资事件与金额
复合增长率及类型/区域结构、政策工具主题分布、方法论公式。

纪律：
- 派生值一律登记到 `Analysis.derived`，由内容构建阶段写入 `content_plan.json`，
  供校验阶段做数字回溯；正文里出现的每个数字都必须能回溯到材料或这里；
- 采集不到的数据返回空结构，由上层整段省略并如实披露，不做零值填充或推测；
- 口径算法（CAGR、分位区间、集中度、关键词词典、政策主题词表）复用
  内部移植副本 `vendor/industry-insight-report/scripts/normalize_mcp.py`，不在本技能复制第二套。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

from insight_materials import Materials, benchmark_peers, composite_dimension, six_dimensions
from insight_paths import SkillDependencyError, load_framework_focus, load_normalize_mcp
from insight_peers import PEER_LIMIT, PEER_MIN, is_same_scale, scale_gap, scale_ratio
from insight_text import to_float

# 方法常量：分位点与注册资本累计门槛来自补充分析建议的口径本身，不是采集事实。
# 登记为派生值后，正文与附录里的「P25 / 500 万元以下」等表述才能通过数字回溯。
METHOD_CONSTANTS: tuple[float, ...] = (25.0, 50.0, 75.0, 500.0, 1000.0, 3000.0)
# 融资金额单位换算：上游返回万元时折亿元。
WAN_PER_YI = 10000.0
# 累计占比门槛对应的注册资本区间上限（万元）。
CAPITAL_THRESHOLDS: tuple[tuple[float, str], ...] = (
    (500.0, "500 万元以下"),
    (1000.0, "1,000 万元以下"),
    (3000.0, "3,000 万元以下"),
)
# 一级结构的链段顺序，用于判断链条完整性。
SEGMENT_ORDERS: tuple[str, ...] = ("上游", "中游", "下游")

_BAND_SPLIT = re.compile(r"[~～\-—–至]")
_BAND_NUMBER = re.compile(r"(\d+(?:\.\d+)?)\s*(亿元|亿|万元|万|元)?")
_BAND_LOWER = ("以下", "以内", "不足", "少于")
_BAND_UPPER = ("以上", "及以上", "超过")


@dataclass
class Analysis:
    """一次报告的全部派生结构与派生值。"""

    data: dict[str, Any] = field(default_factory=dict)
    derived: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def add(self, *values: Any) -> None:
        for value in values:
            number = to_float(value)
            if number is not None:
                self.derived.append(round(number, 4))

    def note(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)


# --------------------------------------------------------------------- 基础算法
def cagr(start: Any, end: Any, years: Any) -> float | None:
    """复合年均增长率（%）；基期或年数无效时返回 None。"""
    first, last, span = to_float(start), to_float(end), to_float(years)
    if first is None or last is None or span is None:
        return None
    if first <= 0 or last <= 0 or span <= 0:
        return None
    return round(((last / first) ** (1.0 / span) - 1.0) * 100.0, 2)


def share_of(part: Any, total: Any) -> float | None:
    """占比（%），分母无效时返回 None。"""
    numerator, denominator = to_float(part), to_float(total)
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return round(numerator / denominator * 100.0, 2)


def concentration(values: Sequence[Any]) -> dict[str, Any]:
    """集中度：CR3 / CR5 / HHI（万分制）与首位占比。"""
    numbers = sorted((to_float(value) or 0.0 for value in values), reverse=True)
    numbers = [value for value in numbers if value > 0]
    total = sum(numbers)
    if not total:
        return {}
    shares = [value / total for value in numbers]
    return {
        "total": total,
        "units": len(numbers),
        "cr3": round(sum(shares[:3]) * 100.0, 2),
        "cr5": round(sum(shares[:5]) * 100.0, 2),
        "hhi": round(sum(item * item for item in shares) * 10000.0, 1),
        "top_share": round(shares[0] * 100.0, 2),
    }


def _band_bounds(label: Any) -> tuple[float | None, float | None] | None:
    """把注册资本区间标签解析成（下限, 上限），单位万元；无法解析返回 None。"""
    text = str(label or "").strip()
    if not text:
        return None
    parts = [part for part in _BAND_SPLIT.split(text) if part.strip()]
    numbers: list[float] = []
    unit_seen = ""
    for part in parts:
        match = _BAND_NUMBER.search(part)
        if not match:
            continue
        value = float(match.group(1))
        unit = match.group(2) or ""
        if unit.startswith("亿"):
            value *= WAN_PER_YI
            unit_seen = unit_seen or "亿"
        elif unit == "元":
            value /= WAN_PER_YI
        numbers.append(value)
    if not numbers:
        return None
    if any(token in text for token in _BAND_LOWER):
        return (0.0, numbers[0])
    if any(token in text for token in _BAND_UPPER):
        return (numbers[0], None)
    if len(numbers) >= 2:
        return (min(numbers[0], numbers[1]), max(numbers[0], numbers[1]))
    return (numbers[0], numbers[0])


def _row_count(row: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = to_float(row.get(key))
        if value is not None:
            return value
    return None


def median_band(
    rows: Sequence[Mapping[str, Any]],
    *,
    order_key: Callable[[str], float | None] | None = None,
) -> dict[str, Any]:
    """按累计占比定位 P25 / 中位数 / P75 所在区间。

    区间顺序默认沿用平台返回顺序（由小到大），与 `normalize_mcp._median_band`
    口径一致；给出 `order_key` 且全部区间可解析时按区间下限升序排序，避免上游
    返回顺序变化导致分位定位漂移。
    """
    entries: list[tuple[str, float]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        label = str(row.get("名称") or row.get("name") or "").strip()
        count = _row_count(row, "数量", "count")
        if not label or count is None:
            continue
        entries.append((label, count))
    total = sum(count for _, count in entries)
    if not entries or total <= 0:
        return {}
    if order_key is not None:
        keys = [order_key(label) for label, _ in entries]
        if all(key is not None for key in keys):
            entries = [entry for _, entry in sorted(zip(keys, entries), key=lambda pair: pair[0])]
    result: dict[str, Any] = {"sample": total, "bands": len(entries)}
    cumulative = 0.0
    pending = {"p25": 25.0, "median": 50.0, "p75": 75.0}
    for label, count in entries:
        cumulative += count
        share = cumulative / total * 100.0
        for key, threshold in list(pending.items()):
            if share >= threshold:
                result[key] = label
                result[f"{key}_cum_share"] = round(share, 2)
                pending.pop(key)
    for key in pending:
        result[key] = entries[-1][0]
        result[f"{key}_cum_share"] = 100.0
    return result


def capital_band_low(label: str) -> float | None:
    """注册资本区间下限（万元），用于区间排序。"""
    bounds = _band_bounds(label)
    return None if bounds is None else bounds[0]


def age_band_low(label: str) -> float | None:
    """经营年限区间下限（年），用于区间排序。"""
    return _age_years(label)


def cumulative_below(
    rows: Sequence[Mapping[str, Any]], thresholds: Sequence[tuple[float, str]]
) -> list[dict[str, Any]]:
    """注册资本累计占比：区间上限不超过门槛的企业数与占比。"""
    parsed: list[tuple[float | None, float | None, float]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        count = _row_count(row, "数量", "count")
        bounds = _band_bounds(row.get("名称") or row.get("name"))
        if count is None or bounds is None:
            continue
        parsed.append((bounds[0], bounds[1], count))
    total = sum(count for _, _, count in parsed)
    if not parsed or total <= 0:
        return []
    out: list[dict[str, Any]] = []
    for threshold, label in thresholds:
        count = sum(item[2] for item in parsed if item[1] is not None and item[1] <= threshold)
        out.append(
            {
                "label": label,
                "threshold": threshold,
                "count": count,
                "share": round(count / total * 100.0, 2),
            }
        )
    return out


# --------------------------------------------------------------------- 评分与对标
def _score_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    composite = composite_dimension(materials)
    coords = materials.coords
    dims = [
        {
            "维度": str(row.get("维度") or "").strip(),
            "评分": to_float(row.get("评分")),
            "等级": str(row.get("等级") or "").strip(),
            "全国排名": to_float(row.get("全国排名")),
            "全国同业数": to_float(row.get("全国同业数")),
        }
        for row in six_dimensions(materials)
        if str(row.get("维度") or "").strip() and to_float(row.get("评分")) is not None
    ]
    score = to_float(composite.get("评分", coords.get("score")))
    block: dict[str, Any] = {
        "score": score,
        "grade": str(composite.get("等级") or coords.get("grade") or "").strip(),
        "rank": to_float(composite.get("全国排名", coords.get("national_rank"))),
        "denom": to_float(composite.get("全国同业数", coords.get("national_denom"))),
        "year": str(composite.get("年份") or coords.get("eval_year") or "").strip(),
        "contrast_type": str(materials.ch04.get("contrast_type") or "同层级").strip(),
        "dims": dims,
    }
    analysis.add(score, block["rank"], block["denom"])
    for row in dims:
        analysis.add(row["评分"], row["全国排名"], row["全国同业数"])
    if dims:
        ordered = sorted(dims, key=lambda row: row["评分"] or 0.0, reverse=True)
        block["strongest"] = ordered[0]
        block["weakest"] = ordered[-1]
        scores = [row["评分"] for row in ordered if row["评分"] is not None]
        block["spread"] = round(max(scores) - min(scores), 2)
        block["mean"] = round(sum(scores) / len(scores), 2)
        analysis.add(block["spread"], block["mean"])
    return block


def _peer_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    """同能级 + 同体量对标地区。

    优先使用采集阶段按体量接近度选出的地区（企业数来自 `get_industry_detail`）；
    采集不到或不足 2 个时回退到平台按得分接近度给出的对标地区，并在 `same_scale`
    上标记为假，由内容层如实披露体量差异。
    """
    ranking = {
        str(row.get("区域代码") or ""): row
        for row in (materials.ch04.get("ranking_rows") or [])
        if isinstance(row, dict)
    }
    coords = materials.coords
    local_total = to_float(coords.get("local_total"))
    peer_scale = materials.optional.get("peer_scale") or {}
    selected = [row for row in (peer_scale.get("selected") or []) if isinstance(row, dict)]
    # 体量基准优先用与候选地区同一接口口径的本地企业数，避免跨接口差异。
    baseline = to_float(peer_scale.get("local_total")) or local_total

    if len(selected) >= PEER_MIN:
        peers = [_peer_from_same_scale(row, ranking, baseline) for row in selected]
        source = "same_scale"
    else:
        peers = [_peer_from_platform(row, ranking, baseline) for row in benchmark_peers(materials, limit=PEER_LIMIT)]
        source = "platform"

    for peer in peers:
        peer["source"] = source
        analysis.add(peer["score"], peer["rank"], peer["company_total"], peer["scale_ratio"], peer["scale_gap"])
        for value in peer["dims"].values():
            analysis.add(value)
        for value in peer["metrics"].values():
            analysis.add(value)
    analysis.add(len(peers))
    return {
        "peers": peers,
        "source": source,
        "same_scale": source == "same_scale" and is_same_scale(peers),
        "local_total": baseline,
        "portrait_total": local_total,
        "count": len(peers),
    }


def _peer_from_same_scale(
    row: Mapping[str, Any], ranking: Mapping[str, Any], local_total: Any
) -> dict[str, Any]:
    code = str(row.get("region_code") or "")
    ranked = ranking.get(code) or {}
    total = to_float(row.get("company_total"))
    quality = {
        str(item.get("名称") or ""): to_float(item.get("数量"))
        for item in (row.get("quality_entities") or [])
        if isinstance(item, Mapping)
    }
    innovation = row.get("innovation") or {}
    return {
        "region_code": code,
        "region_name": str(row.get("region_name") or "").strip(),
        "full_name": str(row.get("full_name") or ranked.get("地区全称") or row.get("region_name") or "").strip(),
        "score": to_float(row.get("score", ranked.get("产业综合得分"))),
        "grade": str(row.get("grade") or ranked.get("产业等级") or "").strip(),
        "rank": to_float(row.get("rank", ranked.get("全国排名"))),
        "dims": dict(row.get("dims") or {}),
        "company_total": total,
        "scale_ratio": scale_ratio(total, local_total),
        "scale_gap": scale_gap(total, local_total),
        "metrics": {
            "company_total": total,
            "high_tech": quality.get("高新技术企业"),
            "little_giant": quality.get("专精特新小巨人"),
            "a_share": quality.get("A股上市"),
            "patent_total": to_float(innovation.get("专利总量")),
        },
        "node_scores": {
            str(item.get("node_code") or ""): {
                "score": to_float(item.get("score")),
                "grade": str(item.get("grade") or ""),
            }
            for item in (row.get("node_scores") or [])
            if isinstance(item, Mapping)
        },
    }


def _peer_from_platform(
    row: Mapping[str, Any], ranking: Mapping[str, Any], local_total: Any
) -> dict[str, Any]:
    """平台对标地区：体量取平台已采集的企业数，缺失时按未采集处理。"""
    code = str(row.get("region_code") or "")
    ranked = ranking.get(code) or {}
    total = to_float(row.get("company_total"))
    return {
        "region_code": code,
        "region_name": str(row.get("short_name") or row.get("region_name") or "").strip(),
        "full_name": str(ranked.get("地区全称") or row.get("region_name") or "").strip(),
        "score": to_float(ranked.get("产业综合得分", row.get("score"))),
        "grade": str(ranked.get("产业等级") or row.get("grade") or "").strip(),
        "rank": to_float(ranked.get("全国排名", row.get("national_rank"))),
        "dims": {
            key: to_float(ranked.get(value))
            for key, value in (
                ("产业规模", "产业规模得分"),
                ("优质企业", "优质企业得分"),
                ("创新能力", "创新能力得分"),
                ("融资能力", "融资能力得分"),
                ("产业效益", "产业效益得分"),
                ("成长能力", "成长能力得分"),
            )
        },
        "company_total": total,
        "scale_ratio": scale_ratio(total, local_total),
        "scale_gap": scale_gap(total, local_total),
        "metrics": {
            "company_total": total,
            "high_tech": to_float(row.get("high_tech")),
            "little_giant": to_float(row.get("little_giant")),
            "a_share": to_float(row.get("a_share")),
            "patent_total": to_float(row.get("patent_total")),
        },
        "node_scores": {},
    }


def _node_contrast_block(materials: Materials, analysis: Analysis, peers: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """把同体量对标地区的节点评分并入核心环节对比行。"""
    rows: list[dict[str, Any]] = []
    for row in (materials.ch04.get("core_node_contrast") or []):
        if not isinstance(row, dict):
            continue
        scores = dict(row.get("region_scores") or {})
        node_code = str(row.get("node_code") or "")
        for peer in peers:
            code = str(peer.get("region_code") or "")
            if not code or code in scores:
                continue
            entry = (peer.get("node_scores") or {}).get(node_code)
            if entry:
                scores[code] = entry
        entry = dict(row)
        entry["region_scores"] = scores
        rows.append(entry)
    return rows


# --------------------------------------------------------------------- 规模与结构
def _scale_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    coords = materials.coords
    block: dict[str, Any] = {
        "as_of": materials.as_of,
        "active_total": to_float(coords.get("local_total")),
        "national_total": to_float(coords.get("national_total")),
        "national_share_pct": to_float(coords.get("national_share_pct")),
    }
    analysis.add(block["active_total"], block["national_total"], block["national_share_pct"])

    stock_rows: list[tuple[str, float]] = []
    for row in materials.ch01.get("scale_stock_trend") or []:
        if not isinstance(row, Mapping):
            continue
        year = str(row.get("年份") or "").strip()
        total = sum(
            to_float(item.get("企业数量")) or 0.0
            for item in (row.get("规模明细") or [])
            if isinstance(item, Mapping)
        )
        if year.isdigit() and total > 0:
            stock_rows.append((year, total))
    new_rows: list[tuple[str, float]] = []
    for row in materials.ch01.get("scale_increment_trend") or []:
        if not isinstance(row, Mapping):
            continue
        year = str(row.get("年份") or "").strip()
        total = sum(
            to_float(item.get("企业数量")) or 0.0
            for item in (row.get("规模明细") or [])
            if isinstance(item, Mapping)
        )
        if year.isdigit() and total > 0:
            new_rows.append((year, total))

    if stock_rows:
        first_year, first_value = stock_rows[0]
        last_year, last_value = stock_rows[-1]
        block["registered_stock"] = last_value
        block["stock_year"] = last_year
        block["stock_years"] = len(stock_rows)
        block["stock_cagr"] = cagr(first_value, last_value, int(last_year) - int(first_year))
        block["stock_window"] = f"{first_year}—{last_year}"
        block["stock_start"] = first_value
        analysis.add(first_value, last_value, block["stock_cagr"], len(stock_rows))
        if len(stock_rows) >= 2:
            previous_year, previous_value = stock_rows[-2]
            growth = share_of(last_value - previous_value, previous_value)
            block["latest_growth_pct"] = growth
            block["previous_year"] = previous_year
            block["previous_stock"] = previous_value
            analysis.add(previous_value, growth)
    if new_rows:
        first_year, first_value = new_rows[0]
        last_year, last_value = new_rows[-1]
        block["new_registrations"] = last_value
        block["new_year"] = last_year
        block["new_cagr"] = cagr(first_value, last_value, int(last_year) - int(first_year))
        block["new_window"] = f"{first_year}—{last_year}"
        block["new_start"] = first_value
        analysis.add(first_value, last_value, block["new_cagr"])
    if block.get("stock_cagr") is not None and block.get("new_cagr") is not None:
        block["new_vs_stock"] = round(block["new_cagr"] - block["stock_cagr"], 2)
        # 正文按「高于/低于 X 个百分点」表述，渲染的是绝对值，需一并登记以便数字回溯。
        analysis.add(block["new_vs_stock"], abs(block["new_vs_stock"]))
    return block


def _structure_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    rows = [
        {
            "name": str(row.get("name") or "").strip(),
            "code": str(row.get("code") or ""),
            "order": str(row.get("segment_order") or "").strip(),
            "local_count": to_float(row.get("local_count")),
            "local_share_pct": to_float(row.get("local_share_pct")),
            "national_count": to_float(row.get("national_count")),
        }
        for row in (materials.ch01.get("l1_segments") or [])
        if isinstance(row, dict) and str(row.get("name") or "").strip()
    ]
    block: dict[str, Any] = {"segments": rows}
    for row in rows:
        analysis.add(row["local_count"], row["local_share_pct"], row["national_count"])
    covered = [row["order"] for row in rows if row["order"] in SEGMENT_ORDERS and (row["local_count"] or 0) > 0]
    block["covered_orders"] = [order for order in SEGMENT_ORDERS if order in covered]
    block["missing_orders"] = [order for order in SEGMENT_ORDERS if order not in covered]
    block["complete"] = not block["missing_orders"] and bool(rows)
    block["segment_count"] = len(rows)
    analysis.add(len(rows))
    if rows:
        ordered = sorted(rows, key=lambda row: row["local_count"] or 0.0, reverse=True)
        block["top_segment"] = ordered[0]
        block["bottom_segment"] = ordered[-1]
        counts = [row["local_count"] or 0.0 for row in rows]
        block["concentration"] = concentration(counts)
        for key in ("cr3", "cr5", "hhi", "top_share"):
            analysis.add(block["concentration"].get(key))
    # 细分节点企业数只在核心环节表里给到，按一级结构汇总便于判断环节集中度。
    core_rows = [
        row for row in (materials.ch03.get("core_segments") or []) if isinstance(row, dict)
    ]
    if core_rows:
        by_l1: dict[str, float] = {}
        for row in core_rows:
            label = str(row.get("l1_name") or "").strip()
            count = to_float(row.get("local_count"))
            if label and count is not None:
                by_l1[label] = by_l1.get(label, 0.0) + count
        block["core_node_rows"] = len(core_rows)
        block["core_by_l1"] = by_l1
        analysis.add(len(core_rows))
        for value in by_l1.values():
            analysis.add(value)
    block["segment_patent_counts"] = {}
    block["segment_financing_counts"] = {}
    return block


# --------------------------------------------------------------------- 企业画像
def _capital_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    rows = [row for row in (materials.ch03.get("capital_distribution") or []) if isinstance(row, dict)]
    if not rows:
        return {}
    band = median_band(rows, order_key=capital_band_low)
    below = cumulative_below(rows, CAPITAL_THRESHOLDS)
    block: dict[str, Any] = {"bands": band, "below": below}
    analysis.add(band.get("sample"), band.get("bands"))
    for key in ("p25", "median", "p75"):
        analysis.add(band.get(f"{key}_cum_share"))
    for item in below:
        analysis.add(item["count"], item["share"], item["threshold"])
    return block


def _age_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    rows = [row for row in (materials.ch03.get("age_distribution") or []) if isinstance(row, dict)]
    if not rows:
        return {}
    band = median_band(rows, order_key=age_band_low)
    block: dict[str, Any] = {"bands": band}
    analysis.add(band.get("sample"), band.get("bands"))
    for key in ("p25", "median", "p75"):
        analysis.add(band.get(f"{key}_cum_share"))
    # 成熟度：按累计占比从长年限一端回溯，统计 5 年以上与 10 年以上占比。
    parsed: list[tuple[float | None, float]] = []
    for row in rows:
        count = _row_count(row, "数量", "count")
        label = str(row.get("名称") or "").strip()
        if count is None or not label:
            continue
        years = _age_years(label)
        parsed.append((years, count))
    total = sum(count for _, count in parsed)
    if total > 0:
        for threshold, key in ((5.0, "share_5y_plus"), (10.0, "share_10y_plus")):
            count = sum(count for years, count in parsed if years is not None and years >= threshold)
            block[key] = round(count / total * 100.0, 2)
            block[f"{key}_count"] = count
            analysis.add(block[key], count)
    return block


def _age_years(label: str) -> float | None:
    """把经营年限区间标签折算成「区间下限（年）」，用于成熟度累计。"""
    text = str(label or "")
    if "三个月" in text:
        return 0.25
    if "半年" in text:
        return 0.5
    if "一年" in text and "内" in text:
        return 1.0
    bounds = _band_bounds(text)
    if bounds is None:
        return None
    low, high = bounds
    if high is None:
        return low
    return low


def _region_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    rows = [row for row in (materials.ch01.get("region_distribution") or []) if isinstance(row, dict)]
    districts = [row for row in rows if not row.get("is_other")]
    residual = [row for row in rows if row.get("is_other")]
    if not districts:
        return {}
    counts = [to_float(row.get("count")) or 0.0 for row in districts]
    block: dict[str, Any] = {
        "districts": [
            {
                "name": str(row.get("short_name") or row.get("name") or "").strip(),
                "code": str(row.get("code") or ""),
                "count": to_float(row.get("count")),
                "ratio_pct": to_float(row.get("ratio_pct")),
                "score": to_float(row.get("score")),
                "grade": str(row.get("grade") or "").strip(),
            }
            for row in districts
        ],
        "concentration": concentration(counts),
    }
    for row in block["districts"]:
        analysis.add(row["count"], row["ratio_pct"], row["score"])
    for key in ("cr3", "cr5", "hhi", "top_share", "total", "units"):
        analysis.add(block["concentration"].get(key))
    if residual:
        block["residual"] = {
            "name": str(residual[0].get("name") or "其他区县合计"),
            "count": to_float(residual[0].get("count")),
            "ratio_pct": to_float(residual[0].get("ratio_pct")),
        }
        analysis.add(block["residual"]["count"], block["residual"]["ratio_pct"])
    return block


def _node_region_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    """区县—产业链节点矩阵：识别各区具备比较优势的一级环节。"""
    rows = [row for row in (materials.optional.get("node_region") or []) if isinstance(row, dict)]
    if not rows:
        return {}
    entries: list[dict[str, Any]] = []
    for row in rows:
        nodes = [
            {
                "name": str(node.get("name") or "").strip(),
                "code": str(node.get("code") or ""),
                "count": to_float(node.get("count")),
                "order": str(node.get("order") or ""),
                "score": to_float(node.get("score")),
            }
            for node in (row.get("nodes") or [])
            if isinstance(node, dict) and str(node.get("name") or "").strip()
        ]
        nodes = [node for node in nodes if node["count"] is not None]
        if not nodes:
            continue
        total = sum(node["count"] or 0.0 for node in nodes)
        ordered = sorted(nodes, key=lambda node: node["count"] or 0.0, reverse=True)
        advantage = ordered[0]
        entries.append(
            {
                "district_code": str(row.get("district_code") or ""),
                "district_name": str(row.get("district_name") or ""),
                "district_count": to_float(row.get("district_count")),
                "node_total": total,
                "nodes": nodes,
                "advantage": advantage,
                "advantage_share": round((advantage["count"] or 0.0) / total * 100.0, 2) if total else None,
            }
        )
        analysis.add(total, advantage["count"], advantage.get("score"))
        for node in nodes:
            analysis.add(node["count"], node["score"])
    if not entries:
        return {}
    # 全市口径的环节份额，用于判断某区在该环节是否高于全市平均。
    city: dict[str, float] = {}
    for entry in entries:
        for node in entry["nodes"]:
            city[node["name"]] = city.get(node["name"], 0.0) + (node["count"] or 0.0)
    city_total = sum(city.values())
    for entry in entries:
        node = entry["advantage"]
        city_share = share_of(city.get(node["name"], 0.0), city_total)
        entry["advantage_city_share"] = city_share
        entry["advantage_vs_city"] = (
            round(entry["advantage_share"] - city_share, 2)
            if entry["advantage_share"] is not None and city_share is not None
            else None
        )
        analysis.add(city_share, entry["advantage_vs_city"])
    analysis.add(len(entries))
    return {"districts": entries, "node_names": sorted(city)}


def _company_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    companies = [row for row in (materials.ch03.get("companies") or []) if isinstance(row, dict)]
    enriched = {str(row.get("name") or ""): row for row in (materials.optional.get("top_companies") or []) if isinstance(row, dict)}
    rows: list[dict[str, Any]] = []
    for company in companies:
        name = str(company.get("name") or "").strip()
        if not name:
            continue
        extra = enriched.get(name) or {}
        basic = extra.get("basic") or {}
        tags = extra.get("tags") or {}
        score = extra.get("score") or {}
        listing = extra.get("listing") or {}
        ip = extra.get("ip") or {}
        qualification = extra.get("qualification") or {}
        value_score = score.get("价值评分") if isinstance(score.get("价值评分"), Mapping) else {}
        ip_counts = ip.get("分类计数") if isinstance(ip.get("分类计数"), Mapping) else {}
        listing_status = listing.get("上市状态")
        if isinstance(listing_status, Mapping):
            stage = str(listing_status.get("当前阶段") or "").strip()
            board = str(listing_status.get("板块") or "").strip()
            listed = listing_status.get("是否上市")
            if listed is True:
                listing_status = f"已上市（{board}）" if board else "已上市"
            else:
                listing_status = stage or ("未上市" if listed is False else "")
        elif isinstance(listing_status, list):
            listing_status = "、".join(str(item) for item in listing_status if str(item).strip())
        entry: dict[str, Any] = {
            "name": name,
            "district": str(basic.get("所属区县") or company.get("district") or "").strip(),
            "ownership": str(basic.get("企业类型") or "").strip(),
            "scale": str(basic.get("企业规模") or company.get("scale") or "").strip(),
            "established_date": str(basic.get("成立日期") or company.get("established_date") or "").strip(),
            "established_year": str(company.get("established_year") or "").strip(),
            "registered_capital": str(basic.get("注册资本") or company.get("registered_capital") or "").strip(),
            "national_industry": str(basic.get("行业代码中文") or "").strip(),
            "park": str(basic.get("所属园区名称") or "").strip(),
            "value_score": to_float((value_score or {}).get("总分", company.get("value_score"))),
            "value_grade": str((value_score or {}).get("等级") or "").strip(),
            "value_dims": [
                {"名称": str(item.get("名称") or ""), "得分": to_float(item.get("得分"))}
                for item in (value_score or {}).get("细项") or []
                if isinstance(item, Mapping)
            ],
            "tech_score": to_float(company.get("tech_score")),
            "score_date": str(score.get("评分日期") or "").strip(),
            "listing_status": str(listing_status or "").strip(),
            "capital_tags": [str(item) for item in (tags.get("资本市场标签") or []) if str(item).strip()],
            "tech_tags": [str(item) for item in (tags.get("科技标签") or []) if str(item).strip()],
            "standard_tags": [str(item) for item in (tags.get("标准制定标签") or []) if str(item).strip()],
            "risk_tags": [str(item) for item in (tags.get("风险标签") or []) if str(item).strip()],
            "xinhua_industries": [str(item) for item in (tags.get("所属新华产业") or []) if str(item).strip()],
            "national_industries": [str(item) for item in (tags.get("所属国标产业") or []) if str(item).strip()],
            "strategic_industries": [str(item) for item in (tags.get("所属国战新产业") or []) if str(item).strip()],
            "qualifications": [str(item) for item in (company.get("qualifications") or []) if str(item).strip()],
            "ip_counts": {str(key): to_float(value) for key, value in ip_counts.items()},
            "qualification_counts": {
                str(key): len(value) if isinstance(value, list) else None
                for key, value in qualification.items()
            },
            "enriched": bool(basic or tags or score or listing or ip or qualification),
            "full_enriched": bool(tags or listing or ip or qualification),
        }
        rows.append(entry)
        analysis.add(entry["value_score"], entry["tech_score"])
        for item in entry["value_dims"]:
            analysis.add(item["得分"])
        for value in entry["ip_counts"].values():
            analysis.add(value)
        for value in entry["qualification_counts"].values():
            analysis.add(value)
    if not rows:
        return {}
    block: dict[str, Any] = {"companies": rows, "count": len(rows)}
    analysis.add(len(rows))
    block["enriched_count"] = sum(1 for row in rows if row["enriched"])
    block["full_enriched_count"] = sum(1 for row in rows if row.get("full_enriched"))
    districts: dict[str, int] = {}
    ownership: dict[str, int] = {}
    listings = 0
    for row in rows:
        if row["district"]:
            districts[row["district"]] = districts.get(row["district"], 0) + 1
        if row["ownership"]:
            ownership[row["ownership"]] = ownership.get(row["ownership"], 0) + 1
        if row["capital_tags"] or (row["listing_status"] and "未上市" not in row["listing_status"]):
            listings += 1
    block["district_counts"] = districts
    block["ownership_counts"] = ownership
    block["listed_count"] = listings
    block["top3"] = rows[:3]
    analysis.add(listings, len(districts), len(ownership))
    # 经营年限：按成立年份与截至年折算。
    as_of_year = int(str(materials.as_of)[:4]) if str(materials.as_of)[:4].isdigit() else None
    ages: list[float] = []
    for row in rows:
        year = row["established_year"]
        if year.isdigit() and as_of_year:
            ages.append(float(as_of_year - int(year)))
            row["age_years"] = float(as_of_year - int(year))
            analysis.add(row["age_years"])
    if ages:
        block["age_median"] = round(sorted(ages)[len(ages) // 2], 1)
        block["age_min"] = min(ages)
        block["age_max"] = max(ages)
        block["age_10y_plus"] = sum(1 for value in ages if value >= 10)
        block["age_5_10"] = sum(1 for value in ages if 5 <= value < 10)
        block["age_under_5"] = sum(1 for value in ages if value < 5)
        analysis.add(block["age_median"], block["age_min"], block["age_max"])
        analysis.add(block["age_10y_plus"], block["age_5_10"], block["age_under_5"])
    return block


# --------------------------------------------------------------------- 创新
def _yearly_from_status_trend(rows: Sequence[Any]) -> list[dict[str, Any]]:
    """把专利状态趋势按年合计，作为公开量年度序列的回退来源。

    平台按申请年份给出有效 / 审中 / 失效 / 其他四类状态计数，合计即该年申请量。
    """
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        year = str(row.get("年份") or "").strip()
        if not year.isdigit():
            continue
        entry: dict[str, Any] = {"年份": year}
        total = 0.0
        for key in ("有效", "审中", "失效", "其他"):
            value = to_float(row.get(key))
            if value is None:
                continue
            entry[key] = int(value)
            total += value
        if total <= 0:
            continue
        entry["合计"] = int(total)
        out.append(entry)
    return out


def _patent_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    block: dict[str, Any] = {}
    full = materials.optional.get("patent_full") or {}
    local = materials.ch03.get("innovation_local") or {}

    def type_rows(source: Mapping[str, Any]) -> list[dict[str, Any]]:
        rows = []
        for row in source.get("专利类型分布") or []:
            if not isinstance(row, Mapping):
                continue
            label = str(row.get("类型") or row.get("名称") or "").strip()
            count = to_float(row.get("数量"))
            if not label or count is None:
                continue
            rows.append(
                {
                    "类型": label,
                    "数量": count,
                    "占比": to_float(row.get("占比")),
                }
            )
        return rows

    types = type_rows(full) or type_rows(local)
    window = str(full.get("统计区间") or local.get("统计区间") or "").strip()
    if types:
        total = sum(row["数量"] for row in types)
        for row in types:
            if row["占比"] is None:
                row["占比"] = round(row["数量"] / total * 100.0, 2) if total else None
            analysis.add(row["数量"], row["占比"])
        block["types"] = types
        block["type_total"] = total
        block["window"] = window
        analysis.add(total)

    indicators = full.get("指标") or local.get("指标") or []
    if isinstance(indicators, list):
        block["indicators"] = {}
        for row in indicators:
            if not isinstance(row, Mapping):
                continue
            label = str(row.get("指标名") or "").strip()
            value = to_float(row.get("指标值"))
            if label and value is not None:
                block["indicators"][label] = value
                analysis.add(value)

    yearly = [row for row in (materials.optional.get("patent_yearly") or []) if isinstance(row, dict)]
    if len(yearly) < 2:
        # 类型趋势接口无法给出年度序列时，回退到全窗口创新口径的专利状态趋势。
        yearly = _yearly_from_status_trend(full.get("专利状态趋势") or [])
    if yearly:
        rows = sorted(yearly, key=lambda row: str(row.get("年份") or ""))
        block["yearly"] = rows
        # 截至年当年尚未结束，年度序列的末年不参与复合增长率，避免与整年可比性失真。
        as_of_year = str(materials.as_of)[:4]
        complete = [row for row in rows if str(row.get("年份") or "") != as_of_year]
        usable = complete if len(complete) >= 2 else rows
        first, last = usable[0], usable[-1]
        span = int(str(last.get("年份"))) - int(str(first.get("年份")))
        block["yearly_window"] = f"{first.get('年份')}—{last.get('年份')}"
        block["yearly_excludes_as_of"] = usable is complete and len(complete) >= 2
        block["yearly_total_cagr"] = cagr(first.get("合计"), last.get("合计"), span)
        block["yearly_start"] = to_float(first.get("合计"))
        block["yearly_end"] = to_float(last.get("合计"))
        analysis.add(block["yearly_start"], block["yearly_end"], block["yearly_total_cagr"], span)
        for row in rows:
            analysis.add(to_float(row.get("合计")))

    samples = [row for row in (materials.optional.get("patent_samples") or []) if isinstance(row, dict)]
    if samples:
        ordered = sorted(samples, key=lambda row: str(row.get("年份") or ""))
        block["keywords"] = [
            {
                "年份": str(row.get("年份") or ""),
                "样本量": to_float(row.get("样本量")),
                "返回条数": to_float(row.get("返回条数")),
                "该年专利总数": to_float(row.get("该年专利总数")),
                "关键词": [
                    {"term": str(item.get("term") or ""), "count": to_float(item.get("count"))}
                    for item in (row.get("关键词") or [])
                    if isinstance(item, Mapping) and str(item.get("term") or "").strip()
                ],
            }
            for row in ordered
        ]
        for row in block["keywords"]:
            analysis.add(row["样本量"], row["返回条数"], row["该年专利总数"])
            for item in row["关键词"]:
                analysis.add(item["count"])
        if len(block["keywords"]) >= 2:
            earliest = {item["term"] for item in block["keywords"][0]["关键词"]}
            latest = {item["term"] for item in block["keywords"][-1]["关键词"]}
            block["keyword_stable"] = sorted(earliest & latest)
            block["keyword_emerging"] = sorted(latest - earliest)
            block["keyword_fading"] = sorted(earliest - latest)
            analysis.add(len(block["keyword_stable"]), len(block["keyword_emerging"]), len(block["keyword_fading"]))
    return block


def _research_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    rows = [row for row in (materials.optional.get("research_reports") or []) if isinstance(row, dict)]
    if not rows:
        return {}
    entries = [
        {
            "标题": str(row.get("标题") or "").strip(),
            "机构": str(row.get("机构") or "").strip(),
            "发布时间": str(row.get("发布时间") or "").strip(),
            "评级": str(row.get("评级") or "").strip(),
            "页数": to_float(row.get("页数")),
            "类型": str(row.get("类型") or "").strip(),
        }
        for row in rows
        if str(row.get("标题") or "").strip()
    ]
    for entry in entries:
        analysis.add(entry["页数"])
    if not entries:
        return {}
    return {"reports": entries, "count": len(entries)}


# --------------------------------------------------------------------- 融资
def _financing_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    overview = materials.ch03.get("financing_overview") or {}
    trend = materials.ch03.get("financing_trend") or {}
    block: dict[str, Any] = {}
    events = to_float(overview.get("事件数"))
    if events is not None:
        block["events"] = events
        block["year"] = str(overview.get("年份") or "").strip()
        analysis.add(events)
    types = [
        {
            "类型": str(row.get("融资类型") or "").strip(),
            "事件数": to_float(row.get("事件数")),
            "占比": to_float(row.get("占比")),
        }
        for row in (overview.get("融资类型分布") or [])
        if isinstance(row, dict) and str(row.get("融资类型") or "").strip()
    ]
    types = [row for row in types if row["事件数"] is not None]
    if types:
        total = sum(row["事件数"] or 0.0 for row in types)
        for row in types:
            share = row["占比"]
            if share is not None and share <= 1.0:
                share = round(share * 100.0, 2)
            if share is None and total:
                share = round((row["事件数"] or 0.0) / total * 100.0, 2)
            row["占比"] = share
            analysis.add(row["事件数"], share)
        block["types"] = sorted(types, key=lambda row: row["事件数"] or 0.0, reverse=True)
        block["type_total"] = total
        analysis.add(total)

    regions = [
        {
            "name": str(row.get("地区全称") or row.get("区域名称") or "").split("/")[-1].strip(),
            "事件数": to_float(row.get("事件数")),
            "金额": to_float(row.get("金额")),
        }
        for row in (overview.get("地区分布") or [])
        if isinstance(row, dict)
    ]
    regions = [row for row in regions if row["事件数"] is not None and row["name"]]
    if regions:
        total = sum(row["事件数"] or 0.0 for row in regions)
        for row in regions:
            row["占比"] = round((row["事件数"] or 0.0) / total * 100.0, 2) if total else None
            analysis.add(row["事件数"], row["金额"], row["占比"])
        ordered = sorted(regions, key=lambda row: row["事件数"] or 0.0, reverse=True)
        block["regions"] = ordered
        block["region_total"] = total
        block["region_concentration"] = concentration([row["事件数"] for row in regions])
        for key in ("cr3", "cr5", "hhi", "top_share"):
            analysis.add(block["region_concentration"].get(key))
        analysis.add(total)
        # 「其余行政区合计」在正文里出现，必须同样是可回溯的派生值。
        block["region_rest_events"] = total - sum((row["事件数"] or 0.0) for row in ordered[:5])
        analysis.add(block["region_rest_events"])

    yearly = []
    for row in trend.get("历年趋势") or []:
        if not isinstance(row, dict):
            continue
        year = str(row.get("年份") or row.get("年度") or "").strip()
        count = to_float(row.get("事件数"))
        amount = to_float(row.get("金额"))
        if not year.isdigit() or count is None or amount is None:
            continue
        unit = str(row.get("单位") or "万元").strip()
        amount_wan = amount * WAN_PER_YI if unit.startswith("亿") else amount
        yearly.append({"年份": year, "事件数": count, "金额万元": amount_wan, "金额": amount, "单位": unit})
    if yearly:
        ordered = sorted(yearly, key=lambda row: row["年份"])
        block["yearly"] = ordered
        first, last = ordered[0], ordered[-1]
        span = int(last["年份"]) - int(first["年份"])
        block["yearly_window"] = f"{first['年份']}—{last['年份']}"
        block["event_cagr"] = cagr(first["事件数"], last["事件数"], span)
        block["amount_cagr"] = cagr(first["金额万元"], last["金额万元"], span)
        block["event_start"] = first["事件数"]
        block["event_end"] = last["事件数"]
        block["amount_start_wan"] = first["金额万元"]
        block["amount_end_wan"] = last["金额万元"]
        analysis.add(
            first["事件数"],
            last["事件数"],
            first["金额万元"],
            last["金额万元"],
            block["event_cagr"],
            block["amount_cagr"],
            span,
        )
        if block["event_cagr"] is not None and block["amount_cagr"] is not None:
            block["amount_exceeds_events"] = block["amount_cagr"] > block["event_cagr"]
            block["cagr_gap"] = round(block["amount_cagr"] - block["event_cagr"], 2)
            analysis.add(block["cagr_gap"])
    return block


# --------------------------------------------------------------------- 政策
def _policy_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    try:
        normalizer = load_normalize_mcp()
        keyword_groups = dict(getattr(normalizer, "POLICY_KEYWORDS", {}) or {})
    except SkillDependencyError:  # pragma: no cover - 移植副本缺失时按无主题词表处理
        keyword_groups = {}
        analysis.note("未能加载政策主题词表，政策工具分析整段省略")
    national = [row for row in (materials.ch02.get("national_policies") or []) if isinstance(row, dict)]
    local = [row for row in (materials.ch02.get("local_policies") or []) if isinstance(row, dict)]
    rows = national + local
    if not rows:
        return {}

    details = materials.policy_details.get("details") or {}
    entries: list[dict[str, Any]] = []
    theme_hits: dict[str, int] = {}
    level_counts: dict[str, int] = {}
    for index, row in enumerate(rows, start=1):
        policy_id = str(row.get("policy_id") or "")
        detail = details.get(policy_id) if isinstance(details, dict) else {}
        detail = detail if isinstance(detail, dict) else {}
        title = str(row.get("title") or "").strip()
        abstract = str(detail.get("abstract") or "").strip()
        body = str(detail.get("body_excerpt") or "").strip()
        text = f"{title} {abstract} {body}"
        themes = [
            group
            for group, words in keyword_groups.items()
            if any(str(word) in text for word in words)
        ]
        for group in themes:
            theme_hits[group] = theme_hits.get(group, 0) + 1
        level = str(row.get("level") or "").strip() or "未标注层级"
        level_counts[level] = level_counts.get(level, 0) + 1
        entries.append(
            {
                "序号": index,
                "政策名称": f"《{title}》" if title else "—",
                "发文单位": str(row.get("issuer") or "—").strip(),
                "发布时间": str(row.get("date") or "—").strip(),
                "政策层级": level,
                "关键句": abstract or body,
                "政策类型": str(row.get("type") or "").strip(),
                "标签": [str(item) for item in (row.get("tags") or []) if str(item).strip()],
                "group": "national" if row.get("group") == "national" else "local",
                "themes": themes,
                "has_detail": bool(abstract or body),
            }
        )
    block: dict[str, Any] = {
        "rows": entries,
        "national": [row for row in entries if row["group"] == "national"],
        "local": [row for row in entries if row["group"] != "national"],
        "level_counts": level_counts,
        "theme_counts": dict(sorted(theme_hits.items(), key=lambda item: (-item[1], item[0]))),
        "detail_count": sum(1 for row in entries if row["has_detail"]),
    }
    analysis.add(len(entries), len(block["national"]), len(block["local"]), block["detail_count"])
    for value in level_counts.values():
        analysis.add(value)
    for value in theme_hits.values():
        analysis.add(value)
    if theme_hits:
        total_hits = sum(theme_hits.values())
        block["theme_shares"] = {
            group: round(count / total_hits * 100.0, 2) for group, count in block["theme_counts"].items()
        }
        analysis.add(total_hits)
        for value in block["theme_shares"].values():
            analysis.add(value)
    return block


# --------------------------------------------------------------------- 框架定位
def _framework_block(materials: Materials, analysis: Analysis) -> dict[str, Any]:
    try:
        focus = load_framework_focus(materials.scope.get("industry_code") or "", materials.industry_name)
    except SkillDependencyError as exc:  # pragma: no cover - 框架不可读时整段省略
        analysis.note(f"重点分析方向框架不可用：{exc}")
        return {}
    if not focus:
        analysis.note("未在报告框架中匹配到该产业的重点分析方向")
        return {}
    analysis.add(len(focus.get("analysis_focus") or []), len(focus.get("watch_risks") or []))
    return focus


# --------------------------------------------------------------------- 编排
def build_analysis(materials: Materials) -> Analysis:
    """对一次采集材料做全部确定性派生，返回结构、派生值与口径备注。"""
    analysis = Analysis()
    analysis.add(*METHOD_CONSTANTS)
    peers = _peer_block(materials, analysis)
    analysis.data = {
        "score": _score_block(materials, analysis),
        "peers": peers,
        "node_contrast": _node_contrast_block(materials, analysis, peers["peers"]),
        "scale": _scale_block(materials, analysis),
        "structure": _structure_block(materials, analysis),
        "capital": _capital_block(materials, analysis),
        "age": _age_block(materials, analysis),
        "region": _region_block(materials, analysis),
        "node_region": _node_region_block(materials, analysis),
        "companies": _company_block(materials, analysis),
        "patent": _patent_block(materials, analysis),
        "research": _research_block(materials, analysis),
        "financing": _financing_block(materials, analysis),
        "policy": _policy_block(materials, analysis),
        "framework": _framework_block(materials, analysis),
    }
    analysis.derived = sorted({value for value in analysis.derived})
    return analysis
