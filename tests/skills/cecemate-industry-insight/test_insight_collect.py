"""采集阶段：口径解析、九阶段采集复用、政策明细与可选补充、降级。"""

from __future__ import annotations

import json
from pathlib import Path

import _insight_helpers as helpers
from insight_collect import (
    DISPATCH_LOG_FILE,
    OPTIONAL_FILE,
    POLICY_DETAILS_FILE,
    RECEIPT_FILE,
    collect,
    load_optional_data,
    load_policy_details,
    resolve_scope,
)
from insight_dispatch import FixtureDispatcher


def test_resolve_scope_returns_candidates_instead_of_guessing() -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["search_region_by_name"] = {
        "response": {
            "状态码": "查询成功",
            "数据": {
                "树": [
                    {"名称": "朝阳区", "代码": "110105", "等级": "区县级"},
                    {"名称": "朝阳区", "代码": "220104", "等级": "区县级"},
                ]
            },
        }
    }
    inspection = resolve_scope(FixtureDispatcher(spec), {"region": "朝阳区", "industry": "集成电路"})
    assert inspection["status"] == "ambiguous"
    assert len(inspection["region"]["candidates"]) == 2


def test_resolve_scope_skips_lookups_when_codes_are_given() -> None:
    dispatcher = FixtureDispatcher({})
    inspection = resolve_scope(dispatcher, helpers.PARAMS)
    assert inspection["status"] == "resolved"
    assert inspection["submit_args"]["region_code"] == "310000"
    assert dispatcher.calls == []


def test_collect_writes_materials_and_policy_details(tmp_path: Path) -> None:
    work = tmp_path / "work"
    receipt = helpers.collect_workdir(work)

    assert receipt["status"] == "ok"
    assert receipt["summary"]["company_total"] == 22587
    for name in ("ch01.json", "ch02.json", "ch03.json", "ch04.json", "ch05.json", "meta.json"):
        assert (work / "分章材料" / name).is_file()
    assert (work / "缺项.json").is_file()
    assert (work / "取数记录.json").is_file()
    assert (work / "报告数据.json").is_file()
    assert (work / RECEIPT_FILE).is_file()

    details = load_policy_details(work)
    assert details["details"]["11"]["abstract"].startswith("支持集成电路设计")
    assert (work / POLICY_DETAILS_FILE).is_file()
    assert (work / DISPATCH_LOG_FILE).is_file()
    assert receipt["dispatch"]["calls"] > 0
    # 取数记录里的模块名必须落在监测技能的模块表内，重跑才不会失败。
    records = json.loads((work / "取数记录.json").read_text(encoding="utf-8"))
    import report_data

    assert {record["module"] for record in records["queries"]} <= set(report_data.MODULES)


