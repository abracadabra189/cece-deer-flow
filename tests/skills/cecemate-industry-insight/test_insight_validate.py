"""交付前校验：自检复核、结构、合规词与数字回溯。"""

from __future__ import annotations

import json
from pathlib import Path

import _insight_helpers as helpers
from insight_content import CONTENT_FILE, ENHANCED_FLAG, build_content
from insight_editorial import build_editorial
from insight_materials import load_materials
from insight_validate import (
    _visible_texts,
    build_allowed_numbers,
    check_compliance,
    check_internal_names,
    check_numbers,
    check_schema,
    check_structure,
    expected_chapters,
    rebuild_bundle,
    run_region_checks,
    validate,
)
from insight_text import find_internal_names, scrub_internal_names


def prepare(tmp_path: Path) -> tuple[Path, Path]:
    work = tmp_path / "work"
    content_dir = work / "content"
    helpers.collect_workdir(work)
    materials = load_materials(work)
    editorial = build_editorial(work, materials=materials)
    build_content(
        materials,
        editorial["editorial"],
        content_dir=content_dir,
        derived_values=editorial["derived"],
    )
    return work, content_dir


def load_content(content_dir: Path) -> dict:
    return json.loads((content_dir / CONTENT_FILE).read_text(encoding="utf-8"))


