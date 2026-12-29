"""Deterministic gate checks for enterprise profile editorial text and content.json."""

from __future__ import annotations

import re
from typing import Any

REQUIRED_EDITORIAL_FIELDS: tuple[str, ...] = (
    "overall_positioning",
    "risk_and_scope_alert",
    "one_sentence_profile",
    "basic_commentary",
    "ownership_commentary",
    "risk_commentary",
    "ip_commentary",
    "business_commentary",
    "closing_conclusion",
)

# Forbidden internal technical identifiers, server names, MCP tool codes, dev jargon
FORBIDDEN_TECH_RE = re.compile(
    r"(?:"
    r"mcp__[a-zA-Z0-9_-]+"
    r"|get_enterprise_[a-zA-Z0-9_]+"
    r"|get_company_[a-zA-Z0-9_]+"
    r"|get_person_[a-zA-Z0-9_]+"
    r"|get_query_[a-zA-Z0-9_]+"
    r"|search_enterprise_by_name|search_opinion_events|search_person_by_name|search_group_by_name|find_companies"
    r"|profile_submit_collection|profile_resolve_scope"
    r"|172\.25\.18\.172|172\.20\.28\.224|dev172|test224"
    r"|SKILL\.md|qcc-company|qcc-risk|qcc-history|qcc-executive|qcc-ipr|qcc-operation"
    r"|params invalid|entity_resolve|cece-mcp-servers"
    r")",
    re.IGNORECASE,
)

# Forbidden overstepping investment/credit approval conclusions
FORBIDDEN_APPROVAL_RE = re.compile(
    r"(?:批复额度|批准授信|给予授信|批准贷款|保证贷款|包过|必过|可直接投资|建议立即投资|可放心放款|保证收益)"
)

# Forbidden Markdown formatting / raw URLs / placeholder template tokens inside JSON prose
FORBIDDEN_FORMAT_RE = re.compile(
    r"(?:^\s*#{1,6}\s|```|https?://\S+|\{[^}]{1,30}\}|\[object Object\]|待补充|TODO)"
)

# Guard against leaking the upstream 100%/1.0 actual-controller placeholder bug
FORBIDDEN_CONTROLLER_100_RE = re.compile(
    r"实际控制人[^。；;\n]{0,12}(?:持股比例|持股|控股权)[^。；;\n]{0,6}(?:100(?:\.0+)?%|1\.0\b)"
)


def validate_editorial(
    editorial: dict[str, Any], profile: dict[str, Any]
) -> list[dict[str, str]]:
    """Validate editorial.json against hard business, compliance, and formatting gates."""
    violations: list[dict[str, str]] = []
    if not isinstance(editorial, dict):
        return [{"field": "$", "message": "editorial.json 必须是 JSON 对象"}]

    for field in REQUIRED_EDITORIAL_FIELDS:
        val = editorial.get(field)
        if not isinstance(val, str) or not val.strip():
            violations.append({"field": field, "message": f"必填字段 {field} 不能为空"})
            continue
        text = val.strip()

        m_tech = FORBIDDEN_TECH_RE.search(text)
        if m_tech:
            violations.append(
                {
                    "field": field,
                    "message": f"包含内部技术词/工具名「{m_tech.group(0)}」，请改用业务语言表述",
                }
            )

        m_app = FORBIDDEN_APPROVAL_RE.search(text)
        if m_app:
            violations.append(
                {
                    "field": field,
                    "message": f"包含越权审批/投资承诺表述「{m_app.group(0)}」，画像仅作初步筛查",
                }
            )

        m_fmt = FORBIDDEN_FORMAT_RE.search(text)
        if m_fmt:
            violations.append(
                {
                    "field": field,
                    "message": f"包含非法 Markdown/链接/未替换占位符「{m_fmt.group(0)}」",
                }
            )

        if FORBIDDEN_CONTROLLER_100_RE.search(text):
            violations.append(
                {
                    "field": field,
                    "message": "禁止引用实控人 100%/1.0 异常占位持股比例，请改用受益所有人实际受益股份",
                }
            )

    # Risk boundary check: if redlines hit > 0, forbid claiming "无风险" / "零风险"
    redline_hits = int((profile.get("risk") or {}).get("redline_hit_count") or 0)
    if redline_hits > 0:
        for field in ("risk_and_scope_alert", "risk_commentary", "closing_conclusion"):
            text = str(editorial.get(field) or "")
            if re.search(r"(?:无风险|零风险|风险极低|完全清洁|无任何风险)", text):
                violations.append(
                    {
                        "field": field,
                        "message": f"目标企业已命中 {redline_hits} 项核心风险红线，禁止给出「无风险/风险极低」结论",
                    }
                )

    # Closing disclaimer check: must state non-decision boundary
    closing = str(editorial.get("closing_conclusion") or "")
    if closing and not re.search(r"(?:不构成|不可|不能|仅供|初筛|尽调)", closing):
        violations.append(
            {
                "field": "closing_conclusion",
                "message": "一句话结论须明确「仅供初筛 / 不可直接作为投资或授信决策依据」边界",
            }
        )

    return violations


def validate_content_blocks(content: dict[str, Any]) -> list[dict[str, str]]:
    """Sanity-check assembled content.json before invoking cecemate-format."""
    violations: list[dict[str, str]] = []
    meta = content.get("meta") or {}
    if not meta.get("title") or not meta.get("date"):
        violations.append(
            {"field": "meta", "message": "content.json 缺少 meta.title 或 meta.date"}
        )
    blocks = content.get("blocks") or []
    if not blocks:
        violations.append({"field": "blocks", "message": "content.json 缺少正文内容块"})
    for idx, blk in enumerate(blocks):
        if blk.get("type") == "table":
            cols = blk.get("columns") or []
            rows = blk.get("rows") or []
            if not rows:
                violations.append(
                    {"field": f"blocks[{idx}]", "message": "禁止生成空表格"}
                )
            for r_idx, row in enumerate(rows):
                if len(row) != len(cols):
                    violations.append(
                        {
                            "field": f"blocks[{idx}].rows[{r_idx}]",
                            "message": f"表格列数不匹配（表头 {len(cols)} 列，行数据 {len(row)} 列）",
                        }
                    )
    return violations