def test_collect_degrades_when_the_knowledge_service_is_down(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["search_opinion_events"] = {"error": "本地服务不可用：knowledge"}
    work = tmp_path / "work"
    receipt = collect(work, helpers.PARAMS, FixtureDispatcher(spec))

    assert receipt["status"] == "ok"
    assert receipt["chapters"]["ch05.json"]["company_opinions"] == []
    assert "ch5_company_news" in receipt["checks"]["deleted_sections"]
    assert any("knowledge" in str(issue.get("reason", "")) for issue in receipt["issues"])


def test_collect_writes_optional_enrichment(tmp_path: Path) -> None:
    work = tmp_path / "work"
    receipt = helpers.collect_workdir(work)

    assert receipt["status"] == "ok"
    assert (work / OPTIONAL_FILE).is_file()
    optional = load_optional_data(work)
    assert optional["issues"] == []

    assert [row["年份"] for row in optional["patent_samples"]] == ["2026", "2024", "2022"]
    assert optional["patent_samples"][0]["样本量"] == 2
    assert optional["patent_samples"][0]["该年专利总数"] == 1084
    assert optional["patent_samples"][0]["关键词"]

    assert len(optional["patent_yearly"]) == 11
    assert optional["patent_yearly"][0]["年份"] == "2016"
    assert optional["patent_yearly"][0]["合计"] == 30

    assert optional["patent_full"]["专利类型分布"]
    assert optional["industry_detail"]["产业链路径"]

    assert len(optional["research_reports"]) == 2
    assert optional["research_reports"][0]["评级"] == "增持"

    assert len(optional["top_companies"]) == 2
    first = optional["top_companies"][0]
    assert first["basic"]["所属区县"] == "浦东新区"
    assert first["tags"]["资本市场标签"] == ["A股上市"]
    assert first["score"]["价值评分"]["总分"] == 96.5
    assert first["listing"]["上市状态"] == "已上市"
    assert first["ip"]["分类计数"]["专利"] == 1200
    assert first["qualification"]["科技资质"]

    assert [row["district_name"] for row in optional["node_region"]] == ["浦东新区", "徐汇区"]
    assert optional["node_region"][0]["nodes"][0]["name"] == "支撑层"


def test_collect_writes_the_fetch_task_manifest(tmp_path: Path) -> None:
    work = tmp_path / "work"
    helpers.collect_workdir(work)

    manifest = json.loads((work / "fetch_tasks.json").read_text(encoding="utf-8"))
    assert manifest["workers"] >= 1
    groups = {task["group"] for task in manifest["tasks"]}
    assert {"policy", "patent_samples", "top_companies", "node_region"} <= groups
    assert all(task["status"] in ("ok", "error") for task in manifest["tasks"])


def test_collect_records_missing_optional_data_without_failing(tmp_path: Path) -> None:
    work = tmp_path / "work"
    receipt = helpers.collect_workdir(work, helpers.fixture_spec_without_optional())

    assert receipt["status"] == "ok"
    optional = load_optional_data(work)
    assert optional["patent_samples"] == []
    assert optional["patent_yearly"] == []
    assert optional["research_reports"] == []
    assert optional["node_region"] == []
    assert optional["top_companies"], "企业明细失败也要保留公司名以便披露"
    modules = {str(issue.get("module")) for issue in optional["issues"]}
    assert {"专利名称样本", "专利类型趋势", "研报观点", "龙头企业明细", "区县—节点矩阵"} <= modules
    # 缺口只登记问题，不影响九阶段采集与政策明细。
    assert receipt["chapters"]["ch03.json"]["companies"]
    assert receipt["policy_details"]["details"]


def test_optional_enrichment_can_be_switched_off(tmp_path: Path) -> None:
    work = tmp_path / "work"
    receipt = collect(
        work, helpers.PARAMS, FixtureDispatcher(helpers.fixture_spec()), enrich_optional=False
    )
    assert receipt["status"] == "ok"
    assert load_optional_data(work)["patent_samples"] == []
    assert receipt["optional"]["issues"] == []


def test_collect_degrades_when_policy_detail_is_unavailable(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["get_industry_policy_detail"] = {"error": "policy detail timeout"}
    work = tmp_path / "work"
    receipt = collect(work, helpers.PARAMS, FixtureDispatcher(spec))

    assert receipt["status"] == "ok"
    assert receipt["policy_details"]["details"] == {}
    assert receipt["policy_details"]["issues"]
    assert receipt["chapters"]["ch02.json"]["national_policies"]


def test_collect_reports_needs_clarification_without_raising(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["search_industry_by_name"] = {
        "response": {
            "状态码": "查询成功",
            "匹配列表": [
                {
                    "产业编码": "xh_005001001001",
                    "产业名称": "芯片",
                    "产业体系": "SELECTED",
                    "级别": "4",
                    "根类目": "XHICC005001",
                    "所属路径": "信息技术>元宇宙>基础硬件>芯片",
                },
                {
                    "产业编码": "xh_005001001002",
                    "产业名称": "芯片",
                    "产业体系": "SELECTED",
                    "级别": "4",
                    "根类目": "XHICC005002",
                    "所属路径": "信息技术>元宇宙>另一支>芯片",
                },
            ],
        }
    }
    work = tmp_path / "work"
    params = {key: value for key, value in helpers.PARAMS.items() if key not in ("region_code", "industry_code")}
    params["industry"] = "芯片"
    receipt = collect(work, params, FixtureDispatcher(spec))

    assert receipt["status"] == "needs_clarification"
    assert receipt["inspection"]["status"] == "ambiguous"
    assert receipt["inspection"]["industry"]["status"] == "ambiguous"
    assert len(receipt["inspection"]["industry"]["candidates"]) == 2


def test_collect_reports_failure_when_the_region_has_no_data(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    empty = {"response": {"状态码": "查询无数据", "数据": {}}}
    for alias in (
        "get_industry_detail",
        "get_industry_evaluation",
        "get_industry_company_portrait",
        "get_industry_innovation",
        "get_industry_listed_financial",
    ):
        spec["responses"][alias] = empty
    spec["responses"]["get_industry_chain_tree"] = {
        "response": {
            "状态码": "查询成功",
            "数据": {
                "产业树": {
                    "产业编码": "XHICC005006",
                    "节点名称": "集成电路",
                    "下级节点": [
                        {
                            "产业编码": "xh_005006001",
                            "节点名称": "支撑层",
                            "下级节点": [
                                {"产业编码": "xh_005006001001", "节点名称": "EDA与IP", "下级节点": []}
                            ],
                        }
                    ],
                }
            },
        }
    }
    work = tmp_path / "work"
    receipt = collect(work, {**helpers.PARAMS, "mode": "quick"}, FixtureDispatcher(spec))

    assert receipt["status"] == "failed"
    assert "下钻至 L2 均无有效数据" in receipt["error"]
    stored = json.loads((work / RECEIPT_FILE).read_text(encoding="utf-8"))
    assert stored["status"] == "failed"
