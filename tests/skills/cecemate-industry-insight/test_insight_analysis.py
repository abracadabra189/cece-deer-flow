"""确定性派生层：口径算法、区间排序、集中度与降级。"""

from __future__ import annotations

from pathlib import Path

import _insight_helpers as helpers
from insight_analysis import (
    CAPITAL_THRESHOLDS,
    METHOD_CONSTANTS,
    age_band_low,
    build_analysis,
    capital_band_low,
    cagr,
    concentration,
    cumulative_below,
    median_band,
    share_of,
)
from insight_materials import load_materials
from insight_paths import load_framework_focus, load_normalize_mcp


def test_cagr_and_share_follow_the_documented_formulas() -> None:
    assert cagr(100, 200, 10) == 7.18
    assert cagr(10363, 32494, 10) == 12.11
    assert cagr(0, 100, 10) is None
    assert cagr(100, 200, 0) is None
    assert cagr(None, 200, 10) is None
    assert share_of(25, 200) == 12.5
    assert share_of(25, 0) is None


def test_concentration_reports_cr3_cr5_and_hhi() -> None:
    result = concentration([50, 30, 15, 5])
    assert result["total"] == 100
    assert result["units"] == 4
    assert result["cr3"] == 95.0
    assert result["cr5"] == 100.0
    assert result["top_share"] == 50.0
    assert result["hhi"] == 3650.0
    assert concentration([]) == {}
    assert concentration([0, 0]) == {}


def test_median_band_sorts_bands_by_lower_bound() -> None:
    rows = [
        {"名称": "1000万以上", "数量": 8000},
        {"名称": "500-1000万", "数量": 6000},
    ]
    band = median_band(rows, order_key=capital_band_low)
    assert band["sample"] == 14000
    assert band["p25"] == "500-1000万"
    assert band["median"] == "1000万以上"
    # 不给排序键时沿用平台顺序。
    assert median_band(rows)["p25"] == "1000万以上"


def test_cumulative_below_counts_bands_under_each_threshold() -> None:
    rows = [
        {"名称": "100万元以下", "数量": 1000},
        {"名称": "100万~500万元", "数量": 2000},
        {"名称": "500万~1000万元", "数量": 3000},
        {"名称": "1000万~3000万元", "数量": 4000},
    ]
    below = cumulative_below(rows, CAPITAL_THRESHOLDS)
    assert [item["count"] for item in below] == [3000, 6000, 10000]
    assert [item["share"] for item in below] == [30.0, 60.0, 100.0]
    assert below[0]["label"] == "500 万元以下"


def test_band_keys_cover_capital_and_age_labels() -> None:
    assert capital_band_low("100万元以下") == 0.0
    assert capital_band_low("100万~500万元") == 100.0
    assert capital_band_low("1亿元以上") == 10000.0
    assert capital_band_low("未披露") is None
    assert age_band_low("三个月内") == 0.25
    assert age_band_low("1-3年") == 1.0
    assert age_band_low("10年以上") == 10.0


