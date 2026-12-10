"""Deterministic compliance checks for enterprise risk report editorial.json."""

from __future__ import annotations

import re
from typing import Any

LEAK_RE = re.compile(
    r"cece[-_]mcp|enterprise_|entity_resolve_|research_|pevc_|industry_"
    r"|get_company_graphy|get_enterprise_|search_opinion_events|find_companies"
    r"|company_id|credit_code|risk_submit_collection|risk_resolve_scope"
    r"|qwen[-_]enhanced[-_]search|EnhancedSearch|BaiLianMcpServer|\bsearch_pro\b"
    r"|report-data\.json|editorial\.json|editorial-input\.json|hydc|queryCompanyEvents|queryElasticInfo"
    r"|\b(?:XHICC\d+|xh\d*_\d+|shsjj\d*_\d+|gb\d*_\d+|csf\d*_\d+|nsei\d*_\d+|de\d*_\d+)\b",
    re.I,
)
URL_RE = re.compile(r"https?://\S+")
FACT_ANCHOR_RE = re.compile(r"\d|《[^》]+》|印发|发布|公告|上市|融资|指数|政策|研报|周报|月报|半月报")
PROCESS_TAG_RE = re.compile(
    r"[（(]\s*\d+\s*条合并\s*[）)]|[（(]\s*来源[:：][^）)]*[）)]|待补|详见工商登记"
)
EMPTY_LABEL_RE = re.compile(r"(?:原告|被告|案由|案号|金额|开庭日期)\s*[:：]\s*[，,。;；\s]")
EMPTY_PARENS_RE = re.compile(r"[（(]\s*[）)]")
ZERO_YUAN_RE = re.compile(r"(?<!\d)0(?:\.0+)?\s*(?:万|亿)?元")
MD_HEADING_RE = re.compile(r"(?:^|\n)\s*#{1,6}\s+|```")
TEMPLATE_PLACEHOLDER_RE = re.compile(
    r"填写2-3句总体监测判断|填写1段新注册企业|填写总体研判与后续|分类计数\+经营含义判断|影响方向\s*\+\s*具体建议动作"
    r"|①事件还原：写清|②影响判断：明确|③传导路径：写清|④处置建议：给出"
)
VAGUE_REF_RE = re.compile(r"^上述事件|围绕上述事件|针对上述事件")


def _snippet(text: str, start: int, end: int, radius: int = 18) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return text[lo:hi].replace("\n", " ")


def _iter_editorial_texts(editorial: dict[str, Any]):
    if not isinstance(editorial, dict):
        return
    for key in ("overview_summary", "new_registered_summary", "overall_judgment"):
        val = editorial.get(key)
        if isinstance(val, str) and val.strip():
            yield key, val
    for idx, ind in enumerate(editorial.get("industries") or []):
        if not isinstance(ind, dict):
            continue
        for k in ("industry_trend", "local_dynamics"):
            val = ind.get(k)
            if isinstance(val, str) and val.strip():
                yield f"industries[{idx}].{k}", val
        tj = ind.get("table_judgments")
        if isinstance(tj, dict):
            for cname, text in tj.items():
                if isinstance(text, str) and text.strip():
                    yield f"industries[{idx}].table_judgments.{cname}", text
    for idx, fc in enumerate(editorial.get("focus_enterprises") or []):
        if not isinstance(fc, dict):
            continue
        bl = fc.get("business_layout")
        if isinstance(bl, str) and bl.strip():
            yield f"focus_enterprises[{idx}].business_layout", bl
        ra = fc.get("risk_analysis")
        if isinstance(ra, dict):
            for step in ("event_restore", "impact", "transmission", "action"):
                val = ra.get(step)
                if isinstance(val, str) and val.strip():
                    yield f"focus_enterprises[{idx}].risk_analysis.{step}", val
    sj = editorial.get("signal_judgments")
    if isinstance(sj, dict):
        for group, mapping in sj.items():
            if isinstance(mapping, dict):
                for cname, text in mapping.items():
                    if isinstance(text, str) and text.strip():
                        yield f"signal_judgments.{group}.{cname}", text


