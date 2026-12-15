"""同能级、同体量对标地区的确定性选择规则（采集与派生共用）。

平台「区域对标」榜单只保证同能级（同一 `contrast_type` / `contrast_range`），
默认对标地区按得分接近度选取，体量可能相差数倍。本模块只做纯计算：
按「企业数对数比」的接近度排序选出 2—3 个同体量地区，供采集阶段补数与派生阶段
出表共用，避免两处各写一套规则。

不引入任何外部事实：候选地区的企业数必须来自采集结果，缺失即不参与选择。
"""

from __future__ import annotations

import math
from typing import Any, Mapping, Sequence

from insight_text import to_float

# 同体量对标地区数量：2—3 个，取 3。
PEER_LIMIT = 3
PEER_MIN = 2
# 候选集上限：按得分接近度取前 10 个同能级地区，再补企业数。
PEER_CANDIDATE_LIMIT = 10
# 体量接近度阈值：企业数对数比绝对值超过该值即视为体量差异明显。
SAME_SCALE_LOG_GAP = 0.7


def scale_gap(peer_total: Any, local_total: Any) -> float | None:
    """体量接近度：|ln(对标企业数 ÷ 本地企业数)|，越小越接近。"""
    peer, local = to_float(peer_total), to_float(local_total)
    if peer is None or local is None or peer <= 0 or local <= 0:
        return None
    return round(abs(math.log(peer / local)), 6)


def scale_ratio(peer_total: Any, local_total: Any) -> float | None:
    """对标企业数相当于本地的百分比。"""
    peer, local = to_float(peer_total), to_float(local_total)
    if peer is None or local is None or local <= 0:
        return None
    return round(peer / local * 100.0, 2)


def candidate_rows(
    ranking_rows: Sequence[Mapping[str, Any]],
    *,
    local_code: str,
    local_score: Any,
    limit: int = PEER_CANDIDATE_LIMIT,
) -> list[dict[str, Any]]:
    """从同能级榜单里取候选地区：排除本地，按综合得分接近度升序取前 limit 个。"""
    score = to_float(local_score)
    rows: list[dict[str, Any]] = []
    for row in ranking_rows:
        if not isinstance(row, Mapping):
            continue
        code = str(row.get("区域代码") or "").strip()
        if not code or code == str(local_code or "").strip():
            continue
        rows.append(
            {
                "region_code": code,
                "region_name": str(row.get("区域名称") or "").strip(),
                "full_name": str(row.get("地区全称") or row.get("区域名称") or "").strip(),
                "score": to_float(row.get("产业综合得分")),
                "grade": str(row.get("产业等级") or "").strip(),
                "rank": to_float(row.get("全国排名")),
                "dims": {
                    key: to_float(row.get(value))
                    for key, value in (
                        ("产业规模", "产业规模得分"),
                        ("优质企业", "优质企业得分"),
                        ("创新能力", "创新能力得分"),
                        ("融资能力", "融资能力得分"),
                        ("产业效益", "产业效益得分"),
                        ("成长能力", "成长能力得分"),
                    )
                },
            }
        )
    if score is not None:
        rows.sort(key=lambda row: (abs((row["score"] or 0.0) - score), row["region_code"]))
    else:
        rows.sort(key=lambda row: row["region_code"])
    return rows[:limit]


def select_same_scale_peers(
    candidates: Sequence[Mapping[str, Any]],
    local_total: Any,
    *,
    limit: int = PEER_LIMIT,
) -> list[dict[str, Any]]:
    """按体量接近度选出同体量对标地区（企业数缺失的候选不参与）。"""
    scored: list[tuple[float, str, dict[str, Any]]] = []
    for row in candidates:
        if not isinstance(row, Mapping):
            continue
        total = to_float(row.get("company_total"))
        gap = scale_gap(total, local_total)
        if total is None or gap is None:
            continue
        entry = dict(row)
        entry["company_total"] = total
        entry["scale_gap"] = gap
        entry["scale_ratio"] = scale_ratio(total, local_total)
        scored.append((gap, str(row.get("region_code") or ""), entry))
    scored.sort(key=lambda item: (item[0], item[1]))
    return [entry for _, _, entry in scored[:limit]]


def is_same_scale(peers: Sequence[Mapping[str, Any]]) -> bool:
    """选出的对标地区是否都落在体量接近度阈值内。"""
    if not peers:
        return False
    gaps = [to_float(peer.get("scale_gap")) for peer in peers]
    return all(gap is not None and gap <= SAME_SCALE_LOG_GAP for gap in gaps)


def peer_scale_sentence(peer: Mapping[str, Any]) -> str:
    """对标表里的体量可比性表述。"""
    total = to_float(peer.get("company_total"))
    ratio = to_float(peer.get("scale_ratio"))
    if total is None:
        return "企业数未采集"
    if ratio is None:
        return f"{int(round(total)):,} 家"
    return f"{int(round(total)):,} 家，为本地的 {ratio:.1f}%"
