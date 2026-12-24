"""Run-local, host-issued MCP source identities. Never read these from model text."""

import json
import logging
import re
from collections.abc import Iterator, Set
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from langchain_core.messages import AIMessage, BaseMessage
from markdown_it import MarkdownIt

from deerflow.utils.file_io import await_drained, run_file_io
from deerflow.utils.llm_text import strip_think_blocks

logger = logging.getLogger(__name__)
_PATH = re.compile(r"(?i)(?:sandbox:|file:|[a-z]:[\\/]|\\\\|(?:\.\.?|~)?/)[^\r\n]+")
_FILE_URL = re.compile(r"(?i)[^\s?#]+\.(?:xlsx?|csv|docx?|pptx?|pdf|html?|zip|png|jpe?g|svg|json|txt|md|mp4)(?:[?#]\S*)?")
_LINK_ONLY = re.compile(r"!?\[[^\]\n]*\]\(([^)\n]+)\)")
_SAVED_ONLY = re.compile(r"\[Full [^\n]+ output saved to [^\n]+ \(\d+ chars, ~\d+ tokens\)\.\]")


def has_visible_data(value: Any, depth: int = 0) -> bool:
    """File references alone cannot support a claim, even when wrapped in JSON."""
    if depth > 24 or value is None:
        return False
    if isinstance(value, (list, dict)):
        return any(has_visible_data(v, depth + 1) for v in (value.values() if isinstance(value, dict) else value))
    if not isinstance(value, str):
        return True
    text = value.strip()
    if not text:
        return False
    if text.startswith(("{", "[")):
        try:
            parsed = json.loads(text)
        except (ValueError, RecursionError):
            pass
        else:
            return has_visible_data(parsed, depth + 1)
    for line in text.splitlines():
        item = line.strip().strip("<>\x60")
        if not item:
            continue
        link = _LINK_ONLY.fullmatch(item)
        target = link[1].strip("<>") if link else item
        if not _PATH.fullmatch(target) and not _FILE_URL.fullmatch(target) and not _SAVED_ONLY.fullmatch(item):
            return True
    return False


def has_source_data(raw: dict) -> bool:
    """Inspect the pre-budget payload off the event loop, before issuing a key."""
    if raw.get("content"):
        return any(b["type"] == "text" and has_visible_data(b["text"]) for b in raw["content"])
    return has_visible_data(raw.get("result"))


_LINK = re.compile(r"(?<![!\\])\[citation:(M[1-9]\d{0,8})\](?:\(#mcp-source-\1\)|(?!\())")


def _links(text: str) -> list[re.Match]:
    # Tag each candidate independently so an example inside code cannot borrow
    # the validity of an identical reference in prose.
    if "[citation:M" not in text:
        return []
    matches = list(_LINK.finditer(text))
    if not matches:
        return []
    prefix = "#mcp-position-"
    while prefix in text:
        prefix += "x"
    indexes = iter(range(len(matches)))
    tagged = _LINK.sub(lambda m: f"[citation:{m[1]}]({prefix}{next(indexes)})", text)
    found = []
    for block in MarkdownIt("commonmark").parse(tagged):
        for token in block.children or ():
            if token.type == "link_open":
                href = token.attrGet("href")
                if isinstance(href, str) and href.startswith(prefix) and href[len(prefix) :].isdigit():
                    i = int(href[len(prefix) :])
                    if i < len(matches):
                        found.append(matches[i])
    return found


def citation_keys(text: str) -> set[str]:
    if "[citation:M" not in text:
        return set()
    return {m[1] for m in _links(strip_think_blocks(text))}


def strip_citations(text: str, keys: Set[str] | None = None) -> str:
    """Remove parsed references only. Branches remove all, model requests remove a subset."""
    if keys is not None and not keys:
        return text
    matches = _links(text)
    if not matches:
        return text
    starts = {m.start() for m in matches if keys is None or m[1] in keys}
    return _LINK.sub(lambda m: "" if m.start() in starts else m[0], text)


def strip_message_citations(msg: AIMessage, keys: Set[str]) -> AIMessage:
    """Parse Markdown across visible blocks without rewriting tool calls or reasoning."""
    if isinstance(msg.content, str):
        text = strip_citations(msg.content, keys)
        return msg if text == msg.content else msg.model_copy(update={"content": text})

    # AIMessage.text concatenates strings and text blocks. Fences and markers
    # can span blocks, so use offsets in the joined text and keep block metadata.
    matches = [m for m in _links(msg.text) if m[1] in keys]
    if not matches:
        return msg
    blocks = list(msg.content)
    offset = 0
    for i, block in enumerate(blocks):
        if isinstance(block, str):
            text = block
        elif block.get("type") == "text" and isinstance(block.get("text"), str):
            text = block["text"]
        else:
            continue
        end = offset + len(text)
        for match in reversed(matches):
            if match.end() <= offset:
                break
            if match.start() < end:
                text = text[: max(0, match.start() - offset)] + text[match.end() - offset :]
        blocks[i] = text if isinstance(block, str) else {**block, "text": text}
        offset = end
    return msg.model_copy(update={"content": blocks})


