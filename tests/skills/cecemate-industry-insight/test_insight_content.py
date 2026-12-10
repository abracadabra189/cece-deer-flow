"""规范化内容构建：摘要 + 五章 + 结论与附录、图表编号、缺模块删节与增强分析块。"""

from __future__ import annotations

import json
import re
from pathlib import Path

import _insight_helpers as helpers
from insight_content import CONTENT_FILE, CONTENT_PLAN_FILE, ENHANCED_FLAG, build_content
from insight_editorial import build_editorial
from insight_materials import load_materials

# 执行摘要使用摘要区标题，不占正文章节编号；结论与附录固定在正文末尾。
FULL_CHAPTERS = [
    "执行摘要",
    "区域产业概况",
    "产业政策",
    "产业活跃度监测",
    "区域对标分析",
    "重点企业动向",
    "结论与建议",
    "附录：方法论与数据口径",
]


def prepare(tmp_path: Path, spec: dict | None = None) -> tuple[Path, Path, dict]:
    work = tmp_path / "work"
    content_dir = work / "content"
    helpers.collect_workdir(work, spec)
    materials = load_materials(work)
    editorial = build_editorial(work, materials=materials)
    result = build_content(
        materials,
        editorial["editorial"],
        content_dir=content_dir,
        derived_values=editorial["derived"],
    )
    return work, content_dir, result


def level1_headings(result: dict) -> list[str]:
    return [
        block["text"]
        for block in result["content"]["blocks"]
        if block["type"] == "heading" and block["level"] == 1
    ]


def test_content_follows_the_summary_chapter_structure(tmp_path: Path) -> None:
    _, content_dir, result = prepare(tmp_path)
    content = result["content"]

    assert content["schema"] == "cecemate-content/v1"
    assert content["meta"]["title"] == "上海市集成电路产业洞察报告"
    assert content["meta"]["date"] == "2026-12-07"
    assert content["meta"]["author"] == "中经社行业洞察系统"
    assert "XHICC" not in json.dumps(content["meta"], ensure_ascii=False)
    assert "310000" not in json.dumps(content["meta"], ensure_ascii=False)

    assert level1_headings(result) == FULL_CHAPTERS
    assert result["plan"]["chapters"] == FULL_CHAPTERS
    assert (content_dir / CONTENT_FILE).is_file()
    assert (content_dir / CONTENT_PLAN_FILE).is_file()

    # 执行摘要走摘要区，附录不消耗章节号。
    summary = next(
        block
        for block in content["blocks"]
        if block["type"] == "heading" and block["text"] == "执行摘要"
    )
    assert summary["region"] == "summary"
    appendix = next(
        block
        for block in content["blocks"]
        if block["type"] == "heading" and block["text"] == "附录：方法论与数据口径"
    )
    assert appendix["numbered"] is False


def test_tables_and_figures_are_numbered_sequentially(tmp_path: Path) -> None:
    _, content_dir, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]

    table_numbers = [
        int(re.match(r"表\s*(\d+)", block["caption"]).group(1))
        for block in blocks
        if block["type"] == "table"
    ]
    figure_numbers = [
        int(re.match(r"图\s*(\d+)", block["caption"]).group(1))
        for block in blocks
        if block["type"] == "figure"
    ]
    assert table_numbers == list(range(1, len(table_numbers) + 1))
    assert figure_numbers == list(range(1, len(figure_numbers) + 1))
    assert result["plan"]["tables"] == len(table_numbers)
    assert result["plan"]["figures"] == len(figure_numbers)

    for block in blocks:
        if block["type"] == "table":
            assert block["source"]
            assert all(column["width_cm"] > 0 for column in block["columns"])
            assert all(len(row) == len(block["columns"]) for row in block["rows"])
        if block["type"] == "figure":
            assert block["source"]
            path = content_dir / block["src"]
            assert path.is_file()
            svg = path.read_text(encoding="utf-8")
            assert svg.startswith("<svg")
            assert "<script" not in svg.lower()
            assert "foreignobject" not in svg.lower()


