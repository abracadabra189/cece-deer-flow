"""Programmatic self-checks replacing manual customer-portal verification."""

from __future__ import annotations

from typing import Any


def run_checks(bundle: dict[str, Any]) -> dict[str, Any]:
    """Run all invariants over collected report data and return anomalies + missing sections."""
    scope = bundle.get("scope") or {}
    anomalies: list[dict[str, Any]] = []
    external = bundle.get("external_search") or {}
    has_ch1_ext = bool(external.get("ch1_pages"))
    has_ch6_ind_ext = bool(external.get("ch6_industry_pages"))
    has_ch6_reg_ext = bool(external.get("ch6_region_pages"))

    missing_modules: list[dict[str, Any]] = [
        {"module": "人才活跃度", "section": "ch2_talent", "reason": "平台暂无人才活跃度数据源"},
    ]
    deleted_sections: list[str] = ["ch2_talent"]
    if not has_ch1_ext:
        deleted_sections.extend(["ch1_overview", "ch1_history", "ch1_scale"])
        missing_modules.append({"module": "产业总览", "section": "ch1_overview", "reason": "未启用或未检索到外部权威产业资料"})
    if not has_ch6_ind_ext:
        deleted_sections.append("ch5_industry_news")
        missing_modules.append({"module": "产业资讯热点", "section": "ch5_industry_news", "reason": "未检索到近一年行业级外部热点资讯"})
    if not has_ch6_reg_ext:
        deleted_sections.append("ch5_region_news")
        missing_modules.append({"module": "重点区域动向", "section": "ch5_region_news", "reason": "未检索到近一年重点区域外部动向"})

    local_portrait = bundle.get("portrait_local") or {}
    national_portrait = bundle.get("portrait_national") or {}
    local_total = local_portrait.get("company_total")
    national_total = national_portrait.get("company_total")
    drilldown = bool(scope.get("drilldown_level"))

    # 1. Company total > 0 and local <= national (unless parallel drilldown)
    if not drilldown:
        if not isinstance(local_total, int) or local_total <= 0:
            anomalies.append(
                {
                    "code": "local_company_total_empty",
                    "severity": "error",
                    "message": f"主口径本地企业总数无效：{local_total}",
                }
            )
        if (
            isinstance(local_total, int)
            and isinstance(national_total, int)
            and national_total > 0
            and local_total > national_total
        ):
            anomalies.append(
                {
                    "code": "local_exceeds_national",
                    "severity": "error",
                    "message": f"本地企业数 ({local_total}) 大于全国 ({national_total})",
                }
            )

    # 2. L1 sum >= tree root count (multi-tagging allows >=, disallows < unless missing counts)
    tree_local = bundle.get("tree_local") or {}
    nodes = tree_local.get("nodes") or []
    root_node = next((n for n in nodes if n.get("path_length") == 1), None)
    l1_nodes = [n for n in nodes if n.get("path_length") == 2]
    if root_node and l1_nodes:
        root_cnt = root_node.get("企业数量")
        l1_counts = [n.get("企业数量") for n in l1_nodes if isinstance(n.get("企业数量"), (int, float))]
        if isinstance(root_cnt, (int, float)) and root_cnt > 0 and len(l1_counts) == len(l1_nodes):
            if sum(l1_counts) < root_cnt:
                anomalies.append(
                    {
                        "code": "l1_sum_less_than_root",
                        "severity": "warning",
                        "message": f"L1 各段企业数之和 ({int(sum(l1_counts))}) 小于根节点 ({int(root_cnt)})，可能存在未展开分支",
                    }
                )

    # 3. 11 quality entities each <= local_total
    if isinstance(local_total, int) and local_total > 0:
        for item in local_portrait.get("quality_entities") or []:
            cnt = item.get("count")
            if isinstance(cnt, int) and cnt > local_total:
                anomalies.append(
                    {
                        "code": "quality_exceeds_total",
                        "severity": "warning",
                        "message": f"优质主体「{item.get('name')}」({cnt}) 大于企业总数 ({local_total})",
                    }
                )

    # 4. Scores within 0-100 and rank denominator valid
    evaluation = bundle.get("evaluation") or {}
    for dim in evaluation.get("评分维度明细") or []:
        score = dim.get("评分")
        if isinstance(score, (int, float)) and not (0 <= score <= 100):
            anomalies.append(
                {
                    "code": "score_out_of_range",
                    "severity": "error",
                    "message": f"维度「{dim.get('维度')}」评分越界：{score}",
                }
            )
        rank = dim.get("全国排名")
        denom = dim.get("全国同业数")
        if isinstance(rank, int) and isinstance(denom, int) and (rank < 1 or denom < rank):
            anomalies.append(
                {
                    "code": "rank_invalid",
                    "severity": "warning",
                    "message": f"维度「{dim.get('维度')}」全国排名 {rank}/{denom} 异常",
                }
            )

    # 5. Check optional sections for automatic whole-section deletion
    if len(nodes) <= 1:
        deleted_sections.append("ch2_segments")
        missing_modules.append(
            {
                "module": "产业环节活跃度",
                "section": "ch2_segments",
                "reason": "所选节点为平台末级，无下级环节",
            }
        )

    city_portrait = bundle.get("portrait_city") or {}
    has_region_dist = bool(local_portrait.get("region_distribution") or []) or (
        scope.get("region_level") in ("区县", "区县级") and bool(city_portrait.get("region_distribution") or [])
    )
    if not has_region_dist:
        deleted_sections.append("ch1_region_dist")
        missing_modules.append({"module": "区域产业分布", "section": "ch1_region_dist", "reason": "平台未返回区域分布"})

    if not (local_portrait.get("park_distribution") or []):
        deleted_sections.append("ch1_park_dist")
        missing_modules.append({"module": "园区分布", "section": "ch1_park_dist", "reason": "平台未返回园区分布数据"})

    fin_listed = bundle.get("listed_financial") or {}
    if not (fin_listed.get("上市企业财务趋势") or []):
        deleted_sections.append("ch2_financial")
        missing_modules.append({"module": "产业财务分析", "section": "ch2_financial", "reason": "平台未返回上市企业财务趋势"})

    fin_ov = bundle.get("financing_overview") or {}
    fin_tr = bundle.get("financing_trend") or {}
    fin_ev = bundle.get("financing_events") or []
    act_inv = bundle.get("active_investors") or []
    if not fin_ov.get("事件数") and not (fin_tr.get("历年趋势") or []) and not fin_ev and not act_inv:
        deleted_sections.append("ch2_financing")
        missing_modules.append({"module": "资金活跃度", "section": "ch2_financing", "reason": "平台未返回有效融资数据"})

    if not (bundle.get("region_contrast") or {}).get("对比结果"):
        deleted_sections.append("ch3_benchmark")
        missing_modules.append({"module": "区域对标分析", "section": "ch3_benchmark", "reason": "平台未返回同层级区域对比榜"})

    if not (bundle.get("policies") or []):
        deleted_sections.append("ch4_policy")
        missing_modules.append({"module": "产业政策", "section": "ch4_policy", "reason": "近两年未检索到符合条件的产业政策"})

    if not (bundle.get("opinions") or []):
        deleted_sections.append("ch5_company_news")
        missing_modules.append({"module": "重点企业动向", "section": "ch5_company_news", "reason": "近一年未检索到重点企业重要舆情"})

    # 6. Cross-interface count disclosure (informational, not error)
    cross_counts = {
        "portrait": local_total,
        "detail": (bundle.get("detail") or {}).get("企业数量"),
        "tree_root": root_node.get("企业数量") if root_node else None,
        "find_companies": (bundle.get("companies_meta") or {}).get("total"),
    }

    return {
        "passed": not any(a["severity"] == "error" for a in anomalies),
        "anomalies": anomalies,
        "missing_modules": missing_modules,
        "deleted_sections": sorted(set(deleted_sections)),
        "cross_interface_counts": cross_counts,
        "drilldown_parallel_mode": drilldown,
    }