def test_analysis_registers_every_derived_value(tmp_path: Path) -> None:
    work = tmp_path / "work"
    helpers.collect_workdir(work)
    analysis = build_analysis(load_materials(work))

    assert analysis.notes == []
    for constant in METHOD_CONSTANTS:
        assert constant in analysis.derived

    score = analysis.data["score"]
    assert score["score"] == 92.59
    assert score["strongest"]["维度"] == "优质企业"
    assert score["weakest"]["维度"] == "产业效益"
    assert score["spread"] == 7.0
    assert len(score["dims"]) == 6
    for row in score["dims"]:
        assert row["评分"] in analysis.derived

    peers = analysis.data["peers"]
    assert peers["source"] == "same_scale"
    assert peers["same_scale"] is True
    assert peers["count"] == 3
    # 同体量选择按 |ln(对标企业数 ÷ 本地企业数)| 升序，而不是按得分名次。
    assert [peer["region_name"] for peer in peers["peers"]] == ["北京市", "杭州市", "深圳市"]
    assert [peer["scale_gap"] for peer in peers["peers"]] == [0.053861, 0.322426, 0.425926]
    assert peers["peers"][0]["scale_ratio"] == 94.76
    # 体量基准取与候选地区同一接口口径的本地企业数，画像口径单独保留。
    assert peers["local_total"] == 21817.0
    assert peers["portrait_total"] == 22587.0
    assert set(peers["peers"][0]["dims"]) == {
        "产业规模",
        "优质企业",
        "创新能力",
        "融资能力",
        "产业效益",
        "成长能力",
    }
    assert peers["peers"][0]["metrics"]["company_total"] == 20673.0
    assert peers["peers"][0]["metrics"]["high_tech"] == 15000.0
    # 同体量对标地区的节点评分已并入核心环节对比行。
    node_rows = analysis.data["node_contrast"]
    assert node_rows
    assert "110000" in (node_rows[0].get("region_scores") or {})

    structure = analysis.data["structure"]
    assert structure["complete"] is False
    assert structure["covered_orders"] == ["上游", "中游"]
    assert structure["missing_orders"] == ["下游"]
    assert structure["segment_patent_counts"] == {}
    assert structure["segment_financing_counts"] == {}

    capital = analysis.data["capital"]
    assert capital["bands"]["sample"] == 14000
    assert [item["threshold"] for item in capital["below"]] == [500.0, 1000.0, 3000.0]

    region = analysis.data["region"]
    assert region["concentration"]["units"] == 2
    assert region["concentration"]["cr3"] == 100.0

    patent = analysis.data["patent"]
    assert patent["type_total"] == 50000
    assert patent["yearly_total_cagr"] is not None
    # 截至年当年不参与复合增长率，避免与整年可比性失真。
    assert patent["yearly_window"] == "2016—2025"
    assert patent["yearly_excludes_as_of"] is True
    assert len(patent["yearly"]) == 11
    assert patent["keywords"] and len(patent["keywords"]) == 3
    # 关键词样本按年份升序，末位是截至年。
    assert patent["keywords"][-1]["该年专利总数"] == 1084
    assert patent["keywords"][0]["该年专利总数"] == 811

    research = analysis.data["research"]
    assert research["count"] == 2
    assert research["reports"][0]["评级"] == "增持"

    financing = analysis.data["financing"]
    assert financing["events"] == 500
    assert financing["event_cagr"] is not None
    assert financing["amount_exceeds_events"] is True
    assert financing["region_concentration"]["cr3"] is not None

    policy = analysis.data["policy"]
    assert len(policy["rows"]) == 2
    assert policy["theme_counts"]
    assert policy["detail_count"] == 2

    companies = analysis.data["companies"]
    assert companies["count"] == 2
    assert companies["enriched_count"] == 2
    assert companies["top3"][0]["district"] == "浦东新区"
    assert companies["top3"][0]["value_dims"]

    node_region = analysis.data["node_region"]
    assert node_region["districts"]
    assert node_region["districts"][0]["advantage"]["name"] == "支撑层"

    framework = analysis.data["framework"]
    assert framework["category_id"] == "integrated_circuit"
    assert framework["positioning"]["tier"] == "战略性新兴产业"


def test_analysis_degrades_without_optional_data(tmp_path: Path) -> None:
    work = tmp_path / "work"
    helpers.collect_workdir(work, helpers.fixture_spec_without_optional())
    analysis = build_analysis(load_materials(work))

    assert analysis.data["patent"].get("keywords") in (None, [])
    assert analysis.data["research"] == {}
    assert analysis.data["node_region"] == {}
    companies = analysis.data["companies"]
    assert companies["enriched_count"] == 0
    # 清单既有字段照常保留，明细接口字段整段缺失。
    assert companies["top3"][0]["district"] == "浦东新区"
    assert companies["top3"][0]["ownership"] == ""
    assert companies["top3"][0]["value_dims"] == []
    assert companies["top3"][0]["ip_counts"] == {}
    assert companies["top3"][0]["listing_status"] == ""
    # 采集到的分章材料仍然支撑评分、资本与政策分析。
    assert analysis.data["score"]["score"] == 92.59
    assert analysis.data["capital"]["bands"]["sample"] == 14000
    assert analysis.data["policy"]["rows"]


def test_framework_focus_resolves_by_code_then_name() -> None:
    by_code = load_framework_focus("XHICC005006", "集成电路")
    assert by_code["category_id"] == "integrated_circuit"
    assert by_code["positioning"]["tier"]
    assert by_code["analysis_focus"]
    assert by_code["watch_risks"]

    by_name = load_framework_focus("", "集成电路")
    assert by_name["category_id"] == by_code["category_id"]

    assert load_framework_focus("XHICC999999", "完全不存在的产业") == {}


def test_keyword_logic_comes_from_the_vendored_module() -> None:
    module = load_normalize_mcp()
    terms = module.extract_terms(["一种智能光伏清扫机器人", "光伏组件及光伏系统"], top_n=4)
    assert terms and all("term" in item and "count" in item for item in terms)
    assert module.POLICY_KEYWORDS["技术创新"]
