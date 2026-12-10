"""Build compact chapter materials, chart data and editorial template for offline HTML rendering."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from report_data import (
    QUALIFICATION_ORDER,
    extract_investors,
    format_region_fullname,
    select_core_segment_rows,
    write_json,
)

MAX_EDITORIAL_INPUT_BYTES = 56 * 1024


def _to_float(val: Any) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip().rstrip("%")
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _score_to_grade(score: Any) -> str | None:
    val = _to_float(score)
    if val is None:
        return None
    if val >= 85.0:
        return "A"
    if val >= 70.0:
        return "B"
    if val >= 60.0:
        return "C"
    if val >= 50.0:
        return "D"
    return "E"


def _normalize_listed_financial(raw: Any) -> list[dict[str, Any]]:
    """Normalize both real upstream flat-dict ('指标-年份YYYY第Q季度') and list formats."""
    if isinstance(raw, list):
        return raw
    if not isinstance(raw, dict):
        return []
    by_period: dict[tuple[int, int], dict[str, Any]] = {}
    pat = re.compile(r"^(.+)-年份(\d{4})第([1-4])季度$")
    key_map = {
        "加总营业总收入": "营业总收入",
        "营业总收入": "营业总收入",
        "平均销售毛利率": "平均销售毛利率",
        "平均销售净利率": "平均销售净利率",
        "平均总资产周转率": "总资产周转率",
        "总资产周转率": "总资产周转率",
        "平均总资产周转率同比": "总资产周转率同比",
        "平均资产负债率": "平均资产负债率",
        "平均资产负债率同比": "平均资产负债率同比",
    }
    for k, v in raw.items():
        m = pat.match(str(k))
        if not m:
            continue
        metric_raw, year_s, q_s = m.group(1), m.group(2), m.group(3)
        mapped = key_map.get(metric_raw)
        if not mapped:
            continue
        pkey = (int(year_s), int(q_s))
        row = by_period.setdefault(pkey, {"报告期": f"{year_s}Q{q_s}"})
        row[mapped] = _to_float(v)
    return [by_period[k] for k in sorted(by_period.keys())]


def _pct(part: int | float | None, whole: int | float | None, *, digits: int = 1) -> float | None:
    if not isinstance(part, (int, float)) or not isinstance(whole, (int, float)) or whole <= 0:
        return None
    return round(part / whole * 100.0, digits)


def _select_granularity_layer(nodes: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]], str]:
    """Legacy granularity helper retained for unit-test compatibility."""
    by_len: dict[int, list[dict[str, Any]]] = {}
    for n in nodes:
        plen = int(n.get("path_length") or 0)
        by_len.setdefault(plen, []).append(n)

    l3 = by_len.get(4, [])
    l2 = by_len.get(3, [])
    l1 = by_len.get(2, [])

    def mostly_layer_names(items: list[dict[str, Any]]) -> bool:
        if not items:
            return False
        cnt = sum(1 for x in items if str(x.get("节点名称") or "").endswith("层"))
        return cnt * 2 >= len(items)

    if len(l3) >= 8:
        chosen = sorted(l3, key=lambda x: x.get("企业数量") or 0, reverse=True)
        if len(chosen) > 30:
            return 4, chosen[:20], f"L3（共 {len(l3)} 个环节，按本地企业数取前 20）"
        return 4, chosen, f"L3（共 {len(l3)} 个环节）"

    if l2 and not mostly_layer_names(l2) and len(l2) >= 5:
        chosen = sorted(l2, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 3, chosen[:20], f"L2（L3 仅 {len(l3)} 个，上浮至 L2，共 {len(l2)} 个）"

    if l3:
        chosen = sorted(l3, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 4, chosen, f"L3（上层多为分段名，保留 L3 共 {len(l3)} 个）"

    if l2:
        chosen = sorted(l2, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 3, chosen, f"L2（共 {len(l2)} 个）"

    if l1:
        chosen = sorted(l1, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 2, chosen, f"L1（共 {len(l1)} 个）"

    return 1, [], "所选节点为平台末级，无下级环节"


def _build_region_dist_rows(
    raw_dist: list[dict[str, Any]],
    sub_contrast: list[dict[str, Any]],
    local_total: int | None,
    *,
    other_label: str = "其他区县合计",
) -> list[dict[str, Any]]:
    """Mod 6: 4-col sub-region table (区域 / 企业数 / 占比 / 产业评分(评级)), top 10 + 其他区县合计."""
    if not raw_dist:
        return []
    sub_by_code: dict[str, dict[str, Any]] = {}
    sub_by_name: dict[str, dict[str, Any]] = {}
    for s in sub_contrast or []:
        if not isinstance(s, dict):
            continue
        code = str(s.get("区域代码") or "")
        nm = str(s.get("区域名称") or "")
        if code:
            sub_by_code[code] = s
        if nm:
            sub_by_name[nm] = s

    normalized: list[dict[str, Any]] = []
    for r in raw_dist:
        if not isinstance(r, dict):
            continue
        code = str(r.get("行政区划代码") or r.get("区域代码") or "")
        raw_name = str(r.get("区域名称") or r.get("区域") or "").strip()
        cnt = int(r.get("企业数量") or r.get("企业数") or 0)
        sc_row = sub_by_code.get(code) or sub_by_name.get(raw_name) or {}
        display_name = format_region_fullname(raw_name, sc_row.get("地区全称"), code) or raw_name
        score = _to_float(sc_row.get("产业综合得分"))
        if score is None:
            score = _to_float(r.get("综合评分"))
        grade = sc_row.get("产业等级") or _score_to_grade(score)
        normalized.append(
            {
                "code": code,
                "name": display_name,
                "short_name": raw_name,
                "count": cnt,
                "raw_ratio": _to_float(r.get("企业数量占比") or r.get("企业数量比例") or r.get("占比")),
                "score": score,
                "grade": grade,
                "is_other": False,
            }
        )

    normalized.sort(key=lambda x: x["count"], reverse=True)
    denom = local_total if isinstance(local_total, int) and local_total > 0 else sum(x["count"] for x in normalized)
    for row in normalized:
        row["ratio_pct"] = _pct(row["count"], denom, digits=1) if denom > 0 else row["raw_ratio"]

    if len(normalized) > 10:
        top10 = normalized[:10]
        rest = normalized[10:]
        rest_cnt = sum(x["count"] for x in rest)
        top10.append(
            {
                "code": "",
                "name": other_label,
                "short_name": other_label,
                "count": rest_cnt,
                "ratio_pct": _pct(rest_cnt, denom, digits=1) if denom > 0 else None,
                "score": None,
                "grade": None,
                "is_other": True,
            }
        )
        return top10
    return normalized


def _build_park_rows(raw_parks: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    """Mod 8: Normalize park table with 占比 = 本产业企业数 ÷ 园区企业总数 (0.0% when 0/missing)."""
    if not raw_parks:
        return [], False
    rows: list[dict[str, Any]] = []
    any_ratio_source = False
    for p in raw_parks[:10]:
        if not isinstance(p, dict):
            continue
        cnt = p.get("本产业企业数") if p.get("本产业企业数") is not None else (
            p.get("company_count") if p.get("company_count") is not None else p.get("企业数量")
        )
        total = p.get("园区企业总数") if p.get("园区企业总数") is not None else p.get("park_total_company_count")
        raw_ratio = _to_float(p.get("占比") if p.get("占比") is not None else (p.get("产业密度") or p.get("ratio")))
        if total is not None or raw_ratio is not None:
            any_ratio_source = True
        cnt_num = int(cnt) if isinstance(cnt, (int, float)) else None
        tot_num = int(total) if isinstance(total, (int, float)) else None
        if cnt_num is not None and tot_num is not None and tot_num > 0:
            ratio_pct = round(cnt_num / tot_num * 100.0, 1)
        elif raw_ratio is not None:
            ratio_pct = round(raw_ratio, 1)
        else:
            ratio_pct = 0.0
        rows.append(
            {
                "name": p.get("园区名称") or p.get("park_name") or "",
                "level": p.get("园区级别") or p.get("park_class") or "—",
                "count": cnt_num,
                "park_total": tot_num,
                "ratio_pct": ratio_pct,
            }
        )
    by_name: dict[str, dict[str, Any]] = {}
    for row in rows:
        nm = str(row.get("name") or "").strip()
        if not nm:
            continue
        prev = by_name.get(nm)
        if prev is None or (row["count"] or 0) > (prev["count"] or 0):
            by_name[nm] = row
    deduped = sorted(by_name.values(), key=lambda x: x["count"] or 0, reverse=True)
    hide_ratio = not any_ratio_source
    return deduped, hide_ratio


def build_materials(work_dir: Path, bundle: dict[str, Any], checks: dict[str, Any]) -> dict[str, Any]:
    """Write 分章材料/ (new 5-chapter order), chart_data/, 缺项.json, brief.json, editorial.template.json."""
    scope = bundle["scope"]
    local_p = bundle.get("portrait_local") or {}
    prov_p = bundle.get("portrait_provincial") or local_p
    nat_p = bundle.get("portrait_national") or {}
    evaluation = bundle.get("evaluation") or {}
    detail = bundle.get("detail") or {}
    tree_local = bundle.get("tree_local") or {}
    tree_prov = bundle.get("tree_provincial") or tree_local
    tree_nat = bundle.get("tree_national") or {}

    local_total = local_p.get("company_total")
    prov_total = prov_p.get("company_total") if prov_p.get("company_total") is not None else local_total
    nat_total = nat_p.get("company_total")
    nat_share = _pct(local_total, nat_total, digits=1)

    dims = evaluation.get("评分维度明细") or []
    comp_dim = next((d for d in dims if d.get("维度") == "综合"), {})
    six_dims = [d for d in dims if d.get("维度") != "综合"]

    # Map provincial & national tree node counts by industry code
    prov_node_counts: dict[str, int | None] = {}
    for n in tree_prov.get("nodes") or []:
        code = n.get("产业编码")
        if code:
            prov_node_counts[str(code)] = n.get("企业数量")

    nat_node_counts: dict[str, int | None] = {}
    for n in tree_nat.get("nodes") or []:
        code = n.get("产业编码")
        if code:
            nat_node_counts[str(code)] = n.get("企业数量")

    # G5 + G4: Core segments & major subnodes (upstream/midstream priority, <= 20 rows, 5-column metrics)
    local_nodes = tree_local.get("nodes") or []
    raw_core_rows = select_core_segment_rows(tree_local.get("tree"), max_rows=20)
    node_scores_by_region: dict[str, dict[str, dict[str, Any]]] = bundle.get("node_scores_by_region") or {}
    local_rc = str(scope.get("region_code") or "")

    core_segment_rows: list[dict[str, Any]] = []
    for row in raw_core_rows:
        ncode = str(row.get("node_code") or "")
        lcnt = row.get("local_count")
        pcnt = prov_node_counts.get(ncode, lcnt)
        ncnt = nat_node_counts.get(ncode)
        nat_share_seg = (
            _pct(lcnt, ncnt, digits=1)
            if isinstance(lcnt, (int, float)) and isinstance(ncnt, (int, float)) and lcnt <= ncnt
            else None
        )
        core_segment_rows.append(
            {
                **row,
                "prov_count": pcnt,
                "prov_share_pct": _pct(lcnt, pcnt, digits=1),
                "national_count": ncnt,
                "national_share_pct": nat_share_seg,
            }
        )

    # Mod 10 (G4): 11 quality entities with 本省企业数 & 占本省比例, sorted by local count desc
    prov_qual_map = {q["name"]: q.get("count") for q in (prov_p.get("quality_entities") or [])}
    nat_qual_map = {q["name"]: q.get("count") for q in (nat_p.get("quality_entities") or [])}
    qual_table = []
    for q in local_p.get("quality_entities") or [{"name": n, "count": None} for n in QUALIFICATION_ORDER]:
        lcnt = q.get("count")
        pcnt = prov_qual_map.get(q["name"], lcnt)
        ncnt = nat_qual_map.get(q["name"])
        qual_table.append(
            {
                "name": q["name"],
                "local": lcnt,
                "prov": pcnt,
                "prov_share_pct": _pct(lcnt, pcnt, digits=1),
                "national": ncnt,
                "share_pct": _pct(lcnt, ncnt, digits=1),
            }
        )
    qual_table.sort(key=lambda x: x["local"] if isinstance(x["local"], (int, float)) else -1, reverse=True)

    # Mod 7 & 4: L1 structure summary (company count + local share %, NO score in Ch1 narrative)
    l1_nodes = [n for n in local_nodes if n.get("path_length") == 2]
    l1_summary = [
        {
            "code": n.get("产业编码"),
            "name": n.get("节点名称"),
            "local_count": n.get("企业数量"),
            "local_share_pct": _pct(n.get("企业数量"), local_total, digits=1),
            "national_count": nat_node_counts.get(str(n.get("产业编码") or "")),
            "segment_order": n.get("链段序号"),
        }
        for n in l1_nodes
    ]

    # Mod 6 + 1209(3): Sub-region distribution (district-level reports compare all districts in parent city, no ratio col)
    is_district_report = scope.get("region_level") in ("区县", "区县级")
    city_p = bundle.get("portrait_city") or {}
    city_name = scope.get("city_name") or city_p.get("region_name") or ""
    city_district_total = 0
    local_city_rank: int | None = None
    if is_district_report and (city_p.get("region_distribution") or []):
        raw_city_dists = city_p.get("region_distribution") or []
        city_district_total = len([r for r in raw_city_dists if isinstance(r, dict)])
        city_total_co = city_p.get("company_total") or sum(
            int(r.get("企业数量") or 0) for r in raw_city_dists if isinstance(r, dict)
        )
        region_dist_rows = _build_region_dist_rows(
            raw_city_dists,
            bundle.get("sub_region_contrast") or [],
            city_total_co,
        )
        # Mark local district & compute rank in city
        sorted_all = sorted(
            [r for r in raw_city_dists if isinstance(r, dict)],
            key=lambda x: int(x.get("企业数量") or 0),
            reverse=True,
        )
        for idx_c, r_c in enumerate(sorted_all, 1):
            r_code = str(r_c.get("行政区划代码") or r_c.get("区域代码") or "")
            r_nm = str(r_c.get("区域名称") or "")
            if (r_code and r_code == local_rc) or (r_nm and r_nm == scope.get("region_name")):
                local_city_rank = idx_c
                break
        for row in region_dist_rows:
            if row.get("is_other"):
                continue
            row["is_local"] = (
                (bool(row.get("code")) and str(row.get("code")) == local_rc)
                or (bool(row.get("short_name")) and str(row.get("short_name")) == scope.get("region_name"))
                or (bool(row.get("name")) and str(row.get("name")) == scope.get("region_name"))
            )
    else:
        other_lbl = "其他地市合计" if scope.get("region_level") == "省级" else "其他区县合计"
        region_dist_rows = _build_region_dist_rows(
            local_p.get("region_distribution") or [],
            bundle.get("sub_region_contrast") or [],
            local_total,
            other_label=other_lbl,
        )

    # Mod 8: Park distribution with 占比
    park_rows, hide_park_ratio = _build_park_rows(local_p.get("park_distribution") or [])

    # Benchmark table (Mod 17 & G3: 3-level full region names)
    bench_peers = bundle.get("benchmark_peers") or []
    region_contrast = bundle.get("region_contrast") or {}
    raw_contrast_rows = region_contrast.get("对比结果") or []
    contrast_rows = [
        {
            **r,
            "full_name": format_region_fullname(r.get("区域名称"), r.get("地区全称"), str(r.get("区域代码") or "")),
        }
        for r in raw_contrast_rows
        if isinstance(r, dict)
    ]

    # Mod 20: 5-region core node contrast (local + 4 peers, formatted score(grade))
    peer_codes = [str(p.get("region_code") or "") for p in bench_peers[:4] if p.get("region_code")]
    node_contrast_rows: list[dict[str, Any]] = []
    for row in core_segment_rows:
        ncode = str(row.get("node_code") or "")
        scores_map: dict[str, dict[str, Any]] = {}
        for rcode in [local_rc] + peer_codes:
            entry = (node_scores_by_region.get(rcode) or {}).get(ncode)
            if entry:
                sc = _to_float(entry.get("score"))
                gr = entry.get("grade") or _score_to_grade(sc)
                scores_map[rcode] = {"score": sc, "grade": gr}
            elif rcode == local_rc and row.get("score") is not None:
                sc = _to_float(row.get("score"))
                scores_map[rcode] = {"score": sc, "grade": _score_to_grade(sc)}
            else:
                scores_map[rcode] = {"score": None, "grade": None}
        node_contrast_rows.append(
            {
                "group_idx": row["group_idx"],
                "rowspan": row["rowspan"],
                "core_name": row["core_name"],
                "sub_name": row["sub_name"],
                "node_code": ncode,
                "region_scores": scores_map,
            }
        )

    # Financial & Financing
    fin_listed = bundle.get("listed_financial") or {}
    fin_overview = bundle.get("financing_overview") or {}
    fin_trend = bundle.get("financing_trend") or {}
    fin_events = bundle.get("financing_events") or []
    investors = bundle.get("investors") or {}
    active_investors = bundle.get("active_investors") or extract_investors(investors)

    # Policies (Mod 21) & Companies & Opinions (Mod 22)
    policies = bundle.get("policies") or []
    nat_policies = sorted(
        [p for p in policies if p.get("group") == "national"],
        key=lambda x: str(x.get("date") or ""),
        reverse=True,
    )[:5]
    loc_policies = sorted(
        [p for p in policies if p.get("group") != "national"],
        key=lambda x: str(x.get("date") or ""),
        reverse=True,
    )[:5]
    has_month_only_policy = any(bool(p.get("date_month_only")) for p in nat_policies + loc_policies)

    companies = bundle.get("companies") or []
    opinions = bundle.get("opinions") or []
    innov_local = bundle.get("innovation_local") or {}
    innov_nat = bundle.get("innovation_national") or {}

    chapters_dir = work_dir / "分章材料"
    chart_dir = work_dir / "chart_data"

    # New 5-chapter layout (Mod 23):
    # Ch1: 区域产业概况 | Ch2: 产业政策 | Ch3: 产业活跃度监测 | Ch4: 区域对标分析 | Ch5: 重点企业动向
    ch01 = {
        "basic_coords": {
            "region_name": scope["region_name"],
            "full_region_name": scope.get("full_region_name") or scope["region_name"],
            "region_level": scope.get("region_level"),
            "industry_name": scope["industry_name"],
            "as_of": scope["as_of"],
            "local_total": local_total,
            "prov_total": prov_total,
            "national_total": nat_total,
            "national_share_pct": nat_share,
            "score": comp_dim.get("评分"),
            "grade": comp_dim.get("等级"),
            "national_rank": comp_dim.get("全国排名"),
            "national_denom": comp_dim.get("全国同业数"),
            "eval_year": evaluation.get("年份"),
            "drilldown_level": scope.get("drilldown_level"),
        },
        "is_district_report": is_district_report,
        "city_name": city_name,
        "city_district_total": city_district_total,
        "local_city_rank": local_city_rank,
        "definition_brief": detail.get("产业简介") or "",
        "l1_segments": l1_summary,
        "region_distribution": region_dist_rows,
        "park_distribution": park_rows,
        "hide_park_ratio": hide_park_ratio,
        "park_total": local_p.get("park_total"),
        "park_covered_companies": local_p.get("park_covered_companies"),
        "scale_stock_trend": local_p.get("scale_stock_trend") or [],
        "scale_increment_trend": local_p.get("scale_increment_trend") or [],
    }
    ch02 = {
        "national_policies": nat_policies,
        "local_policies": loc_policies,
        "has_month_only_date": has_month_only_policy,
    }
    ch03 = {
        "core_segments": core_segment_rows,
        "quality_entities": qual_table,
        "companies": companies[:20],
        "companies_sort_note": bundle.get("companies_sort_note") or "",
        "nature_distribution": local_p.get("nature_distribution") or [],
        "capital_distribution": local_p.get("capital_distribution") or [],
        "age_distribution": local_p.get("age_distribution") or [],
        "innovation_local": innov_local,
        "innovation_national": innov_nat,
        "listed_financial_trend": _normalize_listed_financial(fin_listed.get("上市企业财务趋势")),
        "listed_financial_note": fin_listed.get("口径说明"),
        "financing_overview": fin_overview,
        "financing_trend": fin_trend,
        "financing_events": fin_events[:10],
        "investors": investors,
        "active_investors": active_investors[:10],
    }
    # 1209(7): Pre-compute exact rank, level label, neighbor region & score diff so LLM never writes self-contradicting sentences
    # Prefer actual contrast_type (e.g. 城市级 for municipalities like 上海市) over administrative region_level
    contrast_lv = str(region_contrast.get("对比层级") or "").strip()
    level_raw = contrast_lv or str(scope.get("region_level") or "")
    if level_raw in ("城市级", "地级市", "市级"):
        level_unit = "城市"
    elif level_raw in ("省级", "直辖市"):
        level_unit = "省级区域"
    else:
        level_unit = "区县"
    local_score_f = _to_float(comp_dim.get("评分"))
    local_rank_i = comp_dim.get("全国排名")
    total_peers_i = comp_dim.get("全国同业数") or region_contrast.get("匹配总数")
    neighbor_region = None
    neighbor_score = None
    score_diff = None
    rank_ref_sentence = ""
    if isinstance(local_rank_i, int) and isinstance(local_score_f, float) and contrast_rows:
        target_idx = 1 if local_rank_i == 1 else 0
        if target_idx < len(contrast_rows):
            nb = contrast_rows[target_idx]
            nb_score = _to_float(nb.get("产业综合得分"))
            if nb_score is not None:
                neighbor_region = nb.get("full_name") or nb.get("区域名称")
                neighbor_score = round(nb_score, 2)
                score_diff = round(abs(local_score_f - nb_score), 2)
                full_rn = scope.get("full_region_name") or scope.get("region_name")
                ind_n = scope.get("industry_name")
                gr = comp_dim.get("等级") or ""
                total_str = f"{int(total_peers_i):,}" if isinstance(total_peers_i, int) else "若干"
                if local_rank_i == 1:
                    rank_ref_sentence = (
                        f"{full_rn}{ind_n}产业评分 {local_score_f:.2f} 分、等级 {gr}，"
                        f"在全国 {total_str} 个参评{level_unit}中列第 1 位；"
                        f"较第 2 位{neighbor_region}（{neighbor_score:.2f} 分）高 {score_diff:.2f} 分。"
                    )
                else:
                    rank_ref_sentence = (
                        f"{full_rn}{ind_n}产业评分 {local_score_f:.2f} 分、等级 {gr}，"
                        f"在全国 {total_str} 个参评{level_unit}中列第 {local_rank_i} 位；"
                        f"较首位{neighbor_region}（{neighbor_score:.2f} 分）低 {score_diff:.2f} 分。"
                    )

    ch04 = {
        "contrast_type": region_contrast.get("对比层级"),
        "contrast_range": region_contrast.get("对比范围"),
        "total_matched": region_contrast.get("匹配总数"),
        "ranking_rows": contrast_rows,
        "local_evaluation": {
            "composite": comp_dim,
            "six_dims": six_dims,
            "strengths": evaluation.get("优势指标") or [],
        },
        "rank_facts": {
            "rank": local_rank_i,
            "total_peers": total_peers_i,
            "level_unit": level_unit,
            "neighbor_region": neighbor_region,
            "neighbor_score": neighbor_score,
            "score_diff": score_diff,
            "reference_sentence": rank_ref_sentence,
        },
        "benchmark_peers": bench_peers,
        "core_node_contrast": node_contrast_rows,
    }
    ch05 = {
        "company_opinions": opinions[:12],
    }

    # Build numbered external evidence registry E1..E25 for Ch1 & Ch6(1)(2)
    ext_raw = bundle.get("external_search") or {}
    ext_evidence: list[dict[str, Any]] = []
    eid = 0
    for bname, key in (("ch1", "ch1_pages"), ("ch6_ind", "ch6_industry_pages"), ("ch6_reg", "ch6_region_pages")):
        for pg in (ext_raw.get(key) or []):
            eid += 1
            ext_evidence.append(
                {
                    "id": f"E{eid}",
                    "bucket": bname,
                    "query_tag": pg.get("query_tag") or bname,
                    "title": pg.get("title") or "",
                    "hostname": pg.get("hostname") or "",
                    "url": pg.get("url") or "",
                    "snippet": pg.get("snippet") or "",
                }
            )
    write_json(chapters_dir / "external_evidence.json", {"enabled": bool(ext_raw.get("enabled")), "items": ext_evidence})
    meta = {
        "scope": scope,
        "checks": checks,
        "tree_node_count": len(local_nodes),
        "is_custom_chain": bool(scope.get("is_custom_chain")),
    }

    write_json(chapters_dir / "ch01.json", ch01)
    write_json(chapters_dir / "ch02.json", ch02)
    write_json(chapters_dir / "ch03.json", ch03)
    write_json(chapters_dir / "ch04.json", ch04)
    write_json(chapters_dir / "ch05.json", ch05)
    write_json(chapters_dir / "meta.json", meta)

    # Chart data (directly consumed by render_region.py)
    write_json(chart_dir / "chain_tree.json", tree_local.get("tree") or {})
    write_json(chart_dir / "region_dist.json", region_dist_rows)
    write_json(chart_dir / "park_dist.json", park_rows)
    write_json(chart_dir / "stock_trend.json", ch01["scale_stock_trend"])
    write_json(chart_dir / "segments.json", core_segment_rows)
    write_json(chart_dir / "quality_entities.json", qual_table)
    write_json(chart_dir / "structure.json", {
        "nature": ch03["nature_distribution"],
        "capital": ch03["capital_distribution"],
        "age": ch03["age_distribution"],
    })
    write_json(chart_dir / "listed_financial.json", ch03["listed_financial_trend"])
    write_json(chart_dir / "financing.json", {
        "overview": fin_overview,
        "trend": fin_trend,
        "events": fin_events[:10],
        "investors": investors,
        "active_investors": active_investors[:10],
    })
    write_json(chart_dir / "benchmark.json", {
        "contrast_type": ch04["contrast_type"],
        "contrast_range": ch04["contrast_range"],
        "total_matched": ch04["total_matched"],
        "ranking_rows": contrast_rows,
        "peers": bench_peers,
        "local_eval": ch04["local_evaluation"],
        "core_node_contrast": node_contrast_rows,
    })

    write_json(work_dir / "缺项.json", checks)

    brief = {
        "scope": scope,
        "coords": ch01["basic_coords"],
        "l1_names": [s["name"] for s in l1_summary],
        "top_core_segments": core_segment_rows[:5],
        "top_districts": region_dist_rows[:5],
        "top_parks": park_rows[:5],
        "benchmark_peers": [p.get("region_name") for p in bench_peers],
        "policy_counts": {
            "national": len(nat_policies),
            "local": len(loc_policies),
        },
        "company_count_in_list": len(companies),
        "opinion_count": len(opinions),
        "deleted_sections": checks["deleted_sections"],
        "anomalies": checks["anomalies"],
    }
    write_json(work_dir / "brief.json", brief)

    # Compact single-file editorial input (hard-capped <= 12KB) aligned to new 5-chapter order
    editorial_input: dict[str, Any] = {
        "scope": {
            "region_name": scope.get("region_name"),
            "full_region_name": scope.get("full_region_name") or scope.get("region_name"),
            "region_level": scope.get("region_level"),
            "industry_name": scope.get("industry_name"),
            "as_of": scope.get("as_of"),
            "is_custom_chain": bool(scope.get("is_custom_chain")),
            "drilldown_level": scope.get("drilldown_level"),
        },
        "coords": ch01["basic_coords"],
        "deleted_sections": checks["deleted_sections"],
        "ch1": {
            "definition_brief": str(ch01["definition_brief"])[:220],
            # Mod 4: NO score/rank in Ch1 editorial input
            "l1_segments": [
                {"name": s["name"], "local": s["local_count"], "share_pct": s["local_share_pct"]}
                for s in l1_summary[:6]
            ],
            "top_districts": [
                {
                    "name": r["name"],
                    "count": r["count"],
                    "ratio_pct": r["ratio_pct"],
                    "score": r["score"],
                    "grade": r["grade"],
                }
                for r in region_dist_rows[:6]
            ],
            "top_parks": [
                {
                    "name": p["name"],
                    "level": p["level"],
                    "count": p["count"],
                    "ratio_pct": p["ratio_pct"],
                }
                for p in park_rows[:5]
            ],
        },
        "ch2_policies": [
            {
                "id": p.get("policy_id"),
                "group": p.get("group"),
                "title": str(p.get("title") or "")[:60],
                "date": p.get("date"),
                "issuer": str(p.get("issuer") or "")[:36],
            }
            for p in (nat_policies + loc_policies)[:10]
        ],
        "ch3": {
            "core_segments": [
                {
                    "core": s["core_name"],
                    "sub": s["sub_name"],
                    "local": s["local_count"],
                    "prov": s["prov_count"],
                    "prov_pct": s["prov_share_pct"],
                    "nat": s["national_count"],
                    "nat_pct": s["national_share_pct"],
                }
                for s in core_segment_rows[:10]
            ],
            "quality_entities": qual_table,
            "top_companies": [
                {
                    "name": c.get("name"),
                    "district": c.get("district"),
                    "cap": c.get("registered_capital"),
                    "year": c.get("established_year"),
                    "tags": (c.get("qualifications") or [])[:3],
                }
                for c in companies[:8]
            ],
            "capital_top": [
                {"name": x.get("名称"), "count": x.get("数量")}
                for x in (ch03["capital_distribution"] or [])[:4]
            ],
            "age_top": [
                {"name": x.get("名称"), "count": x.get("数量")}
                for x in (ch03["age_distribution"] or [])[:4]
            ],
            "innovation": {
                "year": innov_local.get("年份"),
                "patent": innov_local.get("专利总量"),
                "software": innov_local.get("软件著作权总量"),
                "trademark": innov_local.get("商标总量"),
            },
            "financial_recent": ch03["listed_financial_trend"][-4:],
            "financing": {
                "year": fin_overview.get("年份"),
                "events": fin_overview.get("事件数"),
                "dominant_type": fin_overview.get("第一大融资类型"),
                "top_types": [
                    {"type": x.get("融资类型"), "count": x.get("事件数"), "pct": x.get("占比")}
                    for x in (fin_overview.get("融资类型分布") or [])[:4]
                ],
                "vc_trend": [
                    {
                        "year": str(
                            y.get("年份")
                            or y.get("年度")
                            or y.get("统计年份")
                            or y.get("时间")
                            or y.get("year")
                            or (int(str(scope.get("as_of") or "2026")[:4]) - len((fin_trend.get("历年趋势") or [])[-5:]) + 1 + y_i)
                        ),
                        "events": y.get("事件数"),
                        "amt": y.get("金额"),
                    }
                    for y_i, y in enumerate((fin_trend.get("历年趋势") or [])[-5:])
                ],
                "recent_events": [
                    {
                        "company": str(e.get("company") or "")[:24],
                        "round": e.get("round"),
                        "date": e.get("date"),
                        "amt_wan": e.get("amount_wan"),
                    }
                    for e in fin_events[:4]
                ],
                "top_investors": [
                    {
                        "name": x.get("name"),
                        "type": x.get("type"),
                        "latest_date": x.get("latest_date"),
                        "events": x.get("event_count"),
                    }
                    for x in active_investors[:5]
                ],
            },
        },
        "ch4": {
            "contrast": f"{ch04.get('contrast_type') or ''}/{ch04.get('contrast_range') or ''}/{ch04.get('total_matched') or ''}",
            "rank_facts": ch04["rank_facts"],
            "top_ranking": [
                {
                    "rank": r.get("全国排名"),
                    "name": r.get("full_name"),
                    "score": r.get("产业综合得分"),
                    "grade": r.get("产业等级"),
                }
                for r in contrast_rows[:6]
            ],
            "six_dims": [
                {"dim": x.get("维度"), "score": x.get("评分"), "grade": x.get("等级"), "rank": x.get("全国排名")}
                for x in six_dims
            ],
            "strengths": [x.get("指标") for x in (evaluation.get("优势指标") or [])[:3]],
            "peers": bench_peers[:4],
            "node_contrast_top": [
                {
                    "core": n["core_name"],
                    "sub": n["sub_name"],
                    "local": (n["region_scores"].get(local_rc) or {}).get("score"),
                }
                for n in node_contrast_rows[:8]
            ],
        },
        "ch5_opinions": [
            {
                "company": str(o.get("company") or "")[:24],
                "title": str(o.get("title") or "")[:50],
                "date": o.get("date"),
                "source": str(o.get("source") or "")[:20],
            }
            for o in opinions[:12]
        ],
        "external_evidence": [
            {
                "id": e["id"],
                "bucket": e["bucket"],
                "tag": e["query_tag"],
                "title": e["title"][:60],
                "host": e["hostname"],
                "snippet": e["snippet"][:240],
            }
            for e in ext_evidence[:30]
        ],
    }

    def _encoded_size(obj: Any) -> int:
        return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # Never truncate external_evidence buckets from the tail (which would wipe ch6_reg); shrink snippets first.
    if _encoded_size(editorial_input) > MAX_EDITORIAL_INPUT_BYTES:
        for e in editorial_input["external_evidence"]:
            e["snippet"] = e["snippet"][:160]
        editorial_input["ch3"]["top_companies"] = editorial_input["ch3"]["top_companies"][:6]
        editorial_input["ch3"]["core_segments"] = editorial_input["ch3"]["core_segments"][:8]
    if _encoded_size(editorial_input) > MAX_EDITORIAL_INPUT_BYTES:
        for e in editorial_input["external_evidence"]:
            e["snippet"] = e["snippet"][:100]
        editorial_input["ch3"]["financial_recent"] = editorial_input["ch3"]["financial_recent"][-2:]

    write_json(work_dir / "editorial_input.json", editorial_input)

    # Editorial template aligned to 1209 v9.0 (6-chapter architecture + 9 modification points)
    editorial_template = {
        "ch1_intro_quote": "（150-260字产业定义引用块：学名与英文全称→技术构成→应用对象与场景→产业链位置；纯外部知识，不含本地数）",
        "ch1_intro_paragraphs": [
            "（第1段：国内发展阶段与技术趋势定位，数字须带机构与年份，不含本地数）",
            "（第2段：落一句「产业正从 X 阶段迈向 Y 阶段」）",
        ],
        "ch1_history_global": "（1-2段：全球产业发展历程，按萌芽期/提速期/爆发期写阶段名+时间跨度+标志性事件+格局变化，须基于 external_evidence）",
        "ch1_history_china": "（1-2段：我国产业发展历程，起步时间→政策与资本驱动节点→当前在全球位置，须基于 external_evidence）",
        "ch1_stage_nodes": [
            {"period": "2015-2019", "stage": "萌芽期", "event": "标志性事件短语（基于证据）", "evidence_id": "E1"},
        ],
        "ch1_scale_global_cards": [
            {"value": "示例：3200亿美元", "label": "全球市场规模", "note": "2025年·机构名", "evidence_id": "E2"},
        ],
        "ch1_scale_china_cards": [
            {"value": "示例：3254亿元", "label": "中国市场规模", "note": "2026E·机构名", "evidence_id": "E2"},
        ],
        "ch1_scale_trend": {
            "title": "中国产业市场规模趋势与预测",
            "unit": "亿元",
            "source_label": "机构名",
            "evidence_id": "E2",
            "points": [{"year": "2024", "value": 0, "is_forecast": False}],
        },
        "ch1_global_share": {
            "title": "全球区域市场格局",
            "source_label": "机构名",
            "evidence_id": "E3",
            "segments": [{"name": "亚太", "pct": 0}],
        },
        "ch1_china_pattern": {
            "title": "国内主要细分或头部格局",
            "unit": "%",
            "source_label": "机构名",
            "evidence_id": "E3",
            "items": [{"name": "环节/企业", "value": 0}],
        },
        "ch1_pattern_global_text": "（全球区域分布、集中度与技术路线，1-2段，须挂证据来源）",
        "ch1_pattern_china_text": "（国内竞争格局、国产化率与产业集群分布，1-2段，可加一句平台宽口径营收对照）",
        "ch1_forecast_text": "（2-3家权威机构预测并列写，不取平均，存疑即删）",
        "ch1_lead": "（80-120字本地产业基本盘，放第三章顶部：截至YYYY年M月D日，企业总数、占全国比重、产业评分与等级、全国同层级位次含分母、至少1处亮点；禁用综合评分/行业洞察平台前缀/偏弱/薄弱/短板）",
        "ch1_structure_narrative": "（250-400字，位于第三章（一）产业链结构开篇：首次出现写「行业洞察新华产业链」，只讲价值链三段及各环节企业数与占比、本地1-3个核心环节及分布形态。严禁出现评分、全国排名、分母、位次）",
        "ch1_region_lead": "（位于第三章（二）区域产业分布上方，2-3句：区县级报告开头写明「XX市N个区中」及本区位次、不写占比；省/市级报告写下辖区域集聚格局与占比；地区用三级全称）",
        "ch1_park_lead": "（位于第三章（三）园区分布上方，2-3句：说明园区承载总量、头部园区企业数与占比亮点；无园区数据时留空）",
        "ch2_policy_narrative": "（250-350字政策脉络：国家层面→地方层面→一句总体判断，正向克制，不出现件数统计）",
        "ch2_selected_policies": [
            {
                "policy_id": p.get("policy_id"),
                "group": p.get("group"),
                "title": p.get("title"),
                "date": p.get("date"),
                "issuer": p.get("issuer"),
                "core_summary": "（60-100字核心举措摘要，不再在句末附（来源：××网站），聚焦政策支持重点）",
            }
            for p in (nat_policies + loc_policies)[:10]
        ],
        "ch3_segment_lead": "（位于第四章（一）核心环节表上方，2-3句：点出本地核心环节企业数与占本省/全国比重，以及主要细分节点；正向表述）",
        "ch3_subject_overview": "（位于第四章（二）主体活跃度上方，2-3句：以本地企业总数占全国X%为基准线，突出优势优质主体类型）",
        "ch3_company_lead": "（位于重点企业清单上方，1-2句引导语：点出本地头部企业集聚区域与优质标签特征）",
        "ch3_structure_lead": "（位于企业结构图上方，1-2句引导语：点出注册资本与经营年限的主力分布区间）",
        "ch3_innovation_narrative": "（位于主体活跃度末尾，2-3句：专利、软著、商标总量与创新产出亮点）",
        "ch3_financial_lead": "（位于产业财务分析四图上方，2-3句：总述上市企业营收走势及盈利、营运、偿债三项能力亮点）",
        "ch3_financing_lead": "（位于资金活跃度上方，2-3句：总述年度融资事件数、主导融资方式、近5年创投趋势与代表资方特征）",
        "ch4_score_lead": ch04["rank_facts"]["reference_sentence"] or "（直接引用 ch4.rank_facts.reference_sentence：一句只保留1个位次基准+分差，用「产业评分」，禁用「综合评分」「同业中」「行业最高分实例」）",
        "ch4_score_post_six_dims": "（位于评分对标图下方，严格控制在3句以内：写出最高分维度及全国位次、其余重点维度位次与本地区产业评分的差异；不下负面判断）",
        "ch4_metric_lead": "（位于重点指标对标表上方，2-3句：按9项固定顺序，只对前3项（产业企业数、私募创投企业、高新技术企业）下对比结论，其余不逐项罗列；地区用三级全称）",
        "ch4_node_lead": "（位于重点环节对标表上方，2-3句：先点出本地区领先的2-3个核心环节，再客观陈述1个追赶空间较大的环节数据，不下薄弱类判断）",
        "ch6_industry_news_narrative": "（100-180字：第六章（一）产业资讯热点，最热的2-3条主线→支撑事实→一句克制行业含义；排除单家企业动态）",
        "ch6_industry_news": [
            {"title": "行业级事件标题", "date": "YYYY-MM-DD", "core_summary": "核心内容（不含括号来源，渲染器按 evidence_id 自动补来源与链接）", "source": "媒体/机构名", "evidence_id": "E10"},
        ],
        "ch6_region_news_narrative": "（100-180字：第六章（二）重点区域动向，回答本地与对标/全国重点地区在抢什么，末句克制判断进度差）",
        "ch6_region_news": [
            {"title": "区域动作标题", "date": "YYYY-MM-DD", "tier": "local|peer|national", "core_summary": "省市区三级全称+什么动作+什么时间+动作性质（四要素齐全）", "source": "媒体/官网名", "evidence_id": "E14"},
        ],
        "ch5_company_news_narrative": "（100-180字：第六章（三）重点企业动向，给出近一年本地企业经营扩张方向判断，不写股价与资本运作，正向克制收尾）",
        "ch5_selected_opinions": [
            {
                "company": o.get("company"),
                "title": o.get("title"),
                "date": o.get("date"),
                "source": o.get("source"),
                "core_summary": "（不超过2句：什么企业+什么动作+什么时间+影响，仅正面经营事件）",
            }
            for o in opinions[:12]
        ],
    }
    write_json(work_dir / "editorial.template.json", editorial_template)

    return {
        "editorial_input": "editorial_input.json",
        "brief": "brief.json",
        "missing": "缺项.json",
        "editorial_template": "editorial.template.json",
        "chapters_dir": "分章材料",
        "chart_data_dir": "chart_data",
        "report_data": "报告数据.json",
        "records": "取数记录.json",
    }
