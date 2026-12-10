"""交付前校验：监测自检 + 内容结构 + 合规词 + 内部标识 + 数字回溯。

阻断项（任一命中即不通过）：
- 监测 `region_checks` 的 error 级异常，或与采集期缺项清单不一致；
- content.json 结构不符合 CeCeMate 内容规范（图/表编号、必填字段、图形安全）；
- 章节缺失、顺序错误、被删除小节仍出现、章节缺少来源；
- 正文（段落/提示/清单/图表标题与来源）命中禁用词；
- 制品可见文本（含数据说明）出现技能名、工具英文名或服务代号；
- 正文或表格中的数字无法回溯到采集材料或派生值。

数据说明（`data_note`）与平台等级定义表（`_compliance_exempt`）不参与禁用词与
数字回溯扫描，用于如实披露数据限制。增强分析块（`_enhanced_analysis`）按补充
分析建议需要使用「短板 / 建议」等分析性表述，只豁免禁用词扫描，数字回溯与来源
校验照常生效。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Sequence

from insight_collect import write_json
from insight_materials import Materials, load_materials, opinions, policies
from insight_paths import SkillDependencyError, load_framework_focus, load_validate_data, require_monitor
from insight_text import (
    PLATFORM_MODEL_CONSTANTS,
    STRUCTURAL_CONSTANTS,
    find_forbidden,
    find_internal_names,
    to_float,
)

CONTENT_FILE = "content.json"
CONTENT_PLAN_FILE = "content_plan.json"
VALIDATION_FILE = "validation_report.json"

# 增强分析块的私有标记：只豁免禁用词扫描，不豁免数字回溯与来源校验。
ENHANCED_FLAG = "_enhanced_analysis"
# 报告结构常量：执行摘要与结论、附录三个固定一级标题。
SUMMARY_CHAPTER = "执行摘要"
CONCLUSION_CHAPTER = "结论与建议"
APPENDIX_CHAPTER = "附录：方法论与数据口径"

ALLOWED_BLOCK_TYPES = {
    "heading",
    "paragraph",
    "list",
    "table",
    "figure",
    "toc",
    "page_break",
    "callout",
    "data_note",
}
PLACEHOLDER_TOKENS = ("{{", "}}", "（60-100字", "（80-120字", "待补充", "TODO", "占位符")
INDEX_COLUMN_LABELS = {"序号"}
TOKEN_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?%?")
# 负号在正文里不进入无符号扫描，单独按带符号数字回溯，避免把 -13.31% 误当成 13.31%。
SIGNED_TOKEN_PATTERN = re.compile(r"(?<![\d.,])[-−]\d[\d,]*(?:\.\d+)?%?")
NEGATIVE_SIGNS = "-−"
ISO_DATE_PATTERN = re.compile(r"\d{4}-\d{1,2}(?:-\d{1,2})?")
CN_DATE_PATTERN = re.compile(r"\d{4}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?")
SVG_FORBIDDEN = (
    re.compile(r"<script", re.IGNORECASE),
    re.compile(r"foreignobject", re.IGNORECASE),
    re.compile(r"\son[a-z]+\s*=", re.IGNORECASE),
    re.compile(r"(?:xlink:)?href\s*=\s*[\"'](?:https?:)?//", re.IGNORECASE),
)
# 行内派生值计算的规模上限，避免大容器两两组合导致校验耗时失控。
MAX_PAIRWISE_SCALARS = 12

SECTION_HEADINGS = {
    "ch1_region_dist": "区域产业分布",
    "ch1_park_dist": "园区分布",
    "ch2_segments": "产业环节活跃度",
    "ch2_financial": "产业财务分析",
    "ch2_financing": "资金活跃度",
    "ch3_benchmark": "区域对标分析",
    "ch4_policy": "产业政策",
    "ch5_company_news": "重点企业动向",
}


def _validator_constants() -> tuple[set[float], set[float]]:
    """复用 industry-insight-report 的豁免常量；兄弟脚本缺失时使用等价内置值。"""
    try:
        module = load_validate_data()
    except SkillDependencyError:  # pragma: no cover - 兄弟技能缺失时降级
        return set(range(1900, 2101)), {0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 100.0, 1000.0, 10000.0}
    years = {float(value) for value in getattr(module, "EXEMPT_YEARS", set())}
    consts = {float(value) for value in getattr(module, "EXEMPT_CONSTS", set())}
    return years, consts


def _round(value: Any) -> float | None:
    number = to_float(value)
    return round(number, 2) if number is not None else None


# ------------------------------------------------------------------ 监测自检
def _tree_nodes(tree: dict[str, Any]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], int]] = [(tree, 0)] if tree else []
    while pending:
        node, depth = pending.pop()
        if not isinstance(node, dict):
            continue
        entry = {key: value for key, value in node.items() if key != "下级节点"}
        entry["path_length"] = depth + 1
        nodes.append(entry)
        for child in node.get("下级节点") or []:
            if isinstance(child, dict):
                pending.append((child, depth + 1))
    return nodes


def rebuild_bundle(materials: Materials) -> dict[str, Any]:
    """把分章材料还原成监测 `region_checks.run_checks` 需要的 bundle 结构。"""
    coords = materials.coords
    quality_rows = [
        {"name": row.get("name"), "count": row.get("local")}
        for row in (materials.ch03.get("quality_entities") or [])
        if isinstance(row, dict)
    ]
    region_rows = [
        {
            "行政区划代码": row.get("code"),
            "区域名称": row.get("short_name") or row.get("name"),
            "企业数量": row.get("count"),
        }
        for row in (materials.ch01.get("region_distribution") or [])
        if isinstance(row, dict)
    ]
    park_rows = [
        {
            "园区名称": row.get("name"),
            "本产业企业数": row.get("count"),
            "园区企业总数": row.get("park_total"),
        }
        for row in (materials.ch01.get("park_distribution") or [])
        if isinstance(row, dict)
    ]
    evaluation_rows: list[dict[str, Any]] = []
    composite = (materials.ch04.get("local_evaluation") or {}).get("composite")
    if isinstance(composite, dict) and composite:
        evaluation_rows.append(composite)
    evaluation_rows.extend(
        row for row in ((materials.ch04.get("local_evaluation") or {}).get("six_dims") or []) if isinstance(row, dict)
    )
    national, local = policies(materials)
    return {
        "scope": materials.scope,
        "detail": {},
        "evaluation": {"评分维度明细": evaluation_rows},
        "portrait_local": {
            "company_total": coords.get("local_total"),
            "quality_entities": quality_rows,
            "region_distribution": region_rows,
            "park_distribution": park_rows,
        },
        "portrait_national": {"company_total": coords.get("national_total")},
        "tree_local": {"nodes": _tree_nodes(materials.tree)},
        "listed_financial": {
            "上市企业财务趋势": materials.ch03.get("listed_financial_trend") or []
        },
        "financing_overview": materials.ch03.get("financing_overview") or {},
        "financing_trend": materials.ch03.get("financing_trend") or {},
        "financing_events": materials.ch03.get("financing_events") or [],
        "active_investors": materials.ch03.get("active_investors") or [],
        "region_contrast": {"对比结果": materials.ch04.get("ranking_rows") or []},
        "policies": national + local,
        "opinions": opinions(materials),
        "companies_meta": {},
    }


def run_region_checks(materials: Materials) -> dict[str, Any]:
    """重跑监测自检并与采集期缺项清单比对。"""
    require_monitor()
    from region_checks import run_checks  # 监测脚本目录已由 require_monitor 挂载

    result = run_checks(rebuild_bundle(materials))
    expected = sorted(materials.deleted)
    actual = sorted(result.get("deleted_sections") or [])
    failures: list[dict[str, Any]] = []
    if expected != actual:
        failures.append(
            {
                "level": "region_checks",
                "rule": "deleted_sections_mismatch",
                "detail": f"采集期 {expected} 与复核期 {actual} 不一致",
            }
        )
    for anomaly in result.get("anomalies") or []:
        if anomaly.get("severity") == "error":
            failures.append(
                {
                    "level": "region_checks",
                    "rule": str(anomaly.get("code")),
                    "detail": str(anomaly.get("message")),
                }
            )
    return {"checks": result, "failures": failures}


# ------------------------------------------------------------------ 内容结构
def _iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _iter_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _iter_strings(item)


def check_schema(content: dict[str, Any], content_dir: Path) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    meta = content.get("meta") or {}
    for field in ("title", "date"):
        if not meta.get(field):
            failures.append({"level": "schema", "rule": "meta_required", "detail": f"meta.{field} 缺失"})
    if content.get("schema") != "cecemate-content/v1":
        failures.append({"level": "schema", "rule": "schema_id", "detail": str(content.get("schema"))})
    blocks = content.get("blocks") or []
    if not blocks:
        failures.append({"level": "schema", "rule": "blocks_empty", "detail": "blocks 为空"})
    table_numbers: list[int] = []
    figure_numbers: list[int] = []
    for index, block in enumerate(blocks):
        kind = block.get("type")
        where = f"blocks[{index}]({kind})"
        if kind not in ALLOWED_BLOCK_TYPES:
            failures.append({"level": "schema", "rule": "block_type", "detail": where})
            continue
        if kind == "heading":
            level = block.get("level")
            if level not in (1, 2, 3):
                failures.append({"level": "schema", "rule": "heading_level", "detail": where})
            if not str(block.get("text") or "").strip():
                failures.append({"level": "schema", "rule": "heading_text", "detail": where})
            if re.match(r"^[一二三四五六七八九十]+、", str(block.get("text") or "")):
                failures.append(
                    {"level": "schema", "rule": "manual_numbering", "detail": f"{where} 手写章节编号"}
                )
        elif kind in ("paragraph", "callout"):
            if not str(block.get("text") or "").strip():
                failures.append({"level": "schema", "rule": "empty_text", "detail": where})
        elif kind == "list":
            if not block.get("items"):
                failures.append({"level": "schema", "rule": "empty_list", "detail": where})
        elif kind == "table":
            columns = block.get("columns") or []
            rows = block.get("rows") or []
            if not block.get("caption") or not block.get("source"):
                failures.append({"level": "schema", "rule": "table_caption_source", "detail": where})
            if not columns:
                failures.append({"level": "schema", "rule": "table_columns", "detail": where})
            for column in columns:
                if column.get("align") not in ("left", "right"):
                    failures.append({"level": "schema", "rule": "table_align", "detail": where})
                if to_float(column.get("width_cm")) is None or to_float(column.get("width_cm")) <= 0:
                    failures.append({"level": "schema", "rule": "table_width", "detail": where})
            for row in rows:
                if len(row) != len(columns):
                    failures.append({"level": "schema", "rule": "table_row_width", "detail": where})
                    break
            match = re.match(r"表\s*(\d+)", str(block.get("caption") or ""))
            table_numbers.append(int(match.group(1)) if match else -1)
        elif kind == "figure":
            src = str(block.get("src") or "")
            if not src or not block.get("caption") or not block.get("source"):
                failures.append({"level": "schema", "rule": "figure_fields", "detail": where})
            else:
                path = (content_dir / src).resolve()
                if content_dir.resolve() not in path.parents:
                    failures.append({"level": "schema", "rule": "figure_path", "detail": src})
                elif not path.is_file():
                    failures.append({"level": "schema", "rule": "figure_missing", "detail": src})
                else:
                    svg = path.read_text(encoding="utf-8")
                    if any(pattern.search(svg) for pattern in SVG_FORBIDDEN):
                        failures.append({"level": "schema", "rule": "figure_unsafe", "detail": src})
            match = re.match(r"图\s*(\d+)", str(block.get("caption") or ""))
            figure_numbers.append(int(match.group(1)) if match else -1)
        elif kind == "data_note":
            if not any(block.get(key) for key in ("source", "scope", "period", "limitations")):
                failures.append({"level": "schema", "rule": "data_note_empty", "detail": where})

    for text in _iter_strings(blocks):
        for token in PLACEHOLDER_TOKENS:
            if token in text:
                failures.append({"level": "schema", "rule": "placeholder", "detail": f"命中占位标记：{token}"})
                break
    if table_numbers and table_numbers != list(range(1, len(table_numbers) + 1)):
        failures.append(
            {"level": "schema", "rule": "table_numbering", "detail": f"表号不连续：{table_numbers}"}
        )
    if figure_numbers and figure_numbers != list(range(1, len(figure_numbers) + 1)):
        failures.append(
            {"level": "schema", "rule": "figure_numbering", "detail": f"图号不连续：{figure_numbers}"}
        )
    return failures


def expected_chapters(materials: Materials) -> list[str]:
    """按缺项清单推导应当出现的章顺序。

    固定结构：执行摘要（摘要区，不占章节编号）→ 五个监测章节（缺项时删除）→
    结论与建议 → 方法论与数据口径附录。
    """
    chapters = [SUMMARY_CHAPTER]
    chapters.append("区域产业概况")
    national, local = policies(materials)
    if materials.available("ch4_policy") and (national or local):
        chapters.append("产业政策")
    chapters.append("产业活跃度监测")
    if materials.available("ch3_benchmark") and (materials.ch04.get("ranking_rows") or []):
        chapters.append("区域对标分析")
    if materials.available("ch5_company_news") and opinions(materials):
        chapters.append("重点企业动向")
    chapters.append(CONCLUSION_CHAPTER)
    chapters.append(APPENDIX_CHAPTER)
    return chapters


def has_summary(materials: Materials) -> bool:
    """执行摘要是否应当出现：与 `insight_enhanced` 的生成条件保持一致。"""
    from insight_materials import composite_dimension

    composite = composite_dimension(materials)
    return to_float(composite.get("评分", materials.coords.get("score"))) is not None


def check_structure(content: dict[str, Any], materials: Materials) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    blocks = content.get("blocks") or []
    headings: list[str] = []
    sub_headings: list[str] = []
    current_chapter: str | None = None
    sourced: dict[str, int] = {}
    for block in blocks:
        kind = block.get("type")
        if kind == "heading":
            if int(block.get("level", 1)) == 1:
                current_chapter = str(block.get("text") or "")
                headings.append(current_chapter)
                sourced.setdefault(current_chapter, 0)
            else:
                sub_headings.append(str(block.get("text") or ""))
        elif kind in ("table", "figure") and current_chapter:
            if str(block.get("source") or "").strip():
                sourced[current_chapter] = sourced.get(current_chapter, 0) + 1
            else:
                failures.append(
                    {
                        "level": "structure",
                        "rule": "missing_source",
                        "detail": f"{current_chapter} 下的 {kind} 缺少来源",
                    }
                )
    expected = expected_chapters(materials)
    if not has_summary(materials):
        expected = [chapter for chapter in expected if chapter != SUMMARY_CHAPTER]
    if headings != expected:
        failures.append(
            {
                "level": "structure",
                "rule": "chapter_order",
                "detail": f"实际章节 {headings} 与期望 {expected} 不一致",
            }
        )
    for section, heading in SECTION_HEADINGS.items():
        if not materials.available(section) and heading in sub_headings + headings:
            failures.append(
                {
                    "level": "structure",
                    "rule": "deleted_section_present",
                    "detail": f"{section} 已标记删除，但正文仍出现「{heading}」",
                }
            )
    for chapter, count in sourced.items():
        if count == 0:
            failures.append(
                {
                    "level": "structure",
                    "rule": "chapter_without_source",
                    "detail": f"章节「{chapter}」没有任何带来源的表格或图形",
                }
            )
    return failures


# ------------------------------------------------------------------ 合规词
def _narrative_texts(blocks: Sequence[dict[str, Any]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """返回 (阻断扫描文本, 提示扫描文本)。

    `data_note`、`_compliance_exempt`（平台等级定义表）与 `_enhanced_analysis`
    （补充分析建议要求的分析性表述）都不参与禁用词扫描。
    """
    blocking: list[tuple[str, str]] = []
    warning: list[tuple[str, str]] = []
    for index, block in enumerate(blocks):
        if (
            block.get("_compliance_exempt")
            or block.get(ENHANCED_FLAG)
            or block.get("type") == "data_note"
        ):
            continue
        kind = block.get("type")
        where = f"blocks[{index}]({kind})"
        if kind in ("paragraph", "callout"):
            blocking.append((where, str(block.get("text") or "")))
        elif kind == "list":
            for item in block.get("items") or []:
                blocking.append((where, str(item)))
        elif kind == "table":
            blocking.append((where, str(block.get("caption") or "")))
            blocking.append((where, str(block.get("source") or "")))
            for row in block.get("rows") or []:
                for cell in row:
                    warning.append((where, str(cell)))
        elif kind == "figure":
            blocking.append((where, str(block.get("caption") or "")))
            blocking.append((where, str(block.get("source") or "")))
    return blocking, warning


def check_compliance(content: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    blocking_texts, warning_texts = _narrative_texts(content.get("blocks") or [])
    failures: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for where, text in blocking_texts:
        for word in find_forbidden(text):
            failures.append(
                {"level": "compliance", "rule": "forbidden_word", "detail": f"{where} 命中禁用词「{word}」"}
            )
    for where, text in warning_texts:
        for word in find_forbidden(text):
            warnings.append(
                {"level": "compliance", "rule": "forbidden_word_cell", "detail": f"{where} 表格文本命中「{word}」"}
            )
    return failures, warnings


# ------------------------------------------------------------------ 内部标识
def _visible_texts(blocks: Sequence[dict[str, Any]]) -> Iterable[tuple[str, str]]:
    """全部会出现在制品里的文本，含数据说明与增强分析块。"""
    for index, block in enumerate(blocks):
        kind = block.get("type")
        where = f"blocks[{index}]({kind})"
        if kind in ("paragraph", "callout", "heading"):
            yield where, str(block.get("text") or "")
        elif kind == "list":
            for item in block.get("items") or []:
                yield where, str(item)
        elif kind in ("table", "figure"):
            yield where, str(block.get("caption") or "")
            yield where, str(block.get("source") or "")
            for row in block.get("rows") or []:
                for cell in row:
                    yield where, str(cell)
        elif kind == "data_note":
            for key, value in block.items():
                if key == "type":
                    continue
                for text in _iter_strings(value):
                    yield where, text


def check_internal_names(content: dict[str, Any]) -> list[dict[str, Any]]:
    """报告正文、表格、图注与数据说明都不得出现技能名与工具英文名。"""
    failures: list[dict[str, Any]] = []
    meta = content.get("meta") or {}
    for key in ("title", "subtitle", "header_title", "scope", "author"):
        value = meta.get(key)
        if isinstance(value, str):
            for token in find_internal_names(value):
                failures.append(
                    {
                        "level": "compliance",
                        "rule": "internal_name_leak",
                        "detail": f"meta.{key} 出现内部名称「{token}」",
                    }
                )
    for where, text in _visible_texts(content.get("blocks") or []):
        for token in find_internal_names(text):
            failures.append(
                {
                    "level": "compliance",
                    "rule": "internal_name_leak",
                    "detail": f"{where} 出现内部名称「{token}」",
                }
            )
    return failures


# ------------------------------------------------------------------ 数字回溯
def _scalar_numbers(value: Any) -> set[float]:
    """标量或字符串里的数字（含四舍五入变体，覆盖展示格式差异）。"""
    out: set[float] = set()
    if isinstance(value, bool):
        return out
    if isinstance(value, (int, float)):
        _add_variants(float(value), out)
        return out
    if isinstance(value, str):
        for token in TOKEN_PATTERN.findall(value):
            number = to_float(token.rstrip("%").replace(",", ""))
            if number is not None:
                _add_variants(number, out)
        for token in SIGNED_TOKEN_PATTERN.findall(value):
            number = to_float(token.lstrip(NEGATIVE_SIGNS).rstrip("%").replace(",", ""))
            if number is not None:
                _add_variants(-number, out)
    return out


def _add_variants(value: float, bucket: set[float]) -> None:
    bucket.add(round(value, 2))
    bucket.add(round(value, 1))
    bucket.add(round(value, 0))


def _add_derived_from_set(values: set[float], bucket: set[float]) -> None:
    """同一行内的两两比值与百分比，作为合法派生值（限制规模避免爆炸）。"""
    ordered = sorted(values)[:MAX_PAIRWISE_SCALARS]
    for numerator in ordered:
        for denominator in ordered:
            if denominator == 0:
                continue
            ratio = numerator / denominator
            bucket.add(round(ratio, 2))
            bucket.add(round(ratio * 100.0, 1))
            bucket.add(round(ratio * 100.0, 2))


def _collect_numbers(value: Any, bucket: set[float]) -> None:
    """递归收集材料中的全部数字、行内派生值与列表合计。"""
    if isinstance(value, bool):
        return
    if isinstance(value, (int, float, str)):
        bucket |= _scalar_numbers(value)
        return
    if isinstance(value, dict):
        scalars: set[float] = set()
        for item in value.values():
            if isinstance(item, (dict, list)):
                _collect_numbers(item, bucket)
            else:
                scalars |= _scalar_numbers(item)
        bucket |= scalars
        _add_derived_from_set(scalars, bucket)
        return
    if isinstance(value, list):
        scalars = set()
        for item in value:
            if isinstance(item, (dict, list)):
                _collect_numbers(item, bucket)
            else:
                scalars |= _scalar_numbers(item)
        bucket |= scalars
        if scalars:
            bucket.add(round(sum(scalars), 2))
        _add_derived_from_set(scalars, bucket)


def build_allowed_numbers(materials: Materials, derived_values: Sequence[float] | None = None) -> set[float]:
    allowed: set[float] = set()
    for chapter in materials.chapters.values():
        _collect_numbers(chapter, allowed)
    _collect_numbers(materials.tree, allowed)
    _collect_numbers(materials.policy_details, allowed)
    # 口径字段（产业编码、地区编码、截至日）与可选补充数据同样是合法数字来源。
    _collect_numbers(materials.scope, allowed)
    _collect_numbers(materials.optional, allowed)
    # 附录引用的重点分析方向框架来自已提交的兄弟技能参考文件，表格来源已注明。
    try:
        framework = load_framework_focus(
            materials.scope.get("industry_code") or "", materials.industry_name
        )
    except SkillDependencyError:  # pragma: no cover - 框架不可读时按缺失处理
        framework = {}
    if framework:
        _collect_numbers(framework, allowed)
    for value in derived_values or []:
        number = to_float(value)
        if number is not None:
            _add_variants(number, allowed)
    years, consts = _validator_constants()
    allowed |= years | consts | {float(value) for value in STRUCTURAL_CONSTANTS}
    allowed |= {float(value) for value in PLATFORM_MODEL_CONSTANTS}
    return allowed


CAPTION_NUMBER_PATTERN = re.compile(r"^[图表]\s*\d+\s*")


def _scan_texts(blocks: Sequence[dict[str, Any]]) -> list[tuple[str, str]]:
    """数字回溯扫描文本：增强分析块照常扫描，只有等级定义表与数据说明豁免。"""
    texts: list[tuple[str, str]] = []
    for index, block in enumerate(blocks):
        if block.get("_compliance_exempt") or block.get("type") == "data_note":
            continue
        kind = block.get("type")
        where = f"blocks[{index}]({kind})"
        if kind in ("paragraph", "callout"):
            texts.append((where, str(block.get("text") or "")))
        elif kind == "list":
            for item in block.get("items") or []:
                texts.append((where, str(item)))
        elif kind == "table":
            # 表号/图号是结构性编号，不参与数字回溯。
            texts.append((where, CAPTION_NUMBER_PATTERN.sub("", str(block.get("caption") or ""))))
            texts.append((where, str(block.get("source") or "")))
            columns = block.get("columns") or []
            index_columns = {
                position
                for position, column in enumerate(columns)
                if str(column.get("label") or "") in INDEX_COLUMN_LABELS
            }
            for row in block.get("rows") or []:
                for position, cell in enumerate(row):
                    if position in index_columns:
                        continue
                    texts.append((where, str(cell)))
        elif kind == "figure":
            texts.append((where, CAPTION_NUMBER_PATTERN.sub("", str(block.get("caption") or ""))))
            texts.append((where, str(block.get("source") or "")))
    return texts


def check_numbers(
    content: dict[str, Any],
    allowed: set[float],
    *,
    max_seq: int = 0,
) -> list[dict[str, Any]]:
    years, consts = _validator_constants()
    exempt = years | consts | {float(value) for value in STRUCTURAL_CONSTANTS}
    failures: list[dict[str, Any]] = []
    for where, text in _scan_texts(content.get("blocks") or []):
        cleaned = ISO_DATE_PATTERN.sub(" ", text)
        cleaned = CN_DATE_PATTERN.sub(" ", cleaned)
        tokens: list[tuple[str, bool]] = []
        for match in TOKEN_PATTERN.finditer(cleaned):
            start = match.start()
            signed = start > 0 and cleaned[start - 1] in NEGATIVE_SIGNS
            if signed:
                continue  # 带符号数字由下一轮扫描处理
            tokens.append((match.group(0), False))
        for match in SIGNED_TOKEN_PATTERN.finditer(cleaned):
            tokens.append((match.group(0), True))
        for token, signed in tokens:
            percent = token.endswith("%")
            raw = token.lstrip(NEGATIVE_SIGNS).rstrip("%").replace(",", "")
            try:
                value = round(float(raw), 2)
            except ValueError:  # pragma: no cover - 正则保证可解析
                continue
            if signed:
                value = -value
            if not percent and (value in exempt or value in years):
                continue
            if not percent and max_seq and 1 <= value <= max_seq:
                continue
            if value in allowed:
                continue
            failures.append(
                {
                    "level": "number_trace",
                    "rule": "number_trace",
                    "detail": f"{where} 数字「{token}」无法回溯到采集材料或派生值",
                }
            )
    return failures


# ------------------------------------------------------------------ 编排
def validate(
    work_dir: Path,
    content_dir: Path,
    *,
    report_path: Path | None = None,
    materials: Materials | None = None,
) -> dict[str, Any]:
    """执行全部校验并写出 validation_report.json。"""
    data = materials or load_materials(work_dir)
    content_path = content_dir / CONTENT_FILE
    if not content_path.is_file():
        report = {
            "passed": False,
            "failures": [{"level": "schema", "rule": "content_missing", "detail": str(content_path)}],
            "warnings": [],
            "checks": {},
        }
        write_json(report_path or (content_dir / VALIDATION_FILE), report)
        return report

    content = json.loads(content_path.read_text(encoding="utf-8"))
    plan_path = content_dir / CONTENT_PLAN_FILE
    plan = json.loads(plan_path.read_text(encoding="utf-8")) if plan_path.is_file() else {}
    derived = plan.get("derived_values") or []

    region = run_region_checks(data)
    schema_failures = check_schema(content, content_dir)
    structure_failures = check_structure(content, data)
    compliance_failures, compliance_warnings = check_compliance(content)
    internal_name_failures = check_internal_names(content)
    allowed = build_allowed_numbers(data, derived)
    # 序号列已按列名排除扫描，因此不再额外豁免小整数，保持回溯严格。
    number_failures = check_numbers(content, allowed, max_seq=0)

    failures = (
        region["failures"]
        + schema_failures
        + structure_failures
        + compliance_failures
        + internal_name_failures
        + number_failures
    )
    warnings = compliance_warnings
    blocks = content.get("blocks") or []
    report = {
        "passed": not failures,
        "failures": failures,
        "warnings": warnings,
        "checks": {
            "region_checks": region["checks"],
            "schema": len(schema_failures),
            "structure": len(structure_failures),
            "compliance": len(compliance_failures),
            "internal_names": len(internal_name_failures),
            "number_trace": len(number_failures),
        },
        "content": {
            "chapters": [
                str(block.get("text"))
                for block in blocks
                if block.get("type") == "heading" and int(block.get("level", 1)) == 1
            ],
            "tables": sum(1 for block in blocks if block.get("type") == "table"),
            "figures": sum(1 for block in blocks if block.get("type") == "figure"),
            "dropped": plan.get("dropped") or [],
        },
        "allowed_number_count": len(allowed),
    }
    write_json(report_path or (content_dir / VALIDATION_FILE), report)
    return report
