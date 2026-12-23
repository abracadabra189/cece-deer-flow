"""Read-only assistant-message evidence. No endpoint accepts a filesystem path."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from app.gateway.authz import require_permission
from app.gateway.citations import owner_store
from app.gateway.conversation_access import _visible_text
from app.gateway.conversation_reader import default_history_hidden_run_ids
from app.gateway.deps import get_config, get_current_user, get_run_event_store, get_run_manager, get_thread_store
from deerflow.config.app_config import AppConfig
from deerflow.mcp.citations import citation_keys
from deerflow.utils.file_io import run_file_io
from deerflow.utils.thread_id import ThreadId

router = APIRouter(prefix="/api/threads", tags=["threads"])
logger = logging.getLogger(__name__)


def _unavailable():
    return HTTPException(404, "Citation unavailable", headers={"Cache-Control": "private, no-store"})


def _visible_keys(rows, wanted):
    found = {}
    for row in rows:
        metadata = row.get("metadata") or {}
        if metadata.get("partial") or metadata.get("interrupted"):
            continue
        content = row.get("content")
        mid = content.get("id") if isinstance(content, dict) else None
        if not isinstance(mid, str) or mid not in wanted:
            continue
        visible = _visible_text(row)
        if visible and visible[0] == "assistant":
            found[mid] = citation_keys(visible[1])
    return found


async def _read(request, response, config, tid, mids, evidence_id=None):
    response.headers["Cache-Control"] = "private, no-store"
    settings = config.mcp_citations
    owner = await get_current_user(request)
    if not settings.enabled or not settings.display or not owner:
        raise _unavailable()
    thread = await get_thread_store(request).get(tid, user_id=owner)
    if not thread or thread.get("user_id") != owner or not thread.get("incarnation"):
        raise _unavailable()
    manager = get_run_manager(request)
    hidden = await default_history_hidden_run_ids(manager, tid, user_id=owner)
    try:
        store = await run_file_io(owner_store, tid, owner, thread["incarnation"], settings, getattr(config, "pii_redaction", None))
        mappings = await run_file_io(store.listing, mids)
        by_run = {}
        for mid, item in mappings.items():
            if item["run_id"] not in hidden:
                by_run.setdefault(item["run_id"], set()).add(mid)
        visible = {}
        for rid, wanted in by_run.items():
            cursor = None
            while wanted:
                rows = await get_run_event_store(request).list_messages_by_run(tid, rid, user_id=owner, before_seq=cursor, limit=100)
                found = await run_file_io(_visible_keys, rows, wanted)
                visible.update(found)
                wanted.difference_update(found)
                if len(rows) < 100 or (cursor is not None and rows[0]["seq"] >= cursor):
                    break
                cursor = rows[0]["seq"]
        pending = not evidence_id and len(visible) < len(mids) and await manager.has_inflight(tid)
        results = []
        for mid in mids:
            sources = [s for s in mappings.get(mid, {}).get("sources", []) if s["key"] in visible.get(mid, ())]
            if evidence_id is not None:
                if any(item["id"] == evidence_id for item in sources):
                    detail = await run_file_io(store.detail, mid, evidence_id)
                    if detail:
                        return detail
                raise _unavailable()
            status = "available" if sources else ("pending" if pending else "unavailable")
            unavailable = [key for key in mappings.get(mid, {}).get("unavailable_keys", ()) if key in visible.get(mid, ())]
            results.append({"message_id": mid, "sources": sources, "status": status, "unavailable_keys": unavailable})
        return {"messages": results}
    except (ValueError, TypeError, KeyError, AttributeError, OSError):
        logger.warning("MCP evidence unavailable")
        raise _unavailable() from None


@router.get("/{thread_id}/citations")
@require_permission("runs", "read", owner_check=True, require_existing=True)
async def batch_citations(thread_id: ThreadId, request: Request, response: Response, message_id: Annotated[list[str], Query(min_length=1, max_length=50)], config: AppConfig = Depends(get_config)):
    if any(not mid or len(mid) > 512 for mid in message_id):
        raise HTTPException(422, "Invalid message ID")
    return await _read(request, response, config, thread_id, list(dict.fromkeys(message_id)))


@router.get("/{thread_id}/messages/{message_id}/citations")
@require_permission("runs", "read", owner_check=True, require_existing=True)
async def message_citations(thread_id: ThreadId, message_id: str, request: Request, response: Response, config: AppConfig = Depends(get_config)):
    return (await _read(request, response, config, thread_id, [message_id]))["messages"][0]


@router.get("/{thread_id}/messages/{message_id}/citations/{evidence_id}")
@require_permission("runs", "read", owner_check=True, require_existing=True)
async def citation_detail(thread_id: ThreadId, message_id: str, evidence_id: str, request: Request, response: Response, config: AppConfig = Depends(get_config)):
    return await _read(request, response, config, thread_id, [message_id], evidence_id)