def write_content(content_dir: Path, content: dict) -> None:
    (content_dir / CONTENT_FILE).write_text(
        json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def plain_paragraph(content: dict) -> dict:
    """取第一个既非豁免也非增强的正文段落。"""
    return next(
        block
        for block in content["blocks"]
        if block["type"] == "paragraph"
        and not block.get("_compliance_exempt")
        and not block.get(ENHANCED_FLAG)
    )


def plain_table(content: dict) -> dict:
    return next(
        block
        for block in content["blocks"]
        if block["type"] == "table"
        and not block.get("_compliance_exempt")
        and not block.get(ENHANCED_FLAG)
    )


def test_built_content_passes_every_gate(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    report = validate(work, content_dir, report_path=tmp_path / "validation_report.json")

    assert report["passed"] is True, report["failures"]
    assert report["failures"] == []
    assert report["checks"]["region_checks"]["passed"] is True
    assert report["content"]["chapters"] == expected_chapters(load_materials(work))
    assert report["content"]["tables"] >= 15
    assert report["content"]["figures"] >= 10
    assert (tmp_path / "validation_report.json").is_file()


def test_region_checks_are_recomputed_from_materials(tmp_path: Path) -> None:
    work, _ = prepare(tmp_path)
    materials = load_materials(work)
    result = run_region_checks(materials)

    assert result["failures"] == []
    assert sorted(result["checks"]["deleted_sections"]) == sorted(materials.deleted)
    bundle = rebuild_bundle(materials)
    assert bundle["portrait_local"]["company_total"] == 22587
    assert bundle["portrait_national"]["company_total"] == 200000
    assert bundle["tree_local"]["nodes"][0]["path_length"] == 1


def test_forbidden_word_in_a_paragraph_blocks_but_exempt_table_does_not(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    plain_paragraph(content)["text"] += "上游环节偏弱，存在明显短板。"

    failures, warnings = check_compliance(content)
    assert any(item["rule"] == "forbidden_word" for item in failures)
    assert {item["detail"].split("「")[1].split("」")[0] for item in failures} >= {"偏弱", "短板"}
    assert warnings == []  # 等级定义表已豁免，不产生提示


def test_forbidden_word_in_a_table_cell_is_only_a_warning(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    plain_table(content)["rows"][0][0] = "建议加快推进"

    failures, warnings = check_compliance(content)
    assert failures == []
    assert any(item["rule"] == "forbidden_word_cell" for item in warnings)


def test_enhanced_blocks_are_exempt_from_forbidden_words_only(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    enhanced = next(block for block in content["blocks"] if block.get(ENHANCED_FLAG))
    assert enhanced["type"] in ("paragraph", "list", "table")
    enhanced_text = (
        enhanced["text"] if "text" in enhanced else enhanced["caption"]
    )
    enhanced_text += "短板明显，建议加快布局。"
    if "text" in enhanced:
        enhanced["text"] = enhanced_text
    else:
        enhanced["caption"] = enhanced_text

    failures, _ = check_compliance(content)
    assert failures == [], "增强分析块不参与禁用词扫描"

    # 数字回溯照常生效：写入无法回溯的数字必须阻断。
    enhanced["text" if "text" in enhanced else "caption"] += "另有 987,654 家企业。"
    allowed = build_allowed_numbers(load_materials(work))
    number_failures = check_numbers(content, allowed)
    assert any("987,654" in item["detail"] for item in number_failures)


def test_enhanced_blocks_still_require_sources(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    table = next(
        block
        for block in content["blocks"]
        if block["type"] == "table" and block.get(ENHANCED_FLAG)
    )
    table["source"] = ""
    failures = check_structure(content, load_materials(work))
    assert any(item["rule"] == "missing_source" for item in failures)


def test_untraceable_number_blocks(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    plain_paragraph(content)["text"] += "另有 987,654 家企业。"

    allowed = build_allowed_numbers(load_materials(work))
    failures = check_numbers(content, allowed)
    assert any("987,654" in item["detail"] for item in failures)

    write_content(content_dir, content)
    report = validate(work, content_dir, report_path=tmp_path / "r.json")
    assert report["passed"] is False
    assert any(item["rule"] == "number_trace" for item in report["failures"])


def test_numbers_from_platform_text_are_traceable(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    materials = load_materials(work)
    allowed = build_allowed_numbers(materials)
    # 政策摘要里的金额与平台原文中的字符串数字都应进入允许集合。
    assert 2026.0 in allowed
    assert 22587.0 in allowed
    assert 92.59 in allowed
    assert 1000000.0 in allowed  # 注册资本字符串中的数字
    # 口径字段与可选补充数据同样是合法数字来源。
    assert 310000.0 in allowed
    assert 1084.0 in allowed  # 专利样本总数
    # 方法常量（分位点与注册资本门槛）已登记为派生值。
    for constant in (25.0, 50.0, 75.0, 500.0, 1000.0, 3000.0):
        assert constant in allowed


def test_missing_source_and_numbering_gap_block(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    table = plain_table(content)
    table["source"] = ""
    table["caption"] = "表 99　编号跳跃"

    schema_failures = check_schema(content, content_dir)
    structure_failures = check_structure(content, load_materials(work))
    assert any(item["rule"] == "table_numbering" for item in schema_failures)
    assert any(item["rule"] == "missing_source" for item in structure_failures)


def test_expected_chapters_cover_summary_conclusions_and_appendix(tmp_path: Path) -> None:
    work, _ = prepare(tmp_path)
    materials = load_materials(work)
    chapters = expected_chapters(materials)
    assert chapters[0] == "执行摘要"
    assert chapters[-2:] == ["结论与建议", "附录：方法论与数据口径"]
    assert chapters[1:-2] == [
        "区域产业概况",
        "产业政策",
        "产业活跃度监测",
        "区域对标分析",
        "重点企业动向",
    ]


def test_deleted_section_heading_blocks(tmp_path: Path) -> None:
    work, content_dir = prepare(tmp_path)
    materials = load_materials(work)
    materials.deleted.add("ch2_financing")
    content = load_content(content_dir)

    failures = check_structure(content, materials)
    assert any(item["rule"] == "deleted_section_present" for item in failures)


def test_schema_rejects_placeholders_and_unknown_blocks(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    content["blocks"].append({"type": "metrics", "items": []})
    content["blocks"].append({"type": "paragraph", "text": "待补充 {{TITLE}}"})

    failures = check_schema(content, content_dir)
    rules = {item["rule"] for item in failures}
    assert "block_type" in rules
    assert "placeholder" in rules


def test_schema_rejects_unsafe_figure(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)
    figure = next(block for block in content["blocks"] if block["type"] == "figure")
    path = content_dir / figure["src"]
    path.write_text("<svg><script>alert(1)</script></svg>", encoding="utf-8")

    failures = check_schema(content, content_dir)
    assert any(item["rule"] == "figure_unsafe" for item in failures)


def test_validation_reports_missing_content_instead_of_crashing(tmp_path: Path) -> None:
    report = validate(tmp_path / "empty-work", tmp_path / "empty-content", report_path=tmp_path / "r.json")
    assert report["passed"] is False
    assert report["failures"][0]["rule"] == "content_missing"


def test_internal_names_are_detected_and_scrubbed() -> None:
    assert find_internal_names("调用 get_industry_detail 接口") == ["get_industry_detail"]
    assert find_internal_names("按 industry-insight-report 框架") == ["industry-insight-report"]
    assert find_internal_names("通过 MCP 服务取数") == ["MCP"]
    assert find_internal_names("取数服务 industry 超时") == ["industry"]
    assert find_internal_names("产业链覆盖上游、中游、下游环节") == []

    scrubbed = scrub_internal_names("取数服务 industry（find_companies）：超时")
    assert "industry" not in scrubbed
    assert "find_companies" not in scrubbed


def test_built_content_carries_no_internal_names(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)

    assert check_internal_names(content) == []
    # 只看会出现在制品里的文本值，JSON 键名（下划线字段名）不属于生成内容。
    texts = [text for _, text in _visible_texts(content["blocks"])]
    texts += [str(content["meta"].get(key) or "") for key in ("title", "subtitle", "header_title", "scope", "author")]
    assert find_internal_names("\n".join(texts)) == []


def test_internal_name_in_body_and_data_note_blocks(tmp_path: Path) -> None:
    _, content_dir = prepare(tmp_path)
    content = load_content(content_dir)

    content["blocks"].append({"type": "paragraph", "text": "本节数据来自 get_industry_detail 接口。"})
    failures = check_internal_names(content)
    assert failures and all(item["rule"] == "internal_name_leak" for item in failures)

    note = next(block for block in content["blocks"] if block["type"] == "data_note")
    note["limitations"] = ["产业数据服务（get_industry_innovation）：超时"]
    assert any("data_note" in item["detail"] for item in check_internal_names(content))

    content["meta"]["title"] = "上海市集成电路产业洞察报告（cecemate-format）"
    assert any("meta.title" in item["detail"] for item in check_internal_names(content))
