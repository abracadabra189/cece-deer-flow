"""Offline tests for weekly_collection (disambiguation, pagination, substitution) and weekly_tasks."""

from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills/public/cecemate-early-stage-project-weekly/scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import render_weekly as rw  # noqa: E402
import weekly_collection as wc  # noqa: E402


@pytest.fixture
def weekly_worker(tmp_path, monkeypatch):
    calls: list[tuple[str, str, dict]] = []
    responses: dict[str, object] = {}

    def default_response(tool: str, args: dict):
        if tool == "search_financing_companies":
            if args.get("page", 1) == 1:
                return {
                    "状态码": "查询成功",
                    "数据": {
                        "列表": [
                            {
                                "融资方": ["甲科技股份有限公司"],
                                "投资方": ["星辰资本"],
                                "融资轮次": "天使轮",
                                "融资金额（万元）": "15000",
                                "融资日期": "2026-11-25",
                                "新华产业": "集成电路设计",
                                "所属市": "苏州市",
                            },
                            {
                                "融资方": ["乙智能有限公司"],
                                "投资方": ["启明创投"],
                                "融资轮次": "Pre-A轮",
                                "融资金额（万元）": "8000",
                                "融资日期": "2026-11-26",
                                "新华产业": "人工智能",
                                "所属市": "苏州市",
                            },
                        ]
                    },
                }
            return {"状态码": "查询成功", "数据": {"列表": []}}
        if tool == "search_region_by_name":
            return {"状态码": "查询成功", "数据": {"树": [{"名称": "苏州市", "代码": "320500", "子节点": []}]}}
        if tool == "search_industry_by_name":
            return {
                "状态码": "查询成功",
                "匹配列表": [{"产业名称": "集成电路", "产业编码": "XHICC005006", "根类目": "XHICC005006", "所属路径": "集成电路", "级别": "1"}],
            }
        if tool == "get_enterprise_basic":
            return {"状态码": "查询成功", "数据": {"企业名称": args["company_name"], "成立日期": "2025-05-01", "注册资本": "3000万元"}}
        if tool == "get_company_graphy":
            return {
                "状态码": "查询成功",
                "数据": {
                    "关系列表": [
                        {"关系名称": "实际控制人", "关联对象": [{"名称": "王强", "编号": "P100", "类型": "自然人"}]},
                    ]
                },
            }
        if tool == "get_enterprise_controller_beneficial":
            return {
                "状态码": "查询成功",
                "数据": {"实际控制人": [{"姓名": "王强", "类型": "自然人", "直接持股比例": "30%", "控制比例": "55%", "持股路径": "王强→目标公司"}]},
            }
        if tool == "get_enterprise_shareholders":
            return {"状态码": "查询成功", "数据": {"列表": [{"股东名称": "王强", "持股比例": "30%"}]}}
        if tool == "get_enterprise_management":
            return {"状态码": "查询成功", "数据": {"列表": [{"姓名": "王强", "职务": "董事长"}]}}
        if tool == "get_enterprise_financing_detail":
            return {"状态码": "查询成功", "数据": {"列表": [], "分页": {"页码": 1, "总页数": 1}}}
        if tool == "get_query_competitive_Finance":
            return {"状态码": "查询成功", "数据": {"竞品对比列表": [{"企业名称": "同业参考公司", "最新轮次": "A轮", "最新融资金额": "10000"}]}}
        return {"状态码": "查询无数据", "数据": None}

    class FakeUpstreams:
        def call(self, item):
            server, tool = wc.ALLOWED[item["tool"]]
            calls.append((server, tool, item["arguments"]))
            handler = responses.get(tool)
            payload = handler(item["arguments"]) if callable(handler) else default_response(tool, item["arguments"])
            return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}

        def close(self):
            pass

    monkeypatch.setattr(wc, "WeeklyUpstreams", FakeUpstreams)
    work = tmp_path / "work"
    params = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "project_limit": 1,
        "mode": "standard",
        "funds": [],
    }
    return wc, work, params, calls, responses