def _normalize_compare(text: str) -> str:
    return re.sub(r"[\s\W_]+", "", text or "")


def check_editorial_compliance(
    editorial: dict[str, Any],
    report_data: dict[str, Any],
) -> list[dict[str, str]]:
    """Return structured compliance violations with exact editorial.json field paths."""
    violations: list[dict[str, str]] = []
    if not isinstance(editorial, dict):
        return [
            {
                "field": "$",
                "rule": "invalid_editorial",
                "snippet": str(type(editorial)),
                "fix": "editorial.json 必须是合法的 JSON 对象",
            }
        ]

    # 1. Text-level hygiene checks
    for field, text in _iter_editorial_texts(editorial):
        for rule, pattern, fix in (
            ("no_tool_or_field_leak", LEAK_RE, "删除底层工具、接口、文件名、内部字段名或产业编码，改用业务语言"),
            ("no_process_tags", PROCESS_TAG_RE, "删除过程标注（如合并条数、来源括号、待补、详见工商登记等占位词）"),
            ("no_empty_labels", EMPTY_LABEL_RE, "删除空字段标签（如'原告：，'），将事实改写为连贯自然句"),
            ("no_empty_parens", EMPTY_PARENS_RE, "删除空括号 () 或 （）"),
            ("no_zero_yuan", ZERO_YUAN_RE, "金额为 0 或缺失时写'未披露'，禁止出现'0元'"),
            ("no_raw_url", URL_RE, "删除正文中的裸 URL 链接，改用自然的机构或媒体名称表述"),
            ("no_markdown_heading", MD_HEADING_RE, "禁止在 JSON 字段中使用 Markdown 标题或代码块标记"),
            ("no_template_placeholder", TEMPLATE_PLACEHOLDER_RE, "替换模板占位说明为基于本期数据的真实分析内容"),
        ):
            m = pattern.search(text)
            if m:
                violations.append(
                    {
                        "field": field,
                        "rule": rule,
                        "snippet": _snippet(text, m.start(), m.end()),
                        "fix": fix,
                    }
                )

    # 2. Required top-level summaries
    for req_key in ("overview_summary", "overall_judgment"):
        val = editorial.get(req_key)
        if not isinstance(val, str) or len(val.strip()) < 20:
            violations.append(
                {
                    "field": req_key,
                    "rule": "required_summary",
                    "snippet": str(val or "")[:30],
                    "fix": f"请填写完整的 {req_key}（不少于20字）",
                }
            )

    # 3. Industry sections: required fields & non-duplicate conclusions
    expected_industries = [s["industry"] for s in (report_data.get("industries") or [])]
    ind_entries = {
        item.get("industry"): (idx, item)
        for idx, item in enumerate(editorial.get("industries") or [])
        if isinstance(item, dict) and item.get("industry")
    }
    seen_local: dict[str, str] = {}
    for ind_name in expected_industries:
        if ind_name not in ind_entries:
            violations.append(
                {
                    "field": "industries",
                    "rule": "missing_industry_section",
                    "snippet": ind_name,
                    "fix": f"补充行业「{ind_name}」的 industry_trend 与 local_dynamics",
                }
            )
            continue
        idx, item = ind_entries[ind_name]
        for k in ("industry_trend", "local_dynamics"):
            text = str(item.get(k) or "").strip()
            if len(text) < 15:
                violations.append(
                    {
                        "field": f"industries[{idx}].{k}",
                        "rule": "short_industry_text",
                        "snippet": text[:30],
                        "fix": f"补充行业「{ind_name}」的 {k} 实质内容（不少于15字）",
                    }
                )
            elif k == "industry_trend" and not FACT_ANCHOR_RE.search(text):
                violations.append(
                    {
                        "field": f"industries[{idx}].industry_trend",
                        "rule": "missing_industry_fact_anchor",
                        "snippet": text[:35],
                        "fix": f"行业「{ind_name}」的【行业动态】须包含至少 1 个当期具体数据、政策名或具名事件，禁止空泛套话",
                    }
                )
        norm_local = _normalize_compare(str(item.get("local_dynamics") or ""))
        if len(norm_local) >= 20:
            if norm_local in seen_local:
                violations.append(
                    {
                        "field": f"industries[{idx}].local_dynamics",
                        "rule": "duplicate_industry_conclusion",
                        "snippet": f"与「{seen_local[norm_local]}」雷同",
                        "fix": "各行业区内动态研判必须结合本行业实际企业动态差异化撰写，禁止雷同",
                    }
                )
            else:
                seen_local[norm_local] = ind_name

    # 4. Focus enterprises: mandatory 4-step risk analysis & non-duplication
    expected_focus = [c["name"] for c in (report_data.get("focus_enterprises") or [])]
    focus_entries = {
        item.get("name"): (idx, item)
        for idx, item in enumerate(editorial.get("focus_enterprises") or [])
        if isinstance(item, dict) and item.get("name")
    }
    seen_risk_texts: dict[str, str] = {}
    for cname in expected_focus:
        if cname not in focus_entries:
            violations.append(
                {
                    "field": "focus_enterprises",
                    "rule": "missing_focus_enterprise",
                    "snippet": cname,
                    "fix": f"补充重点企业「{cname}」的 business_layout 与四步 risk_analysis",
                }
            )
            continue
        idx, item = focus_entries[cname]
        if len(str(item.get("business_layout") or "").strip()) < 10:
            violations.append(
                {
                    "field": f"focus_enterprises[{idx}].business_layout",
                    "rule": "missing_business_layout",
                    "snippet": cname,
                    "fix": f"补充重点企业「{cname}」的业务布局点评",
                }
            )
        ra = item.get("risk_analysis")
        if not isinstance(ra, dict):
            violations.append(
                {
                    "field": f"focus_enterprises[{idx}].risk_analysis",
                    "rule": "missing_four_step_analysis",
                    "snippet": cname,
                    "fix": "风险分析必须包含 event_restore / impact / transmission / action 四步",
                }
            )
            continue
        combined_parts: list[str] = []
        for step, label in (
            ("event_restore", "①事件还原"),
            ("impact", "②影响判断"),
            ("transmission", "③传导路径"),
            ("action", "④处置建议"),
        ):
            val = str(ra.get(step) or "").strip()
            if len(val) < 8:
                violations.append(
                    {
                        "field": f"focus_enterprises[{idx}].risk_analysis.{step}",
                        "rule": "incomplete_four_step_analysis",
                        "snippet": f"{cname} 缺少{label}",
                        "fix": f"补全「{cname}」风险分析的{label}",
                    }
                )
            elif step == "event_restore" and VAGUE_REF_RE.search(val):
                violations.append(
                    {
                        "field": f"focus_enterprises[{idx}].risk_analysis.event_restore",
                        "rule": "vague_event_reference",
                        "snippet": val[:25],
                        "fix": "事件还原必须写出具体时间/事件/案号或金额，禁止以'上述事件'指代",
                    }
                )
            combined_parts.append(val)
        norm_risk = _normalize_compare("".join(combined_parts))
        if len(norm_risk) >= 30:
            if norm_risk in seen_risk_texts:
                violations.append(
                    {
                        "field": f"focus_enterprises[{idx}].risk_analysis",
                        "rule": "duplicate_risk_analysis",
                        "snippet": f"与「{seen_risk_texts[norm_risk]}」雷同",
                        "fix": "任意两家重点企业的风险分析不得雷同，请结合各自真实事件改写",
                    }
                )
            else:
                seen_risk_texts[norm_risk] = cname

    return violations