def clean_branch_messages(messages: list) -> list:
    """Clean assistant and internal context text, preserving user examples and the parent."""
    result = []
    for msg in messages:
        data = vars(msg) if isinstance(msg, BaseMessage) else msg
        if not isinstance(data, dict):
            result.append(msg)
            continue
        extra = data.get("additional_kwargs")
        durable = isinstance(extra, dict) and extra.get("durable_context_data") is True
        if data.get("type") in ("ai", "assistant") or durable or data.get("name") == "summary":
            content = data.get("content")
            if isinstance(content, str):
                body = strip_citations(content)
            elif isinstance(content, list):
                body = [strip_citations(b) if isinstance(b, str) else {**b, "text": strip_citations(b["text"])} if isinstance(b, dict) and isinstance(b.get("text"), str) else b for b in content]
            else:
                body = content
            if body != content:
                msg = msg.model_copy(update={"content": body}) if isinstance(msg, BaseMessage) else {**msg, "content": body}
        result.append(msg)
    return result


@dataclass(frozen=True)
class CitationHistory:
    allowed_keys: frozenset[str]
    excluded_web_keys: frozenset[str]


class EvidenceWriter(Protocol):
    web_servers: frozenset[str]

    def save(self, run_id: str, call_id: str, event_id: str, raw: dict, visibility: str) -> str | None: ...
    def bind(self, run_id: str, model_call_id: str, mid: str, keys: set[str]) -> None: ...
    def history(self, mids: list[str]) -> dict[str, CitationHistory]: ...


@dataclass
class CitationSession:
    store: EvidenceWriter
    run_id: str
    generate: bool
    # ToolMessage ids, not provider call IDs (which can repeat).
    tools: dict[str, tuple[str, str]] = field(default_factory=dict)
    pending: dict[str, tuple[str, dict]] = field(default_factory=dict)
    history: dict[str, CitationHistory] = field(default_factory=dict)
    candidates: dict[str, tuple[str, frozenset[str]]] = field(default_factory=dict)

    async def finalize(self, events, thread_id: str, user_id: str | None) -> None:
        """Only the run owner calls this after a successful journal flush."""
        cursor = None
        while self.candidates:
            rows = await events.list_messages_by_run(thread_id, self.run_id, user_id=user_id, before_seq=cursor, limit=100)
            await await_drained(run_file_io(self._commit_messages, rows))
            if len(rows) < 100 or (cursor is not None and rows[0]["seq"] >= cursor):
                break
            cursor = rows[0]["seq"]

    def _commit_messages(self, rows):
        for row in rows:
            msg = row.get("content")
            if not isinstance(msg, dict) or msg.get("type") not in {"ai", "assistant"}:
                continue
            mid = msg.get("id")
            candidate = self.candidates.get(mid)
            if not candidate:
                continue
            meta = row.get("metadata") or {}
            if meta.get("partial") or meta.get("interrupted") or meta.get("caller") != "lead_agent":
                continue
            if msg.get("name") == "summary" or (msg.get("additional_kwargs") or {}).get("hide_from_ui"):
                continue
            body = msg.get("content")
            if isinstance(body, list):
                body = "\n".join(b["text"] for b in body if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
            model_id, allowed = candidate
            keys = citation_keys(body) & allowed if isinstance(body, str) else set()
            if keys:
                self.store.bind(self.run_id, model_id, mid, keys)
                del self.candidates[mid]


@dataclass
class DirectCall:
    server: str
    call_id: str
    registration_scope: str = "unknown"
    receipt: tuple[str, dict] | None = None
    raw: dict | None = None


session: ContextVar[CitationSession | None] = ContextVar("mcp_evidence_session", default=None)
direct_call: ContextVar[DirectCall | None] = ContextVar("direct_mcp_call", default=None)


@contextmanager
def citation_scope(value: CitationSession | None) -> Iterator[None]:
    token = session.set(value)
    try:
        yield
    finally:
        session.reset(token)


def record_dispatch(runtime, server, name, args, result):
    """Only the innermost transport can attest to a successful dispatch."""
    call = direct_call.get()
    if call is not None and call.server == server and getattr(runtime, "tool_call_id", None) == call.call_id:
        call.receipt = (name, dict(args)) if isinstance(args, dict) and getattr(result, "isError", True) is False else None
    return result


async def attest_remote_call(request, handler):
    result = await handler(request)
    if direct_call.get() is None:
        return result
    return record_dispatch(request.runtime, request.server_name, request.name, request.args, result)


def capture_result(result: Any) -> None:
    """Called by the adapter before conversion. No transport metadata leaves this boundary."""
    call = direct_call.get()
    if call is None or call.receipt is None:
        return
    name, args = call.receipt
    try:
        from mcp.types import CallToolResult

        if not isinstance(result, CallToolResult) or result.isError:
            return
        blocks = []
        for item in result.content:
            if item.type == "text":
                blocks.append({"type": "text", "text": item.text})
            elif item.type == "resource_link":
                blocks.append({"type": item.type, "name": item.name, "uri": str(item.uri)})
            elif item.type == "resource" and hasattr(item.resource, "text"):
                blocks.append({"type": item.type, "text": item.resource.text})
            else:
                encoded = getattr(item, "data", None) or getattr(getattr(item, "resource", None), "blob", "")
                blocks.append({"type": item.type, "size_bytes": len(encoded) * 3 // 4 - encoded.count("=")})
        # Resource placeholders, receipts for files and omitted media are not data.
        # A structured-only result is projected as text by the adapter.
        if blocks:
            if not any(b["type"] == "text" and b["text"].strip() for b in blocks):
                return
        elif result.structuredContent is None:
            return
        call.raw = {
            "server": call.server,
            "registration_scope": call.registration_scope,
            "tool": name,
            "arguments": args,
            "result": result.structuredContent,
            "content": blocks,
            "queried_at": datetime.now(UTC).isoformat(),
        }
    except Exception:
        logger.warning("MCP evidence capture skipped", exc_info=True)
