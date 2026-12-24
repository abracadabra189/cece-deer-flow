"""Private, immutable MCP evidence. All methods run in a file I/O worker."""

import asyncio
import hashlib
import json
import logging
import re
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from deerflow.agents.middlewares.pii_redaction_middleware import redact_content
from deerflow.config.app_config import McpCitationConfig, get_app_config
from deerflow.config.extensions_config import extensions_config_file_lock
from deerflow.config.paths import get_paths, make_safe_user_id, thread_id_from_directory
from deerflow.mcp.citations import CitationHistory, CitationSession
from deerflow.utils.atomic_write import publish_bytes_atomically
from deerflow.utils.file_io import await_drained, run_file_io
from deerflow.utils.host_paths import extended_length_path

logger = logging.getLogger(__name__)
_LOCKS = [threading.Lock() for _ in range(64)]
_SECRET = re.compile(r"password|passwd|secret|authorization|credential|cookie|token|api[-_]?key|private[-_]?key|headers?|密码|密钥|令牌|凭证|身份证|手机号|银行卡", re.I)
_PRIVATE = re.compile(
    r"(?i)(?:\b(?:127|10)\.\d{1,3}\.\d{1,3}\.\d{1,3}\b|\b(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254)\.\d{1,3}\.\d{1,3}\b|"
    r"\b0\.0\.0\.0\b|localhost\b|host\.docker\.internal|\[::1\]|file://|/(?:mnt|var|home|tmp|root|etc|opt|usr)/|[a-z]:\\|"
    r"https?://(?:[^\s/]+@|[\w.-]+\.(?:internal|local|lan|svc)\b|[\w-]+(?=[:/\s]|$))|bearer\s+|data:[^,]*;base64,|"
    r"(?:password|passwd|secret|cookie|token|api[-_]?key|authorization|credential|private[-_]?key|密码|密钥|手机号|身份证|银行卡)[\"']?\s*[:=：])"
)


def owner_store(thread_id, owner, incarnation, settings, pii=None):
    return EvidenceStore(get_paths().thread_dir(thread_id, user_id=make_safe_user_id(owner)), incarnation, settings, pii=pii)


