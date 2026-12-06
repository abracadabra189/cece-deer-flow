"""Offline import/view/prepare contracts using the observed Chinese MCP schema."""

import json
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/public/cecemate-early-stage-project-weekly/scripts/report_data.py"
)
SCOPE = {
    "start_date": "2026-11-23",
    "end_date": "2026-11-29",
    "rounds": ["天使轮"],
    "region": None,
    "industry": None,
}


def cli(*args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def row(**changes):
    return {
        "融资方": ["测试公司"],
        "投资方": ["机构甲"],
        "融资轮次": "天使轮",
        "融资金额（万元）": "123.1234567890123456789",
        "融资日期": "2026-11-25",
        "新华产业": "芯片",
        "企业简介": "长" * 20000,
        **changes,
    }


def query(page=1, rows=None, **changes):
    return {
        "tool": "pevc_search_financing_companies",
        "arguments": {
            "page": page,
            "start_date": SCOPE["start_date"],
            "end_date": SCOPE["end_date"],
            "finance_rounds": SCOPE["rounds"],
        },
        "result": {"状态码": "查询成功", "数据": {"列表": rows} if rows else []},
        **changes,
    }


def load(tmp_path, queries, scope=None):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"scope": scope or SCOPE, "queries": queries}, ensure_ascii=False),
        encoding="utf-8",
    )
    directory = tmp_path / "batch"
    return cli("import", directory, manifest), directory


def view(directory, module):
    result = cli("view", directory, "--module", module)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def test_enterprise_evidence_cache_reuses_empty_and_limits_retries(tmp_path):
    result, data = load(tmp_path, [query(rows=[row()]), query(page=2)])
    assert result.returncode == 0, result.stderr
    path = tmp_path / "requests.json"
    common = {"tool": "enterprise_get_enterprise_shareholders", "arguments": {"company_name": "测试公司"}}
    def check(*items):
        path.write_text(json.dumps(items), encoding="utf8")
        result = cli("evidence", data, path)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert [r["status"] for r in check(common, common)] == ["missing"]
    assert check({**common, "result": {"状态码": "查询无数据", "数据": None}})[0]["status"] == "empty"
    assert check({**common, "failure": "ignored duplicate"})[0]["status"] == "empty"
    other = {**common, "arguments": {"company_name": "测试公司", "page": 2}}
    for attempt, state in [(1, "retry"), (1, "retry"), (2, "retry"), (3, "failed"), (3, "failed")]:
        assert check({**other, "attempt": attempt, "failure": "timeout"})[0]["status"] == state
    stored = json.loads((data / "queries.json").read_text(encoding="utf8"))["queries"]
    assert [q["attempt"] for q in stored if q["tool"] == common["tool"]] == [1, 3]
    summary = cli("view", data, "--module", "project_evidence", "--company", "测试公司")
    assert json.loads(summary.stdout)["total"] == 2