def test_each_svg_is_written_once_and_reused_by_every_format(tmp_path: Path) -> None:
    _, content_dir, result = prepare(tmp_path)
    sources = [block["src"] for block in result["content"]["blocks"] if block["type"] == "figure"]

    assert len(sources) == len(set(sources))
    written = sorted(path.name for path in (content_dir / "figures").glob("*.svg"))
    assert written == sorted(Path(src).name for src in sources)
    assert "l1_structure.svg" in written
    assert "chain_tree.svg" in written
    assert "six_dims.svg" in written


def test_missing_modules_delete_sections_and_renumber(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    empty = {"response": {"状态码": "查询无数据", "数据": {}}}
    spec["responses"]["get_industry_policy_list"] = empty
    spec["responses"]["search_opinion_events"] = {"error": "knowledge 服务未启动"}
    spec["responses"]["get_industry_financing_overview"] = empty
    spec["responses"]["get_industry_financing_trend"] = empty
    spec["responses"]["get_industry_financing_events"] = empty
    spec["responses"]["get_industry_investors"] = empty

    _, _, result = prepare(tmp_path, spec)
    blocks = result["content"]["blocks"]
    headings = [block["text"] for block in blocks if block["type"] == "heading" and block["level"] == 1]
    sub_headings = [block["text"] for block in blocks if block["type"] == "heading" and block["level"] == 2]

    assert headings == [
        "执行摘要",
        "区域产业概况",
        "产业活跃度监测",
        "区域对标分析",
        "结论与建议",
        "附录：方法论与数据口径",
    ]
    assert "产业政策" not in headings
    assert "重点企业动向" not in headings
    assert "资金活跃度" not in sub_headings

    table_numbers = [
        int(re.match(r"表\s*(\d+)", block["caption"]).group(1))
        for block in blocks
        if block["type"] == "table"
    ]
    assert table_numbers == list(range(1, len(table_numbers) + 1))

    text = json.dumps(blocks, ensure_ascii=False)
    for placeholder in ("暂无数据", "数据缺失", "待补充", "占位"):
        assert placeholder not in text

    dropped = {item["key"] for item in result["plan"]["dropped"]}
    assert {"ch4_policy", "ch5_company_news", "ch2_financing"} <= dropped


def test_grade_definition_table_is_marked_exempt(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    exempt = [
        block
        for block in result["content"]["blocks"]
        if block.get("_compliance_exempt") is True
    ]
    assert len(exempt) == 1
    assert "等级说明" in exempt[0]["caption"]
    assert any("薄弱" in cell for row in exempt[0]["rows"] for cell in row)


def test_data_note_discloses_missing_modules(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    notes = [block for block in result["content"]["blocks"] if block["type"] == "data_note"]
    assert len(notes) == 1
    note = notes[0]
    assert note["source"] == "中经社行业洞察系统"
    assert note["scope"] == "上海市集成电路产业"
    assert "数据截至 2026-12-07" == note["period"]
    joined = "；".join(note["limitations"])
    assert "人才活跃度" in joined
    assert "跨接口企业数存在口径差异" in joined


def test_financing_scope_notes_are_listed(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    lists = [block for block in result["content"]["blocks"] if block["type"] == "list"]
    assert lists
    items = next(
        block["items"]
        for block in lists
        if any(str(item).startswith("统计期间：") for item in block["items"])
    )
    assert any(item.startswith("统计期间：2026-01-01") for item in items)
    assert any("活跃投资机构" in item for item in items)


# ------------------------------------------------------------------ 增强分析块
def test_executive_summary_carries_judgment_support_and_findings(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]
    summary_index = next(
        index
        for index, block in enumerate(blocks)
        if block["type"] == "heading" and block["text"] == "执行摘要"
    )
    body_index = next(
        index
        for index, block in enumerate(blocks)
        if block["type"] == "heading" and block["text"] == "区域产业概况"
    )
    summary_blocks = blocks[summary_index + 1 : body_index]
    assert summary_blocks, "执行摘要后应有内容块"

    judgment = next(
        block["text"]
        for block in summary_blocks
        if block["type"] == "paragraph" and block["text"].startswith("总体判断：")
    )
    assert "92.59 分" in judgment
    assert "排名第 1" in judgment
    assert "总体格局" in judgment

    support = next(
        block for block in summary_blocks if block["type"] == "list" and any("评分与位次：" in item for item in block["items"])
    )
    joined = "".join(support["items"])
    for label in ("评分与位次：", "结构：", "创新：", "资本与政策："):
        assert label in joined

    findings = next(
        block for block in summary_blocks if block["type"] == "list" and any("评分结构分化" in item for item in block["items"])
    )
    assert 3 <= len(findings["items"]) <= 5

    table = next(block for block in summary_blocks if block["type"] == "table")
    assert table[ENHANCED_FLAG] is True
    assert "核心指标一览" in table["caption"]


def test_every_enhanced_block_is_flagged(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]
    flagged = [block for block in blocks if block.get(ENHANCED_FLAG) is True]
    assert flagged, "应存在增强分析块"
    for block in flagged:
        assert block["type"] in ("paragraph", "list", "table", "callout")
        assert block.get("_compliance_exempt") is not True


def test_policy_table_matches_the_workbook_sheet2_columns(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    table = next(
        block
        for block in result["content"]["blocks"]
        if block["type"] == "table" and block.get(ENHANCED_FLAG) and "政策环境" in block["caption"]
    )
    assert [column["label"] for column in table["columns"]] == [
        "序号",
        "政策名称",
        "发文单位",
        "发布时间",
        "政策层级",
        "政策关键句摘录（3—5 句）",
    ]
    assert table["rows"][0][0] == "1"
    assert table["rows"][0][1].startswith("《")
    assert "支持集成电路设计" in table["rows"][0][5]


def test_score_analysis_explains_six_dimensions_and_benchmarks_peers(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]
    text = "".join(block["text"] for block in blocks if block["type"] == "paragraph")
    assert "共 6 个分项维度" in text
    for dimension in ("产业规模", "优质企业", "创新能力", "融资能力", "产业效益", "成长能力"):
        assert f"{dimension} " in text
    assert "维度最强" in text and "维度相对最弱" in text

    table = next(
        block
        for block in blocks
        if block["type"] == "table" and block.get(ENHANCED_FLAG) and "六维评分对标" in block["caption"]
    )
    labels = [column["label"] for column in table["columns"]]
    assert labels[0] == "维度"
    assert labels[1] == "上海市"
    assert "深圳市" in labels
    assert table["rows"][0][0] == "综合评分"
    assert any("同层级地区" in block["text"] for block in blocks if block["type"] == "paragraph")


def test_conclusions_and_appendix_close_the_report(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]
    conclusion_index = next(
        index
        for index, block in enumerate(blocks)
        if block["type"] == "heading" and block["text"] == "结论与建议"
    )
    appendix_index = next(
        index
        for index, block in enumerate(blocks)
        if block["type"] == "heading" and block["text"] == "附录：方法论与数据口径"
    )
    assert conclusion_index < appendix_index

    conclusion_blocks = blocks[conclusion_index + 1 : appendix_index]
    conclusions = next(
        block for block in conclusion_blocks if block["type"] == "list" and block["items"]
    )
    assert 3 <= len(conclusions["items"]) <= 5
    advice = next(
        block["text"]
        for block in conclusion_blocks
        if block["type"] == "paragraph" and "分主体建议" in block["text"]
    )
    for actor in ("政府层面", "企业层面", "投资机构层面"):
        assert actor in advice
    risk_table = next(
        block
        for block in conclusion_blocks
        if block["type"] == "table" and "风险提示与下一步监测指标" in block["caption"]
    )
    assert [column["label"] for column in risk_table["columns"]] == ["监测对象", "当前值或来源", "跟踪方式"]

    appendix_blocks = blocks[appendix_index + 1 :]
    formula_table = next(
        block
        for block in appendix_blocks
        if block["type"] == "table" and "指标计算公式与数据来源" in block["caption"]
    )
    formulas = "".join(cell for row in formula_table["rows"] for cell in row)
    for token in ("CAGR", "CR3", "HHI", "中位数", "六维评分"):
        assert token in formulas
    focus_table = next(
        block
        for block in appendix_blocks
        if block["type"] == "table" and "重点分析方向" in block["caption"]
    )
    assert "报告分析框架" in focus_table["source"]


def test_optional_enrichment_degrades_without_fabricating(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path, helpers.fixture_spec_without_optional())
    blocks = result["content"]["blocks"]
    text = json.dumps(blocks, ensure_ascii=False)

    # 缺专利样本与研报时，对应分析整段省略并写明原因。
    assert "平台未返回专利名称样本" in text
    assert "平台未返回研报列表" in text
    assert "企业明细接口未返回数据" in text
    dropped = {item["key"] for item in result["plan"]["dropped"]}
    assert "peer_benchmark" not in dropped  # 对标仍由分章材料支撑

    notes = next(block for block in blocks if block["type"] == "data_note")
    joined = "；".join(notes["limitations"])
    assert "专利名称样本" in joined
    assert "研报观点" in joined
    assert "龙头企业明细" in joined


def _section_blocks(blocks: list[dict], heading: str, level: int) -> list[dict]:
    """取某个标题下的块，直到同级或更高级标题。"""
    start = next(
        index
        for index, block in enumerate(blocks)
        if block["type"] == "heading" and block["text"] == heading and block["level"] == level
    )
    end = len(blocks)
    for index in range(start + 1, len(blocks)):
        block = blocks[index]
        if block["type"] == "heading" and block["level"] <= level:
            end = index
            break
    return blocks[start:end]


def test_subject_activity_is_split_into_three_subsections(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    section = _section_blocks(result["content"]["blocks"], "主体活跃度", 2)
    level3 = [block["text"] for block in section if block["type"] == "heading" and block["level"] == 3]
    assert level3 == ["企业结构", "优质企业", "产业创新"]

    structure = _section_blocks(section, "企业结构", 3)
    quality = _section_blocks(section, "优质企业", 3)
    innovation = _section_blocks(section, "产业创新", 3)

    structure_srcs = {block["src"] for block in structure if block["type"] == "figure"}
    assert {"figures/capital_dist.svg", "figures/age_dist.svg"} <= structure_srcs
    structure_text = json.dumps(structure, ensure_ascii=False)
    assert "注册资本" in structure_text and "经营年限" in structure_text
    assert "CR3" in structure_text  # 地区分布

    quality_captions = [block["caption"] for block in quality if block["type"] == "table"]
    assert any("十一类优质主体" in caption for caption in quality_captions)
    assert any("重点企业清单" in caption for caption in quality_captions)
    assert "龙头企业" in json.dumps(quality, ensure_ascii=False)

    innovation_srcs = {block["src"] for block in innovation if block["type"] == "figure"}
    assert "figures/innovation.svg" in innovation_srcs
    assert "专利" in json.dumps(innovation, ensure_ascii=False)


def test_policy_chapter_keeps_only_the_workbook_table(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    section = _section_blocks(result["content"]["blocks"], "产业政策", 1)

    captions = [block["caption"] for block in section if block["type"] == "table"]
    assert len(captions) == 1
    assert "政策环境" in captions[0]
    assert not any("重点产业政策" in caption for caption in captions)

    paragraphs = [block["text"] for block in section if block["type"] == "paragraph"]
    assert len(paragraphs) == 3
    assert paragraphs[0].startswith("从政策层级看")
    assert paragraphs[1].startswith("国家层面")
    assert paragraphs[2].startswith("省市级与区级层面")


def test_scale_section_carries_stock_and_new_registration_charts(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    section = _section_blocks(result["content"]["blocks"], "产业规模与结构", 2)
    srcs = [block["src"] for block in section if block["type"] == "figure"]
    assert "figures/stock_trend.svg" in srcs
    assert "figures/new_reg_trend.svg" in srcs

    scale_index = next(
        index
        for index, block in enumerate(section)
        if block["type"] == "paragraph" and "登记口径存量企业" in block["text"]
    )
    assert section[scale_index + 1]["src"] == "figures/stock_trend.svg"
    assert section[scale_index + 2]["src"] == "figures/new_reg_trend.svg"


def test_structure_paragraph_does_not_repeat_segment_counts(tmp_path: Path) -> None:
    _, _, result = prepare(tmp_path)
    section = _section_blocks(result["content"]["blocks"], "产业规模与结构", 2)
    paragraphs = [block["text"] for block in section if block["type"] == "paragraph"]

    # 各环节企业数与占比只出现一次，增强段落只补充集中度、缺口与口径披露。
    assert sum(1 for text in paragraphs if "占本地" in text) == 1
    assert any("首位占比" in text for text in paragraphs)
