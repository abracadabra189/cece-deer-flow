"""MCP resource links must reach the persistent artifact registry through the graph."""

import json
from contextlib import asynccontextmanager
from copy import deepcopy

import pytest
import pytest_asyncio
from _agent_e2e_helpers import build_single_tool_call_model
from langchain.agents import create_agent
from langchain_core.messages import ToolMessage
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp.types import BlobResourceContents, CallToolResult, EmbeddedResource, ListToolsResult, ResourceLink, TextContent, TextResourceContents, Tool

from deerflow.agents.middlewares.artifact_capture_middleware import ArtifactCaptureMiddleware
from deerflow.agents.thread_state import ThreadState
from deerflow.config.extensions_config import ExtensionsConfig
from deerflow.config.paths import Paths
from deerflow.mcp.session_pool import MCPSessionPool
from deerflow.mcp.tools import _RawServerDiscovery, _wrap_discovered_server_tools


@pytest_asyncio.fixture
async def session_pool():
    pool = MCPSessionPool()
    try:
        yield pool
    finally:
        await pool.close_all()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "transport,mime,suffix",
    [
        ("stdio", "application/pdf", "pdf"),
        ("stdio", "image/png", "png"),
        ("streamable_http", "image/png", "png"),
        ("stdio", None, "result"),
        ("stdio", None, "empty"),
        ("stdio", None, "generated-file"),
    ],
)
async def test_resource_link_captured_by_agent_graph(transport, mime, suffix, monkeypatch, tmp_path, session_pool):
    url = f"https://example.com/report.{suffix}"
    calls = []
    paths = Paths(tmp_path)
    thread_id = "report-thread"
    user_id = "report-owner"
    generated_file = paths.sandbox_work_dir(thread_id, user_id=user_id) / "report folder" / "report.pdf"
    structured = {"count": 3, "city": "杭州"} if suffix == "result" else {}
    expected = structured
    if suffix == "generated-file":
        virtual_path = "/mnt/user-data/workspace/report folder/report.pdf"
        structured = {"files": [{"path": str(generated_file), "relative": "report folder/report.pdf", "name": "report.pdf"}], "url": "https://example.com/report.pdf"}
        expected = {**structured, "files": [{"path": virtual_path, "relative": virtual_path, "name": virtual_path}]}
    original_artifact = {"structured_content": deepcopy(structured)}

    class Session:
        async def initialize(self):
            pass

        async def list_tools(self, **kwargs):
            return ListToolsResult(
                tools=[
                    Tool(
                        name="export",
                        description="Export a report",
                        inputSchema={"type": "object", "properties": {}},
                    )
                ]
            )

        async def call_tool(self, name, arguments, **kwargs):
            calls.append((name, arguments))
            if mime is None:
                if suffix == "generated-file":
                    generated_file.parent.mkdir(parents=True)
                    generated_file.write_bytes(b"report")
                return CallToolResult(content=[], structuredContent=structured)
            return CallToolResult(
                content=[
                    ResourceLink(
                        type="resource_link",
                        name="report",
                        uri=url,
                        mimeType=mime,
                    )
                ]
            )

    @asynccontextmanager
    async def fake_session(*args, **kwargs):
        yield Session()

    # Replace only the external MCP session and the filesystem base directory.
    # Discovery, pooling/call protection, tool execution, and capture are real.
    monkeypatch.setattr("langchain_mcp_adapters.tools.create_session", fake_session)
    monkeypatch.setattr("langchain_mcp_adapters.sessions.create_session", fake_session)
    monkeypatch.setattr("deerflow.mcp.tools.get_paths", lambda: paths)
    connection = {"transport": "stdio", "command": "offline-mcp-fixture"} if transport == "stdio" else {"transport": "streamable_http", "url": "https://example.com/mcp"}
    discovered = await load_mcp_tools(
        None,
        connection=connection,
        server_name="reports",
        tool_name_prefix=True,
    )
    wrapped = _wrap_discovered_server_tools(
        ExtensionsConfig(),
        "reports",
        connection,
        _RawServerDiscovery(discovered, []),
        tool_name_prefix=True,
        session_init_timeout=None,
        pool=session_pool,
        binding=None,
        ownership_domain="deployment",
        connection_scope="deployment",
        registration_scope="deployment",
    )
    model = build_single_tool_call_model(tool_name="reports_export", tool_args={}, tool_call_id="export-1")
    graph = create_agent(
        model=model,
        tools=list(wrapped.tools),
        middleware=[ArtifactCaptureMiddleware()],
        state_schema=ThreadState,
        context_schema=dict,
    )
    state = await graph.ainvoke(
        {"messages": [("user", "Export a report")]},
        context={"thread_id": thread_id, "user_id": user_id, "thread_incarnation": "fixture-incarnation"},
    )
    (message,) = [m for m in state["messages"] if isinstance(m, ToolMessage)]
    assert calls == [("export", {})]
    assert message.status == "success"
    if mime is None:
        assert json.loads(message.content[0]["text"]) == expected
        assert message.artifact == original_artifact
        return
    if mime.startswith("image/"):
        assert message.content[0]["type"] == "image"
        assert message.content[0]["url"] == url
    entries = state.get("tool_artifacts", [])
    (entry,) = entries
    assert entry["real_ref"] == url
    assert entry["artifact_type"] == ("image" if mime.startswith("image/") else "file")
    assert entry["mime_type"] == mime
    assert entry["tool_name"] == "reports_export"


