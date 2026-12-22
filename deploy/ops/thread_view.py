"""ADK-inspired split-pane conversation and trace waterfall renderer.

Shared by ``/threads/{thread_id}`` and ``/runs/{run_id}`` in the read-only
operations console. Parses persisted ``run_events`` rows without importing
the ``deerflow`` harness package and degrades gracefully for legacy plain-text
rows.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from pricing import estimate_run_cost, fmt_cost
from skills import activation_label, category_label
from skills import display_name as skill_display_name
from ui import TZ, clip, esc, fmt_dt, fmt_duration, fmt_tokens, origin_label, pretty_json, status_badge

# Keep inline SSR payloads small; full payloads are fetched lazily from
# ``/api/threads/{thread_id}/events/{seq}`` when an operator inspects them.
INLINE_PREVIEW_CHARS = 6000
INLINE_MESSAGE_CHARS = 12000

_ARG_PRIORITY = (
    "query",
    "command",
    "cmd",
    "path",
    "file_path",
    "url",
    "skill_name",
    "description",
    "prompt",
    "task",
    "name",
    "sql",
    "pattern",
)

_CODE_BLOCK_RE = re.compile(r"```([A-Za-z0-9_+-]*)\n(.*?)```", re.DOTALL)
_INLINE_CODE_RE = re.compile(r"`([^`\n]+)`")
_BOLD_RE = re.compile(r"\*\*([^\n*]+)\*\*")


def _safe_json_loads(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text or text[0] not in "{[":
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def _extract_text_and_blocks(raw_content: Any) -> tuple[str, list[str], list[str]]:
    """Return ``(text, thinking_parts, attachment_labels)`` from LangChain content."""
    if raw_content is None:
        return "", [], []
    if isinstance(raw_content, str):
        return raw_content, [], []
    if isinstance(raw_content, list):
        texts: list[str] = []
        thinking: list[str] = []
        attachments: list[str] = []
        for item in raw_content:
            if isinstance(item, str):
                if item:
                    texts.append(item)
                continue
            if not isinstance(item, dict):
                texts.append(str(item))
                continue
            kind = str(item.get("type") or "").lower()
            if kind in ("text", "output_text", "input_text"):
                value = item.get("text")
                if isinstance(value, str) and value:
                    texts.append(value)
            elif kind in ("thinking", "reasoning"):
                value = item.get("thinking") or item.get("reasoning") or item.get("text") or ""
                if isinstance(value, str) and value.strip():
                    thinking.append(value.strip())
            elif kind in ("image_url", "image", "file", "input_audio", "document"):
                name = (
                    item.get("filename")
                    or item.get("name")
                    or (item.get("file") or {}).get("filename")
                    or kind
                )
                attachments.append(str(name))
            elif "text" in item and isinstance(item["text"], str):
                texts.append(item["text"])
        return "\n".join(texts).strip(), thinking, attachments
    return pretty_json(raw_content), [], []


def _normalize_tool_calls(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_calls = payload.get("tool_calls")
    if not isinstance(raw_calls, list) or not raw_calls:
        raw_calls = (payload.get("additional_kwargs") or {}).get("tool_calls")
    if not isinstance(raw_calls, list):
        return []
    calls: list[dict[str, Any]] = []
    for item in raw_calls:
        if not isinstance(item, dict):
            continue
        if "function" in item and isinstance(item["function"], dict):
            fn = item["function"]
            name = str(fn.get("name") or "tool")
            raw_args = fn.get("arguments")
            args = _safe_json_loads(raw_args) if isinstance(raw_args, str) else raw_args
            if args is None:
                args = raw_args if raw_args is not None else {}
        else:
            name = str(item.get("name") or "tool")
            args = item.get("args")
            if args is None:
                args = item.get("arguments", {})
            if isinstance(args, str):
                parsed_args = _safe_json_loads(args)
                if parsed_args is not None:
                    args = parsed_args
        calls.append(
            {
                "id": str(item.get("id") or ""),
                "name": name,
                "args": args,
            }
        )
    return calls


def summarize_args(args: Any, limit: int = 84) -> str:
    """Produce a compact single-line summary of tool call arguments."""
    if isinstance(args, dict):
        if not args:
            return ""
        parts: list[str] = []
        picked: set[str] = set()
        for key in _ARG_PRIORITY:
            if key in args and args[key] not in (None, "", [], {}):
                parts.append(f"{key}={clip(args[key], 44)}")
                picked.add(key)
                if len(parts) >= 2:
                    break
        if not parts:
            for key, value in args.items():
                if value not in (None, "", [], {}):
                    parts.append(f"{key}={clip(value, 44)}")
                    if len(parts) >= 2:
                        break
        return clip(", ".join(parts), limit)
    if isinstance(args, str):
        return clip(args, limit)
    if args is None:
        return ""
    return clip(pretty_json(args), limit)


def _format_ms(ms: int | float | None) -> str:
    if ms is None:
        return "—"
    value = max(0, int(round(ms)))
    if value < 1000:
        return f"{value}ms"
    seconds = value / 1000.0
    if seconds < 60:
        return f"{seconds:.1f}s"
    whole = int(seconds)
    if whole < 3600:
        return f"{whole // 60}m{whole % 60:02d}s"
    return f"{whole // 3600}h{(whole % 3600) // 60:02d}m"


def _format_bytes(char_count: int) -> str:
    if char_count >= 10_000:
        return f"{char_count / 1000:.1f}K 字"
    return f"{char_count} 字"


def _ts_ms(value: Any) -> float | None:
    if isinstance(value, datetime):
        return value.timestamp() * 1000.0
    return None


def _fmt_time_precise(value: Any) -> str:
    if not isinstance(value, datetime):
        return "—"
    return value.astimezone(TZ).strftime("%H:%M:%S")


def render_rich_text(text: str) -> str:
    """Escape text and apply lightweight, XSS-safe code/emphasis formatting."""
    if not text:
        return ""
    out: list[str] = []
    pos = 0
    for match in _CODE_BLOCK_RE.finditer(text):
        before = text[pos : match.start()]
        if before:
            out.append(_format_inline(before))
        lang = match.group(1).strip()
        code = match.group(2)
        lang_tag = f'<span class="tv-code-lang">{esc(lang)}</span>' if lang else ""
        out.append(f'<div class="tv-code-wrap">{lang_tag}<pre class="tv-code"><code>{esc(code)}</code></pre></div>')
        pos = match.end()
    tail = text[pos:]
    if tail:
        out.append(_format_inline(tail))
    return "".join(out)


def _format_inline(chunk: str) -> str:
    escaped = esc(chunk)
    escaped = _INLINE_CODE_RE.sub(r'<code class="tv-inline">\1</code>', escaped)
    escaped = _BOLD_RE.sub(r"<strong>\1</strong>", escaped)
    return f'<span class="tv-text-seg">{escaped}</span>'


def parse_event(row: dict[str, Any]) -> dict[str, Any]:
    """Parse one ``run_events`` row into a normalized structure for rendering."""
    seq = int(row["seq"])
    run_id = str(row.get("run_id") or "")
    event_type = str(row.get("event_type") or "")
    category = str(row.get("category") or "")
    raw_content = "" if row.get("content") is None else str(row.get("content"))
    raw_meta = row.get("event_metadata")
    meta = raw_meta if isinstance(raw_meta, dict) else (_safe_json_loads(raw_meta) or {})
    if not isinstance(meta, dict):
        meta = {}
    payload = _safe_json_loads(raw_content)
    created_at = row.get("created_at")

    caller = str(meta.get("caller") or "")
    is_internal = caller.startswith("middleware:")
    is_subagent = caller.startswith("subagent:") or event_type.startswith("subagent.")

    text = ""
    reasoning = ""
    attachments: list[str] = []
    tool_calls: list[dict[str, Any]] = []
    tool_call_id = ""
    tool_name = ""
    tool_status = "ok"
    skill_refs: list[str] = []
    skill_usages: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    model_name = str(meta.get("model") or "")
    kind = "trace"
    label = event_type
    summary = ""

    if event_type == "llm.human.input":
        kind = "human"
        label = "用户"
        if isinstance(payload, dict):
            text, _, attachments = _extract_text_and_blocks(payload.get("content"))
            extra = payload.get("additional_kwargs") or {}
            if isinstance(extra, dict) and isinstance(extra.get("skill_references"), list):
                skill_refs = [str(item) for item in extra["skill_references"] if item]
        else:
            text = raw_content
        summary = clip(text, 80) or (f"[{len(attachments)} 个附件]" if attachments else "(空消息)")

    elif event_type == "llm.ai.response":
        kind = "ai"
        label = "助手"
        if isinstance(payload, dict):
            text, thinking_blocks, attachments = _extract_text_and_blocks(payload.get("content"))
            extra = payload.get("additional_kwargs") or {}
            resp_meta = payload.get("response_metadata") or {}
            if isinstance(extra, dict):
                for key in ("reasoning_content", "reasoning"):
                    val = extra.get(key)
                    if isinstance(val, str) and val.strip():
                        thinking_blocks.insert(0, val.strip())
                if isinstance(extra.get("skill_usages"), list):
                    skill_usages = [u for u in extra["skill_usages"] if isinstance(u, dict) and u.get("name")]
            if isinstance(payload.get("reasoning_content"), str) and payload["reasoning_content"].strip():
                thinking_blocks.insert(0, payload["reasoning_content"].strip())
            reasoning = "\n\n".join(dict.fromkeys(thinking_blocks))
            tool_calls = _normalize_tool_calls(payload)
            if isinstance(payload.get("usage_metadata"), dict):
                usage = payload["usage_metadata"]
            elif isinstance(resp_meta, dict) and isinstance(resp_meta.get("token_usage"), dict):
                usage = resp_meta["token_usage"]
            if isinstance(resp_meta, dict) and resp_meta.get("model_name"):
                model_name = str(resp_meta["model_name"])
        else:
            text = raw_content

        if tool_calls and not text:
            names = ", ".join(c["name"] for c in tool_calls[:3])
            suffix = f" +{len(tool_calls) - 3}" if len(tool_calls) > 3 else ""
            label = "LLM · 调用工具"
            summary = f"⚡ {names}{suffix}"
        elif tool_calls:
            summary = f"⚡ {', '.join(c['name'] for c in tool_calls[:2])} · {clip(text, 50)}"
        else:
            summary = clip(text, 80) or (f"思考 {len(reasoning)} 字" if reasoning else "(空响应)")

    elif event_type == "llm.tool.result":
        kind = "tool"
        if isinstance(payload, dict):
            tool_call_id = str(payload.get("tool_call_id") or meta.get("tool_call_id") or "")
            tool_name = str(payload.get("name") or meta.get("tool_name") or "tool")
            text, _, attachments = _extract_text_and_blocks(payload.get("content"))
            raw_status = str(payload.get("status") or "").lower()
            if raw_status == "error" or payload.get("is_error"):
                tool_status = "error"
        else:
            tool_call_id = str(meta.get("tool_call_id") or "")
            tool_name = str(meta.get("tool_name") or "tool")
            text = raw_content
        label = f"工具 · {tool_name}"
        summary = clip(text, 80) or "(空返回)"

    elif event_type in ("run.error", "llm.error") or category == "error":
        kind = "error"
        label = event_type
        err_type = str(meta.get("error_type") or "")
        text = raw_content if not isinstance(payload, dict) else pretty_json(payload)
        summary = clip(f"{err_type}: {text}" if err_type and err_type not in text else text, 90) or event_type

    elif event_type.startswith("middleware:") or category == "middleware":
        kind = "middleware"
        tag = event_type.split(":", 1)[1] if ":" in event_type else event_type
        label = f"MW · {tag}"
        if isinstance(payload, dict):
            changes = payload.get("changes") if isinstance(payload.get("changes"), dict) else {}
            if changes.get("skill_name"):
                summary = f"激活技能 {skill_display_name(str(changes['skill_name']))}"
            elif payload.get("reason"):
                summary = clip(payload["reason"], 80)
            elif payload.get("action"):
                summary = clip(f"{payload['action']} {payload.get('detail') or ''}", 80)
            else:
                summary = clip(pretty_json(payload), 80)
        else:
            summary = clip(raw_content, 80) or tag

    elif event_type.startswith("subagent.") or category == "subagent":
        kind = "subagent"
        label = event_type
        if isinstance(payload, dict):
            agent = payload.get("subagent_type") or payload.get("agent") or payload.get("name") or ""
            desc = payload.get("description") or payload.get("status") or payload.get("task") or ""
            summary = clip(f"{agent}: {desc}" if agent and desc else (agent or desc or pretty_json(payload)), 80)
        else:
            summary = clip(raw_content, 80) or event_type

    elif event_type == "context:memory" or category == "context":
        kind = "context"
        label = "记忆上下文"
        summary = clip(raw_content, 80) or "注入记忆上下文"

    elif event_type == "workspace.changes" or category == "workspace":
        kind = "workspace"
        label = "工作区变更"
        if isinstance(payload, dict):
            files = payload.get("files") or payload.get("changes") or []
            if isinstance(files, list) and files:
                summary = f"{len(files)} 个文件变更"
            else:
                summary = clip(pretty_json(payload), 80)
        else:
            summary = clip(raw_content, 80) or "工作区变更"

    else:
        kind = "trace"
        label = event_type or "trace"
        summary = clip(raw_content, 80) or event_type

    if is_subagent and kind in ("human", "ai", "tool"):
        label = f"Subagent · {label}"

    # Build compact inspector payload (lazily expandable via API when truncated).
    truncated = len(raw_content) > INLINE_PREVIEW_CHARS
    raw_preview = pretty_json(payload) if payload is not None else raw_content
    if len(raw_preview) > INLINE_PREVIEW_CHARS:
        raw_preview = raw_preview[:INLINE_PREVIEW_CHARS] + "\n…（已截断，正在加载完整内容）"
        truncated = True

    structured: dict[str, Any] = {
        "event_type": event_type,
        "category": category,
        "caller": caller or "main",
        "model": model_name,
        "tool_name": tool_name,
        "tool_call_id": tool_call_id,
        "tool_status": tool_status if kind == "tool" else "",
        "usage": usage,
        "metadata": meta,
        "reasoning": reasoning[:INLINE_PREVIEW_CHARS] if reasoning else "",
        "text": text[:INLINE_PREVIEW_CHARS] if text else "",
        "tool_calls": [
            {
                "id": call["id"],
                "name": call["name"],
                "args": clip(pretty_json(call["args"]), 2000) if not isinstance(call["args"], str) else clip(call["args"], 2000),
            }
            for call in tool_calls
        ],
        "skill_refs": skill_refs,
        "skill_usages": [
            {
                "name": skill_display_name(str(u.get("name") or "")),
                "raw_name": str(u.get("name") or ""),
                "category": category_label(u.get("category")),
                "activation": activation_label(u.get("activation")),
            }
            for u in skill_usages
        ],
    }

    return {
        "seq": seq,
        "run_id": run_id,
        "event_type": event_type,
        "category": category,
        "kind": kind,
        "label": label,
        "summary": summary,
        "caller": caller,
        "is_internal": is_internal,
        "is_subagent": is_subagent,
        "created_at": created_at,
        "ts_ms": _ts_ms(created_at),
        "ts_str": _fmt_time_precise(created_at),
        "dt_str": fmt_dt(created_at),
        "text": text,
        "reasoning": reasoning,
        "attachments": attachments,
        "tool_calls": tool_calls,
        "tool_call_id": tool_call_id,
        "tool_name": tool_name,
        "tool_status": tool_status,
        "skill_refs": skill_refs,
        "skill_usages": skill_usages,
        "usage": usage,
        "model": model_name,
        "content_len": len(raw_content),
        "truncated": truncated,
        "raw_preview": raw_preview,
        "structured": structured,
        "meta": meta,
        "payload": payload,
    }


def build_event_detail_payload(row: dict[str, Any]) -> dict[str, Any]:
    """Return full (untruncated) structured + raw JSON payload for the API."""
    parsed = parse_event(row)
    raw_content = "" if row.get("content") is None else str(row.get("content"))
    raw_pretty = pretty_json(parsed["payload"]) if parsed["payload"] is not None else raw_content
    structured = dict(parsed["structured"])
    structured["text"] = parsed["text"]
    structured["reasoning"] = parsed["reasoning"]
    structured["tool_calls"] = [
        {
            "id": call["id"],
            "name": call["name"],
            "args": pretty_json(call["args"]) if not isinstance(call["args"], str) else call["args"],
        }
        for call in parsed["tool_calls"]
    ]
    return {
        "seq": parsed["seq"],
        "run_id": parsed["run_id"],
        "event_type": parsed["event_type"],
        "category": parsed["category"],
        "kind": parsed["kind"],
        "label": parsed["label"],
        "caller": parsed["caller"] or "main",
        "ts_str": parsed["ts_str"],
        "dt_str": parsed["dt_str"],
        "content_len": parsed["content_len"],
        "truncated": False,
        "structured": structured,
        "raw": raw_pretty,
    }


def _build_run_waterfall(
    run_id: str,
    run_row: dict[str, Any] | None,
    events: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], float, float]:
    """Construct waterfall spans (with relative % offsets) for one run."""
    ts_values = [ev["ts_ms"] for ev in events if ev["ts_ms"] is not None]
    run_start_ms = _ts_ms(run_row.get("created_at")) if run_row else None
    run_end_ms = _ts_ms(run_row.get("updated_at")) if run_row else None

    if run_start_ms is None:
        run_start_ms = min(ts_values) if ts_values else 0.0
    elif ts_values:
        run_start_ms = min(run_start_ms, min(ts_values))

    if run_end_ms is None:
        run_end_ms = max(ts_values) if ts_values else run_start_ms
    elif ts_values:
        run_end_ms = max(run_end_ms, max(ts_values))

    total_ms = max(1.0, run_end_ms - run_start_ms)

    # Map tool_call_id -> originating AI event timestamp for accurate tool spans.
    call_start_by_id: dict[str, float] = {}
    for ev in events:
        if ev["kind"] == "ai" and ev["tool_calls"] and ev["ts_ms"] is not None:
            for call in ev["tool_calls"]:
                if call["id"]:
                    call_start_by_id[call["id"]] = ev["ts_ms"]

    spans: list[dict[str, Any]] = []
    prev_ts = run_start_ms
    for ev in events:
        end_ms = ev["ts_ms"] if ev["ts_ms"] is not None else prev_ts
        if ev["kind"] == "tool" and ev["tool_call_id"] in call_start_by_id:
            start_ms = call_start_by_id[ev["tool_call_id"]]
        elif ev["kind"] == "human":
            start_ms = end_ms
        else:
            start_ms = prev_ts
        if start_ms > end_ms:
            start_ms = end_ms

        dur_ms = max(0.0, end_ms - start_ms)
        left_pct = max(0.0, min(99.5, (start_ms - run_start_ms) / total_ms * 100.0))
        width_pct = max(0.5, min(100.0 - left_pct, dur_ms / total_ms * 100.0))

        depth = 1
        if ev["kind"] == "tool" or ev["is_subagent"]:
            depth = 2
        if ev["event_type"] in ("subagent.start", "subagent.end"):
            depth = 1

        span_label = ev["label"]
        if ev["kind"] == "ai" and ev["model"]:
            span_label = f"{ev['label']} ({clip(ev['model'], 20)})"

        spans.append(
            {
                "seq": ev["seq"],
                "run_id": run_id,
                "kind": ev["kind"],
                "event_type": ev["event_type"],
                "depth": depth,
                "label": span_label,
                "summary": ev["summary"],
                "caller": ev["caller"] or "main",
                "is_internal": ev["is_internal"],
                "is_subagent": ev["is_subagent"],
                "tool_status": ev["tool_status"],
                "offset_ms": int(round(start_ms - run_start_ms)),
                "duration_ms": int(round(dur_ms)),
                "duration_str": _format_ms(dur_ms) if dur_ms > 0 else "0ms",
                "left_pct": round(left_pct, 2),
                "width_pct": round(width_pct, 2),
            }
        )
        prev_ts = max(prev_ts, end_ms)

    return spans, run_start_ms, total_ms


def _render_tool_chip(
    call: dict[str, Any],
    ai_ev: dict[str, Any],
    result_ev: dict[str, Any] | None,
) -> str:
    name = call["name"]
    arg_preview = summarize_args(call["args"])
    is_subagent_tool = name in ("task", "subagent", "delegate")
    target_seq = result_ev["seq"] if result_ev is not None else ai_ev["seq"]

    status_cls = "ok"
    status_icon = "✓"
    meta_bits: list[str] = []
    if result_ev is None:
        status_cls = "pending"
        status_icon = "…"
        meta_bits.append("无返回事件")
    else:
        if result_ev["tool_status"] == "error":
            status_cls = "err"
            status_icon = "✗"
        if ai_ev["ts_ms"] is not None and result_ev["ts_ms"] is not None:
            dur = max(0.0, result_ev["ts_ms"] - ai_ev["ts_ms"])
            meta_bits.append(_format_ms(dur))
        meta_bits.append(_format_bytes(result_ev["content_len"]))

    sub_badge = '<span class="tv-chip-sub">Subagent</span>' if is_subagent_tool else ""
    args_html = f'<span class="tv-chip-args">{esc(arg_preview)}</span>' if arg_preview else ""
    meta_html = f'<span class="tv-chip-meta">{esc(" · ".join(meta_bits))}</span>' if meta_bits else ""
    return (
        f'<button type="button" class="tv-tool-chip {status_cls}" '
        f'data-inspect-seq="{target_seq}" data-call-seq="{ai_ev["seq"]}">'
        f'<span class="tv-chip-icon">{status_icon}</span>'
        f'<span class="tv-chip-name">{esc(name)}</span>'
        f"{sub_badge}{args_html}{meta_html}"
        f"</button>"
    )


def _render_chat_event(
    ev: dict[str, Any],
    tool_results_by_id: dict[str, dict[str, Any]],
    paired_tool_seqs: set[int],
) -> str:
    kind = ev["kind"]
    seq = ev["seq"]
    hidden_cls = " tv-internal" if ev["is_internal"] else ""
    sub_cls = " tv-subagent-msg" if ev["is_subagent"] else ""

    if kind == "human":
        refs = "".join(f'<span class="tv-tag">@{esc(skill_display_name(r))}</span>' for r in ev["skill_refs"])
        atts = "".join(f'<span class="tv-tag tv-tag-att">📎 {esc(a)}</span>' for a in ev["attachments"])
        tags_html = f'<div class="tv-tags">{refs}{atts}</div>' if (refs or atts) else ""
        body_text = clip(ev["text"], INLINE_MESSAGE_CHARS) if len(ev["text"]) > INLINE_MESSAGE_CHARS else ev["text"]
        more_hint = (
            f'<div class="tv-trunc-note">内容较长（{_format_bytes(ev["content_len"])}），点击卡片在右侧查看完整内容</div>'
            if len(ev["text"]) > INLINE_MESSAGE_CHARS
            else ""
        )
        return (
            f'<article class="tv-msg tv-human{hidden_cls}{sub_cls}" data-inspect-seq="{seq}">'
            f'<header class="tv-msg-head">'
            f'<span class="tv-role">用户</span>'
            f'<span class="tv-msg-meta">seq #{seq} · {esc(ev["ts_str"])}</span>'
            f"</header>"
            f'<div class="tv-msg-body">{render_rich_text(body_text) or "<span class=muted>(空消息)</span>"}</div>'
            f"{tags_html}{more_hint}"
            f"</article>"
        )

    if kind == "ai":
        parts: list[str] = []
        if ev["reasoning"]:
            r_preview = clip(ev["reasoning"], INLINE_MESSAGE_CHARS)
            parts.append(
                f'<details class="tv-thinking">'
                f"<summary>💭 思考过程（{_format_bytes(len(ev['reasoning']))}）</summary>"
                f'<div class="tv-thinking-body">{render_rich_text(r_preview)}</div>'
                f"</details>"
            )
        if ev["tool_calls"]:
            chips = []
            for call in ev["tool_calls"]:
                matched = tool_results_by_id.get(call["id"]) if call["id"] else None
                if matched is not None:
                    paired_tool_seqs.add(matched["seq"])
                chips.append(_render_tool_chip(call, ev, matched))
            parts.append(f'<div class="tv-tool-chips">{"".join(chips)}</div>')
        if ev["text"]:
            body_text = clip(ev["text"], INLINE_MESSAGE_CHARS) if len(ev["text"]) > INLINE_MESSAGE_CHARS else ev["text"]
            parts.append(f'<div class="tv-msg-body">{render_rich_text(body_text)}</div>')
            if len(ev["text"]) > INLINE_MESSAGE_CHARS:
                parts.append(
                    f'<div class="tv-trunc-note">内容较长（{_format_bytes(ev["content_len"])}），点击在右侧查看完整内容</div>'
                )
        if not parts:
            parts.append('<div class="muted">(无文本输出)</div>')

        caller_pill = f'<span class="tv-caller-pill">{esc(ev["caller"])}</span>' if ev["caller"] else ""
        model_pill = f'<span class="tv-model-pill">{esc(ev["model"])}</span>' if ev["model"] else ""
        return (
            f'<article class="tv-msg tv-ai{hidden_cls}{sub_cls}" data-inspect-seq="{seq}">'
            f'<header class="tv-msg-head">'
            f'<span class="tv-role">助手</span>{caller_pill}{model_pill}'
            f'<span class="tv-msg-meta">seq #{seq} · {esc(ev["ts_str"])}</span>'
            f"</header>"
            f'{"".join(parts)}'
            f"</article>"
        )

    if kind == "tool":
        if seq in paired_tool_seqs:
            return ""
        status_cls = "err" if ev["tool_status"] == "error" else "ok"
        icon = "✗" if status_cls == "err" else "✓"
        return (
            f'<div class="tv-orphan-tool{hidden_cls}{sub_cls}">'
            f'<button type="button" class="tv-tool-chip {status_cls}" data-inspect-seq="{seq}">'
            f'<span class="tv-chip-icon">{icon}</span>'
            f'<span class="tv-chip-name">{esc(ev["tool_name"] or "tool")}</span>'
            f'<span class="tv-chip-args">{esc(clip(ev["text"], 84))}</span>'
            f'<span class="tv-chip-meta">seq #{seq} · {_format_bytes(ev["content_len"])}</span>'
            f"</button></div>"
        )

    if kind == "error":
        return (
            f'<article class="tv-msg tv-error" data-inspect-seq="{seq}">'
            f'<header class="tv-msg-head">'
            f'<span class="tv-role">错误 · {esc(ev["event_type"])}</span>'
            f'<span class="tv-msg-meta">seq #{seq} · {esc(ev["ts_str"])}</span>'
            f"</header>"
            f'<div class="tv-msg-body">{esc(clip(ev["summary"], 600))}</div>'
            f"</article>"
        )

    # Non-message events (middleware, subagent, context, workspace, trace) are
    # shown in the right-hand Trace/Events pane and optionally toggled on left.
    return (
        f'<div class="tv-inline-event tv-internal" data-inspect-seq="{seq}">'
        f'<span class="tv-ev-dot kind-{esc(kind)}"></span>'
        f'<span class="tv-ev-tag">{esc(ev["label"])}</span>'
        f'<span class="tv-ev-sum">{esc(ev["summary"])}</span>'
        f'<span class="tv-msg-meta">#{seq} · {esc(ev["ts_str"])}</span>'
        f"</div>"
    )


def render_workbench(
    *,
    thread_id: str,
    runs: list[dict[str, Any]],
    all_runs: list[dict[str, Any]],
    raw_events: list[dict[str, Any]],
    org: int = 0,
    single_run_mode: bool = False,
    pager_html: str = "",
) -> str:
    """Render the ADK-style split-pane workbench (chat + Trace/Events/Runs)."""
    parsed_events = [parse_event(row) for row in raw_events]

    events_by_run: dict[str, list[dict[str, Any]]] = {}
    for ev in parsed_events:
        events_by_run.setdefault(ev["run_id"], []).append(ev)

    run_map = {str(r["run_id"]): r for r in runs}
    ordered_run_ids: list[str] = [str(r["run_id"]) for r in runs]
    for rid in events_by_run:
        if rid not in run_map:
            ordered_run_ids.append(rid)

    run_index_map = {str(r["run_id"]): idx + 1 for idx, r in enumerate(all_runs)}

    chat_blocks: list[str] = []
    waterfall_groups: list[str] = []
    inspector_events: list[dict[str, Any]] = []
    skill_summary: dict[str, dict[str, str]] = {}
    workspace_notes: list[dict[str, Any]] = []

    for rid in ordered_run_ids:
        run_row = run_map.get(rid)
        run_events = events_by_run.get(rid, [])
        run_num = run_index_map.get(rid)

        # Pair tool results by tool_call_id within this run.
        tool_results_by_id: dict[str, dict[str, Any]] = {}
        for ev in run_events:
            if ev["kind"] == "tool" and ev["tool_call_id"]:
                tool_results_by_id[ev["tool_call_id"]] = ev
            for usage in ev["skill_usages"]:
                raw_name = str(usage.get("name") or "")
                if raw_name and raw_name not in skill_summary:
                    skill_summary[raw_name] = {
                        "display": skill_display_name(raw_name),
                        "category": category_label(usage.get("category")),
                        "activation": activation_label(usage.get("activation")),
                    }
            if ev["kind"] == "workspace":
                workspace_notes.append({"seq": ev["seq"], "run_id": rid, "summary": ev["summary"], "ts": ev["ts_str"]})

        paired_tool_seqs: set[int] = set()
        rendered_items: list[str] = []
        for ev in run_events:
            html_chunk = _render_chat_event(ev, tool_results_by_id, paired_tool_seqs)
            if html_chunk:
                rendered_items.append(html_chunk)

        if run_row and run_row.get("error"):
            has_err_ev = any(ev["kind"] == "error" for ev in run_events)
            if not has_err_ev:
                rendered_items.append(
                    f'<article class="tv-msg tv-error">'
                    f'<header class="tv-msg-head"><span class="tv-role">runs.error</span>'
                    f'<span class="tv-msg-meta">stop_reason {esc(run_row.get("stop_reason") or "—")}</span></header>'
                    f'<div class="tv-msg-body">{esc(clip(run_row["error"], 1500))}</div>'
                    f"</article>"
                )

        if not rendered_items:
            rendered_items.append('<div class="muted" style="padding:8px 2px">该轮次暂无可显示事件。</div>')

        # Run header bar
        run_skills = []
        seen_run_skills: set[str] = set()
        for ev in run_events:
            for usage in ev["skill_usages"]:
                raw_name = str(usage.get("name") or "")
                if raw_name and raw_name not in seen_run_skills:
                    seen_run_skills.add(raw_name)
                    run_skills.append(skill_display_name(raw_name))

        run_label = f"Run #{run_num}" if run_num else "Run"
        run_short = rid[:10] if rid else "unknown"
        run_href = f'/runs/{quote(rid, safe="")}{"?org=1" if org else ""}' if rid else ""
        if run_row:
            cost = estimate_run_cost(run_row, TZ)
            dur_str = fmt_duration(run_row.get("created_at"), run_row.get("updated_at"))
            tok_str = fmt_tokens(run_row.get("total_tokens"))
            model_str = str(run_row.get("model_name") or "—")
            status_html = status_badge(run_row.get("status"))
            cost_str = fmt_cost(cost)
            created_str = fmt_dt(run_row.get("created_at"))
            origin_str = origin_label(run_row.get("origin_kind"))
            meta_line = f"{created_str} · {dur_str} · {tok_str} tok · {cost_str} · {model_str} · {origin_str}"
        else:
            dur_str = "—"
            status_html = '<span class="badge other">未关联 Run</span>'
            meta_line = f"{len(run_events)} 条事件"

        run_link_html = (
            f'<a class="tv-run-id" href="{run_href}">{esc(run_short)}</a>'
            if (run_href and not single_run_mode)
            else f'<code class="tv-run-id">{esc(run_short)}</code>'
        )
        skill_pills = "".join(f'<span class="tv-skill-pill">{esc(s)}</span>' for s in run_skills)
        chat_blocks.append(
            f'<section class="tv-run-block" id="run-{esc(rid)}" data-run-id="{esc(rid)}">'
            f'<div class="tv-run-head">'
            f'<div class="tv-run-title"><b>{esc(run_label)}</b> {run_link_html} {status_html}{skill_pills}</div>'
            f'<div class="tv-run-meta">{esc(meta_line)}</div>'
            f"</div>"
            f'<div class="tv-run-body">{"".join(rendered_items)}</div>'
            f"</section>"
        )

        # Build Waterfall group for this run
        spans, run_start_ms, total_ms = _build_run_waterfall(rid, run_row, run_events)
        span_rows_html: list[str] = []
        for sp in spans:
            err_cls = " is-err" if (sp["kind"] == "error" or sp["tool_status"] == "error") else ""
            span_rows_html.append(
                f'<button type="button" class="tv-wf-row kind-{esc(sp["kind"])}{err_cls}" '
                f'data-wf-seq="{sp["seq"]}" data-wf-kind="{esc(sp["kind"])}" data-wf-run="{esc(rid)}">'
                f'<span class="tv-wf-label depth-{sp["depth"]}" title="{esc(sp["label"] + " · " + sp["summary"])}">'
                f'<span class="tv-ev-dot kind-{esc(sp["kind"])}"></span>'
                f'<span class="tv-wf-name">{esc(sp["label"])}</span>'
                f'<span class="tv-wf-seq">#{sp["seq"]}</span>'
                f"</span>"
                f'<span class="tv-wf-track">'
                f'<span class="tv-wf-bar kind-{esc(sp["kind"])}{err_cls}" '
                f'style="left:{sp["left_pct"]}%;width:{sp["width_pct"]}%"></span>'
                f"</span>"
                f'<span class="tv-wf-dur">{esc(sp["duration_str"])}</span>'
                f"</button>"
            )

        wf_head_dur = _format_ms(total_ms) if run_events else dur_str
        waterfall_groups.append(
            f'<details class="tv-wf-group" open data-wf-group="{esc(rid)}">'
            f'<summary class="tv-wf-group-head">'
            f'<span class="tv-wf-group-title">{esc(run_label)} · {esc(run_short)}</span>'
            f'{status_html}'
            f'<span class="tv-wf-group-meta">{len(spans)} spans · {esc(wf_head_dur)}</span>'
            f"</summary>"
            f'<div class="tv-wf-list">{"".join(span_rows_html) or "<div class=muted style=padding:8px>无事件</div>"}</div>'
            f"</details>"
        )

        # Collect client-side inspector JSON index
        span_by_seq = {sp["seq"]: sp for sp in spans}
        for ev in run_events:
            sp = span_by_seq.get(ev["seq"], {})
            inspector_events.append(
                {
                    "seq": ev["seq"],
                    "run_id": rid,
                    "run_label": run_label,
                    "event_type": ev["event_type"],
                    "category": ev["category"],
                    "kind": ev["kind"],
                    "label": ev["label"],
                    "summary": ev["summary"],
                    "caller": ev["caller"] or "main",
                    "ts_str": ev["ts_str"],
                    "dt_str": ev["dt_str"],
                    "offset_str": f'+{_format_ms(sp.get("offset_ms", 0))}',
                    "duration_str": sp.get("duration_str", "0ms"),
                    "content_len": ev["content_len"],
                    "truncated": ev["truncated"],
                    "structured": ev["structured"],
                    "raw": ev["raw_preview"],
                }
            )

    if not chat_blocks:
        chat_blocks.append('<div class="muted" style="padding:16px">这个会话还没有可显示的事件。</div>')

    # Runs summary tab (shows all runs in thread)
    runs_tab_items: list[str] = []
    for idx, r in enumerate(all_runs, start=1):
        rid = str(r["run_id"])
        in_page = rid in run_map
        cost = estimate_run_cost(r, TZ)
        dur = fmt_duration(r.get("created_at"), r.get("updated_at"))
        q_preview = clip(r.get("first_human_message"), 64) or "(无首条提问)"
        err_note = f'<div class="tv-run-item-err">{esc(clip(r.get("error"), 100))}</div>' if r.get("error") else ""
        href = f'/runs/{quote(rid, safe="")}{"?org=1" if org else ""}'
        jump_attr = f' data-jump-run="{esc(rid)}"' if in_page else ""
        runs_tab_items.append(
            f'<div class="tv-run-item{" is-current" if in_page else ""}"{jump_attr}>'
            f'<div class="tv-run-item-top">'
            f'<b>Run #{idx}</b> <a href="{href}">{esc(rid[:10])}</a> {status_badge(r.get("status"))}'
            f'<span class="tv-run-item-stat">{esc(dur)} · {fmt_tokens(r.get("total_tokens"))} · {esc(fmt_cost(cost))}</span>'
            f"</div>"
            f'<div class="tv-run-item-q">{esc(q_preview)}</div>'
            f'<div class="muted">{fmt_dt(r.get("created_at"))} · {esc(r.get("model_name") or "—")}</div>'
            f"{err_note}"
            f"</div>"
        )

    skills_summary_html = ""
    if skill_summary:
        s_rows = "".join(
            f'<div class="tv-kv-row"><span>{esc(info["display"])}</span>'
            f'<span class="muted">{esc(info["category"])} · {esc(info["activation"])}</span></div>'
            for info in skill_summary.values()
        )
        skills_summary_html = f'<div class="tv-side-sec"><h4>本页加载的技能（{len(skill_summary)}）</h4>{s_rows}</div>'

    ws_summary_html = ""
    if workspace_notes:
        w_rows = "".join(
            f'<button type="button" class="tv-kv-row tv-kv-btn" data-inspect-seq="{item["seq"]}">'
            f'<span>{esc(item["summary"])}</span><span class="muted">#{item["seq"]} · {esc(item["ts"])}</span></button>'
            for item in workspace_notes
        )
        ws_summary_html = f'<div class="tv-side-sec"><h4>工作区变更（{len(workspace_notes)}）</h4>{w_rows}</div>'

    # Escape ``</`` so embedded JSON can never close the enclosing <script> tag.
    payload_json = json.dumps(
        {
            "thread_id": thread_id,
            "events": inspector_events,
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    event_count = len(inspector_events)
    return f"""
