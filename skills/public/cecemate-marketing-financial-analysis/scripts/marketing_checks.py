"""Compliance and structural quality gate for cecemate-marketing-financial-analysis.

Python 3.10 compatible.
"""

from __future__ import annotations

from pathlib import Path
import re
import sys
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from render_marketing_template import (  # noqa: E402
    validate_fields,
    validate_financial_analysis,
    validate_material_catalog,
    validate_scans,
)

FORBIDDEN_CREDIT_PHRASES = [
    "批复额度",
    "授信承诺",
    "给予授信",
    "批准贷款",
    "定价为",
    "利率为",
    "已通过审批",
    "准予放款",
]

INTERNAL_LEAK_PATTERNS = [
    r"\bmarketing_submit_collection\b",
    r"\bmarketing_resolve_scope\b",
    r"\bmarketing_status_collection\b",
    r"\bmarketing_cancel_collection\b",
    r"\beditorial_input\.json\b",
    r"\bbase_fields\.json\b",
    r"\braw_input\.json\b",
]


def _extract_visible_text(html_text: str) -> str:
    """Strip style/script blocks and tags to inspect visible report text."""
    cleaned = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", html_text, flags=re.S | re.I)
    cleaned = re.sub(r"<!--.*?-->", " ", cleaned, flags=re.S)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    return cleaned


def run_checks(
    fields: dict[str, Any],
    html_text: str,
    xlsx_path: Path | None = None,
) -> dict[str, Any]:
    """Validate TEMPLATE_FIELDS invariants, compliance rules, and rendered HTML/Excel."""
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Existing template contract validation
    try:
        validate_fields(fields)
    except Exception as exc:
        errors.append(f"fields校验失败: {exc}")
    try:
        validate_financial_analysis(fields)
    except Exception as exc:
        errors.append(f"四维财务分析校验失败: {exc}")
    try:
        validate_scans(fields.get("fraudScans") or {})
    except Exception as exc:
        errors.append(f"三链造假排查校验失败: {exc}")
    try:
        validate_material_catalog(fields)
    except Exception as exc:
        errors.append(f"全量材料目录校验失败: {exc}")

    # 2. Rating cap: missing full 3-statements MUST NOT be rated A
    data_mode = str(fields.get("dataMode") or "")
    has_full_statements = bool(
        fields.get("hasFullStatements")
        if "hasFullStatements" in fields
        else data_mode not in ("public_only", "limited_no_financials")
    )
    rating = str(fields.get("rating") or "")
    if (data_mode == "limited_no_financials" or not has_full_statements) and rating == "A":
        errors.append(f"资料模式为 {data_mode}（缺少完整企业三表），营销分级不得评为 A")

    # 3. HTML structural & placeholder checks
    if re.search(r"\{\{[^}]+\}\}", html_text):
        errors.append("HTML 中存在未替换的 {{...}} 占位符")
    for required_id in ("decision-conclusion", "financial-dimensions", "risk-map", "fraud-review", "materials-section"):
        if f'id="{required_id}"' not in html_text:
            errors.append(f"HTML 缺少关键模块容器 id={required_id}")

    # 4. Visible text compliance checks
    visible = _extract_visible_text(html_text)
    for phrase in FORBIDDEN_CREDIT_PHRASES:
        if phrase in visible:
            errors.append(f"存在违规授信承诺/定价表述: {phrase}")

    for pat in INTERNAL_LEAK_PATTERNS:
        if re.search(pat, visible):
            errors.append(f"正文泄漏内部工具或文件名: {pat}")

    if "**" in visible:
        errors.append("正文存在未剥离的 Markdown 粗体标记 **")

    # 5. Title check
    title_match = re.search(r"<title>(.*?)</title>", html_text, flags=re.S | re.I)
    if not title_match or not title_match.group(1).strip().endswith("对公营销财务初筛报告"):
        errors.append("HTML <title> 必须以“对公营销财务初筛报告”结尾")

    # 6. Excel workbook existence check
    if xlsx_path is not None:
        if not xlsx_path.exists() or xlsx_path.stat().st_size == 0:
            errors.append(f"Excel 附件未生成或为空: {xlsx_path}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
    }