def test_four_tier_industry_and_region_disambiguation(weekly_worker):
    worker, _, _, _, responses = weekly_worker

    # Tier 1: unique XHICC L1 root suppresses same-named xh_ child nodes.
    responses["search_industry_by_name"] = lambda _: {
        "状态码": "查询成功",
        "匹配列表": [
            {"产业名称": "集成电路", "产业编码": "XHICC005006", "根类目": "XHICC005006", "所属路径": "集成电路", "级别": "1"},
            {"产业名称": "集成电路", "产业编码": "xh_005007003006", "根类目": "XHICC005007", "所属路径": "电子信息/集成电路", "级别": "3"},
            {"产业名称": "集成电路", "产业编码": "xh_005032001001", "根类目": "XHICC005032", "所属路径": "智能终端/集成电路", "级别": "3"},
        ],
    }
    tier1 = worker.resolve_scope("集成电路")
    assert tier1["status"] == "resolved"
    assert tier1["code"] == "XHICC005006"

    # Tier 2: multiple distinct XHICC L1 roots -> needs_confirmation with readable options.
    responses["search_industry_by_name"] = lambda _: {
        "状态码": "查询成功",
        "匹配列表": [
            {"产业名称": "芯片", "产业编码": "XHICC001", "根类目": "XHICC001", "所属路径": "半导体/芯片", "级别": "1"},
            {"产业名称": "芯片", "产业编码": "XHICC002", "根类目": "XHICC002", "所属路径": "电子信息/芯片", "级别": "1"},
        ],
    }
    tier2 = worker.resolve_scope("芯片")
    assert tier2["status"] == "needs_confirmation"
    assert len(tier2["options"]) == 2

    # Tier 3: child-only deduplicated by root_code, shallowest first.
    responses["search_industry_by_name"] = lambda _: {
        "状态码": "查询成功",
        "匹配列表": [
            {"产业名称": "光刻胶", "产业编码": "xh_1a", "根类目": "XHICC001", "所属路径": "半导体/光刻胶", "级别": "3"},
            {"产业名称": "光刻胶", "产业编码": "xh_1b", "根类目": "XHICC001", "所属路径": "半导体/材料/光刻胶", "级别": "4"},
            {"产业名称": "光刻胶", "产业编码": "xh_2a", "根类目": "XHICC002", "所属路径": "新材料/光刻胶", "级别": "2"},
        ],
    }
    tier3 = worker.resolve_scope("光刻胶")
    assert tier3["status"] == "needs_confirmation"
    assert [c["code"] for c in tier3["candidates"]] == ["xh_2a", "xh_1a"]

    # Tier 4: empty -> not_found.
    responses["search_industry_by_name"] = lambda _: {"状态码": "查询无数据", "匹配列表": []}
    assert worker.resolve_scope("不存在的赛道")["status"] == "not_found"

    # Broad tech labels -> tech_14_chains.
    tech = worker.resolve_scope("硬科技")
    assert tech["status"] == "tech_14_chains" and tech["tech_only"] is True
    assert worker.resolve_scope("科技赛道")["status"] == "tech_14_chains"

    # Region + combined.
    assert worker.resolve_scope(region="全国")["status"] == "all_regions"
    reg = worker.resolve_scope(region="苏州市")
    assert reg["status"] == "resolved" and reg["name"] == "苏州市"
    combined = worker.resolve_scope(industry="硬科技", region="苏州市")
    assert combined["status"] == "resolved"
    assert combined["industry"]["tech_only"] is True
    assert combined["region"]["name"] == "苏州市"


def test_worker_substitutes_next_candidate_when_graphy_fails_and_renders(weekly_worker, tmp_path):
    worker, work, params, calls, responses = weekly_worker

    # First candidate 甲科技 fails get_company_graphy -> worker should substitute 乙智能!
    def fail_first_graphy(args):
        if args["company_name"] == "甲科技股份有限公司":
            return {"状态码": "调用失败", "数据": None}
        return {
            "状态码": "查询成功",
            "数据": {"关系列表": [{"关系名称": "实际控制人", "关联对象": [{"名称": "陈峰", "编号": "P200", "类型": "自然人"}]}]},
        }

    responses["get_company_graphy"] = fail_first_graphy
    params["project_limit"] = 1
    params["tech_only"] = True
    receipt = worker.run_collection(work, params, lambda: None)

    assert receipt["status"] == "complete"
    assert receipt["event_count"] == 2
    assert receipt["project_count"] == 1
    assert receipt["coverage_notes"] == 1  # substitution recorded

    ed_input_path = work / receipt["materials"]["editorial_input"]
    assert ed_input_path.is_file()
    assert len(ed_input_path.read_bytes()) <= 16 * 1024
    ed_input = json.loads(ed_input_path.read_text(encoding="utf8"))
    assert [p["company_name"] for p in ed_input["projects"]] == ["乙智能有限公司"]
    assert any("甲科技股份有限公司" in note for note in ed_input["substituted"])

    # Quick render directly from collected statistics directory
    out_html = tmp_path / "collected.html"
    render_receipt = rw.render(work / "statistics", out_html, receipt_dir=tmp_path / "rcache")
    assert render_receipt["status"] == "ready"
    assert "present_files(filepaths=" in render_receipt["next_action"]


