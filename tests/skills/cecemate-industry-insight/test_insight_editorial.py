"""确定性编辑稿：字段齐全、正向中性、政策/舆情摘要来源与删除小节留空。"""

from __future__ import annotations

import re
from pathlib import Path

import _insight_helpers as helpers
from insight_editorial import EDITORIAL_FILE, EDITORIAL_META_FILE, build_editorial
from insight_materials import load_materials
from insight_text import forbidden_words, is_compliant


def build(tmp_path: Path) -> dict:
    work = tmp_path / "work"
    helpers.collect_workdir(work)
    return build_editorial(work)


def test_every_template_field_is_filled_without_placeholders(tmp_path: Path) -> None:
    result = build(tmp_path)
    editorial = result["editorial"]
    template = load_materials(tmp_path / "work").template
    guidance = re.compile(r"\d+\s*[-—]\s*\d+\s*字|（位于|（严格|（不超过|（只讲|（总述|（给出|（点出|（说明|（首次|（每段|（正向")

    assert set(template) <= set(editorial)
    for key, value in editorial.items():
        if isinstance(value, str):
            assert not guidance.search(value), f"{key} 泄漏了模板指引"
            assert value != template.get(key), f"{key} 未替换模板占位"
            assert is_compliant(value), f"{key} 命中禁用词"
        else:
            assert isinstance(value, list)
            for item in value:
                assert not guidance.search(item["core_summary"]), key
                assert is_compliant(item["core_summary"]), key

    assert editorial["ch1_lead"]
    assert "行业洞察新华产业链" in editorial["ch1_definition_comment"]
    assert (tmp_path / "work" / EDITORIAL_FILE).is_file()
    assert (tmp_path / "work" / EDITORIAL_META_FILE).is_file()


def test_leads_only_use_collected_numbers(tmp_path: Path) -> None:
    editorial = build(tmp_path)["editorial"]
    assert "22,587" in editorial["ch1_lead"]
    assert "92.59" in editorial["ch1_lead"]
    assert "337" in editorial["ch1_lead"]
    assert "占全国比重 11.3%" in editorial["ch1_lead"]
    assert "浦东新区" in editorial["ch1_region_lead"]
    assert "张江科学城" in editorial["ch1_park_lead"]
    assert "创投融资" in editorial["ch3_financing_lead"]


def test_structure_narrative_excludes_scores_and_ranks(tmp_path: Path) -> None:
    narrative = build(tmp_path)["editorial"]["ch1_structure_narrative"]
    assert narrative
    for banned in ("评分", "排名", "位次", "分母", "全国"):
        assert banned not in narrative
    assert "占本地" in narrative


def test_policy_core_summary_prefers_the_detail_abstract(tmp_path: Path) -> None:
    editorial = build(tmp_path)["editorial"]
    selected = editorial["ch2_selected_policies"]
    assert [item["group"] for item in selected] == ["national", "local"]
    assert selected[0]["core_summary"].startswith("支持集成电路设计")
    assert "来源：" not in selected[0]["core_summary"]


def test_policy_core_summary_falls_back_when_the_abstract_is_not_compliant(tmp_path: Path) -> None:
    work = tmp_path / "work"
    helpers.collect_workdir(work)
    materials = load_materials(work)
    policy_id = str(materials.ch02["national_policies"][0]["policy_id"])
    materials.policy_details["details"][policy_id]["abstract"] = "建议企业加快布局，存在明显短板。"

    result = build_editorial(work, materials=materials)
    summary = result["editorial"]["ch2_selected_policies"][0]["core_summary"]
    assert is_compliant(summary)
    assert "建议" not in summary and "短板" not in summary
    assert any("政策摘要" in note for note in result["notes"])


def test_opinion_summary_comes_from_the_event_summary(tmp_path: Path) -> None:
    editorial = build(tmp_path)["editorial"]
    opinions = editorial["ch5_selected_opinions"]
    assert opinions
    assert opinions[0]["core_summary"].startswith("产能持续释放")
    assert opinions[0]["company"]
    assert "股价" not in editorial["ch5_company_news_narrative"]
    assert "扩产与产能建设" in editorial["ch5_company_news_narrative"]


def test_six_dimension_conclusion_stays_within_three_sentences(tmp_path: Path) -> None:
    editorial = build(tmp_path)["editorial"]
    text = editorial["ch4_score_post_six_dims"]
    assert text.count("。") <= 3
    assert "优质企业" in text
    assert "全国第 2 位" in text


def test_deleted_sections_leave_their_fields_empty(tmp_path: Path) -> None:
    work = tmp_path / "work"
    helpers.collect_workdir(work)
    materials = load_materials(work)
    materials.deleted.add("ch4_policy")
    materials.deleted.add("ch5_company_news")

    result = build_editorial(work, materials=materials)
    editorial = result["editorial"]
    assert editorial["ch2_policy_narrative"] == ""
    assert editorial["ch2_selected_policies"] == []
    assert editorial["ch5_company_news_narrative"] == ""
    assert editorial["ch5_selected_opinions"] == []
    assert "ch2_policy_narrative" in result["notes"] or editorial["ch2_policy_narrative"] == ""
    assert editorial["ch1_lead"]  # 未删除的字段照常生成


def test_forbidden_word_table_is_shared_with_the_monitor_skill() -> None:
    words = forbidden_words()
    for expected in ("偏弱", "薄弱", "短板", "错位", "建议", "应当", "本期", "暂无数据"):
        assert expected in words
