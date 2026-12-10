"""LocalDispatcher：别名映射、主机探测、回退链与降级记录。"""

from __future__ import annotations

import sys
import threading
from typing import Any

import pytest

import _insight_helpers as helpers
from insight_dispatch import (
    ALIAS_ROUTES,
    SERVICE_PORTS,
    DispatcherError,
    FixtureDispatcher,
    LocalDispatcher,
    Route,
    ServiceUnavailable,
    detect_host,
    service_url,
)


class FakeClient:
    """Stand-in for MCPClient: records calls, returns canned payloads."""

    def __init__(self, url: str, responses: dict[str, Any], failures: dict[str, int] | None = None) -> None:
        self.url = url
        self.responses = responses
        # 共享失败计数，重试时新建的会话才能看到剩余次数。
        self.failures = failures if failures is not None else {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.initialized = False
        self.closed = False

    def initialize(self) -> None:
        self.initialized = True

    def call(self, name: str, arguments: dict[str, Any]) -> Any:
        self.calls.append((name, arguments))
        remaining = self.failures.get(name, 0)
        if remaining:
            self.failures[name] = remaining - 1
            raise RuntimeError(f"transient failure for {name}")
        return self.responses.get(name, {"状态码": "查询成功", "数据": {}})

    def close(self) -> None:
        self.closed = True


def make_dispatcher(responses: dict[str, Any], *, available: set[str] | None = None, failures=None):
    created: list[FakeClient] = []

    def factory(service: str, url: str, timeout: float) -> FakeClient:
        client = FakeClient(url, responses, failures)
        created.append(client)
        return client

    dispatcher = LocalDispatcher(
        host="127.0.0.1",
        client_factory=factory,
        availability=lambda host, port: available is None or service_of(port) in available,
    )
    return dispatcher, created


def service_of(port: int) -> str:
    return next(name for name, value in SERVICE_PORTS.items() if value == port)


def test_alias_routes_match_the_documented_service_map() -> None:
    assert ALIAS_ROUTES["search_region_by_name"] == (Route("NER", "search_region_by_name"),)
    assert ALIAS_ROUTES["search_industry_by_name"][0].service == "NER"
    assert ALIAS_ROUTES["search_park_by_name"][0].service == "NER"
    assert ALIAS_ROUTES["search_group_by_name"][0].service == "NER"
    assert ALIAS_ROUTES["find_companies"][0].service == "enterprise"
    assert ALIAS_ROUTES["get_enterprise_listing_process"][0].service == "enterprise"
    assert ALIAS_ROUTES["get_industry_evaluation"][0].service == "industry"
    assert ALIAS_ROUTES["get_industry_chain_tree"][0].service == "industry"
    assert ALIAS_ROUTES["get_industry_patent_list"][0].service == "industry"
    assert ALIAS_ROUTES["get_industry_patent_type_trend"][0].service == "industry"

    # research + policy + news 合并为 knowledge，不再分三个服务。
    assert ALIAS_ROUTES["search_reports"][0] == Route("knowledge", "search_reports")
    assert ALIAS_ROUTES["policy_advance_search"] == (Route("knowledge", "policy_advance_search"),)
    assert ALIAS_ROUTES["get_policy_detail"] == (Route("knowledge", "get_policy_detail"),)
    assert ALIAS_ROUTES["search_opinion_events"] == (Route("knowledge", "search_opinion_events"),)
    assert ALIAS_ROUTES["get_opinion_analysis"] == (Route("knowledge", "get_opinion_analysis"),)

    # 园区 / 科技人才 / 工商人物统一走 entity。
    for alias in ("find_park", "get_park_detail", "find_talents", "get_talent_industry_links", "get_person_basic"):
        assert ALIAS_ROUTES[alias] == (Route("entity", alias),)
    # 产业基金走 finance。
    assert ALIAS_ROUTES["get_industryFund_list"] == (Route("finance", "get_industryFund_list"),)

    policy_list = ALIAS_ROUTES["get_industry_policy_list"]
    assert policy_list[0] == Route("industry", "get_industry_policy_list")
    assert policy_list[1].service == "knowledge"
    assert policy_list[1].tool == "policy_advance_search"
    assert policy_list[1].adapter is not None
    assert policy_list[1].validator is not None

    reports = ALIAS_ROUTES["search_reports"]
    assert reports[1].service == "industry"
    assert reports[1].tool == "get_industry_research_report_list"
    assert reports[1].adapter is not None
    assert reports[1].validator is not None


def test_every_monitor_allowlisted_alias_is_routable() -> None:
    from insight_paths import require_monitor

    require_monitor()
    from region_client import ALLOWED

    missing = sorted(set(ALLOWED) - set(ALIAS_ROUTES))
    assert missing == []


def test_service_urls_use_the_documented_ports() -> None:
    assert SERVICE_PORTS == {
        "NER": 18906,
        "enterprise": 18907,
        "industry": 18908,
        "entity": 18909,
        "finance": 18910,
        "knowledge": 18914,
    }
    assert service_url("knowledge", "172.25.18.172") == (
        "http://172.25.18.172:18914/cece-mcp-servers/knowledge/stream"
    )
    assert service_url("entity", "172.25.18.172") == (
        "http://172.25.18.172:18909/cece-mcp-servers/entity/stream"
    )
    assert service_url("NER", "host.docker.internal") == (
        "http://host.docker.internal:18906/cece-mcp-servers/NER/stream"
    )


def test_detect_host_prefers_explicit_then_env_then_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.setattr("insight_dispatch.probe_port", lambda host, port, timeout=2.0: host == "127.0.0.1")
    assert detect_host() == "127.0.0.1"
    assert detect_host("10.0.0.5") == "10.0.0.5"

    monkeypatch.setenv("MCP_HOST", "mcp.internal")
    assert detect_host() == "mcp.internal"

    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.setattr("insight_dispatch.probe_port", lambda host, port, timeout=2.0: False)
    # 远程主机优先：全部不可达时回退到候选列表首位。
    assert detect_host() == "172.25.18.172"


def test_default_host_is_the_remote_cece_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.setattr("insight_dispatch.probe_port", lambda host, port, timeout=2.0: True)
    assert detect_host() == "172.25.18.172"
    assert LocalDispatcher().host == "172.25.18.172"


def test_unavailable_service_records_issue_instead_of_crashing() -> None:
    dispatcher, created = make_dispatcher({}, available=set())
    with pytest.raises(DispatcherError):
        dispatcher.call("get_industry_evaluation", {"industry_code": "X"})
    assert created == []
    issues = dispatcher.summary()["issues"]
    assert [issue["service"] for issue in issues] == ["industry"]
    assert "不可用" in issues[0]["reason"]


def test_opinion_is_served_by_the_merged_knowledge_service() -> None:
    payload = {"状态码": "查询成功", "舆情列表": []}
    dispatcher, created = make_dispatcher({"search_opinion_events": payload}, available={"knowledge"})
    result = dispatcher.call("search_opinion_events", {"company_name": "甲"})
    assert result == payload
    assert [client.url for client in created] == [
        "http://127.0.0.1:18914/cece-mcp-servers/knowledge/stream"
    ]
    summary = dispatcher.summary()
    assert summary["fallbacks"] == []
    assert summary["issues"] == []


def test_research_reports_fall_back_to_the_industry_report_list() -> None:
    payload = {"状态码": "查询成功", "数据": {"研报列表": [{"研报标题": "甲"}]}}
    dispatcher, created = make_dispatcher(
        {"get_industry_research_report_list": payload}, available={"industry"}
    )
    result = dispatcher.call("search_reports", {"industry_code": "XHICC005006", "page_size": 5})
    assert result == payload
    assert created[0].calls == [
        (
            "get_industry_research_report_list",
            {
                "industry_code": "XHICC005006",
                "industry_type": "SELECTED",
                "page": 1,
                "page_size": 5,
            },
        )
    ]
    summary = dispatcher.summary()
    assert summary["fallbacks"][0]["from"]["service"] == "knowledge"
    assert summary["fallbacks"][0]["to"]["service"] == "industry"
    assert [issue["service"] for issue in summary["issues"]] == ["knowledge"]


def test_policy_list_fallback_adapts_arguments_and_validates_shape() -> None:
    good = {"状态码": "查询成功", "数据": {"政策列表": [{"政策标题": "甲"}]}}
    dispatcher, created = make_dispatcher({"policy_advance_search": good}, available={"knowledge"})
    dispatcher.set_context(industry_name="集成电路")
    result = dispatcher.call(
        "get_industry_policy_list",
        {
            "industry_code": "XHICC005006",
            "industry_type": "SELECTED",
            "region_code": "310000",
            "levels": ["国家级"],
            "page_size": 20,
        },
    )
    assert result == good
    # knowledge 的 policy_advance_search 级别参数名是 level，不是 levels。
    assert created[0].calls == [
        (
            "policy_advance_search",
            {
                "keyword": "集成电路",
                "page": 1,
                "page_size": 20,
                "industry_code": "XHICC005006",
                "industry_type": "SELECTED",
                "region_code": ["310000"],
                "level": ["国家级"],
            },
        )
    ]

    bad_dispatcher, _ = make_dispatcher(
        {"policy_advance_search": {"状态码": "查询成功", "数据": {}}}, available={"knowledge"}
    )
    bad_dispatcher.set_context(industry_name="集成电路")
    with pytest.raises(DispatcherError):
        bad_dispatcher.call("get_industry_policy_list", {"industry_code": "X", "region_code": "310000"})


def test_find_companies_flat_rows_are_nested_for_the_monitor_extractor() -> None:
    payload = {
        "状态码": "查询成功",
        "数据": {
            "总数": 1,
            "列表": [{
                "企业名称": "甲公司",
                "注册资本": "100.00万元",
                "成立日期": "2014-10-13",
                "企业规模": "小型",
                "经营状态": "存续",
                "价值评分": "74.19",
                "科创评分": "64.39",
                "经营地址": "上海市浦东新区",
            }],
        },
    }
    dispatcher, _ = make_dispatcher({"find_companies": payload}, available={"enterprise"})
    result = dispatcher.call("find_companies", {"region_codes": ["310000"]})
    row = result["数据"]["列表"][0]
    assert row["工商信息"]["注册资本"] == "100.00万元"
    assert row["评分信息"] == {"综合评分": "74.19", "科创评分": "64.39"}
    assert row["地址信息"]["经营地址"] == "上海市浦东新区"


def test_transient_error_is_retried_once() -> None:
    payload = {"状态码": "查询成功", "数据": {"评分维度明细": []}}
    dispatcher, created = make_dispatcher(
        {"get_industry_evaluation": payload}, failures={"get_industry_evaluation": 1}
    )
    assert dispatcher.call("get_industry_evaluation", {"industry_code": "X"}) == payload
    assert len(created) == 2  # 失败后会话被丢弃并重建
    assert sum(len(client.calls) for client in created) == 2


def test_first_vendored_module_load_is_thread_safe() -> None:
    import insight_paths

    registered = insight_paths.SIBLING_MODULE_NAMES["mcp_client"]
    previous = sys.modules.pop(registered, None)
    barrier = threading.Barrier(8)
    modules: list[Any] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            barrier.wait()
            modules.append(insight_paths.load_mcp_client())
        except Exception as exc:  # pragma: no cover - 回归失败时记录
            errors.append(exc)

    try:
        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        if previous is not None:
            sys.modules[registered] = previous
        else:
            sys.modules.pop(registered, None)

    assert errors == []
    assert len(modules) == 8
    assert all(hasattr(module, "MCPClient") for module in modules)


def test_sessions_are_thread_local_and_calls_are_counted() -> None:
    payload = {"状态码": "查询成功", "数据": {}}
    dispatcher, created = make_dispatcher({"get_industry_detail": payload})
    results: list[Any] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            results.append(dispatcher.call("get_industry_detail", {"industry_code": "X"}))
        except Exception as exc:  # pragma: no cover - 失败时用于断言
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(results) == 8
    assert dispatcher.summary()["calls"] == 8
    assert len(created) == 8  # 每个线程各自持有一个会话

def test_unknown_alias_is_rejected() -> None:
    dispatcher, _ = make_dispatcher({})
    with pytest.raises(DispatcherError, match="白名单"):
        dispatcher.call("drop_tables", {})


def test_unavailable_knowledge_service_records_issue() -> None:
    dispatcher, created = make_dispatcher({}, available={"industry"})
    with pytest.raises(DispatcherError):
        dispatcher.call("search_opinion_events", {"company_name": "甲"})
    assert created == []
    issues = dispatcher.summary()["issues"]
    assert [issue["service"] for issue in issues] == ["knowledge"]
    assert "不可用" in issues[0]["reason"]


def test_fixture_dispatcher_matches_arguments_and_records_errors() -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["search_opinion_events"] = {"error": "knowledge 服务未启动"}
    dispatcher = FixtureDispatcher(spec)

    local = dispatcher.call("get_industry_company_portrait", {"region_code": "310000"})
    national = dispatcher.call("get_industry_company_portrait", {})
    assert local["数据"]["企业总数"] == 22587
    assert national["数据"]["企业总数"] == 200000

    with pytest.raises(DispatcherError, match="knowledge 服务未启动"):
        dispatcher.call("search_opinion_events", {"company_name": "甲"})
    assert dispatcher.summary()["issues"][0]["alias"] == "search_opinion_events"

    with pytest.raises(DispatcherError, match="未提供别名"):
        dispatcher.call("get_person_basic", {})
