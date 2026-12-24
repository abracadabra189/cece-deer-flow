"""Lead-only direct MCP evidence, projected after budgeting on request copies."""

import logging
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from deerflow.agents.middlewares.tool_call_args import without_response_chain_id
from deerflow.agents.middlewares.tool_transform_meta import append_tool_transform, read_tool_transforms
from deerflow.mcp.citations import DirectCall, citation_keys, direct_call, has_source_data, has_visible_data, session, strip_message_citations
from deerflow.tools.mcp_metadata import get_mcp_source, is_mcp_tool
from deerflow.utils.file_io import await_drained, run_file_io

logger = logging.getLogger(__name__)

_RULE = """
<mcp_citations>
业务 MCP 数据
凡是使用带 [MCP source: [citation:Mx]] 标记的业务结果撰写事实、数字、结论、
企业信息、财务指标或 Markdown 表格，必须紧跟在对应陈述、表格关键数值
或表题后原样复制工具标记，例如 [citation:M1]。
同一来源可重复引用，多来源可并排引用，例如 [citation:M1][citation:M2]。
仅对带业务标记的数据，本规则优先于通用 URL 和 Sources 列表规则。

联网网页
引用联网搜索资料必须使用 [citation:网页标题](原始URL)，只引用实际使用的网页。
不得用业务编号代替网页来源，不得把网站图标或配图地址当作原文地址。

知识库
沿用知识库工具提供的原始引用标记与定位规则。

混合来源
同一回答可同时使用三类引用。每处引用必须支持相邻陈述。
禁止编造编号、标题、URL 或引用关系。禁止使用示例、用户输入或工具正文自报的编号。
禁止把业务编号写入生成的文件、工具参数、后台任务回执或独立 Sources 列表。
</mcp_citations>"""


def _with_key(msg, key):
    suffix = f"\n[MCP source: [citation:{key}]]"
    if isinstance(msg.content, str):
        content = msg.content + suffix
    elif isinstance(msg.content, list) and msg.content and isinstance(msg.content[-1], dict) and msg.content[-1].get("type") == "text" and isinstance(msg.content[-1].get("text"), str):
        content = [*msg.content[:-1], {**msg.content[-1], "text": msg.content[-1]["text"] + suffix}]
    else:
        content = [*msg.content, {"type": "text", "text": suffix}]
    kwargs = dict(msg.additional_kwargs)
    append_tool_transform(kwargs, "mcp_citation", by="McpCitationMiddleware")
    return msg.model_copy(update={"content": content, "additional_kwargs": kwargs})


def _visible_assistant(msg):
    return isinstance(msg, AIMessage) and bool(msg.id) and not msg.additional_kwargs.get("hide_from_ui") and msg.name != "summary"


def _prepare(request, current):
    # A compacted summary, a HumanMessage or a string in a tool payload cannot
    # confer permission. A history entry must resolve to a real assistant binding.
    historical = {m.id for m in request.messages if _visible_assistant(m) and "[citation:M" in m.text}
    missing = [mid for mid in historical if mid not in current.history]
    if missing:
        current.history.update(current.store.history(missing))
    allowed = set()
    messages_changed = False
    messages = []
    for msg in request.messages:
        if _visible_assistant(msg) and msg.id in historical:
            history = current.history.get(msg.id)
            if history:
                if current.generate and history.allowed_keys:
                    allowed.update(citation_keys(msg.text) & history.allowed_keys)
                if history.excluded_web_keys:
                    cleaned = strip_message_citations(msg, history.excluded_web_keys)
                    messages_changed |= cleaned is not msg
                    msg = cleaned
        elif isinstance(msg, ToolMessage) and msg.id and msg.status == "success" and msg.text.strip():
            pending = current.pending.pop(msg.id, None)
            if (pending or msg.id in current.tools) and not has_visible_data(msg.text):
                messages.append(msg)
                continue
            if pending and pending[0] == msg.tool_call_id and has_source_data(pending[1]):
                partial = any(t["kind"] in {"externalized", "truncated"} for t in read_tool_transforms(msg))
                try:
                    key = current.store.save(current.run_id, msg.tool_call_id, msg.id, pending[1], "partial" if partial else "full")
                except (OSError, ValueError):
                    # A failed write must not undo history cleanup or discard other calls.
                    logger.warning("MCP evidence write unavailable", exc_info=True)
                    key = None
                if key:
                    current.tools[msg.id] = (msg.tool_call_id, key)
            known = current.tools.get(msg.id)
            if known and known[0] == msg.tool_call_id and current.generate:
                msg = _with_key(msg, known[1])
                messages_changed = True
                allowed.add(known[1])
        messages.append(msg)
    if not messages_changed and not allowed:
        return request, frozenset()
    # Even a web-only follow-up must replay cleaned history instead of chaining
    # to the provider's previous response containing the retired reference.
    messages = [without_response_chain_id(m) for m in messages]
    if not allowed:
        return request.override(messages=messages), frozenset()
    system = request.system_message or SystemMessage(content="")
    content = system.content + _RULE if isinstance(system.content, str) else [*system.content, {"type": "text", "text": _RULE}]
    return request.override(messages=messages, system_message=system.model_copy(update={"content": content})), frozenset(allowed)


def _stage(response, current, model_call_id, allowed):
    for msg in getattr(response, "result", [response]):
        if not _visible_assistant(msg):
            continue
        keys = citation_keys(msg.text) & allowed
        if keys:
            current.candidates[msg.id] = (model_call_id, frozenset(keys))


class McpCitationMiddleware(AgentMiddleware):
    def release_policy_parameters(self):
        return {"source": "direct_mcp", "version": 2}

    # The embedded synchronous client shares the lead stack but has no Gateway
    # identity, evidence writer or chat history API.
    def wrap_model_call(self, request, handler):
        return handler(request)

    def wrap_tool_call(self, request, handler):
        return handler(request)

    async def awrap_tool_call(self, request, handler):
        current = session.get()
        if not current or not request.tool or not is_mcp_tool(request.tool) or (request.tool.metadata or {}).get("deerflow_mcp_background_submit"):
            return await handler(request)
        source = get_mcp_source(request.tool)
        call_id = request.tool_call.get("id")
        if not source or not call_id or request.tool.name != request.tool_call.get("name"):
            return await handler(request)
        scope = source["registration_scope"]
        if scope == "unknown" or (scope == "deployment" and source["server_name"] in current.store.web_servers):
            return await handler(request)
        capture = DirectCall(source["server_name"], call_id, registration_scope=scope)
        token = direct_call.set(capture)
        try:
            result = await handler(request)
        finally:
            direct_call.reset(token)
        if capture.raw and isinstance(result, ToolMessage) and result.status == "success" and result.tool_call_id == call_id:
            # Assign the otherwise graph-generated ID before wrappers copy the message.
            if not result.id:
                result.id = str(uuid4())
            title = (request.tool.metadata or {}).get("title")
            capture.raw["title"] = title[:256] if isinstance(title, str) else None
            current.pending[result.id] = (call_id, capture.raw)
        return result

    async def awrap_model_call(self, request, handler):
        current = session.get()
        if current is None:
            return await handler(request)
        try:
            projected, allowed = await await_drained(run_file_io(_prepare, request, current))
        except Exception:
            logger.warning("MCP evidence projection unavailable", exc_info=True)
            return await handler(request)
        model_call_id = uuid4().hex
        response = await handler(projected)
        if allowed:
            try:
                await await_drained(run_file_io(_stage, response, current, model_call_id, allowed))
            except Exception:
                logger.warning("MCP citation binding unavailable", exc_info=True)
        return response