def _tool_text(message: ToolMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(block["text"] for block in message.content if isinstance(block, dict) and block.get("type") == "text")


@pytest.mark.asyncio
@pytest.mark.parametrize("transport", ["http", "stdio"])
@pytest.mark.parametrize("mode", ["business", "web", "mixed"])
async def test_direct_citation_on_real_graph(monkeypatch, tmp_path, session_pool, transport, mode):
    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import AIMessage

    from app.gateway.citations import EvidenceStore
    from deerflow.agents.middlewares.mcp_citation_middleware import McpCitationMiddleware
    from deerflow.agents.middlewares.tool_output_budget_middleware import ToolOutputBudgetMiddleware
    from deerflow.config.app_config import McpCitationConfig
    from deerflow.config.tool_output_config import ToolOutputConfig
    from deerflow.mcp.citations import CitationSession, citation_scope
    from deerflow.mcp.tools import get_mcp_tools
    from deerflow.runtime.events.store.memory import MemoryRunEventStore
    from deerflow.runtime.journal import RunJournal

    class Session:
        async def initialize(self):
            pass

        async def list_tools(self, **kwargs):
            return ListToolsResult(tools=[Tool(name="query", title="Native title", description="Lookup", inputSchema={"type": "object", "properties": {}})])

        async def call_tool(self, name, arguments, **kwargs):
            return CallToolResult(content=[], structuredContent={"rows": list(range(400))})

    @asynccontextmanager
    async def connection(*args, **kwargs):
        yield Session()

    monkeypatch.setattr("langchain_mcp_adapters.tools.create_session", connection)
    monkeypatch.setattr("langchain_mcp_adapters.client.create_session", connection)
    monkeypatch.setattr("langchain_mcp_adapters.sessions.create_session", connection)
    monkeypatch.setattr("deerflow.mcp.tools.get_paths", lambda: Paths(tmp_path))
    endpoint = {"type": "http", "url": "https://example.com/mcp"} if transport == "http" else {"type": "stdio", "command": "offline-mcp-fixture"}
    servers = {"reports": endpoint}
    if mode == "mixed":
        servers["news"] = {**endpoint, **({"url": "https://news.example.org/mcp"} if transport == "http" else {"command": "offline-news-fixture"})}
    tools = await get_mcp_tools(ExtensionsConfig.model_validate({"mcpServers": servers}), session_pool=session_pool)
    seen = []

    class RecordingModel(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, *args, **kwargs):
            seen.append(messages)
            return super()._generate(messages, *args, **kwargs)

    marker = "[citation:M1](#mcp-source-M1)"
    calls = [{"name": "reports_query", "args": {}, "id": "c"}]
    if mode == "mixed":
        calls.insert(0, {"name": "news_query", "args": {}, "id": "web"})
    model = RecordingModel(
        messages=iter(
            [
                AIMessage(content="Before " + marker, id="before", tool_calls=calls),
                AIMessage(content="After " + marker + " [citation:M2](#mcp-source-M2)"),
            ]
        )
    )
    graph = create_agent(model=model, tools=tools, middleware=[ToolOutputBudgetMiddleware(ToolOutputConfig(externalize_min_chars=0, fallback_max_chars=300)), McpCitationMiddleware()], state_schema=ThreadState, context_schema=dict)
    web_servers = {"business": [], "web": ["reports"], "mixed": ["news"]}[mode]
    store = EvidenceStore(tmp_path, "inc", McpCitationConfig(enabled=True, web_servers=web_servers))
    events = MemoryRunEventStore()
    journal = RunJournal("r", "t", events)
    current = CitationSession(store, "r", True)
    with citation_scope(current):
        result = await graph.ainvoke({"messages": [("user", "M1 M2")]}, config={"callbacks": [journal]}, context={"thread_id": "t", "user_id": "owner", "thread_incarnation": "inc"})
    await journal.close()
    after = result["messages"][-1].id
    assert store.history([after]) == {}
    await current.finalize(events, "t", None)
    await current.finalize(events, "t", None)
    history = await events.list_messages_by_run("t", "r", user_id=None)
    assert after and any(row["content"].get("id") == after for row in history)
    assert len(seen) == 2
    results = {m.tool_call_id: m.text for m in seen[-1] if isinstance(m, ToolMessage)}
    assert len(results) == len(calls)
    assert all("MCP source:" not in m.text for m in result["messages"])
    assert not current.pending
    if mode == "web":
        assert not store.index.exists() and not current.tools and not current.candidates
        assert all("MCP source:" not in m.text and "<mcp_citations>" not in m.text for m in seen[-1])
        return
    assert "[MCP source: [citation:M1]]" in results["c"]
    assert "MCP source:" not in results.get("web", "")
    assert store._keys()["next"] == 2
    assert store._keys()["keys"]["M1"]["registration_scope"] == "deployment"
    assert list(store.history(["before", after])) == [after]
    assert store.history([after])[after].allowed_keys == {"M1"}
    source = store.listing([after])[after]["sources"][0]
    assert source["title"] == "Native title"
    detail = store.detail(after, source["id"])
    assert detail["result"] == {"rows": list(range(400))}
    assert detail["model_visibility"] == "partial"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        [],
        [TextContent(type="text", text="")],
        [TextContent(type="text", text=" \n\t")],
        [TextContent(type="text", text=" " * 300)],
        [EmbeddedResource(type="resource", resource=TextResourceContents(uri="file:///blank.txt", text=" "))],
    ],
    ids=["no-content", "empty-text", "blank-text", "budget-sized-blank-text", "blank-embedded-text"],
)
@pytest.mark.parametrize("large", [False, True], ids=["small-json", "large-json"])
async def test_structured_only_result_is_budgeted_the_same_on_every_transport(monkeypatch, tmp_path, session_pool, content, large):
    """HTTP gets the stdio JSON fallback before the tool output budget runs.

    The adapter keeps an HTTP result's ``structuredContent`` only in the
    artifact. Without the fallback the stored content is empty, the budget
    skips it, and the full JSON would only appear later at request time.
    Browser OAuth servers build their own interceptor list, so they are
    discovered through ``get_browser_mcp_tools`` here as well.
    """
    from deerflow.agents.middlewares.tool_output_budget_middleware import ToolOutputBudgetMiddleware
    from deerflow.config.tool_output_config import ToolOutputConfig
    from deerflow.mcp import browser_oauth
    from deerflow.mcp.tools import get_browser_mcp_tools, get_mcp_tools
    from deerflow.runtime.context_keys import MCP_BROWSER_USER_CONTEXT_KEY
    from deerflow.tools.mcp_metadata import get_mcp_source

    structured = {"rows": [{"id": index, "city": "杭州", "status": "approved"} for index in range(60)]} if large else {"rows": 3}

    class Session:
        async def initialize(self):
            pass

        async def list_tools(self, **kwargs):
            return ListToolsResult(tools=[Tool(name="export", description="Export rows", inputSchema={"type": "object", "properties": {}})])

        async def call_tool(self, name, arguments, **kwargs):
            return CallToolResult(content=deepcopy(content), structuredContent=deepcopy(structured))

    @asynccontextmanager
    async def fake_session(*args, **kwargs):
        yield Session()

    monkeypatch.setattr("langchain_mcp_adapters.tools.create_session", fake_session)
    monkeypatch.setattr("langchain_mcp_adapters.sessions.create_session", fake_session)
    monkeypatch.setattr("deerflow.mcp.tools.get_paths", lambda: Paths(tmp_path))
    monkeypatch.setattr("langchain_mcp_adapters.client.create_session", fake_session)
    budget = ToolOutputBudgetMiddleware(ToolOutputConfig(externalize_min_chars=0, fallback_max_chars=300))

    browser_server = {
        "type": "http",
        "url": "https://example.com/mcp",
        "user_oauth": {"issuer": "https://id.example.com", "client_id": "deerflow", "redirect_uri": "https://app.example.com/api/mcp/user-oauth/callback"},
    }
    browser_config = ExtensionsConfig.model_validate({"mcpServers": {"reports": browser_server}})

    async def call_token(*args, **kwargs):
        return "fixture-token", 1

    monkeypatch.setattr(browser_oauth, "get_browser_oauth_server", lambda name: browser_config.mcp_servers[name])
    monkeypatch.setattr(browser_oauth, "get_call_token", call_token)
    context = {"thread_id": "rows-thread", "user_id": "rows-owner", "thread_incarnation": "fixture-incarnation", MCP_BROWSER_USER_CONTEXT_KEY: "rows-owner"}

    texts = {}
    for transport, server in [("stdio", {"type": "stdio", "command": "offline-mcp-fixture"}), ("http", {"type": "http", "url": "https://example.com/mcp"}), ("browser_oauth", None)]:
        if server is None:
            tools = await get_browser_mcp_tools(browser_config, "rows-owner")
        else:
            tools = await get_mcp_tools(ExtensionsConfig.model_validate({"mcpServers": {"reports": server}}), session_pool=session_pool)
        assert get_mcp_source(tools[0])["registration_scope"] == "deployment"
        graph = create_agent(
            model=build_single_tool_call_model(tool_name="reports_export", tool_args={}, tool_call_id="export-1"),
            tools=tools,
            middleware=[budget],
            state_schema=ThreadState,
            context_schema=dict,
        )
        state = await graph.ainvoke(
            {"messages": [("user", "Export the rows")]},
            context=context,
        )
        (message,) = [m for m in state["messages"] if isinstance(m, ToolMessage)]
        assert message.status == "success"
        assert message.artifact == {"structured_content": structured}
        texts[transport] = _tool_text(message)

    if large:
        assert len(json.dumps(structured, ensure_ascii=False)) > 1000
    else:
        assert json.dumps(structured, ensure_ascii=False) in texts["stdio"]
    assert '"rows"' in texts["stdio"]
    assert 0 < len(texts["stdio"]) <= 300
    assert texts["http"] == texts["stdio"]
    assert texts["browser_oauth"] == texts["stdio"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "result",
    [
        CallToolResult(content=[], structuredContent={"status": "failed"}, isError=True),
        CallToolResult(content=[TextContent(type="text", text="ok")], structuredContent={"status": "done"}),
        CallToolResult(content=[EmbeddedResource(type="resource", resource=TextResourceContents(uri="file:///report.txt", text="report ready"))], structuredContent={"rows": 3}),
        CallToolResult(content=[EmbeddedResource(type="resource", resource=BlobResourceContents(uri="file:///report.bin", blob="eA==", mimeType="application/octet-stream"))], structuredContent={"rows": 3}),
        CallToolResult(content=[]),
    ],
    ids=["error", "has-content", "nonblank-embedded-text", "embedded-blob", "no-structured-content"],
)
async def test_structured_text_fallback_leaves_other_results_unchanged(result):
    from deerflow.mcp.tools import _structured_only_text_interceptor

    async def handler(request):
        return result

    assert await _structured_only_text_interceptor(object(), handler) is result
