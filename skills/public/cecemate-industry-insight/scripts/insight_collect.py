"""采集阶段：复用监测技能九阶段采集，并补充政策正文明细与补充分析用的可选数据。

流程：
1. 口径解析（`region_collection.inspect_scope`）：地区与产业均唯一命中才继续；
   歧义或未命中时返回候选，由上层向用户澄清，不自行假设。
2. 全量采集（`region_collection.run_collection(..., dispatcher=LocalDispatcher)`）：
   本地/本省/全国画像、链树、节点对比、区域对比、对标地区、融资、政策、企业、舆情、
   自检与分章材料全部由监测技能产出，本技能不改其代码。
3. 政策明细补充：对入选政策调用 `get_industry_policy_detail`，供编辑阶段生成核心内容。
4. 可选补充（`enrich_optional_data`）：专利名称样本、专利类型年度趋势、研报观点、
   龙头企业工商/标签/评分/知产/资质、区县—产业链节点矩阵。

第 3、4 步的缺失只登记问题，不影响其余章节；对应分析整段省略，绝不推测填充。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from insight_paths import require_monitor
from insight_peers import (
    PEER_MIN,
    candidate_rows,
    is_same_scale,
    select_same_scale_peers,
)

CHAPTER_FILES = ("ch01.json", "ch02.json", "ch03.json", "ch04.json", "ch05.json")
MISSING_FILE = "缺项.json"
POLICY_DETAILS_FILE = "policy_details.json"
OPTIONAL_FILE = "optional_data.json"
RECEIPT_FILE = "collection_receipt.json"
DISPATCH_LOG_FILE = "dispatch_log.json"

# 可选补充的取数规模：专利名称样本每年 100 件（上游上限），龙头企业 5 家，
# 区县—节点矩阵取企业数前 5 的下辖区县。
PATENT_SAMPLE_PAGE_SIZE = 100
PATENT_SAMPLE_YEAR_STEP = 2
PATENT_SAMPLE_YEARS = 3
TOP_COMPANY_LIMIT = 5
NODE_REGION_DISTRICT_LIMIT = 5
RESEARCH_REPORT_LIMIT = 5
PATENT_TREND_START_YEAR = 2016
# 取数记录必须落在监测技能的模块表内（report_data.MODULES），否则重跑时
# `rebuild` 会因未知模块失败；这里按语义映射到既有模块。
MODULE_BASIC = "basic"
MODULE_CHAIN = "chain"
MODULE_COMPANIES = "companies"
MODULE_EXTERNAL = "external"


def _monitor():
    modules = require_monitor()
    return modules


def read_json(path: Path) -> Any:
    return _monitor()["report_data"].read_json(path)


def write_json(path: Path, value: Any) -> None:
    _monitor()["report_data"].write_json(path, value)


def resolve_scope(dispatcher: Any, params: Mapping[str, Any]) -> dict[str, Any]:
    """口径解析：已给编码时直接通过，否则走四层漏斗并返回候选。"""
    region = str(params.get("region") or "").strip()
    industry = str(params.get("industry") or "").strip()
    region_code = str(params.get("region_code") or "").strip()
    industry_code = str(params.get("industry_code") or "").strip()
    if region_code and industry_code:
        return {
            "status": "resolved",
            "region": {"query": region, "status": "provided", "selected": {"code": region_code}},
            "industry": {
                "query": industry,
                "status": "provided",
                "selected": {"code": industry_code, "type": params.get("industry_type") or "SELECTED"},
            },
            "submit_args": {
                "region": region,
                "region_code": region_code,
                "industry": industry,
                "industry_code": industry_code,
                "industry_type": params.get("industry_type") or "SELECTED",
            },
        }
    collection = _monitor()["region_collection"]
    try:
        inspected = collection.inspect_scope(dispatcher, region, industry)
    except Exception as exc:  # noqa: BLE001 - 口径解析失败按失败处理，不猜口径
        return {"status": "failed", "error": f"口径解析失败：{exc}", "region": {}, "industry": {}}
    return inspected


def _extract_policy_detail(payload: Any) -> dict[str, Any]:
    """从政策详情响应里取出摘要、正文摘录与涉及产业。"""
    data = payload.get("数据") if isinstance(payload, Mapping) else None
    body = data if isinstance(data, Mapping) else (payload if isinstance(payload, Mapping) else {})

    def pick(*names: str) -> str:
        for name in names:
            value = body.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    return {
        "title": pick("政策标题", "标题"),
        "abstract": pick("摘要", "政策摘要", "内容摘要"),
        "body_excerpt": pick("正文", "全文", "政策正文")[:600],
        "industries": body.get("涉及产业") or body.get("产业信息"),
        "level": pick("政策级别", "等级"),
        "type": pick("政策类型"),
    }


def enrich_policy_details(
    work_dir: Path,
    scope: Mapping[str, Any],
    dispatcher: Any,
    policies: list[Mapping[str, Any]],
    *,
    check_cancel: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """为入选政策拉取详情，写入 `policy_details.json`；失败只登记问题。"""
    modules = _monitor()
    collection = modules["region_collection"]
    runner = collection.QueryRunner(work_dir, dict(scope), dispatcher, check_cancel or (lambda: None))
    details: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for policy in policies:
        policy_id = policy.get("policy_id")
        if policy_id in (None, ""):
            continue
        key = str(policy_id)
        response, error = runner.call(
            "get_industry_policy_detail", {"policy_id": key}, module="policy"
        )
        if error or not isinstance(response, Mapping):
            issues.append({"policy_id": key, "reason": error or "政策详情响应结构不可用"})
            continue
        details[key] = _extract_policy_detail(response)
    runner.finalize()
    payload = {"details": details, "issues": issues}
    write_json(work_dir / POLICY_DETAILS_FILE, payload)
    return payload


def load_policy_details(work_dir: Path) -> dict[str, Any]:
    path = work_dir / POLICY_DETAILS_FILE
    if not path.is_file():
        return {"details": {}, "issues": []}
    try:
        loaded = read_json(path)
    except (OSError, ValueError):  # pragma: no cover - 文件损坏时按缺失处理
        return {"details": {}, "issues": [{"policy_id": None, "reason": "政策明细文件不可读"}]}
    return {
        "details": dict(loaded.get("details") or {}),
        "issues": list(loaded.get("issues") or []),
    }


# --------------------------------------------------------------------- 可选补充
def _data_of(payload: Any) -> dict[str, Any]:
    """统一取 `数据` 层；上游直接返回顶层时按原样使用。"""
    if not isinstance(payload, Mapping):
        return {}
    data = payload.get("数据")
    return data if isinstance(data, Mapping) else payload


def _pick_text(row: Mapping[str, Any], *names: str) -> str:
    for name in names:
        value = row.get(name)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _patent_sample_years(as_of: str) -> list[str]:
    """专利名称样本年份：截至年往前每 2 年取一年，覆盖 3—5 年技术趋势窗口。"""
    try:
        year = int(str(as_of)[:4])
    except (TypeError, ValueError):
        return []
    return [str(year - index * PATENT_SAMPLE_YEAR_STEP) for index in range(PATENT_SAMPLE_YEARS)]


def _collect_patent_samples(
    runner: Any, scope: Mapping[str, Any], issues: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """按年取专利名称样本，供确定性关键词趋势分析使用。"""
    from insight_paths import load_normalize_mcp

    normalizer = load_normalize_mcp()
    industry = str(scope.get("industry_name") or "")
    rows: list[dict[str, Any]] = []
    for year in _patent_sample_years(str(scope.get("as_of") or "")):
        response, error = runner.call(
            "get_industry_patent_list",
            {
                "industry_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": scope.get("region_code"),
                "application_year": year,
                "page": 1,
                "page_size": PATENT_SAMPLE_PAGE_SIZE,
            },
            module=MODULE_BASIC,
        )
        if error or not isinstance(response, Mapping):
            issues.append({"module": "专利名称样本", "year": year, "reason": error or "响应结构不可用"})
            continue
        data = _data_of(response)
        patents = data.get("专利列表")
        if not isinstance(patents, list) or not patents:
            issues.append({"module": "专利名称样本", "year": year, "reason": "该年度未返回专利样本"})
            continue
        titles = [_pick_text(row, "专利名称", "名称") for row in patents if isinstance(row, Mapping)]
        titles = [title for title in titles if title]
        keywords = normalizer.extract_terms(titles, extra_terms=(industry,), top_n=8)
        rows.append(
            {
                "年份": year,
                "样本量": len(titles),
                "返回条数": len(patents),
                "该年专利总数": _patent_total(data, response),
                "关键词": [dict(item) for item in keywords if isinstance(item, Mapping)],
            }
        )
    return rows


def _patent_total(data: Mapping[str, Any], response: Mapping[str, Any]) -> Any:
    """该年专利总数：优先取分页总条数，其次总数，最后从平台摘要里解析。"""
    paging = data.get("分页")
    if isinstance(paging, Mapping) and paging.get("总条数") not in (None, ""):
        return paging.get("总条数")
    if data.get("总数") not in (None, ""):
        return data.get("总数")
    match = re.search(r"共\s*([\d,]+)\s*条", str(response.get("摘要") or ""))
    if match:
        return int(match.group(1).replace(",", ""))
    return None


def _collect_patent_yearly(
    runner: Any, scope: Mapping[str, Any], issues: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """把专利类型趋势按年聚合，供专利总量与分类型复合增长率计算使用。"""
    response, error = runner.call(
        "get_industry_patent_type_trend",
        {
            "industry_code": scope.get("industry_code"),
            "industry_type": scope.get("industry_type") or "SELECTED",
            "region_code": scope.get("region_code"),
        },
        module=MODULE_BASIC,
    )
    if error or not isinstance(response, Mapping):
        issues.append({"module": "专利类型趋势", "reason": error or "响应结构不可用"})
        return []
    data = _data_of(response)
    trend = data.get("类型趋势")
    if not isinstance(trend, list) or not trend:
        issues.append({"module": "专利类型趋势", "reason": "未返回年度类型趋势"})
        return []
    buckets: dict[str, dict[str, float]] = {}
    for row in trend:
        if not isinstance(row, Mapping):
            continue
        year = str(row.get("年份") or "").strip()
        if not year.isdigit():
            continue
        bucket = buckets.setdefault(year, {})
        for item in row.get("类型分布") or []:
            if not isinstance(item, Mapping):
                continue
            label = str(item.get("类型") or "").strip()
            try:
                count = float(item.get("数量") or 0)
            except (TypeError, ValueError):
                continue
            if label:
                bucket[label] = bucket.get(label, 0.0) + count
    rows: list[dict[str, Any]] = []
    for year in sorted(buckets):
        entry: dict[str, Any] = {"年份": year}
        total = 0.0
        for label, count in sorted(buckets[year].items()):
            entry[label] = int(count)
            total += count
        entry["合计"] = int(total)
        rows.append(entry)
    if not rows:
        issues.append({"module": "专利类型趋势", "reason": "年度类型趋势无可用年份"})
    elif len(rows) < 2:
        # 实测该接口只返回最早一段日期的时间点，无法构成年度序列；如实登记并回退。
        issues.append(
            {
                "module": "专利类型趋势",
                "reason": f"接口仅返回 {rows[0]['年份']} 年时间点，无法构成年度序列，已改用专利状态趋势",
            }
        )
        return []
    return rows


def _collect_patent_full_range(
    runner: Any, scope: Mapping[str, Any], issues: list[dict[str, Any]]
) -> dict[str, Any]:
    """按全窗口重取创新能力口径，得到累计专利类型构成（监测默认只取近三年）。"""
    as_of = str(scope.get("as_of") or "")
    response, error = runner.call(
        "get_industry_innovation",
        {
            "industry_code": scope.get("industry_code"),
            "industry_type": scope.get("industry_type") or "SELECTED",
            "region_code": scope.get("region_code"),
            "date_range": {"startDate": f"{PATENT_TREND_START_YEAR}-01-01", "endDate": as_of},
        },
        module=MODULE_BASIC,
    )
    if error or not isinstance(response, Mapping):
        issues.append({"module": "专利全窗口口径", "reason": error or "响应结构不可用"})
        return {}
    data = _data_of(response)
    if not data.get("专利类型分布"):
        issues.append({"module": "专利全窗口口径", "reason": "未返回专利类型分布"})
        return {}
    return {
        "统计区间": str(data.get("统计区间") or ""),
        "指标": [dict(row) for row in (data.get("指标") or []) if isinstance(row, Mapping)],
        "专利类型分布": [dict(row) for row in (data.get("专利类型分布") or []) if isinstance(row, Mapping)],
        "专利价值分布": [dict(row) for row in (data.get("专利价值分布") or []) if isinstance(row, Mapping)],
        "专利状态趋势": [dict(row) for row in (data.get("专利状态趋势") or []) if isinstance(row, Mapping)],
    }


def _collect_industry_detail(
    runner: Any, scope: Mapping[str, Any], issues: list[dict[str, Any]]
) -> dict[str, Any]:
    """产业详情：补充产业链路径与产业体系，供产业范畴与统计口径说明使用。"""
    response, error = runner.call(
        "get_industry_detail",
        {
            "industry_code": scope.get("industry_code"),
            "industry_type": scope.get("industry_type") or "SELECTED",
            "region_code": scope.get("region_code"),
        },
        module=MODULE_BASIC,
    )
    if error or not isinstance(response, Mapping):
        issues.append({"module": "产业范畴口径", "reason": error or "响应结构不可用"})
        return {}
    data = _data_of(response)
    detail = {
        key: data.get(key)
        for key in ("产业编码", "产业名称", "产业体系", "产业链路径", "企业数量", "产业简介")
        if data.get(key) not in (None, "")
    }
    if not detail:
        issues.append({"module": "产业范畴口径", "reason": "未返回产业链路径与产业体系"})
    return detail


def _normalize_report(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "标题": _pick_text(row, "标题", "研报标题"),
        "机构": _pick_text(row, "发布机构", "研究机构"),
        "发布时间": _pick_text(row, "发布时间", "发布日期"),
        "评级": _pick_text(row, "评级"),
        "页数": row.get("页数"),
        "类型": _pick_text(row, "报告类型", "类型"),
        "摘要": _pick_text(row, "摘要")[:400],
    }


def _collect_research_reports(
    runner: Any, scope: Mapping[str, Any], issues: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """研报观点：research 服务优先，失败回退到 industry 研报列表。"""
    response, error = runner.call(
        "search_reports",
        {
            "industry_code": scope.get("industry_code"),
            "industry_type": scope.get("industry_type") or "SELECTED",
            "page": 1,
            "page_size": RESEARCH_REPORT_LIMIT,
        },
        module=MODULE_EXTERNAL,
    )
    if error or not isinstance(response, Mapping):
        issues.append({"module": "研报观点", "reason": error or "响应结构不可用"})
        return []
    data = _data_of(response)
    rows = data.get("报告列表")
    if not isinstance(rows, list):
        rows = data.get("研报列表")
    if not isinstance(rows, list) or not rows:
        issues.append({"module": "研报观点", "reason": "未返回研报列表"})
        return []
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        entry = _normalize_report(row)
        title = entry["标题"]
        if not title or title in seen:
            continue
        seen.add(title)
        normalized.append(entry)
        if len(normalized) >= RESEARCH_REPORT_LIMIT:
            break
    return normalized


def _enterprise_call(
    runner: Any,
    alias: str,
    company: Mapping[str, Any],
    issues: list[dict[str, Any]],
    **extra: Any,
) -> dict[str, Any]:
    arguments: dict[str, Any] = {"company_name": str(company.get("name") or "")}
    credit_code = str(company.get("credit_code") or "").strip()
    if credit_code:
        arguments["credit_code"] = credit_code
    arguments.update(extra)
    response, error = runner.call(alias, arguments, module=MODULE_COMPANIES)
    if error or not isinstance(response, Mapping):
        issues.append(
            {
                "module": "龙头企业明细",
                "company": arguments["company_name"],
                "tool": alias,
                "reason": error or "响应结构不可用",
            }
        )
        return {}
    return dict(_data_of(response))


def _collect_top_companies(
    runner: Any, companies: Sequence[Mapping[str, Any]], issues: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """龙头企业深化：工商、标签、评分、上市进程、知产、资质六类明细，逐项降级。"""
    rows: list[dict[str, Any]] = []
    for company in list(companies)[:TOP_COMPANY_LIMIT]:
        if not isinstance(company, Mapping) or not str(company.get("name") or "").strip():
            continue
        basic = _enterprise_call(runner, "get_enterprise_basic", company, issues)
        tags = _enterprise_call(runner, "get_enterprise_tags", company, issues)
        score = _enterprise_call(runner, "get_enterprise_score", company, issues)
        listing = _enterprise_call(runner, "get_enterprise_listing_process", company, issues)
        intellectual = _enterprise_call(
            runner, "get_enterprise_intellectual_property", company, issues, top_n=1
        )
        qualification = _enterprise_call(runner, "get_enterprise_qualification_honor", company, issues)
        rows.append(
            {
                "name": str(company.get("name") or ""),
                "credit_code": str(company.get("credit_code") or ""),
                "basic": {
                    key: basic.get(key)
                    for key in (
                        "所属区县",
                        "所属省",
                        "所属市",
                        "企业类型",
                        "企业规模",
                        "经营状态",
                        "注册资本",
                        "成立日期",
                        "行业代码中文",
                        "行业代码",
                        "所属园区名称",
                        "人员规模",
                        "养老保险参保人数",
                    )
                    if basic.get(key) not in (None, "")
                },
                "tags": {
                    key: tags.get(key)
                    for key in (
                        "资本市场标签",
                        "科技标签",
                        "榜单荣誉标签",
                        "标准制定标签",
                        "风险标签",
                        "所属新华产业",
                        "所属国战新产业",
                        "所属国标产业",
                    )
                    if tags.get(key) not in (None, "", [])
                },
                "score": {
                    key: score.get(key)
                    for key in ("价值评分", "科创评分", "评分日期")
                    if score.get(key) not in (None, "")
                },
                "listing": {
                    key: listing.get(key)
                    for key in ("上市状态", "IPO进程", "解禁记录")
                    if listing.get(key) not in (None, "", [], {})
                },
                "ip": {
                    key: intellectual.get(key)
                    for key in ("分类计数", "趋势")
                    if intellectual.get(key) not in (None, "", [], {})
                },
                "qualification": {
                    key: qualification.get(key)
                    for key in ("科技资质", "绿色资质", "管理体系认证", "荣誉奖项", "榜单排名", "标准制定")
                    if qualification.get(key) not in (None, "", [], {})
                },
            }
        )
    return rows


def _collect_node_region(
    runner: Any,
    scope: Mapping[str, Any],
    districts: Sequence[Mapping[str, Any]],
    issues: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """区县—产业链节点矩阵：按区县重取链树，得到各区一级节点企业数。"""
    rows: list[dict[str, Any]] = []
    for district in list(districts)[:NODE_REGION_DISTRICT_LIMIT]:
        if not isinstance(district, Mapping):
            continue
        code = str(district.get("code") or "").strip()
        name = str(district.get("short_name") or district.get("name") or "").strip()
        if not code or not name:
            continue
        response, error = runner.call(
            "get_industry_chain_tree",
            {
                "root_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": code,
                "depth": 2,
            },
            module=MODULE_CHAIN,
        )
        if error or not isinstance(response, Mapping):
            issues.append({"module": "区县—节点矩阵", "district": name, "reason": error or "响应结构不可用"})
            continue
        tree = _data_of(response).get("产业树")
        if not isinstance(tree, Mapping):
            issues.append({"module": "区县—节点矩阵", "district": name, "reason": "未返回产业树"})
            continue
        nodes: list[dict[str, Any]] = []
        for child in tree.get("下级节点") or []:
            if not isinstance(child, Mapping):
                continue
            label = str(child.get("节点名称") or "").strip()
            if not label:
                continue
            nodes.append(
                {
                    "name": label,
                    "code": str(child.get("产业编码") or ""),
                    "count": child.get("企业数量"),
                    "order": str(child.get("链段序号") or ""),
                    "score": child.get("综合评分"),
                }
            )
        if not nodes:
            issues.append({"module": "区县—节点矩阵", "district": name, "reason": "未返回一级节点"})
            continue
        rows.append(
            {
                "district_code": code,
                "district_name": name,
                "district_count": district.get("count"),
                "tree_total": tree.get("企业数量"),
                "nodes": nodes,
            }
        )
    return rows


def _collect_peer_scale(
    runner: Any,
    scope: Mapping[str, Any],
    ranking_rows: Sequence[Mapping[str, Any]],
    *,
    local_total: Any,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    """同能级候选地区的体量补数，并按体量接近度选出同体量对标地区。

    步骤：① 从同能级榜单取候选（排除本地）；② 用 `get_industry_detail` 取各候选
    企业数；③ 按企业数对数比接近度选 2—3 个；④ 对入选地区补画像、创新与节点评分。
    任一步失败只登记问题，派生阶段回退到平台对标地区并如实披露体量差异。
    """
    local_code = str(scope.get("region_code") or "")
    local_score = None
    for row in ranking_rows:
        if isinstance(row, Mapping) and str(row.get("区域代码") or "") == local_code:
            local_score = row.get("产业综合得分")
            break

    # 体量基准与候选地区取同一接口口径，避免跨接口企业数差异影响可比性。
    baseline = local_total
    response, error = runner.call(
        "get_industry_detail",
        {
            "industry_code": scope.get("industry_code"),
            "industry_type": scope.get("industry_type") or "SELECTED",
            "region_code": local_code,
        },
        module=MODULE_BASIC,
    )
    if error or not isinstance(response, Mapping):
        issues.append({"module": "同体量对标", "reason": f"本地企业数基准：{error or '响应结构不可用'}"})
    else:
        detail_total = _data_of(response).get("企业数量")
        if detail_total not in (None, ""):
            baseline = detail_total

    candidates = candidate_rows(
        ranking_rows, local_code=local_code, local_score=local_score
    )
    if not candidates:
        issues.append({"module": "同体量对标", "reason": "同能级榜单无可用候选地区"})
        return {"candidates": [], "selected": [], "local_total": baseline}

    enriched: list[dict[str, Any]] = []
    for candidate in candidates:
        response, error = runner.call(
            "get_industry_detail",
            {
                "industry_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": candidate["region_code"],
            },
            module=MODULE_BASIC,
        )
        if error or not isinstance(response, Mapping):
            issues.append(
                {
                    "module": "同体量对标",
                    "district": candidate["region_name"],
                    "reason": error or "企业数响应结构不可用",
                }
            )
            continue
        data = _data_of(response)
        total = data.get("企业数量")
        if total in (None, ""):
            issues.append(
                {
                    "module": "同体量对标",
                    "district": candidate["region_name"],
                    "reason": "未返回企业数量",
                }
            )
            continue
        entry = dict(candidate)
        entry["company_total"] = total
        enriched.append(entry)

    selected = select_same_scale_peers(enriched, baseline)
    if len(selected) < PEER_MIN:
        issues.append(
            {
                "module": "同体量对标",
                "reason": f"仅能确定 {len(selected)} 个同体量地区，已回退到平台对标地区并披露体量差异",
            }
        )
        return {
            "candidates": enriched,
            "selected": [],
            "local_total": baseline,
            "fallback": True,
        }

    for peer in selected:
        code = peer["region_code"]
        portrait, error = runner.call(
            "get_industry_company_portrait",
            {
                "industry_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": code,
                "park_top_n": 1,
            },
            module=MODULE_BASIC,
        )
        if error or not isinstance(portrait, Mapping):
            issues.append(
                {"module": "同体量对标", "district": peer["region_name"], "reason": f"画像：{error or '响应结构不可用'}"}
            )
        else:
            data = _data_of(portrait)
            peer["quality_entities"] = [
                dict(row) for row in (data.get("优质主体分布") or []) if isinstance(row, Mapping)
            ]
            peer["portrait_total"] = data.get("企业总数")
        innovation, error = runner.call(
            "get_industry_innovation",
            {
                "industry_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": code,
            },
            module=MODULE_BASIC,
        )
        if error or not isinstance(innovation, Mapping):
            issues.append(
                {"module": "同体量对标", "district": peer["region_name"], "reason": f"创新：{error or '响应结构不可用'}"}
            )
        else:
            data = _data_of(innovation)
            peer["innovation"] = {
                key: data.get(key)
                for key in ("专利总量", "软件著作权总量", "商标总量", "统计区间")
                if data.get(key) not in (None, "")
            }
        nodes, error = runner.call(
            "get_industry_score_node_contrast",
            {
                "industry_code": scope.get("industry_code"),
                "industry_type": scope.get("industry_type") or "SELECTED",
                "region_code": code,
                "contrast_range": "TREE",
                "top_n": 20,
            },
            module=MODULE_CHAIN,
        )
        if error or not isinstance(nodes, Mapping):
            issues.append(
                {"module": "同体量对标", "district": peer["region_name"], "reason": f"节点评分：{error or '响应结构不可用'}"}
            )
        else:
            data = _data_of(nodes)
            peer["node_scores"] = [
                {
                    "node_code": str(row.get("产业编码") or ""),
                    "node_name": str(row.get("产业名称") or ""),
                    "score": row.get("产业综合得分"),
                    "grade": str(row.get("产业等级") or ""),
                }
                for row in (data.get("对比结果") or [])
                if isinstance(row, Mapping)
            ]

    return {
        "candidates": enriched,
        "selected": selected,
        "local_total": baseline,
        "fallback": False,
        "same_scale": is_same_scale(selected),
    }


def enrich_optional_data(
    work_dir: Path,
    scope: Mapping[str, Any],
    dispatcher: Any,
    *,
    companies: Sequence[Mapping[str, Any]] = (),
    districts: Sequence[Mapping[str, Any]] = (),
    ranking_rows: Sequence[Mapping[str, Any]] = (),
    local_total: Any = None,
    check_cancel: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """补充分析用的可选数据；任何一项失败都只登记问题，不影响主报告。"""
    modules = _monitor()
    collection = modules["region_collection"]
    runner = collection.QueryRunner(work_dir, dict(scope), dispatcher, check_cancel or (lambda: None))
    issues: list[dict[str, Any]] = []
    payload: dict[str, Any] = {
        "patent_samples": [],
        "patent_yearly": [],
        "patent_full": {},
        "industry_detail": {},
        "research_reports": [],
        "top_companies": [],
        "node_region": [],
        "peer_scale": {},
        "issues": issues,
    }
    steps: tuple[tuple[str, Callable[[], Any]], ...] = (
        ("patent_samples", lambda: _collect_patent_samples(runner, scope, issues)),
        ("patent_yearly", lambda: _collect_patent_yearly(runner, scope, issues)),
        ("patent_full", lambda: _collect_patent_full_range(runner, scope, issues)),
        ("industry_detail", lambda: _collect_industry_detail(runner, scope, issues)),
        ("research_reports", lambda: _collect_research_reports(runner, scope, issues)),
        ("top_companies", lambda: _collect_top_companies(runner, companies, issues)),
        ("node_region", lambda: _collect_node_region(runner, scope, districts, issues)),
        (
            "peer_scale",
            lambda: _collect_peer_scale(
                runner, scope, ranking_rows, local_total=local_total, issues=issues
            ),
        ),
    )
    for key, step in steps:
        try:
            payload[key] = step()
        except Exception as exc:  # noqa: BLE001 - 单项失败只登记问题
            issues.append({"module": key, "reason": f"{type(exc).__name__}: {exc}"})
    runner.finalize()
    write_json(work_dir / OPTIONAL_FILE, payload)
    return payload


def load_optional_data(work_dir: Path) -> dict[str, Any]:
    """读取可选补充数据；缺文件时返回空结构，对应分析整段省略。"""
    empty: dict[str, Any] = {
        "patent_samples": [],
        "patent_yearly": [],
        "patent_full": {},
        "industry_detail": {},
        "research_reports": [],
        "top_companies": [],
        "node_region": [],
        "peer_scale": {},
        "issues": [],
    }
    path = work_dir / OPTIONAL_FILE
    if not path.is_file():
        return empty
    try:
        loaded = read_json(path)
    except (OSError, ValueError):  # pragma: no cover - 文件损坏时按缺失处理
        empty["issues"] = [{"module": "可选补充数据", "reason": "optional_data.json 不可读"}]
        return empty
    if not isinstance(loaded, dict):
        return empty
    for key in ("patent_samples", "patent_yearly", "research_reports", "top_companies", "node_region"):
        value = loaded.get(key)
        empty[key] = [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []
    for key in ("patent_full", "industry_detail", "peer_scale"):
        value = loaded.get(key)
        empty[key] = value if isinstance(value, dict) else {}
    issues = loaded.get("issues")
    empty["issues"] = [row for row in issues if isinstance(row, dict)] if isinstance(issues, list) else []
    return empty


def collect(
    work_dir: Path,
    params: Mapping[str, Any],
    dispatcher: Any,
    *,
    check_cancel: Callable[[], None] | None = None,
    enrich_policies: bool = True,
    enrich_optional: bool = True,
) -> dict[str, Any]:
    """执行采集并返回回执；口径需澄清或失败时返回结构化状态，不抛异常。"""
    modules = _monitor()
    collection = modules["region_collection"]
    cancel = check_cancel or (lambda: None)
    work_dir.mkdir(parents=True, exist_ok=True)

    inspection = resolve_scope(dispatcher, params)
    if inspection["status"] not in ("resolved", "unique"):
        needs_clarification = inspection["status"] in ("ambiguous", "not_found")
        receipt = {
            "status": "needs_clarification" if needs_clarification else "failed",
            "scope": None,
            "inspection": inspection,
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": inspection.get("error")
            or ("口径未唯一命中，需要用户澄清" if needs_clarification else "口径解析失败"),
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt

    submit = dict(inspection.get("submit_args") or {})
    call_params: dict[str, Any] = {
        "region": submit.get("region") or params.get("region"),
        "industry": submit.get("industry") or params.get("industry"),
        "region_code": submit.get("region_code"),
        "industry_code": submit.get("industry_code"),
        "industry_type": submit.get("industry_type") or params.get("industry_type") or "SELECTED",
        "as_of": params.get("as_of"),
        "mode": params.get("mode") or "full",
    }
    if params.get("region_level"):
        call_params["region_level"] = params["region_level"]
    if params.get("benchmark_regions"):
        call_params["benchmark_regions"] = list(params["benchmark_regions"])

    try:
        result = collection.run_collection(
            work_dir, call_params, cancel, dispatcher=dispatcher
        )
    except collection.NeedsClarification as exc:
        receipt = {
            "status": "needs_clarification",
            "scope": None,
            "inspection": {"status": "ambiguous", "payload": exc.payload},
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": exc.payload.get("message"),
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt
    except Exception as exc:  # noqa: BLE001 - 采集失败转为结构化回执
        receipt = {
            "status": "failed",
            "scope": None,
            "inspection": inspection,
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": f"{type(exc).__name__}: {exc}",
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt

    scope = result["scope"]
    checks = read_json(work_dir / MISSING_FILE)
    chapters = {
        name: read_json(work_dir / "分章材料" / name) for name in CHAPTER_FILES
    }
    policies = list(chapters["ch02.json"].get("national_policies") or []) + list(
        chapters["ch02.json"].get("local_policies") or []
    )
    policy_details = {"details": {}, "issues": []}
    if enrich_policies and policies:
        try:
            policy_details = enrich_policy_details(
                work_dir, scope, dispatcher, policies, check_cancel=cancel
            )
        except Exception as exc:  # noqa: BLE001 - 明细补充失败不影响主报告
            policy_details = {
                "details": {},
                "issues": [{"policy_id": None, "reason": f"政策明细补充失败：{exc}"}],
            }

    optional = load_optional_data(work_dir)
    if enrich_optional:
        try:
            optional = enrich_optional_data(
                work_dir,
                scope,
                dispatcher,
                companies=[row for row in (chapters["ch03.json"].get("companies") or []) if isinstance(row, dict)],
                districts=[
                    row
                    for row in (chapters["ch01.json"].get("region_distribution") or [])
                    if isinstance(row, dict) and not row.get("is_other")
                ],
                ranking_rows=[
                    row
                    for row in (chapters["ch04.json"].get("ranking_rows") or [])
                    if isinstance(row, dict)
                ],
                local_total=chapters["ch01.json"].get("basic_coords", {}).get("local_total"),
                check_cancel=cancel,
            )
        except Exception as exc:  # noqa: BLE001 - 可选补充失败不影响主报告
            optional = load_optional_data(work_dir)
            optional["issues"] = list(optional.get("issues") or []) + [
                {"module": "可选补充数据", "reason": f"补充失败：{exc}"}
            ]
            write_json(work_dir / OPTIONAL_FILE, optional)

    dispatch_summary = (
        dispatcher.summary() if hasattr(dispatcher, "summary") else {"issues": [], "calls": 0}
    )
    write_json(work_dir / DISPATCH_LOG_FILE, dispatch_summary)

    issues = (
        list(dispatch_summary.get("issues") or [])
        + list(policy_details.get("issues") or [])
        + list(optional.get("issues") or [])
    )
    receipt = {
        "status": "ok",
        "scope": scope,
        "materials": result["materials"],
        "summary": result["summary"],
        "checks": checks,
        "chapters": chapters,
        "policy_details": policy_details,
        "optional": optional,
        "dispatch": dispatch_summary,
        "issues": issues,
        "error": None,
    }
    write_json(work_dir / RECEIPT_FILE, _receipt_for_disk(receipt))
    return receipt


def _receipt_for_disk(receipt: Mapping[str, Any]) -> dict[str, Any]:
    """回执落盘时去掉大体积章节材料，章节本身已在 分章材料/ 中。"""
    return {key: value for key, value in receipt.items() if key not in ("chapters", "optional")}
