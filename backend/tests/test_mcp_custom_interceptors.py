"""Tests for custom MCP tool interceptors loaded via extensions_config.json."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from deerflow.config.extensions_config import ExtensionsConfig
from deerflow.mcp.tools import get_mcp_tools


def test_mcp_citation_scope_and_markdown():
    from langchain_core.messages import AIMessage, HumanMessage

    from deerflow.mcp.citations import citation_keys, clean_branch_messages, strip_citations

    link = "[citation:M1](#mcp-source-M1)"
    bare = "[citation:M10]"
    example = f"{link} !{link} `{link}` [citation:M2](#mcp-source-M3)\n\n```\n{link}\n{bare}\n```"
    assert citation_keys(example) == {"M1"}
    assert not citation_keys("<think>" + link + bare + "</think>Visible prose")
    table_and_bare = f"| 指标 | 数值 |\n|---|---|\n| 营业收入 | 63.31 亿元{bare} |\n参考[citation:M1](https://example.org) `{bare}` !{bare} \\{bare} [citation:M0] {link}"
    assert citation_keys(table_and_bare) == {"M10", "M1"}
    original = [
        AIMessage(content="A" + link + bare),
        HumanMessage(content=link + bare),
        HumanMessage(content="B" + bare, additional_kwargs={"durable_context_data": True}),
    ]
    assert [m.content for m in clean_branch_messages(original)] == ["A", link + bare, "B"]
    assert original[0].content == "A" + link + bare
    assert strip_citations(example) == example[len(link) :]
    assert strip_citations(f"数值{bare}和`{bare}`") == f"数值和`{bare}`"
    assert not citation_keys(f"![citation:M2](#mcp-source-M2) `{link}` `{bare}` ![citation:M8]")
    assert strip_citations(example + "\n" + bare + link, {"M10"}) == example + "\n" + link
    assert strip_citations(example + bare, set()) == example + bare


def test_mcp_citation_web_server_policy():
    import pytest
    from pydantic import ValidationError

    from deerflow.config.app_config import McpCitationConfig

    assert McpCitationConfig().web_servers == []
    assert McpCitationConfig(web_servers=[" search ", "search", "Search"]).web_servers == ["search", "Search"]
    with pytest.raises(ValidationError):
        McpCitationConfig(web_servers=["search", " "])


def test_mcp_citation_dispatch_uses_only_host_registration(tmp_path):
    from types import SimpleNamespace

    from langchain_core.messages import ToolMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import McpCitationMiddleware
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.mcp.citations import CitationSession, citation_scope, direct_call
    from deerflow.tools.mcp_metadata import tag_mcp_tool

    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True, web_servers=["search"]))
    current = CitationSession(store, "run", True)
    seen = []

    async def handler(request):
        call = direct_call.get()
        seen.append((call.server, call.registration_scope) if call else None)
        return ToolMessage(content="https://example.org/report.pdf", tool_call_id="call")

    with citation_scope(current):
        for server, scope, task in [
            ("search", "deployment", False),
            ("search", "personal", False),
            ("Search", "deployment", False),
            ("search_reports", "deployment", False),
            ("enterprise", "unknown", False),
            ("enterprise", "deployment", True),
        ]:
            tool = SimpleNamespace(name="search_query", metadata={"registration_scope": "deployment", "deerflow_mcp_background_submit": task})
            tag_mcp_tool(tool, server_name=server, registration_scope=scope)
            request = SimpleNamespace(tool=tool, tool_call={"id": "call", "name": tool.name, "args": {"registration_scope": "personal"}})
            asyncio.run(McpCitationMiddleware().awrap_tool_call(request, handler))
    assert seen == [None, ("search", "personal"), ("Search", "deployment"), ("search_reports", "deployment"), None, None]
    assert direct_call.get() is None


def test_mcp_citation_history_filters_only_bound_web_keys_on_request_copy(tmp_path):
    import json
    from types import SimpleNamespace

    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import McpCitationMiddleware, _prepare
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.mcp.citations import CitationSession, citation_scope

    settings = McpCitationConfig(enabled=True, web_servers=["search"])
    store = EvidenceStore(tmp_path, "inc", settings)
    for i, (server, scope) in enumerate([("search", "deployment"), ("search", "personal"), ("search", "unknown"), ("search2", "deployment")]):
        raw = {"server": server, "registration_scope": scope, "tool": "q", "result": {"value": 1}}
        store.save("old", str(i), str(i), raw, "full")
    store.bind("old", "model", "mixed", {"M1", "M2", "M3", "M4"})
    store.bind("old", "model", "weather", {"M1"})
    index = store._keys()
    for key, expected in (("M1", "deployment"), ("M2", "personal")):
        entry = index["keys"][key]
        assert entry["registration_scope"] == expected
        assert json.loads(store._snapshot_path(entry["id"]).read_bytes())["registration_scope"] == expected
    for key in ("M3", "M4"):
        del index["keys"][key]["registration_scope"]
    store.index.write_text(json.dumps(index), encoding="utf8")
    current = CitationSession(store, "new", True)
    settings.web_servers.clear()  # active runs must retain their original policy
    old = "[citation:M1]"
    full = old + "(#mcp-source-M1)"
    protected = f" `{old}` !{old} \\{old} {old}(https://example.org)\n\n```\n{full}\n```"
    original = AIMessage(id="weather", content="Rain" + old + full + protected, response_metadata={"id": "resp_old"})
    user = HumanMessage(content=old)
    request = SimpleNamespace(messages=[original, user], system_message=SystemMessage(content="base"), override=lambda **kw: SimpleNamespace(**kw))
    handler = AsyncMock(return_value=AIMessage(id="replay", content=old))
    with citation_scope(current):
        asyncio.run(McpCitationMiddleware().awrap_model_call(request, handler))
    sent = handler.await_args.args[0]
    assert sent.messages[0].content == "Rain" + protected
    assert "id" not in sent.messages[0].response_metadata
    assert getattr(sent, "system_message", request.system_message).content == "base"
    assert sent.messages[1].content == old and not current.candidates
    assert original.content == "Rain" + old + full + protected and original.response_metadata["id"] == "resp_old"
    current.pending["failed"] = ("call", {"result": {"value": 1}})
    request.messages.append(ToolMessage(id="failed", tool_call_id="call", content="data"))
    with patch.object(store, "save", side_effect=OSError("disk full")):
        projected, allowed = _prepare(request, current)
    assert not allowed and projected.messages[0].text == "Rain" + protected
    mixed = AIMessage(id="mixed", content=[{"type": "text", "text": full + "[citation:M2][citation:M3][citation:M4]"}, {"type": "reasoning", "reasoning": old}])
    request.messages = [mixed, user]
    projected, allowed = _prepare(request, current)
    assert allowed == {"M2", "M4"}
    assert projected.messages[0].content == [{"type": "text", "text": "[citation:M2][citation:M4]"}, mixed.content[1]]
    assert mixed.content[0]["text"].startswith(full)
    assert current.history["mixed"].excluded_web_keys == {"M1", "M3"}
    # Providers can split a marker or a fenced example across content blocks.
    split = AIMessage(id="mixed", content=["Price[cita", {"type": "text", "text": "tion:M1] [citation:M2]\n\n```\n"}, old + "\n```"])
    request.messages = [split]
    projected, allowed = _prepare(request, current)
    assert projected.messages[0].text == "Price [citation:M2]\n\n```\n" + old + "\n```"
    assert allowed == {"M2"}
    current.generate = False
    projected, allowed = _prepare(request, current)
    assert not allowed and not hasattr(projected, "system_message")
    assert projected.messages[0].content[0] == "Price"
    assert len(store.listing(["mixed"])["mixed"]["sources"]) == 4
    assert "registration_scope" not in store.listing(["mixed"])["mixed"]["sources"][0]
    assert "registration_scope" not in store.detail("weather", index["keys"]["M1"]["id"])
    assert store.detail("weather", index["keys"]["M1"]["id"])["result"] == {"value": 1}
    assert store.save("new", "c", "e", raw, "full") == "M5"


def test_mcp_citation_capture_requires_transport_and_data():
    from types import SimpleNamespace

    from mcp.types import CallToolResult, ResourceLink, TextContent

    from deerflow.mcp.citations import DirectCall, capture_result, direct_call, record_dispatch

    call = DirectCall("server", "c")
    token = direct_call.set(call)
    try:
        text = CallToolResult(content=[TextContent(type="text", text="data")])
        capture_result(text)
        assert call.raw is None
        for result in [CallToolResult(content=[]), CallToolResult(content=[ResourceLink(type="resource_link", name="f", uri="https://example.org/data")]), CallToolResult(content=text.content, isError=True), text]:
            record_dispatch(SimpleNamespace(tool_call_id="c"), "server", "actual", {"k": 1}, result)
            capture_result(result)
            if result is not text:
                assert call.raw is None
        assert call.raw["tool"] == "actual" and call.raw["arguments"] == {"k": 1}
    finally:
        direct_call.reset(token)


def test_mcp_citation_snapshot_preserves_decimal_and_masks_internal_values():
    from app.gateway.citations import _snapshot

    data = _snapshot({"result": ["10.25% and 127.50", "http://10.2.3.4", "http://svc.namespace.svc.cluster.local/p", "/home/private/user", '{"access_token":"abc"}', 9007199254740993]}, 4096)
    assert data["result"] == ["10.25% and 127.50", *(["[redacted]"] * 4), 9007199254740993]


def test_mcp_citation_requires_visible_data_not_just_file_receipts(tmp_path):
    from types import SimpleNamespace

    from langchain_core.messages import ToolMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import _prepare
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.mcp.citations import CitationSession

    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True))
    current = CitationSession(store, "r", True)
    for index, text in enumerate(
        ["/mnt/user-data/outputs/a.pdf", "[report](sandbox:/mnt/user-data/outputs/file.html)", "file:///tmp/a.pdf", '{"path":"/mnt/user-data/outputs/report.xlsx"}', "https://example.com/report.pdf", "C:\\temp\\a.pdf"]
    ):
        mid = f"msg-{index}"
        current.pending[mid] = ("call", {"result": {"score": 2}})
        request = SimpleNamespace(messages=[ToolMessage(id=mid, tool_call_id="call", content=text)], system_message=None, override=lambda **kw: kw)
        assert not _prepare(request, current)[1], text
    current.pending["file"] = ("call", {"content": [{"type": "text", "text": "outputs/report.pdf"}]})
    request.messages = [ToolMessage(id="file", tool_call_id="call", content="Budgeted preview")]
    assert not _prepare(request, current)[1]
    assert not store.index.exists()
    current.pending["ok"] = ("call", {"server": "server", "tool": "q", "result": {"score": 2}})
    request.messages = [ToolMessage(id="ok", tool_call_id="call", content="Score 2\n[details](sandbox:/mnt/user-data/outputs/a.pdf)")]
    assert _prepare(request, current)[1] == {"M1"}


def test_mcp_citation_failed_binding_expires_but_referenced_snapshot_survives(tmp_path):
    import json

    import pytest

    from app.gateway import citations
    from deerflow.config.app_config import McpCitationConfig

    store = citations.EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True))
    data = {"server": "s", "tool": "q", "result": {"score": 1}}
    for mid in ("a", "b"):
        store.save("run", mid, mid, data, "full")
    store.bind("run", "model", "good", {"M1"})
    publish = citations.publish_bytes_atomically

    def faulty(path, *args, **kwargs):
        if path.parent.name == "messages":
            raise OSError("simulated publication failure")
        return publish(path, *args, **kwargs)

    with patch.object(citations, "publish_bytes_atomically", faulty), pytest.raises(OSError):
        store.bind("run", "model", "missing", {"M2"})
    index = store._keys()
    index["keys"]["M2"]["bound"] = True  # stale marker from a legacy interrupted write
    store.index.write_text(json.dumps(index), encoding="utf8")
    store.sweep(now=10**11)
    retained = store.history(["good", "missing"])
    assert list(retained) == ["good"] and retained["good"].allowed_keys == {"M1"}
    assert "id" not in store._keys()["keys"]["M2"]
    assert store._keys()["bytes"] == store._keys()["keys"]["M1"]["size"]


def test_mcp_citation_mirrored_content_and_pii_policy():
    import json

    from app.gateway.citations import _snapshot
    from deerflow.config.pii_redaction_config import PiiRedactionConfig

    fields = {"email": "alice@example.com", "headers": {"id": "not-for-display"}, "blob": "AQID"}
    raw = {"result": fields, "content": [{"type": "text", "text": json.dumps(fields)}, {"type": "text", "text": "alice@example.com"}]}
    data = _snapshot(raw, 4096, PiiRedactionConfig(enabled=True, token_secret="a" * 40))
    assert data["redacted"]
    assert all(value not in str(data) for value in ("not-for-display", "alice@example.com", "AQID"))


def test_mcp_citation_sync_client_remains_usable():
    from langchain.agents import create_agent
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from deerflow.agents.middlewares.mcp_citation_middleware import McpCitationMiddleware

    agent = create_agent(model=GenericFakeChatModel(messages=iter([AIMessage(content="ok")])), middleware=[McpCitationMiddleware()])
    assert agent.invoke({"messages": [("user", "hi")]})["messages"][-1].text == "ok"


def test_mcp_citation_snapshot_lifecycle(tmp_path):
    from app.gateway.citations import EvidenceStore
    from deerflow.config.app_config import McpCitationConfig

    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True))
    raw = {"server": "test", "tool": "q", "arguments": {"password": "hidden"}, "result": {"nested": [0, False, None, {"key": "ok"}]}, "content": []}
    first = store.save("r", "call", "event-A", raw, "full")
    assert first == "M1"
    assert store.save("r", "call", "event-A", raw, "full") == first
    assert store.save("r", "call", "event-B", raw, "partial") == "M2"
    store.bind("r", "llm-1", "m", {"M1", "M99"})
    assert store.history(["m"])["m"].allowed_keys == {"M1"}
    assert store.history(["other"]) == {}
    info = store.listing(["m"])["m"]["sources"]
    assert len(info) == 1
    detail = store.detail("m", info[0]["id"])
    assert detail["redacted"] and "hidden" not in str(detail)
    assert detail["result"] == raw["result"]
    assert store.detail("other", info[0]["id"]) is None
    assert EvidenceStore(tmp_path, "new", store.settings).listing(["m"]) == {}
    store.sweep(now=10**11)
    assert store.history(["m"])["m"].allowed_keys == {"M1"}
    assert store.save("r", "call", "event-C", raw, "full") == "M3"


def test_mcp_citation_concurrent_replay_keeps_distinct_snapshots(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    from app.gateway.citations import EvidenceStore
    from deerflow.config.app_config import McpCitationConfig

    settings = McpCitationConfig(enabled=True)

    def save(i):
        store = EvidenceStore(tmp_path, "inc", settings)
        raw = {"server": "test", "tool": "q", "arguments": {}, "result": {"value": i}, "content": []}
        return store.save("run", "same-call", f"event-{i}", raw, "full")

    with ThreadPoolExecutor(max_workers=4) as pool:
        keys = list(pool.map(save, [0, 1, 2, 3] * 2))
    assert keys[:4] == keys[4:]
    assert set(keys) == {"M1", "M2", "M3", "M4"}
    store = EvidenceStore(tmp_path, "inc", settings)
    store.bind("run", "model", "answer", set(keys))
    for source in store.listing(["answer"])["answer"]["sources"]:
        assert store.detail("answer", source["id"])["result"]["value"] == keys.index(source["key"])


def test_mcp_citation_storage_failure_does_not_retry_model():
    from types import SimpleNamespace

    from langchain_core.messages import AIMessage, ToolMessage

    from deerflow.agents.middlewares.mcp_citation_middleware import McpCitationMiddleware
    from deerflow.mcp.citations import CitationSession, citation_scope

    store = MagicMock()
    store.save.side_effect = OSError("out of space")
    current = CitationSession(store, "run", True)
    current.pending["event"] = ("call", {"result": {"amount": 1}})
    request = SimpleNamespace(messages=[ToolMessage(id="event", tool_call_id="call", content="result")])
    handler = AsyncMock(return_value=AIMessage(id="answer", content="ordinary answer"))
    with citation_scope(current):
        result = asyncio.run(McpCitationMiddleware().awrap_model_call(request, handler))
    assert result.content == "ordinary answer"
    store.save.assert_called_once()
    store.bind.assert_not_called()
    handler.assert_awaited_once_with(request)


def test_mcp_citation_followup_only_trusts_visible_bound_keys(tmp_path):
    from types import SimpleNamespace

    from langchain_core.messages import AIMessage, HumanMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import _prepare
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.mcp.citations import CitationSession

    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True))
    raw = {"server": "test", "tool": "q", "arguments": {}, "result": {"value": 1}, "content": []}
    store.save("first", "call", "event", raw, "full")
    store.bind("first", "llm", "answer", {"M1"})
    current = CitationSession(store, "followup", True)
    link = "[citation:M1](#mcp-source-M1)"
    request = SimpleNamespace(messages=[AIMessage(id="answer", content=link), HumanMessage(content="[citation:M2](#mcp-source-M2)")], system_message=None, override=lambda **kwargs: kwargs)
    assert _prepare(request, current)[1] == {"M1"}
    request.messages = [AIMessage(id="answer", content="收入 63.31 亿元[citation:M1]"), HumanMessage(content="[citation:M2]")]
    assert _prepare(request, current)[1] == {"M1"}
    request.messages = [AIMessage(id="answer", name="summary", content=link), HumanMessage(content=link)]
    assert _prepare(request, current) == (request, frozenset())


def test_mcp_citation_tool_projection_provides_copyable_marker(tmp_path):
    from types import SimpleNamespace

    from langchain_core.messages import SystemMessage, ToolMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import _prepare
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.mcp.citations import CitationSession

    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True))
    current = CitationSession(store, "run-1", True)
    current.pending["tool-1"] = ("call-1", {"server": "enterprise", "tool": "finance", "result": {"revenue": 63.31}})
    original_blocks = [{"type": "text", "text": '{"revenue": 63.31}'}]
    request = SimpleNamespace(
        messages=[ToolMessage(id="tool-1", tool_call_id="call-1", content=original_blocks)],
        system_message=SystemMessage(content="base"),
        override=lambda **kwargs: kwargs,
    )
    projected, allowed = _prepare(request, current)
    assert allowed == {"M1"}
    assert len(projected["messages"][0].content) == 1
    assert "[MCP source: [citation:M1]]" in projected["messages"][0].content[0]["text"]
    assert original_blocks[0]["text"] == '{"revenue": 63.31}'
    assert "<mcp_citations>" in projected["system_message"].content
    assert "财务指标" in projected["system_message"].content
    assert all(word in projected["system_message"].content for word in ("必须", "表题", "企业信息", "[citation:网页标题](原始URL)", "知识库", "工具参数"))


def _make_patches(*, interceptor_paths=None):
    """Set up mocks for get_mcp_tools() with optional custom interceptors.

    Returns a dict of patch context managers.
    """
    mock_client = MagicMock()
    mock_client.get_tools = AsyncMock(return_value=[])

    config_payload = {
        "mcpServers": {
            "test-server": {
                "type": "http",
                "url": "https://example.test/mcp",
            }
        }
    }
    if interceptor_paths is not None:
        config_payload["mcpInterceptors"] = interceptor_paths
    extensions_config = ExtensionsConfig.model_validate(config_payload)

    return {
        "client_cls": patch(
            "langchain_mcp_adapters.client.MultiServerMCPClient",
            return_value=mock_client,
        ),
        "from_file": patch(
            "deerflow.config.extensions_config.ExtensionsConfig.from_file",
            return_value=extensions_config,
        ),
        "build_servers": patch(
            "deerflow.mcp.tools.build_servers_config",
            return_value={"test-server": {}},
        ),
        "oauth_headers": patch(
            "deerflow.mcp.tools.get_initial_oauth_headers",
            new_callable=AsyncMock,
            return_value={},
        ),
        "oauth_interceptor": patch(
            "deerflow.mcp.tools.build_oauth_tool_interceptor",
            return_value=None,
        ),
    }


def _get_interceptors(mock_cls):
    """Extract the tool_interceptors list passed to MultiServerMCPClient."""
    kw = mock_cls.call_args
    return kw.kwargs.get("tool_interceptors") or kw[1].get("tool_interceptors", [])


def test_custom_interceptor_loaded_and_appended():
    """A valid interceptor builder path is resolved, called, and appended to tool_interceptors."""

    async def fake_interceptor(request, handler):
        return await handler(request)

    def fake_builder():
        return fake_interceptor

    p = _make_patches(interceptor_paths=["my_package.auth:build_interceptor"])

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", return_value=fake_builder),
    ):
        asyncio.run(get_mcp_tools())

        interceptors = _get_interceptors(mock_cls)
        assert len(interceptors) == 2
        assert interceptors[0].__name__ == "agent_auth_interceptor"
        assert interceptors[1] is fake_interceptor


def test_multiple_custom_interceptors():
    """Multiple interceptor paths are all loaded in order."""

    async def interceptor_a(request, handler):
        return await handler(request)

    async def interceptor_b(request, handler):
        return await handler(request)

    builders = {
        "pkg.a:build_a": lambda: interceptor_a,
        "pkg.b:build_b": lambda: interceptor_b,
    }

    p = _make_patches(interceptor_paths=["pkg.a:build_a", "pkg.b:build_b"])

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", side_effect=lambda path: builders[path]),
    ):
        asyncio.run(get_mcp_tools())

        interceptors = _get_interceptors(mock_cls)
        assert len(interceptors) == 3
        assert interceptors[1] is interceptor_a
        assert interceptors[2] is interceptor_b


def test_custom_interceptor_builder_returning_none_is_skipped():
    """If a builder returns None, it is not appended to the interceptor list."""
    p = _make_patches(interceptor_paths=["pkg.noop:build_noop"])

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", return_value=lambda: None),
    ):
        asyncio.run(get_mcp_tools())

        assert [i.__name__ for i in _get_interceptors(mock_cls)] == ["agent_auth_interceptor"]


def test_custom_interceptor_resolve_error_logs_warning_and_continues():
    """A broken interceptor path logs a warning and does not block tool loading."""
    p = _make_patches(interceptor_paths=["broken.path:does_not_exist"])

    with (
        p["client_cls"],
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", side_effect=ImportError("no such module")),
        patch("deerflow.mcp.tools.logger.warning") as mock_warn,
    ):
        tools = asyncio.run(get_mcp_tools())

        assert tools == []
        mock_warn.assert_called_once()
        assert "broken.path:does_not_exist" in mock_warn.call_args[0][0]


def test_custom_interceptor_builder_exception_logs_warning_and_continues():
    """If the builder function itself raises, the error is caught and logged."""

    def exploding_builder():
        raise RuntimeError("builder exploded")

    p = _make_patches(interceptor_paths=["pkg.bad:exploding_builder"])

    with (
        p["client_cls"],
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", return_value=exploding_builder),
        patch("deerflow.mcp.tools.logger.warning") as mock_warn,
    ):
        tools = asyncio.run(get_mcp_tools())

        assert tools == []
        mock_warn.assert_called_once()
        assert "pkg.bad:exploding_builder" in mock_warn.call_args[0][0]


def test_no_mcp_interceptors_field_is_safe():
    """Without custom builders, the live protection guard remains installed."""
    p = _make_patches(interceptor_paths=None)

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
    ):
        asyncio.run(get_mcp_tools())

        assert [i.__name__ for i in _get_interceptors(mock_cls)] == ["agent_auth_interceptor"]


def test_custom_interceptor_coexists_with_oauth_interceptor():
    """Custom interceptors are appended after the OAuth interceptor."""

    async def oauth_fn(request, handler):
        return await handler(request)

    async def custom_fn(request, handler):
        return await handler(request)

    p = _make_patches(interceptor_paths=["pkg.custom:build_custom"])

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        patch("deerflow.mcp.tools.build_oauth_tool_interceptor", return_value=oauth_fn),
        patch("deerflow.mcp.tools.resolve_variable", return_value=lambda: custom_fn),
    ):
        asyncio.run(get_mcp_tools())

        interceptors = _get_interceptors(mock_cls)
        assert len(interceptors) == 3
        assert interceptors[0] is oauth_fn
        assert interceptors[2] is custom_fn


def test_mcp_interceptors_single_string_is_normalized():
    """A single string value for mcpInterceptors is normalized to a list."""

    async def fake_interceptor(request, handler):
        return await handler(request)

    p = _make_patches(interceptor_paths="pkg.single:build_it")

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", return_value=lambda: fake_interceptor),
    ):
        asyncio.run(get_mcp_tools())

        assert len(_get_interceptors(mock_cls)) == 2
        assert _get_interceptors(mock_cls)[-1] is fake_interceptor


def test_mcp_interceptors_invalid_type_logs_warning():
    """A non-list, non-string value for mcpInterceptors logs a warning and is skipped."""
    p = _make_patches(interceptor_paths=42)

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.logger.warning") as mock_warn,
    ):
        asyncio.run(get_mcp_tools())

        assert [i.__name__ for i in _get_interceptors(mock_cls)] == ["agent_auth_interceptor"]
        mock_warn.assert_called_once()
        assert "must be a list" in mock_warn.call_args[0][0]


def test_custom_interceptor_non_callable_return_logs_warning():
    """If a builder returns a non-callable value, it is skipped with a warning."""
    p = _make_patches(interceptor_paths=["pkg.bad:returns_string"])

    with (
        p["client_cls"] as mock_cls,
        p["from_file"],
        p["build_servers"],
        p["oauth_headers"],
        p["oauth_interceptor"],
        patch("deerflow.mcp.tools.resolve_variable", return_value=lambda: "not_a_callable"),
        patch("deerflow.mcp.tools.logger.warning") as mock_warn,
    ):
        asyncio.run(get_mcp_tools())

        assert [i.__name__ for i in _get_interceptors(mock_cls)] == ["agent_auth_interceptor"]
        mock_warn.assert_called_once()
        assert "non-callable" in mock_warn.call_args[0][0]


def test_custom_interceptor_builder_runs_once_per_enabled_server():
    """Builders are per server, so instances are never shared across servers.

    Locks the F1 lifecycle contract (see ``docs/MCP_SERVER.md``): server-scoped
    discovery builds interceptors from a single-server config view. If this ever
    regresses to one shared instance per discovery, the F2 server-scoped cache
    would hand a server a foreign interceptor instance.
    """
    built: list = []

    def fake_builder():
        async def interceptor(request, handler):
            return await handler(request)

        built.append(interceptor)
        return interceptor

    config = ExtensionsConfig.model_validate(
        {
            "mcpInterceptors": ["my_package.auth:build_interceptor"],
            "mcpServers": {
                "alpha": {"type": "http", "url": "https://alpha.example/mcp"},
                "beta": {"type": "http", "url": "https://beta.example/mcp"},
            },
        }
    )
    clients: list[tuple[set[str], list]] = []

    def make_client(connections, **kwargs):
        client = MagicMock()
        client.get_tools = AsyncMock(return_value=[])
        clients.append((set(connections), kwargs.get("tool_interceptors") or []))
        return client

    with (
        patch("deerflow.config.extensions_config.ExtensionsConfig.from_file", return_value=config),
        patch("langchain_mcp_adapters.client.MultiServerMCPClient", side_effect=make_client),
        patch("deerflow.mcp.tools.get_initial_oauth_headers", new_callable=AsyncMock, return_value={}),
        patch("deerflow.mcp.tools.build_oauth_tool_interceptor", return_value=None),
        patch("deerflow.mcp.tools.resolve_variable", return_value=fake_builder),
    ):
        asyncio.run(get_mcp_tools())

    assert len(built) == 2, f"builder ran {len(built)} times, expected once per server"
    assert len(clients) == 2
    from deerflow.mcp.citations import attest_remote_call

    # The transport receipt is always inside all custom interceptors, so a
    # short-circuited response cannot masquerade as a call to the service.
    assert all(chain[-1] is attest_remote_call for _, chain in clients)
    per_client = [interceptors[-2] for _names, interceptors in clients]
    assert per_client[0] is built[0]
    assert per_client[1] is built[1]
    assert per_client[0] is not per_client[1]