def test_direct_fetch_resumes_and_imports_short_and_empty_pages(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from fetch_financing import collect

    scope = {**SCOPE, "region": "江苏省"}
    calls = []
    pages = {
        1: query(rows=[row(), row(融资方=["第二家"])])["result"],
        2: query(rows=[row(融资方=["第三家"], 所属省="江苏省")])["result"],
        3: query()["result"],
    }

    def call(args):
        page = args["page"]
        calls.append(page)
        assert args["region"] == "江苏省"
        return {"content": [{"type": "text", "text": json.dumps(pages[page])}]}

    directory = tmp_path / "monthly"
    pending = collect(directory, scope, call, should_pause=lambda: len(calls) == 1)
    assert pending["next_page"] == 2
    assert not (directory / "statistics").exists()
    result = collect(directory, scope, call)
    assert result["event_count"] == 3
    assert calls == [1, 2, 3]
    report = cli(
        "view", directory / "data", "--statistics-dir", directory / "statistics"
    )
    assert report.returncode == 0, report.stderr
    summary = json.loads(report.stdout)
    assert summary["top_projects"][0]["company_profile"]
    assert len(summary["featured_projects"]) == 3
    assert summary["sector_signals"][0]["event_count"] == 3
    assert summary["insight_metrics"]["top_three_disclosed_share_pct"] == "100.0"
    assert any(r["name"] == "江苏省" for r in summary["regional_distribution"])
    assert collect(directory, scope, call) == result
    assert calls == [1, 2, 3]
    with pytest.raises(ValueError, match="different scope"):
        collect(directory, {**scope, "region": "上海市"}, call)


def test_monitor_command_collects_once_and_resumes_verified_page(tmp_path, monkeypatch, capsys):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import fetch_financing
    import render_weekly

    calls = []

    class Session:
        def __init__(self, endpoint):
            assert endpoint == "http://pevc.test/stream"

        def __call__(self, args):
            calls.append(args["page"])
            return query(rows=[row()] if args["page"] == 1 else [])["result"]

        def close(self):
            pass

    work = tmp_path / "work"
    output = tmp_path / "outputs" / "monitor.html"
    args = ["fetch_financing.py", str(work), "--start-date", SCOPE["start_date"],
            "--end-date", SCOPE["end_date"], "--round", "天使轮", "--output", str(output)]
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setenv(fetch_financing.ENDPOINT_ENV, "http://pevc.test/stream")
    monkeypatch.setattr(fetch_financing, "PevcSession", Session)
    assert fetch_financing.main() == 0
    ready = json.loads(capsys.readouterr().out)
    assert ready["status"] == "ready" and ready["events"] == 1
    assert ready["path"] == str(output)
    assert calls == [1, 2]
    monkeypatch.delenv(fetch_financing.ENDPOINT_ENV)
    with monkeypatch.context() as resumed:
        resumed.setattr(render_weekly, "render_page", lambda *args: pytest.fail("duplicate render"))
        assert fetch_financing.main() == 0
        assert json.loads(capsys.readouterr().out) == ready
        resumed.setattr(sys, "argv", [*args, "--region", "江苏省"])
        assert fetch_financing.main() != 0
        assert "different scope" in capsys.readouterr().err
    output.write_text("interrupted", encoding="utf8")
    assert fetch_financing.main() == 0
    assert "brand-mark" in output.read_text(encoding="utf8")
    assert calls == [1, 2]


def test_direct_fetch_repeated_page_cannot_complete(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from fetch_financing import collect

    response = query(rows=[row()])["result"]
    with pytest.raises(ValueError, match="page 2: repeated financing page"):
        collect(tmp_path, SCOPE, lambda _: response)
    assert (tmp_path / "pages/1.json").exists()
    assert not (tmp_path / "pages/2.json").exists()
    assert not (tmp_path / "statistics").exists()


def test_import_prepare_exact_decimal_and_bounded_evidence(tmp_path):
    result, directory = load(tmp_path, [query(rows=[row()]), query(2)])
    assert result.returncode == 0, result.stderr
    events = view(directory, "events")
    assert events["items"][0]["amount_wan"] == "123.1234567890123456789"
    assert len(json.dumps(events)) < 4000
    q = view(directory, "queries")["items"][0]
    evidence = cli(
        "view",
        directory,
        "--evidence",
        q["snapshot"],
        "--pointer",
        "/数据/列表",
        "--limit",
        1,
    )
    assert evidence.returncode == 0
    assert "长" * 1000 not in evidence.stdout
    output = tmp_path / "stats"
    prepared = cli("prepare", directory, "--output-dir", output)
    assert prepared.returncode == 0, prepared.stderr
    assert (
        json.loads((output / "summary.json").read_text(encoding="utf-8"))[
            "disclosed_amount_wan"
        ]
        == "123.1234567890123456789"
    )


@pytest.mark.parametrize(
    "pages", [[query(rows=[row()])], [query(2)], [query(rows=[row()]), query(3)]]
)
def test_incomplete_pagination_blocks_prepare(tmp_path, pages):
    _, directory = load(tmp_path, pages)
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode != 0
    assert view(directory, "issues")["total"] > 0


def test_zero_events_and_retry_failed_query(tmp_path):
    result, directory = load(tmp_path, [query(failure="timeout")])
    assert result.returncode != 0
    result, _ = load(tmp_path, [query()])
    assert result.returncode == 0, result.stderr
    assert view(directory, "issues")["total"] == 0
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode == 0
    assert (
        json.loads((tmp_path / "stats/summary.json").read_text(encoding="utf-8"))[
            "event_count"
        ]
        == 0
    )


def test_unknown_schema_archived_and_rejected(tmp_path):
    result, directory = load(
        tmp_path, [query(result={"状态码": "查询成功", "数据": {"unknown": []}})]
    )
    assert result.returncode != 0
    assert list((directory / "evidence").iterdir())
    assert view(directory, "issues")["total"]


def test_scope_and_arguments_identity_and_reuse(tmp_path):
    result, directory = load(tmp_path, [query()])
    assert result.returncode == 0
    original = view(directory, "queries")["items"][0]
    result, _ = load(tmp_path, [query(result={"bad": True})])
    assert result.returncode == 0
    assert view(directory, "queries")["items"][0]["id"] == original["id"]
    result, _ = load(tmp_path, [query()], {**SCOPE, "region": "北京"})
    assert result.returncode != 0


def test_source_text_blocks_and_ambiguous_amount(tmp_path):
    source = tmp_path / "response.txt"
    source.write_text(
        json.dumps(
            [
                {
                    "type": "text",
                    "text": json.dumps(
                        query(rows=[row(**{"融资金额（万元）": "数千万元"})])["result"],
                        ensure_ascii=False,
                    ),
                }
            ],
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    q = query()
    del q["result"]
    q["source"] = str(source)
    result, directory = load(tmp_path, [q, query(2)])
    assert result.returncode == 0, result.stderr
    assert view(directory, "events")["items"][0]["amount_wan"] is None
    assert cli("view", directory, "--evidence", "../manifest.json").returncode != 0


def test_peers_unverified_even_with_keyword_and_large_total(tmp_path):
    q = {
        "tool": "enterprise_find_companies",
        "arguments": {"keyword": "芯片"},
        "result": {
            "状态码": "查询成功",
            "数据": {
                "总数": 150712820,
                "列表": [{"企业名称": "芯片公司", "企业简介": "芯片"}],
                "生效筛选": {"keyword": "芯片"},
            },
        },
    }
    result, directory = load(tmp_path, [query(), q])
    assert result.returncode != 0
    peers = view(directory, "peers")["items"]
    assert peers[0]["status"] == "pending_verification"
    assert view(directory, "issues")["total"]


@pytest.mark.parametrize(
    "tool",
    [
        "get_enterprise_basic",
        "get_company_graphy",
        "get_enterprise_shareholders",
        "get_enterprise_management",
        "get_enterprise_financing_detail",
        "get_person_basic",
        "get_person_partner",
        "get_person_enterprise_relations",
        "get_fund_detail_investment_list",
        "get_fund_detail_investor_list",
    ],
)
def test_supporting_tools_preserve_nested_evidence(tmp_path, tool):
    q = {
        "tool": tool,
        "arguments": {"company_name": "测试公司"},
        "result": {
            "状态码": "查询成功",
            "数据": {
                "企业名称": "测试公司",
                "实际控制人": [{"ID": "a" * 32, "类型": "企业"}],
                "未知原字段": "保留",
            },
        },
    }
    result, directory = load(tmp_path, [query(), q])
    assert result.returncode == 0, result.stderr
    records = view(directory, "queries")["items"]
    stored = json.loads(
        (directory / records[1]["snapshot"]).read_text(encoding="utf-8")
    )
    assert stored == q["result"]
    assert "person_no" not in cli("view", directory, "--module", "relations").stdout


def test_null_empty_and_multiple_industry_tags(tmp_path):
    terminal = query(2, result={"状态码": "查询无数据", "数据": None})
    result, directory = load(
        tmp_path, [query(rows=[row(**{"新华产业": ["芯片", "集成电路"]})]), terminal]
    )
    assert result.returncode == 0, result.stderr
    assert view(directory, "events")["items"][0]["industry_node"] == "芯片 / 集成电路"
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode == 0


def test_null_success_is_not_an_empty_page(tmp_path):
    result, directory = load(
        tmp_path, [query(result={"状态码": "查询成功", "数据": None})]
    )
    assert result.returncode != 0
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode != 0


def test_round_scope_mismatch_blocks_prepare(tmp_path):
    q = query()
    q["arguments"]["finance_rounds"] = ["天使轮", "A轮"]
    result, directory = load(tmp_path, [q])
    assert result.returncode != 0
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode != 0


def test_identical_candidate_ids_for_different_keywords_flagged(tmp_path):
    def peer(keyword):
        return {
            "tool": "find_companies",
            "arguments": {
                "keyword": keyword,
                "keyword_scope_types": ["企业简介", "产品服务"],
            },
            "result": {
                "状态码": "查询成功",
                "数据": {
                    "列表": [
                        {"企业名称": "美的", "统一社会信用代码": "id1"},
                        {"企业名称": "京东方", "统一社会信用代码": "id2"},
                    ],
                    "总数": 150712820,
                },
            },
        }

    _, directory = load(tmp_path, [query(), peer("ADC毒素"), peer("中性原子量子")])
    assert any(
        "identical candidate IDs" in r["reason"]
        for r in view(directory, "issues")["items"]
    )


def test_company_filter_and_evidence_text_window(tmp_path):
    q = {
        "tool": "get_enterprise_basic",
        "arguments": {"company_name": "测试公司"},
        "result": {
            "状态码": "查询成功",
            "数据": {"企业简介": "a" * 1000 + "MARKER" + "b" * 1000},
        },
    }
    _, directory = load(tmp_path, [query(), q])
    result = cli("view", directory, "--module", "basic", "--company", "另一公司")
    assert json.loads(result.stdout)["total"] == 0
    snapshot = view(directory, "queries")["items"][1]["snapshot"]
    result = cli(
        "view",
        directory,
        "--evidence",
        snapshot,
        "--pointer",
        "/数据/企业简介",
        "--offset",
        1000,
        "--limit",
        6,
    )
    assert json.loads(result.stdout)["items"] == ["MARKER"]


def test_repeated_pages_rejected(tmp_path):
    result, directory = load(
        tmp_path, [query(rows=[row()]), query(2, rows=[row()]), query(3)]
    )
    assert result.returncode != 0
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode != 0


def test_missing_industry_is_explicit_failure_and_reimport_keeps_evidence(tmp_path):
    incomplete = row()
    del incomplete["新华产业"]
    result, directory = load(tmp_path, [query(rows=[incomplete]), query(2)])
    assert result.returncode != 0
    assert cli("prepare", directory, "--output-dir", tmp_path / "stats").returncode != 0
    first = view(directory, "queries")["items"][0]["snapshot"]
    result, _ = load(tmp_path, [query(rows=[row()])])
    assert result.returncode == 0, result.stderr
    journal = json.loads((directory / "queries.json").read_text(encoding="utf-8"))
    assert len(journal["queries"][0]["attempts"]) == 2
    assert (directory / first).exists()
    assert first != journal["queries"][0]["snapshot"]


def test_sparse_industry_field_preserves_every_event(tmp_path):
    incomplete = row(**{"融资方": ["缺标签公司"]})
    del incomplete["新华产业"]
    result, directory = load(tmp_path, [query(rows=[row(), incomplete]), query(2)])
    assert result.returncode == 0, result.stderr
    assert view(directory, "summary")["missing_fields"]["industry_node"] == 1
    output = tmp_path / "stats"
    result = cli("prepare", directory, "--output-dir", output)
    assert result.returncode == 0, result.stderr
    events = json.loads((output / "events.json").read_text(encoding="utf8"))
    assert len(events) == 2


def test_source_event_id_and_municipality_district_are_preserved(tmp_path):
    _, directory = load(
        tmp_path,
        [
            query(
                rows=[
                    row(
                        **{
                            "事件ID": "event-source-1",
                            "所属省": "上海市",
                            "所属市": "上海市",
                            "所属区": "闵行区",
                        }
                    )
                ]
            ),
            query(2),
        ],
    )
    imported = view(directory, "events")["items"][0]
    assert imported["event_id"] == "event-source-1"
    assert imported["city"] == "闵行区"


@pytest.mark.parametrize(
    "tool",
    [
        "park_get_person_enterprise_relations",
        "pevc_get_query_competitive_Finance",
        "pevc_get_fund_detail_basic",
        "enterprise_get_enterprise_product_service",
    ],
)
def test_current_service_tools_import_without_schema_guessing(tmp_path, tool):
    q = {
        "tool": tool,
        "arguments": {"company_name": "测试公司"},
        "result": {"状态码": "查询成功", "数据": {"核验内容": "保留原始结构"}},
    }
    _, directory = load(tmp_path, [query(), q])
    journal = json.loads((directory / "queries.json").read_text(encoding="utf8"))
    assert journal["queries"][1]["status"] == "complete"
    assert (directory / journal["queries"][1]["snapshot"]).is_file()


def test_final_statistics_can_be_read_without_custom_python(tmp_path):
    _, directory = load(tmp_path, [query(rows=[row()]), query(2)])
    output = tmp_path / "stats"
    assert cli("prepare", directory, "--output-dir", output).returncode == 0
    result = cli("view", directory, "--statistics-dir", output)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["event_count"] == 1
    assert summary["disclosed_amount_wan"] == "123.1234567890123456789"
    result = cli("view", directory, "--statistics-dir", output, "--module", "events")
    assert json.loads(result.stdout)["items"][0]["company_name"] == "测试公司"
    result = cli("view", directory, "--statistics-dir", output, "--module", "rankings")
    assert (
        json.loads(result.stdout)["top_projects"][0]["amount_wan"]
        == "123.1234567890123456789"
    )


def test_financing_business_context_is_available_for_project_selection(tmp_path):
    _, directory = load(
        tmp_path,
        [query(rows=[row(**{"注册资本": "1000万元", "实控人": "待核人名"})]), query(2)],
    )
    item = view(directory, "events")["items"][0]
    assert item["registered_capital"] == "1000万元"
    assert item["reported_controller"] == "待核人名"
    assert item["company_profile"].startswith("长")


def test_bounded_event_preview_exposes_investor_names(tmp_path):
    _, directory = load(tmp_path, [query(rows=[row()]), query(2)])
    assert view(directory, "events")["items"][0]["investors"]["items"] == ["机构甲"]


def test_statistics_view_rejects_a_different_scope(tmp_path):
    _, directory = load(tmp_path, [query(rows=[row()]), query(2)])
    output = tmp_path / "stats"
    assert cli("prepare", directory, "--output-dir", output).returncode == 0
    source = output / "raw/input.json"
    payload = json.loads(source.read_text(encoding="utf8"))
    payload["scope"]["region"] = "不同范围"
    source.write_text(json.dumps(payload), encoding="utf8")
    assert cli("view", directory, "--statistics-dir", output).returncode != 0