@pytest.mark.skipif(sys.platform == "win32", reason="weekly_tasks uses Linux fcntl")
def test_submit_collection_parameter_validation():
    import weekly_tasks as wt

    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        wt.submit_collection("2026/11/23", "2026-11-29")
    with pytest.raises(ValueError, match="precedes"):
        wt.submit_collection("2026-11-29", "2026-11-23")
    with pytest.raises(ValueError, match="project_limit"):
        wt.submit_collection("2026-11-23", "2026-11-29", project_limit=11)
    with pytest.raises(ValueError, match="request_id"):
        wt.submit_collection("2026-11-23", "2026-11-29", refresh=True)


def test_multi_region_disambiguation_and_collection_merges_pages(weekly_worker):
    worker, work, params, calls, responses = weekly_worker

    def region_handler(args):
        kw = args["keyword"]
        if kw in ("上海", "上海市"):
            return {"状态码": "查询成功", "数据": {"树": [{"名称": "上海市", "代码": "310000", "子节点": []}]}}
        if kw in ("北京", "北京市"):
            return {"状态码": "查询成功", "数据": {"树": [{"名称": "北京市", "代码": "110000", "子节点": []}]}}
        return {"状态码": "查询无数据", "数据": {"树": []}}

    responses["search_region_by_name"] = region_handler
    res = worker.resolve_scope(regions=["上海市", "北京市"])
    assert res["status"] == "resolved"
    assert res["resolved_regions"] == ["上海市", "北京市"]

    # Also accepts delimiter-joined string in region parameter.
    res_str = worker.resolve_scope(region="上海、北京")
    assert res_str["status"] == "resolved"
    assert res_str["resolved_regions"] == ["上海市", "北京市"]

    def financing_by_region(args):
        if args.get("page", 1) > 1:
            return {"状态码": "查询成功", "数据": {"列表": []}}
        reg = args.get("region")
        if reg == "上海市":
            return {
                "状态码": "查询成功",
                "数据": {"列表": [{"融资方": ["上海芯片有限公司"], "投资方": ["沪上基金"], "融资轮次": "天使轮", "融资金额（万元）": "10000", "融资日期": "2026-11-25", "新华产业": "集成电路", "所属市": "上海市", "所属区": "浦东新区"}]},
            }
        if reg == "北京市":
            return {
                "状态码": "查询成功",
                "数据": {"列表": [{"融资方": ["北京智能有限公司"], "投资方": ["京华创投"], "融资轮次": "A轮", "融资金额（万元）": "20000", "融资日期": "2026-11-26", "新华产业": "人工智能", "所属市": "北京市", "所属区": "海淀区"}]},
            }
        return {"状态码": "查询成功", "数据": {"列表": []}}

    responses["search_financing_companies"] = financing_by_region
    params.update(mode="quick", regions=["上海市", "北京市"])
    receipt = worker.run_collection(work, params, lambda: None)
    assert receipt["event_count"] == 2
    queried_regions = {args.get("region") for _, tool, args in calls if tool == "search_financing_companies"}
    assert queried_regions == {"上海市", "北京市"}


def test_pevc_transient_connection_reset_recovers_with_retry(weekly_worker, monkeypatch):
    worker, work, params, calls, responses = weekly_worker
    monkeypatch.setattr(worker, "sleep", lambda _: None)
    attempts = {"n": 0}

    def flaky_pevc(args):
        if args.get("page", 1) > 1:
            return {"状态码": "查询成功", "数据": {"列表": []}}
        attempts["n"] += 1
        if attempts["n"] <= 2:
            raise ConnectionResetError(104, "Connection reset by peer")
        return {
            "状态码": "查询成功",
            "数据": {"列表": [{"融资方": ["重试成功科技有限公司"], "投资方": ["机构A"], "融资轮次": "天使轮", "融资金额（万元）": "5000", "融资日期": "2026-11-25", "新华产业": "人工智能", "所属市": "北京市", "所属区": "海淀区"}]},
        }

    responses["search_financing_companies"] = flaky_pevc
    params["mode"] = "quick"
    receipt = worker.run_collection(work, params, lambda: None)
    assert receipt["status"] == "complete"
    assert receipt["event_count"] == 1
    assert attempts["n"] == 3
