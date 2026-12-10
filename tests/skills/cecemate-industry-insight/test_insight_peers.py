"""同能级 + 同体量对标地区：选择规则、表间一致性与两条降级路径。"""

from __future__ import annotations

from pathlib import Path

import _insight_helpers as helpers
from insight_analysis import build_analysis
from insight_content import ENHANCED_FLAG, build_content
from insight_editorial import build_editorial
from insight_materials import load_materials
from insight_peers import (
    PEER_LIMIT,
    PEER_MIN,
    SAME_SCALE_LOG_GAP,
    candidate_rows,
    is_same_scale,
    peer_scale_sentence,
    scale_gap,
    scale_ratio,
    select_same_scale_peers,
)


def prepare(tmp_path: Path, spec: dict | None = None) -> tuple[dict, dict]:
    work = tmp_path / "work"
    helpers.collect_workdir(work, spec)
    materials = load_materials(work)
    analysis = build_analysis(materials)
    editorial = build_editorial(work, materials=materials, analysis=analysis)
    result = build_content(
        materials,
        editorial["editorial"],
        content_dir=work / "content",
        derived_values=editorial["derived"],
        analysis=analysis,
    )
    return analysis.data, result


# ------------------------------------------------------------------ 纯规则
def test_scale_gap_and_ratio_are_pure_math() -> None:
    assert scale_gap(22587, 22587) == 0.0
    assert scale_gap(45174, 22587) == round(abs(__import__("math").log(2.0)), 6)
    assert scale_gap(0, 22587) is None
    assert scale_gap(None, 22587) is None
    assert scale_ratio(11293, 22587) == 50.0
    assert scale_ratio(100, 0) is None


def test_candidates_exclude_local_and_sort_by_score_proximity() -> None:
    rows = [
        {"区域代码": "310000", "区域名称": "上海市", "产业综合得分": 92.59},
        {"区域代码": "440300", "区域名称": "深圳市", "产业综合得分": 91.8},
        {"区域代码": "110000", "区域名称": "北京市", "产业综合得分": 91.5},
        {"区域代码": "320200", "区域名称": "无锡市", "产业综合得分": 90.2},
    ]
    candidates = candidate_rows(rows, local_code="310000", local_score=92.59)
    assert [row["region_code"] for row in candidates] == ["440300", "110000", "320200"]
    assert all(row["region_code"] != "310000" for row in candidates)
    assert candidates[0]["dims"]["产业规模"] is None  # 榜单未给分项时留空，不臆造


def test_same_scale_selection_ranks_by_log_ratio_not_by_score() -> None:
    candidates = [
        {"region_code": "440300", "region_name": "深圳市", "score": 91.8, "company_total": 33402},
        {"region_code": "110000", "region_name": "北京市", "score": 91.5, "company_total": 20673},
        {"region_code": "320200", "region_name": "无锡市", "score": 90.2, "company_total": 9059},
        {"region_code": "330100", "region_name": "杭州市", "score": 89.9, "company_total": 15804},
        {"region_code": "999999", "region_name": "无企业数地区", "score": 89.0, "company_total": None},
    ]
    selected = select_same_scale_peers(candidates, 22587)
    # 得分最接近的深圳因体量差距更大，排在杭州之后；企业数缺失的候选直接排除。
    assert [row["region_code"] for row in selected] == ["110000", "330100", "440300"]
    assert len(selected) == PEER_LIMIT
    assert is_same_scale(selected) is True
    assert all(row["scale_gap"] <= SAME_SCALE_LOG_GAP for row in selected)


def test_same_scale_flag_is_false_when_the_gap_is_large() -> None:
    peers = [{"scale_gap": 0.1}, {"scale_gap": 1.2}]
    assert is_same_scale(peers) is False
    assert is_same_scale([]) is False


def test_peer_scale_sentence_shows_count_and_ratio() -> None:
    assert peer_scale_sentence({"company_total": 9059, "scale_ratio": 40.11}) == (
        "9,059 家，为本地的 40.1%"
    )
    assert peer_scale_sentence({"company_total": None}) == "企业数未采集"


# ------------------------------------------------------------------ 端到端
def test_same_scale_peers_are_used_by_all_three_tables(tmp_path: Path) -> None:
    data, result = prepare(tmp_path)
    blocks = result["content"]["blocks"]

    six_dim = next(
        block
        for block in blocks
        if block["type"] == "table" and block.get(ENHANCED_FLAG) and "六维评分对标" in block["caption"]
    )
    metric = next(
        block
        for block in blocks
        if block["type"] == "table" and "重点指标绝对值对比" in block["caption"]
    )
    node = next(
        block
        for block in blocks
        if block["type"] == "table" and "核心环节评分对比" in block["caption"]
    )

    peer_names = [column["label"] for column in six_dim["columns"][2:]]
    assert peer_names == ["北京市", "杭州市", "深圳市"]
    assert 2 <= len(peer_names) <= 3
    # 三张表的对标地区与列数必须完全一致。
    assert [column["label"] for column in metric["columns"][2:]] == peer_names
    assert [column["label"] for column in node["columns"][3:]] == peer_names

    # 对标表必须展示企业数与相对本地的比例，体量可比性可见。
    scale_row = next(row for row in six_dim["rows"] if row[0] == "产业企业数")
    # 本地基准与候选地区取同一接口口径（get_industry_detail），避免跨接口差异。
    assert scale_row[1] == "21,817 家"
    assert scale_row[2] == "20,673 家，为本地的 94.8%"
    assert scale_row[3] == "15,804 家，为本地的 72.4%"
    assert scale_row[4] == "33,402 家，为本地的 153.1%"
    assert "体量可比" in six_dim["source"]

    text = "".join(block["text"] for block in blocks if block["type"] == "paragraph")
    assert "同能级、同体量地区" in text


def test_fallback_keeps_platform_peers_and_discloses_the_scale_gap(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    # 让同体量补数全部失败：候选地区企业数取不到。
    spec["responses"]["get_industry_detail"] = {"error": "本地服务不可用：get_industry_detail"}
    data, result = prepare(tmp_path, spec)
    blocks = result["content"]["blocks"]

    peers = data["peers"]
    assert peers["source"] == "platform"
    assert peers["same_scale"] is False
    assert 2 <= peers["count"] <= 3

    six_dim = next(
        block
        for block in blocks
        if block["type"] == "table" and block.get(ENHANCED_FLAG) and "六维评分对标" in block["caption"]
    )
    assert "体量差异" in six_dim["source"]
    assert "不满足同体量口径" in six_dim["source"]

    text = "".join(block["text"] for block in blocks if block["type"] == "paragraph")
    assert "未能确定足够的同体量地区" in text
    assert "体量与本地存在差异" in text

    note = next(block for block in blocks if block["type"] == "data_note")
    joined = "；".join(note["limitations"])
    assert "同体量对标" in joined


def test_insufficient_same_scale_peers_fall_back_and_are_recorded(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    # 只保留一个候选地区的企业数，达不到 PEER_MIN，必须回退并登记问题。
    spec["responses"]["get_industry_detail"] = [
        {
            "when": {"region_code": "110000"},
            "response": {"状态码": "查询成功", "数据": {"企业数量": 20673}},
        },
        {"when": {}, "error": "本地服务不可用：get_industry_detail"},
    ]
    data, result = prepare(tmp_path, spec)
    assert data["peers"]["source"] == "platform"
    assert data["peers"]["same_scale"] is False

    note = next(block for block in result["content"]["blocks"] if block["type"] == "data_note")
    joined = "；".join(note["limitations"])
    assert "同体量对标" in joined
    assert PEER_MIN == 2