<div class="tv-toolbar">
  <div class="tv-toolbar-left">
    <label class="tv-toggle"><input type="checkbox" id="tv-show-internal"> 显示内部/中间件事件</label>
    <button type="button" class="tv-btn-ghost" id="tv-toggle-thinking">展开全部思考</button>
  </div>
  <div class="tv-toolbar-right">
    <span class="muted">点击左侧消息或工具芯片，右侧实时联动</span>
    <button type="button" class="tv-btn-ghost" id="tv-toggle-inspector" aria-expanded="true">收起调试面板</button>
  </div>
</div>
{pager_html}
<div class="tv-workbench" id="tv-workbench">
  <div class="tv-chat-pane" id="tv-chat-pane">
    {"".join(chat_blocks)}
  </div>
  <aside class="tv-inspector" id="tv-inspector" aria-label="调试检查器">
    <div class="tv-insp-tabs" role="tablist">
      <button type="button" class="tv-tab active" role="tab" aria-selected="true" data-tab="trace">Trace 瀑布流</button>
      <button type="button" class="tv-tab" role="tab" aria-selected="false" data-tab="events">Events ({event_count})</button>
      <button type="button" class="tv-tab" role="tab" aria-selected="false" data-tab="runs">Runs ({len(all_runs)})</button>
    </div>
    <div class="tv-insp-filters" id="tv-insp-filters">
      <button type="button" class="tv-fchip active" data-filter="all">全部</button>
      <button type="button" class="tv-fchip" data-filter="ai">LLM</button>
      <button type="button" class="tv-fchip" data-filter="tool">工具</button>
      <button type="button" class="tv-fchip" data-filter="middleware">中间件</button>
      <button type="button" class="tv-fchip" data-filter="subagent">子Agent</button>
      <button type="button" class="tv-fchip" data-filter="error">异常</button>
    </div>
    <div class="tv-insp-list">
      <div class="tv-panel active" data-panel="trace">
        <div class="tv-wf-note">时间条基于相邻事件时间戳估算，点击任意 Span 查看详情</div>
        {"".join(waterfall_groups) or '<div class="muted" style="padding:12px">暂无 Trace 事件。</div>'}
      </div>
      <div class="tv-panel" data-panel="events" id="tv-events-list"></div>
      <div class="tv-panel" data-panel="runs">
        {"".join(runs_tab_items) or '<div class="muted" style="padding:12px">暂无 Run 记录。</div>'}
        {skills_summary_html}
        {ws_summary_html}
      </div>
    </div>
    <div class="tv-detail" id="tv-detail">
      <div class="tv-detail-head">
        <span id="tv-detail-title" class="tv-detail-title">选择任意事件查看详情</span>
        <div class="tv-detail-actions">
          <button type="button" class="tv-dtab active" data-dmode="structured">结构化</button>
          <button type="button" class="tv-dtab" data-dmode="raw">Raw JSON</button>
          <button type="button" class="tv-dcopy" id="tv-detail-copy">复制</button>
        </div>
      </div>
      <div class="tv-detail-body" id="tv-detail-body">
        <div class="muted">点击上方瀑布流 Span、Events 行或左侧对话中的工具芯片。</div>
      </div>
    </div>
  </aside>
</div>
{pager_html}
<script type="application/json" id="ops-inspector-data">{payload_json}</script>
"""