async def interactive_session(config, record, thread_id, incarnation, *, interactive):
    settings = getattr(config, "mcp_citations", None)
    if not interactive or not isinstance(settings, McpCitationConfig) or not settings.enabled or not settings.collect or not incarnation or not record.user_id:
        return None
    try:
        store = await run_file_io(owner_store, thread_id, record.user_id, incarnation, settings, getattr(config, "pii_redaction", None))
        return CitationSession(store, record.run_id, settings.generate and settings.display)
    except Exception:
        logger.warning("MCP citations disabled for this run", exc_info=True)
        return None


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _encode(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _snapshot(raw: dict, limit: int, pii=None) -> dict:
    """Filter before writing. Never persist MCP transport metadata or binary payloads."""
    redacted = False
    truncated = False
    remaining = limit - 1024

    def sensitive_echo(text):
        # MCP often mirrors a structured result inside a JSON text block.
        # Never let an escaped or differently formatted duplicate undo key filtering.
        if not text.lstrip().startswith(("{", "[")):
            return False

        def check(pairs):
            if any(_SECRET.search(key) or key.lower() in {"blob", "base64", "_meta"} for key, _ in pairs):
                raise PermissionError
            if any(isinstance(value, str) and _PRIVATE.search(value) for _, value in pairs):
                raise PermissionError
            return None

        try:
            json.loads(text, object_pairs_hook=check)
        except (PermissionError, RecursionError):
            return True
        except ValueError:
            return bool(_SECRET.search(text))
        return False

    def clean(value, depth=0):
        nonlocal remaining, redacted, truncated
        if remaining <= 0 or depth > 24:
            truncated = True
            return None
        remaining -= 8
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                if remaining <= 0:
                    truncated = True
                    break
                remaining -= len(key.encode())
                if _PRIVATE.search(key) or len(key) > 1024:
                    redacted = True
                    continue
                if _SECRET.search(key) or key.lower() in {"blob", "base64", "_meta"}:
                    result[key] = "[redacted]"
                    redacted = True
                else:
                    result[key] = clean(item, depth + 1)
            return result
        if isinstance(value, list):
            items = []
            for item in value:
                if remaining <= 0:
                    truncated = True
                    break
                items.append(clean(item, depth + 1))
            return items
        if isinstance(value, str):
            if _PRIVATE.search(value) or sensitive_echo(value) or (len(value) > 512 and re.fullmatch(r"[a-zA-Z0-9+/]+=*", value)):
                redacted = True
                return "[redacted]"
            data = value.encode()
            size = max(0, remaining)
            remaining -= len(data)
            if len(data) > size:
                truncated = True
                return data[:size].decode(errors="ignore")
        return value

    fields = {k: raw.get(k) for k in ("server", "tool", "title", "arguments", "result", "content")}
    filtered = redact_content([{"type": "json", "json": fields}], pii)[0]["json"]
    redacted = fields != filtered
    data = {k: clean(v) for k, v in filtered.items()}
    data.update(redacted=redacted, truncated=truncated)
    data["content"] = data.get("content") or []
    data["arguments"] = data.get("arguments") or {}
    return data


def _expired_stores():
    settings = get_app_config().mcp_citations
    if not settings.enabled:
        return []
    results = []
    for index in extended_length_path(get_paths().base_dir / "users").glob("*/threads/*/evidence/*/keys.json"):
        if not re.fullmatch(r"[a-f0-9]{32}", index.parent.name) or any(p.is_symlink() for p in [index, *index.parents[:5]]):
            continue
        try:
            tid = thread_id_from_directory(index.parents[2].name)
        except ValueError:
            continue
        results.append((tid, EvidenceStore(index.parents[2], index.parent.name, settings, encoded=True)))
    return results


async def sweep_loop(app):
    """Sweep idle threads even when the user never returns to the conversation."""
    while True:
        try:
            for tid, store in await run_file_io(_expired_stores):
                try:
                    if not await app.state.run_manager.has_inflight(tid):
                        await await_drained(run_file_io(store.sweep))
                except Exception:
                    logger.warning("MCP evidence sweep skipped a thread")
        except Exception:
            logger.warning("MCP evidence sweep unavailable")
        await asyncio.sleep(3600)


class EvidenceStore:
    """Scoped by the host, never by user-supplied filenames. One writer reservation per run."""

    def __init__(self, thread_dir: Path, incarnation: str, settings: McpCitationConfig, *, encoded=False, pii=None):
        self.root = extended_length_path(thread_dir) / "evidence" / (incarnation if encoded else _digest(incarnation)[:32])
        self.pii = pii
        self.settings = settings
        # One frozen policy per run, shared by dispatch and history projection.
        self.web_servers = frozenset(settings.web_servers)
        self.index = self.root / "keys.json"
        self.lock = _LOCKS[hash(self.root) % len(_LOCKS)]

    def _snapshot_path(self, eid):
        if not re.fullmatch(r"ev_[a-f0-9]{32}", eid):
            raise ValueError("Invalid evidence ID")
        return self.root / "snapshots" / (eid + ".json")

    def _message(self, mid):
        return self.root / "messages" / (_digest(mid)[:32] + ".json")

    def _keys(self):
        index = json.loads(self.index.read_bytes())
        if not isinstance(index, dict) or index.get("schema_version") != 1 or not isinstance(index.get("keys"), dict) or index["next"] != len(index["keys"]) + 1 or any(f"M{i}" not in index["keys"] for i in range(1, index["next"])):
            raise ValueError("Damaged citation index")
        return index

    def save(self, run_id, call_id, event_id, raw, visibility):
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        event = _digest(_encode([run_id, call_id, event_id]).decode())
        data = _snapshot(raw, self.settings.max_snapshot_bytes, self.pii)
        scope = raw.get("registration_scope")
        data["registration_scope"] = scope if scope in ("deployment", "personal") else "unknown"
        eid = "ev_" + uuid4().hex
        data.update(schema_version=1, source_type="mcp", id=eid, queried_at=raw.get("queried_at") or datetime.now(UTC).isoformat(), model_visibility=visibility)
        payload = _encode(data)
        if len(payload) > self.settings.max_snapshot_bytes:
            return None
        with self.lock, extensions_config_file_lock(self.index):
            if not self.index.exists():
                if (self.root / "snapshots").exists():
                    raise ValueError("Missing citation index")
                publish_bytes_atomically(self.index, _encode({"schema_version": 1, "next": 1, "keys": {}, "bytes": 0}))
            index = self._keys()
            for key, entry in index["keys"].items():
                if entry.get("event") == event:
                    return key if entry.get("id") else None
            if index["bytes"] + len(payload) > self.settings.max_thread_bytes or index["next"] > 10000:
                return None
            key = f"M{index['next']}"
            info = {k: data[k] for k in ("id", "tool", "server", "registration_scope", "title", "queried_at")}
            index["keys"][key] = dict(info, event=event, run_id=run_id, tool_call_id=call_id, created=time.time(), size=len(payload))
            index["next"] += 1
            index["bytes"] += len(payload)
            path = self._snapshot_path(eid)
            path.parent.mkdir(exist_ok=True)
            publish_bytes_atomically(path, payload, temporary_prefix=".snapshot-")
            publish_bytes_atomically(self.index, _encode(index))
            return key

    def bind(self, run_id, model_call_id, mid, keys):
        with self.lock, extensions_config_file_lock(self.index):
            index = self._keys()
            bindings = []
            for key in sorted(keys):
                entry = index["keys"].get(key)
                if entry and entry.get("id") and self._snapshot_path(entry["id"]).is_file():
                    bindings.append({"key": key, "evidence_id": entry["id"]})
            if not bindings:
                return
            path = self._message(mid)
            record = {"schema_version": 1, "target": {"kind": "message", "id": mid}, "run_id": run_id, "model_call_id": model_call_id, "bindings": bindings}
            if path.exists():
                existing = json.loads(path.read_bytes())
                if any(existing.get(field) != record[field] for field in ("target", "run_id", "bindings")):
                    raise ValueError("Conflicting citation binding")
                return
            path.parent.mkdir(exist_ok=True)
            # This single atomic publish is the commit. A failed write cannot
            # leave a permanent retention flag in the separately stored index.
            publish_bytes_atomically(path, _encode(record), temporary_prefix=".binding-")

    def listing(self, mids):
        return self._listing(mids, include_scope=False)

    def _listing(self, mids, *, include_scope):
        if not self.index.exists():
            if (self.root / "messages").is_dir():
                raise ValueError("Missing citation index")
            return {}
        entries = self._keys()["keys"]
        out = {}
        for mid in mids:
            path = self._message(mid)
            if not path.is_file():
                continue
            row = json.loads(path.read_bytes())
            if row["target"] != {"kind": "message", "id": mid}:
                continue
            sources = []
            unavailable = []
            for binding in row["bindings"]:
                key = binding["key"]
                entry = entries.get(key, {})
                if entry.get("id") and entry["id"] == binding["evidence_id"] and self._snapshot_path(entry["id"]).is_file():
                    source = {"key": key, **{k: entry[k] for k in ("id", "tool", "server", "title", "queried_at")}}
                    if include_scope:
                        source["registration_scope"] = entry.get("registration_scope", "unknown")
                    sources.append(source)
                else:
                    unavailable.append(key)
            out[mid] = {"run_id": row["run_id"], "sources": sources, "unavailable_keys": unavailable}
        return out

    def history(self, mids: list[str]) -> dict[str, CitationHistory]:
        history = {}
        for mid, item in self._listing(mids, include_scope=True).items():
            allowed, excluded = set(), set()
            for source in item["sources"]:
                server = source["server"]
                scope = source["registration_scope"]
                if not isinstance(server, str) or not server.strip() or server == "[redacted]" or scope not in ("deployment", "personal", "unknown"):
                    continue
                # Legacy entries lack scope. A matching name cannot prove a personal registration.
                if server in self.web_servers and scope != "personal":
                    excluded.add(source["key"])
                else:
                    allowed.add(source["key"])
            history[mid] = CitationHistory(frozenset(allowed), frozenset(excluded))
        return history

    def detail(self, mid, eid):
        if any(s["id"] == eid for s in self.listing([mid]).get(mid, {}).get("sources", [])):
            data = json.loads(self._snapshot_path(eid).read_bytes())
            if data.get("id") == eid:
                data.pop("registration_scope", None)
                if self.pii and self.pii.enabled:
                    payload = {k: data[k] for k in ("arguments", "content", "result")}
                    projected = redact_content([{"type": "json", "json": payload}], self.pii)[0]["json"]
                    if projected != payload:
                        data.update(projected, redacted=True)
                return data
        return None

    def sweep(self, now=None):
        if not self.index.is_file():
            return
        cutoff = (now or time.time()) - self.settings.unreferenced_hours * 3600
        with self.lock, extensions_config_file_lock(self.index):
            index = self._keys()
            # Reconcile legacy bound flags from actual message records as well.
            # Abort on unreadable bindings instead of deleting potential evidence.
            referenced = set()
            directory = self.root / "messages"
            if directory.is_dir():
                for path in directory.iterdir():
                    if path.suffix != ".json":
                        continue
                    record = json.loads(path.read_bytes())
                    if record["target"]["kind"] != "message" or path != self._message(record["target"]["id"]):
                        raise ValueError("Invalid message binding")
                    referenced.update((b["key"], b["evidence_id"]) for b in record["bindings"])
            expired = []
            live = set()
            for key, entry in index["keys"].items():
                if not entry.get("id"):
                    continue
                if (key, entry["id"]) in referenced or entry["created"] > cutoff:
                    live.add(entry["id"])
                    continue
                expired.append(key)
                index["bytes"] -= entry["size"]
                index["keys"][key] = {"event": entry["event"]}
            if expired:
                publish_bytes_atomically(self.index, _encode(index))
            for path in (self.root / "snapshots").glob("ev_*.json"):
                if path.stem not in live and path.stat().st_mtime <= cutoff:
                    path.unlink(missing_ok=True)
            for directory in (self.root, self.root / "messages", self.root / "snapshots"):
                for path in directory.glob(".*.tmp"):
                    if path.stat().st_mtime <= cutoff:
                        path.unlink(missing_ok=True)
