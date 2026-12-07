"""Build compact chapter materials, chart data and editorial template for offline HTML rendering."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from report_data import QUALIFICATION_ORDER, write_json


def _to_float(val: Any) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        try:
            return float(val.strip())
        except ValueError:
            return None
    return None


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


def _pct(part: int | float | None, whole: int | float | None) -> float | None:
    if not isinstance(part, (int, float)) or not isinstance(whole, (int, float)) or whole <= 0:
        return None
    return round(part / whole * 100.0, 2)


def _select_granularity_layer(nodes: list[dict[str, Any]]) -> tuple[int, list[dict[str, Any]], str]:
    """Zip 产业结构解析 第四节: pick analysis granularity layer (path_length 4=L3, 3=L2, 2=L1)."""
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

    # Rule 1 & 2: L3 in 8..30 or >30 -> L3
    if len(l3) >= 8:
        chosen = sorted(l3, key=lambda x: x.get("企业数量") or 0, reverse=True)
        if len(chosen) > 30:
            return 4, chosen[:20], f"L3（共 {len(l3)} 个环节，按本地企业数取前 20）"
        return 4, chosen, f"L3（共 {len(l3)} 个环节）"

    # Rule 3 & 4: L3 < 8 -> try L2 unless L2 names mostly end with 层
    if l2 and not mostly_layer_names(l2) and len(l2) >= 5:
        chosen = sorted(l2, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 3, chosen[:20], f"L2（L3 仅 {len(l3)} 个，上浮至 L2，共 {len(l2)} 个）"

    if l3:
        chosen = sorted(l3, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 4, chosen, f"L3（上层多为分段名，保留 L3 共 {len(l3)} 个）"

    if l2:
        chosen = sorted(l2, key=lambda x: x.get("企业数量") or 0, reverse=True)
        return 3, chosen, f"L2（共 {len(l2)} 个）"

    chosen = sorted(l1, key=lambda x: x.get("企业数量") or 0, reverse=True)
    return 2, chosen, f"L1（共 {len(l1)} 个）"


def build_materials(work_dir: Path, bundle: dict[str, Any], checks: dict[str, Any]) -> dict[str, Any]:
    """Write 分章材料/, chart_data/, 缺项.json, brief.json, editorial.template.json."""
    scope = bundle["scope"]
    local_p = bundle.get("portrait_local") or {}
    nat_p = bundle.get("portrait_national") or {}
    evaluation = bundle.get("evaluation") or {}
    detail = bundle.get("detail") or {}
    tree_local = bundle.get("tree_local") or {}
    tree_nat = bundle.get("tree_national") or {}

    local_total = local_p.get("company_total")
    nat_total = nat_p.get("company_total")
    nat_share = _pct(local_total, nat_total)

    dims = evaluation.get("评分维度明细") or []
    comp_dim = next((d for d in dims if d.get("维度") == "综合"), {})
    six_dims = [d for d in dims if d.get("维度") != "综合"]

    # Map national tree node counts by industry code
    nat_node_counts: dict[str, int | None] = {}
    for n in tree_nat.get("nodes") or []:
        code = n.get("产业编码")
        if code:
            nat_node_counts[str(code)] = n.get("企业数量")

    # Granularity layer rows for Ch2(1)
    local_nodes = tree_local.get("nodes") or []
    layer_plen, layer_nodes, layer_note = _select_granularity_layer(local_nodes)
    segment_rows = []
    for n in layer_nodes:
        code = str(n.get("产业编码") or "")
        lcnt = n.get("企业数量")
        ncnt = nat_node_counts.get(code)
        segment_rows.append(
            {
                "code": code,
                "name": n.get("节点名称"),
                "path": n.get("path"),
                "local_count": lcnt,
                "national_count": ncnt,
                "share_pct": _pct(lcnt, ncnt),
                "score": n.get("综合评分"),
                "national_rank": n.get("全国排名"),
            }
        )

    # 11 quality entities comparison table
    nat_qual_map = {q["name"]: q.get("count") for q in (nat_p.get("quality_entities") or [])}
    qual_table = []
    for q in local_p.get("quality_entities") or [{"name": n, "count": None} for n in QUALIFICATION_ORDER]:
        lcnt = q.get("count")
        ncnt = nat_qual_map.get(q["name"])
        qual_table.append(
            {
                "name": q["name"],
                "local": lcnt,
                "national": ncnt,
                "share_pct": _pct(lcnt, ncnt),
            }
        )

    # L1 segments
    l1_nodes = [n for n in local_nodes if n.get("path_length") == 2]
    l1_summary = [
        {
            "code": n.get("产业编码"),
            "name": n.get("节点名称"),
            "local_count": n.get("企业数量"),
            "national_count": nat_node_counts.get(str(n.get("产业编码") or "")),
            "score": n.get("综合评分"),
            "rank": n.get("全国排名"),
            "segment_order": n.get("链段序号"),
        }
        for n in l1_nodes
    ]

    # Benchmark table
    bench_peers = bundle.get("benchmark_peers") or []
    region_contrast = bundle.get("region_contrast") or {}
    contrast_rows = region_contrast.get("对比结果") or []

    # Financial trend
    fin_listed = bundle.get("listed_financial") or {}
    fin_overview = bundle.get("financing_overview") or {}
    fin_trend = bundle.get("financing_trend") or {}
    investors = bundle.get("investors") or {}

    # Policies & companies & opinions
    policies = bundle.get("policies") or []
    companies = bundle.get("companies") or []
    opinions = bundle.get("opinions") or []
    innov_local = bundle.get("innovation_local") or {}
    innov_nat = bundle.get("innovation_national") or {}

    chapters_dir = work_dir / "分章材料"
    chart_dir = work_dir / "chart_data"

    ch01 = {
        "basic_coords": {
            "region_name": scope["region_name"],
            "industry_name": scope["industry_name"],
            "as_of": scope["as_of"],
            "local_total": local_total,
            "national_total": nat_total,
            "national_share_pct": nat_share,
            "score": comp_dim.get("评分"),
            "grade": comp_dim.get("等级"),
            "national_rank": comp_dim.get("全国排名"),
            "national_denom": comp_dim.get("全国同业数"),
            "eval_year": evaluation.get("年份"),
            "drilldown_level": scope.get("drilldown_level"),
        },
        "definition_brief": detail.get("产业简介") or "",
        "l1_segments": l1_summary,
        "region_distribution": local_p.get("region_distribution") or [],
        "park_distribution": local_p.get("park_distribution") or [],
        "park_total": local_p.get("park_total"),
        "park_covered_companies": local_p.get("park_covered_companies"),
        "scale_stock_trend": local_p.get("scale_stock_trend") or [],
        "scale_increment_trend": local_p.get("scale_increment_trend") or [],
    }
    ch02 = {
        "granularity_note": layer_note,
        "granularity_path_length": layer_plen,
        "segments": segment_rows,
        "quality_entities": qual_table,
        "companies": companies[:20],
        "companies_sort_note": bundle.get("companies_sort_note") or "按综合评分降序",
        "nature_distribution": local_p.get("nature_distribution") or [],
        "capital_distribution": local_p.get("capital_distribution") or [],
        "age_distribution": local_p.get("age_distribution") or [],
        "innovation_local": innov_local,
        "innovation_national": innov_nat,
        "listed_financial_trend": _normalize_listed_financial(fin_listed.get("上市企业财务趋势")),
        "listed_financial_note": fin_listed.get("口径说明"),
        "financing_overview": fin_overview,
        "financing_trend": fin_trend,
        "investors": investors,
    }
    ch03 = {
        "contrast_type": region_contrast.get("对比层级"),
        "contrast_range": region_contrast.get("对比范围"),
        "total_matched": region_contrast.get("匹配总数"),
        "ranking_rows": contrast_rows,
        "local_evaluation": {
            "composite": comp_dim,
            "six_dims": six_dims,
            "strengths": evaluation.get("优势指标") or [],
            "weaknesses": evaluation.get("短板指标") or [],
        },
        "benchmark_peers": bench_peers,
        "node_contrast": bundle.get("node_contrast") or {},
    }
    ch04 = {
        "national_policies": [p for p in policies if p.get("group") == "national"],
        "local_policies": [p for p in policies if p.get("group") == "local"],
    }
    ch05 = {
        "company_opinions": opinions[:12],
    }
    appendix = {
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
    write_json(chapters_dir / "appendix.json", appendix)

    # Chart data (directly consumed by render_region.py)
    write_json(chart_dir / "chain_tree.json", tree_local.get("tree") or {})
    write_json(chart_dir / "region_dist.json", ch01["region_distribution"])
    write_json(chart_dir / "park_dist.json", ch01["park_distribution"])
    write_json(chart_dir / "stock_trend.json", ch01["scale_stock_trend"])
    write_json(chart_dir / "segments.json", segment_rows)
    write_json(chart_dir / "quality_entities.json", qual_table)
    write_json(chart_dir / "structure.json", {
        "nature": ch02["nature_distribution"],
        "capital": ch02["capital_distribution"],
        "age": ch02["age_distribution"],
    })
    write_json(chart_dir / "listed_financial.json", ch02["listed_financial_trend"])
    write_json(chart_dir / "financing.json", {
        "overview": fin_overview,
        "trend": fin_trend,
        "investors": investors,
    })
    write_json(chart_dir / "benchmark.json", {
        "contrast_type": ch03["contrast_type"],
        "contrast_range": ch03["contrast_range"],
        "total_matched": ch03["total_matched"],
        "ranking_rows": contrast_rows,
        "peers": bench_peers,
        "local_eval": ch03["local_evaluation"],
    })

    write_json(work_dir / "缺项.json", checks)

    # Compact brief for LLM to read in one shot without touching large raw files
    brief = {
        "scope": scope,
        "coords": ch01["basic_coords"],
        "l1_names": [s["name"] for s in l1_summary],
        "granularity": layer_note,
        "top_segments": segment_rows[:5],
        "top_districts": (ch01["region_distribution"] or [])[:5],
        "top_parks": (ch01["park_distribution"] or [])[:5],
        "benchmark_peers": [p.get("region_name") for p in bench_peers],
        "policy_counts": {
            "national": len(ch04["national_policies"]),
            "local": len(ch04["local_policies"]),
        },
        "company_count_in_list": len(companies),
        "opinion_count": len(opinions),
        "deleted_sections": checks["deleted_sections"],
        "anomalies": checks["anomalies"],
    }
    write_json(work_dir / "brief.json", brief)

    # Editorial template: LLM fills narrative/judgment slots only; renderer merges with numbers & SVGs
    editorial_template = {
        "ch1_lead": "（80-120字产业基本盘：企业总数、占全国比重、综合评分与等级、全国位次含分母、一句结构特征）",
        "ch1_definition_comment": "（基于平台简介与L1分层说明定义及本地集中段，不编造外部知识）",
        "ch1_structure_narrative": "（250-400字产业链结构描述段：定性一句+价值链逻辑并点明对应平台哪一段+结构判断）",
        "ch1_region_judgment": "（区域产业分布图后判断：前几位占比、集中度、各区与环节对应）",
        "ch1_park_judgment": "（园区分布后判断：头部园区集聚度与承载特征；无园区数据时留空）",
        "ch2_segment_judgment": "（环节活跃度表后判断：规模最大三环节、全国份额最高环节、规模大份额低的配套环节）",
        "ch2_quality_judgment": "（11类主体表后判断：哪些类别占全国比重高于企业总数占比、哪些低于）",
        "ch2_company_judgment": "（重点企业清单后判断：头部企业集中在哪些区/环节、断层特征）",
        "ch2_structure_judgment": "（企业结构图后判断：主体规模与经营年限特征）",
        "ch2_innovation_narrative": "（创新产出正文段：专利、软著、商标总量与主导创新形态）",
        "ch2_financial_judgment": "（上市企业财务四图综合判断：营收与利润方向、周转率、负债率变化）",
        "ch2_financing_judgment": "（资金活跃度判断：主导融资方式、趋势变化、机构特征与披露制口径说明）",
        "ch3_score_judgment": "（综合评分与等级判断：位次含分母、分数等级、与首位及上一位差距）",
        "ch3_dim_judgment": "（六维对标判断：长板维度、洼地维度、各差多少分）",
        "ch3_metric_judgment": "（重点指标对标判断：量与质的错位特征）",
        "ch3_node_judgment": "（重点环节对标判断：进入全国前列的环节与薄弱环节）",
        "ch4_policy_narrative": "（250-350字政策脉络：国家层面→地方层面→总体方向判断，不出现件数统计）",
        "ch4_selected_policies": [
            {
                "policy_id": p.get("policy_id"),
                "group": p.get("group"),
                "title": p.get("title"),
                "date": p.get("date"),
                "issuer": p.get("issuer"),
                "url": p.get("url"),
                "core_summary": "（60-110字：YYYY年M月，发文机关印发《全称》，一条核心动作。（来源））",
            }
            for p in policies[:12]
        ],
        "ch5_company_news_narrative": "（100-200字重点企业动向叙述，克制收尾）",
        "ch5_selected_opinions": [
            {
                "company": o.get("company"),
                "title": o.get("title"),
                "date": o.get("date"),
                "source": o.get("source"),
                "url": o.get("url"),
                "core_summary": "（一句客观事实摘要，格末括号注来源）",
            }
            for o in opinions[:12]
        ],
        "appendix_glossary": [
            {"term": "新华特色产业链（SELECTED）", "desc": "中国经济信息社行业洞察系统构建的产业链分类体系。"}
        ],
    }
    write_json(work_dir / "editorial.template.json", editorial_template)

    return {
        "brief": "brief.json",
        "missing": "缺项.json",
        "editorial_template": "editorial.template.json",
        "chapters_dir": "分章材料",
        "chart_data_dir": "chart_data",
        "report_data": "报告数据.json",
        "records": "取数记录.json",
    }
