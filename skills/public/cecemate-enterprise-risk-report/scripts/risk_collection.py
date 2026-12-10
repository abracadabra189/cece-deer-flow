"""Collect enterprise risk monitoring evidence in one durable task workspace."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import date
import hashlib
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from time import monotonic, sleep
from typing import Any, Callable
from urllib.parse import urlsplit

import risk_brief as rb

MAX_RESPONSE_BYTES = 4 * 1024 * 1024
OVERVIEW_THRESHOLD = 200
OVERVIEW_SAMPLE_LIMIT = 50
MAX_WORKERS = 6
MAX_WEB_SEARCH_CALLS = 15

SERVICES = {
    "entity_resolve": (
        "search_enterprise_by_name",
        "search_region_by_name",
        "search_industry_by_name",
    ),
    "enterprise": (
        "find_companies",
        "get_enterprise_basic",
        "get_enterprise_tags",
        "get_enterprise_risk",
        "get_enterprise_change_history",
        "get_enterprise_shareholders",
        "get_enterprise_controller_beneficial",
        "get_company_graphy",
        "get_enterprise_outbound_investment",
        "get_enterprise_financing_detail",
        "get_enterprise_intellectual_property",
    ),
    "research": (
        "search_opinion_events",
        "get_opinion_analysis",
        "policy_advance_search",
        "search_reports",
    ),
    "industry": (
        "get_industry_policy_list",
    ),
    "pevc": (
        "search_financing_companies",
    ),
    "qwen-enhanced-search": (
        "search_pro",
    ),
}
ALLOWED = {
    f"{server}_{name}": (server, name)
    for server, names in SERVICES.items()
    for name in names
}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(_dumps(value))
            stream.flush()
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def _sha(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def unwrap_envelope(result: Any) -> dict[str, Any]:
    """Extract the inner Chinese MCP JSON envelope from an MCP tool result."""
    if not isinstance(result, dict):
        raise ValueError("MCP 返回非对象")
    if result.get("isError"):
        raise ValueError("MCP 工具返回错误状态")
    if "状态码" in result:
        return result
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and "状态码" in structured:
        return structured
    content = result.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parsed = json.loads(block["text"])
                if isinstance(parsed, dict) and "状态码" in parsed:
                    return parsed
    raise ValueError("MCP 返回缺少有效状态码信封")


class McpSession:
    """Minimal Streamable HTTP JSON-RPC client for read-only CeCe & Qwen MCP endpoints."""

    def __init__(
        self,
        url: str,
        *,
        timeout: int = 25,
        extra_headers: dict[str, str] | None = None,
    ):
        self.timeout = timeout
        self.url = urlsplit(url)
        if (
            self.url.scheme not in ("http", "https")
            or not self.url.hostname
            or self.url.username is not None
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError("invalid operator-provided MCP endpoint")
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if extra_headers:
            self.headers.update(extra_headers)
        self.request_id = 0
        self.initialized = False

    def _post(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        notification: bool = False,
    ) -> dict[str, Any] | None:
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            self.request_id += 1
            message["id"] = self.request_id
        factory = HTTPSConnection if self.url.scheme == "https" else HTTPConnection
        conn = factory(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request(
                "POST",
                self.url.path or "/",
                _dumps(message).encode("utf-8"),
                headers=self.headers,
            )
            with conn.getresponse() as response:
                if 500 <= response.status <= 599 or response.status == 429:
                    raise OSError(f"MCP HTTP {response.status}")
                if response.status != (202 if notification else 200):
                    raise ValueError(f"MCP HTTP {response.status} during {method}")
                session_id = response.getheader("Mcp-Session-Id")
                if session_id:
                    self.headers["Mcp-Session-Id"] = session_id
                if notification:
                    return None
                payload = self._reply(response)
        finally:
            conn.close()
        if "error" in payload:
            raise ValueError(f"MCP rejected {method}: {payload['error']}")
        if not isinstance(payload.get("result"), dict):
            raise ValueError(f"missing MCP result for {method}")
        return payload["result"]

    def _reply(self, response) -> dict[str, Any]:
        content_type = response.headers.get_content_type()
        if content_type == "application/json":
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("MCP response exceeds size limit")
            payload = json.loads(body.decode("utf-8"))
            if isinstance(payload, dict) and payload.get("id") == self.request_id:
                return payload
        elif content_type == "text/event-stream":
            remaining = MAX_RESPONSE_BYTES
            data_lines: list[bytes] = []
            deadline = monotonic() + self.timeout
            while remaining and monotonic() < deadline:
                line = response.readline(remaining + 1)
                if not line:
                    break
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError("MCP response exceeds size limit")
                if line.startswith(b"data:"):
                    data_lines.append(line[5:].lstrip().rstrip(b"\r\n"))
                elif not line.strip() and data_lines:
                    payload = json.loads(b"\n".join(data_lines).decode("utf-8"))
                    if isinstance(payload, dict) and payload.get("id") == self.request_id:
                        return payload
                    data_lines.clear()
        raise ValueError("no matching MCP response")

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not self.initialized:
            self._post(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "cecemate-risk", "version": "2.0.0"},
                },
            )
            self._post("notifications/initialized", notification=True)
            self.initialized = True
        res = self._post("tools/call", {"name": tool, "arguments": arguments})
        assert isinstance(res, dict)
        return res

    def close(self) -> None:
        self.initialized = False
        self.headers.pop("Mcp-Session-Id", None)


def _resolve_qwen_auth_header(settings: dict[str, Any]) -> str:
    """Resolve Authorization header for qwen-enhanced-search from env vars (in-memory only)."""
    headers = settings.get("headers") or {}
    raw = str(headers.get("Authorization") or "").strip()
    token = ""
    if raw.startswith("$"):
        token = os.environ.get(raw[1:], "").strip()
    elif raw:
        token = raw
    if not token:
        token = os.environ.get("DASHSCOPE_API_KEY", "").strip()
    if not token:
        return ""
    return token if token.lower().startswith("bearer ") else f"Bearer {token}"


class RiskUpstreams:
    """Thread-safe client pool over operator-configured HTTP MCP servers."""

    def __init__(self, config_path: str | Path | None = None):
        cfg = str(config_path or os.environ.get("RISK_MCP_CONFIG") or "")
        if not cfg:
            raise ValueError("RISK_MCP_CONFIG is required for risk collection")
        deployment = _read_json(Path(cfg))
        if deployment.get("mcpInterceptors"):
            raise ValueError("upstream MCP interceptors require Gateway-native dispatch")
        self.servers = deployment["mcpServers"]
        self._local = threading.local()
        self._rate_lock = threading.Lock()
        self._last_call: dict[str, float] = {}

    def web_search_available(self) -> bool:
        settings = self.servers.get("qwen-enhanced-search") or {}
        if not settings.get("enabled", False) or settings.get("type") != "http":
            return False
        return bool(_resolve_qwen_auth_header(settings))

    def _get_session(self, server: str) -> McpSession:
        sessions: dict[str, McpSession] = getattr(self._local, "sessions", None) or {}
        self._local.sessions = sessions
        if server not in sessions:
            settings = self.servers.get(server, {})
            if server == "qwen-enhanced-search":
                if (
                    not settings.get("enabled", False)
                    or settings.get("type") != "http"
                    or any(
                        settings.get(k)
                        for k in ("oauth", "agent_auth", "user_oauth", "user_auth", "headers_from_context")
                    )
                ):
                    raise ValueError("qwen-enhanced-search is not enabled as an HTTP MCP server")
                auth = _resolve_qwen_auth_header(settings)
                if not auth:
                    raise ValueError("missing authorization key for qwen-enhanced-search")
                sessions[server] = McpSession(
                    settings["url"], timeout=30, extra_headers={"Authorization": auth}
                )
            else:
                if (
                    not settings.get("enabled", True)
                    or settings.get("type") != "http"
                    or any(
                        settings.get(k)
                        for k in (
                            "headers",
                            "oauth",
                            "agent_auth",
                            "user_oauth",
                            "user_auth",
                            "headers_from_context",
                        )
                    )
                ):
                    raise ValueError(
                        f"{server} requires an enabled unauthenticated HTTP MCP deployment"
                    )
                sessions[server] = McpSession(settings["url"], timeout=25)
        return sessions[server]

    def call(self, tool_key: str, arguments: dict[str, Any]) -> dict[str, Any]:
        server, tool = ALLOWED[tool_key]
        min_interval = 0.25 if server == "enterprise" else 0.1
        last_exc: Exception | None = None
        for attempt in range(3):
            with self._rate_lock:
                now = monotonic()
                wait = self._last_call.get(server, 0.0) + min_interval - now
                if wait > 0:
                    sleep(wait)
                self._last_call[server] = monotonic()
            try:
                session = self._get_session(server)
                return session.call(tool, arguments)
            except (ValueError, KeyError, OSError, HTTPException) as exc:
                last_exc = exc
                sessions = getattr(self._local, "sessions", {})
                old = sessions.pop(server, None)
                if old:
                    old.close()
                if attempt < 2:
                    sleep(0.5 * (attempt + 1))
        assert last_exc is not None
        raise last_exc

    def close(self) -> None:
        sessions = getattr(self._local, "sessions", {})
        for s in sessions.values():
            s.close()
        sessions.clear()


def parse_uploaded_company_file(path: Path) -> list[dict[str, str]]:
    """Parse an uploaded .csv, .txt, or .xlsx file into [{name, credit_code?}, ...]."""
    suffix = path.suffix.lower()
    rows: list[dict[str, str]] = []
    name_headers = ("企业名称", "公司名称", "主体名称", "企业", "名称", "company_name", "name")
    code_headers = ("统一社会信用代码", "信用代码", "社会信用代码", "credit_code")

    def _pick(row_map: dict[str, str], keys: tuple[str, ...]) -> str:
        for k in keys:
            for col, val in row_map.items():
                if col and k.lower() in col.lower() and val.strip():
                    return val.strip()
        return ""

    if suffix == ".txt":
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            cleaned = rb.clean_company_name(line)
            if cleaned and not cleaned.startswith("#"):
                rows.append({"name": cleaned})
    elif suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames:
                for rec in reader:
                    norm = {str(k or "").strip(): str(v or "").strip() for k, v in rec.items()}
                    name = rb.clean_company_name(_pick(norm, name_headers))
                    code = _pick(norm, code_headers)
                    if not name and norm:
                        first_val = next(iter(norm.values()), "")
                        name = rb.clean_company_name(first_val)
                    if name or code:
                        entry = {"name": name}
                        if code:
                            entry["credit_code"] = code
                        rows.append(entry)
    elif suffix in (".xlsx", ".xlsm"):
        try:
            import openpyxl
        except ImportError as exc:
            raise ValueError("解析 xlsx 文件需要 openpyxl 依赖，请改传 CSV/TXT 或安装 openpyxl") from exc
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.active
            header: list[str] = []
            for idx, r in enumerate(ws.iter_rows(values_only=True)):
                vals = [str(v or "").strip() for v in r]
                if idx == 0:
                    header = vals
                    continue
                if not any(vals):
                    continue
                norm = {header[i] if i < len(header) else f"col{i}": vals[i] for i in range(len(vals))}
                name = rb.clean_company_name(_pick(norm, name_headers))
                code = _pick(norm, code_headers)
                if not name and vals:
                    name = rb.clean_company_name(vals[0])
                if name or code:
                    entry = {"name": name}
                    if code:
                        entry["credit_code"] = code
                    rows.append(entry)
        finally:
            wb.close()
    else:
        raise ValueError(f"不支持的名单文件格式：{suffix}（仅支持 .xlsx/.csv/.txt）")

    # Deduplicate preserving order
    deduped: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in rows:
        key = item.get("credit_code") or item.get("name") or ""
        if key and key not in seen:
            seen.add(key)
            deduped.append(item)
    return deduped


def _extract_region_matches(envelope: dict[str, Any], keyword: str) -> list[dict[str, str]]:
    if envelope.get("状态码") != "查询成功":
        return []
    tree = (envelope.get("数据") or {}).get("树") or []
    flat: list[dict[str, str]] = []

    def walk(nodes: list[dict[str, Any]], parent: str = "") -> None:
        for node in nodes:
            if not isinstance(node, dict):
                continue
            name = str(node.get("名称") or node.get("区域名称") or "").strip()
            code = str(node.get("代码") or node.get("区域代码") or "").strip()
            level = str(node.get("等级") or "").strip()
            path = f"{parent}{name}" if parent and not name.startswith(parent) else name
            if name and code:
                flat.append({"name": name, "code": code, "level": level, "path": path})
            children = node.get("子节点") or node.get("子级") or node.get("children") or []
            if isinstance(children, list):
                walk(children, path)

    walk(tree)
    if not flat:
        return []
    # Prefer the deepest/most-specific node matching the keyword (e.g., 上海市徐汇区 -> 徐汇区 310104)
    exact = [n for n in flat if n["path"] == keyword or n["name"] == keyword]
    if exact:
        return [exact[-1]]
    return [flat[-1]]


def _extract_industry_matches(envelope: dict[str, Any], keyword: str, industry_type: str = "SELECTED") -> list[dict[str, str]]:
    if envelope.get("状态码") != "查询成功":
        return []
    rows = envelope.get("匹配列表") or []
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = str(row.get("产业编码") or "").strip()
        name = str(row.get("产业名称") or "").strip()
        itype = str(row.get("产业体系") or industry_type).strip()
        path = str(row.get("所属路径") or name).strip()
        level = str(row.get("级别") or "").strip()
        if not code or not name or code in seen:
            continue
        seen.add(code)
        candidates.append(
            {"code": code, "name": name, "industry_type": itype, "path": path, "level": level}
        )
    if not candidates:
        return []
    # Prefer L1 root if exact match
    l1_exact = [c for c in candidates if c["name"] == keyword and (c["level"] == "1" or c["code"].startswith("XHICC"))]
    if l1_exact:
        return [l1_exact[0]]
    exact = [c for c in candidates if c["name"] == keyword]
    return exact[:5] if exact else candidates[:5]


def _resolve_scope_impl(
    companies: list[str] | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    industry: str | None = None,
    industry_type: str = "SELECTED",
    uploaded_file: str | None = None,
    *,
    upstreams: RiskUpstreams | None = None,
) -> dict[str, Any]:
    """Internal scope resolver supporting injected upstreams for tests."""
    own_upstreams = upstreams is None
    client = upstreams or RiskUpstreams()
    try:
        result: dict[str, Any] = {
            "status": "resolved",
            "resolved_companies": [],
            "ambiguous_companies": [],
            "not_found_companies": [],
            "resolved_regions": [],
            "resolved_region_codes": [],
            "industry_candidates": [],
        }

        if uploaded_file:
            result["uploaded_file"] = uploaded_file
            result["note"] = "上传名单文件将在后台任务中批量解析与实体对齐。"

        # Resolve regions
        raw_regions: list[str] = []
        for r in [*(regions or []), *([region] if region else [])]:
            for part in re.split(r"[、,，/]+", str(r or "").strip()):
                p = part.strip()
                if p and p != "全国" and p not in raw_regions:
                    raw_regions.append(p)
        for rname in raw_regions:
            env = unwrap_envelope(client.call("entity_resolve_search_region_by_name", {"keyword": rname}))
            matches = _extract_region_matches(env, rname)
            if matches:
                result["resolved_regions"].append(matches[0]["path"])
                result["resolved_region_codes"].append(matches[0]["code"])
            else:
                result["status"] = "not_found"
                result.setdefault("not_found_regions", []).append(rname)

        # Resolve industry
        if industry and industry.strip():
            kw = industry.strip()
            env = unwrap_envelope(
                client.call(
                    "entity_resolve_search_industry_by_name",
                    {"keyword": kw, "industry_type": industry_type},
                )
            )
            cands = _extract_industry_matches(env, kw, industry_type)
            result["industry_candidates"] = cands
            if not cands:
                result["status"] = "not_found"
            elif len(cands) == 1:
                result["resolved_industry"] = cands[0]
            else:
                result["status"] = "needs_confirmation"
                result["industry_options"] = [f"{c['name']}（{c['path']}）" for c in cands]

        # Resolve small company list synchronously; large lists (>10) resolve in background worker.
        comp_list = [rb.clean_company_name(c) for c in (companies or []) if rb.clean_company_name(c)]
        if len(comp_list) > 10:
            result["resolved_companies"] = [{"name": c} for c in comp_list]
            result["background_entity_resolve"] = True
        else:
            for query in comp_list:
                env = unwrap_envelope(
                    client.call("entity_resolve_search_enterprise_by_name", {"query": query})
                )
                if env.get("状态码") != "查询成功" or not env.get("企业名称"):
                    result["not_found_companies"].append(query)
                    continue
                top_name = rb.clean_company_name(env.get("企业名称"))
                top_code = str(env.get("企业统一社会信用代码") or "").strip()
                others = env.get("其他候选企业列表") or []
                if top_name == query or not others:
                    result["resolved_companies"].append({"name": top_name, "credit_code": top_code})
                else:
                    # Exact brand abbreviation with multiple regional subsidiaries -> offer confirmation
                    opts = [{"name": top_name, "credit_code": top_code}]
                    for o in others[:4]:
                        if isinstance(o, dict) and o.get("企业名称"):
                            opts.append(
                                {
                                    "name": rb.clean_company_name(o["企业名称"]),
                                    "credit_code": str(o.get("企业统一社会信用代码") or "").strip(),
                                }
                            )
                    result["ambiguous_companies"].append({"query": query, "candidates": opts})
                    result["status"] = "needs_confirmation"

        if result["not_found_companies"] and not result["resolved_companies"] and not result["ambiguous_companies"]:
            result["status"] = "not_found"
        return result
    finally:
        if own_upstreams:
            client.close()


def resolve_scope(
    companies: list[str] | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    industry: str | None = None,
    industry_type: str = "SELECTED",
    uploaded_file: str | None = None,
) -> dict[str, Any]:
    """Normalize company names, regions, and industry into verified IDs before submit_collection."""
    return _resolve_scope_impl(
        companies=companies,
        region=region,
        regions=regions,
        industry=industry,
        industry_type=industry_type,
        uploaded_file=uploaded_file,
    )


class CachedFetcher:
    """Disk-cached, cancellation-aware wrapper over RiskUpstreams."""

    def __init__(self, work: Path, upstreams: RiskUpstreams, check_cancel: Callable[[], None]):
        self.raw_dir = work / "raw"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.upstreams = upstreams
        self.check_cancel = check_cancel
        self._lock = threading.Lock()
        self.failed_steps: list[dict[str, str]] = []

    def fetch(self, tool_key: str, arguments: dict[str, Any], *, label: str = "") -> dict[str, Any] | None:
        self.check_cancel()
        cache_path = self.raw_dir / f"{_sha({'tool': tool_key, 'args': arguments})}.json"
        if cache_path.is_file():
            return _read_json(cache_path)
        try:
            raw = self.upstreams.call(tool_key, arguments)
            envelope = unwrap_envelope(raw)
            _write_json(cache_path, envelope)
            return envelope
        except Exception as exc:
            with self._lock:
                self.failed_steps.append(
                    {"label": label or tool_key, "tool": tool_key, "error": str(exc)[:200]}
                )
            return None

    def fetch_raw(
        self, tool_key: str, arguments: dict[str, Any], *, label: str = ""
    ) -> dict[str, Any] | None:
        """Fetch and cache raw MCP result (for non-CeCe envelopes such as search_pro)."""
        self.check_cancel()
        cache_path = self.raw_dir / f"{_sha({'tool': tool_key, 'args': arguments})}.json"
        if cache_path.is_file():
            return _read_json(cache_path)
        try:
            raw = self.upstreams.call(tool_key, arguments)
            if isinstance(raw, dict):
                _write_json(cache_path, raw)
                return raw
            return None
        except Exception as exc:
            with self._lock:
                self.failed_steps.append(
                    {"label": label or tool_key, "tool": tool_key, "error": str(exc)[:200]}
                )
            return None


def _period_to_time_range(start_date: str, end_date: str) -> str:
    try:
        span = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days
    except ValueError:
        return "OneMonth"
    if span <= 1:
        return "OneDay"
    if span <= 7:
        return "OneWeek"
    if span <= 35:
        return "OneMonth"
    if span <= 366:
        return "OneYear"
    return "NoLimit"


def _build_company_targets(
    params: dict[str, Any],
    fetcher: CachedFetcher,
    check_cancel: Callable[[], None],
) -> tuple[list[dict[str, str]], int, str, list[str]]:
    """Stage 1: Build resolved target company list, total matched count, effective mode, and unresolved names."""
    source_type = params["source_type"]
    start_date = params["start_date"]
    end_date = params["end_date"]
    unresolved: list[str] = []
    raw_targets: list[dict[str, str]] = []

    if source_type == "list":
        raw_targets.extend(params.get("companies") or [])
        host_file = params.get("uploaded_file_host") or params.get("uploaded_file")
        if host_file and Path(host_file).is_file():
            raw_targets.extend(parse_uploaded_company_file(Path(host_file)))
        # Resolve missing credit_code / standardize names concurrently
        resolved: list[dict[str, str]] = []
        seen: set[str] = set()

        def resolve_one(item: dict[str, str]) -> dict[str, str] | None:
            name = rb.clean_company_name(item.get("name"))
            code = str(item.get("credit_code") or "").strip()
            if name and code:
                return {"name": name, "credit_code": code}
            if not name:
                return None
            env = fetcher.fetch(
                "entity_resolve_search_enterprise_by_name",
                {"query": name},
                label=f"主体识别:{name}",
            )
            if env and env.get("状态码") == "查询成功" and env.get("企业名称"):
                return {
                    "name": rb.clean_company_name(env["企业名称"]),
                    "credit_code": str(env.get("企业统一社会信用代码") or code).strip(),
                }
            unresolved.append(name)
            return None

        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futs = [pool.submit(resolve_one, item) for item in raw_targets]
            for fut in as_completed(futs):
                check_cancel()
                res = fut.result()
                if res:
                    key = res.get("credit_code") or res["name"]
                    if key not in seen:
                        seen.add(key)
                        resolved.append(res)
        total_matched = len(resolved)
    elif source_type in ("filter", "new_registered"):
        query_args: dict[str, Any] = {
            "page": 1,
            "page_size": 100,
            "sort_by": "综合评分",
            "sort_order": "降序",
        }
        if params.get("region_codes"):
            query_args["region_codes"] = params["region_codes"]
        if params.get("industry_code"):
            query_args["industry_codes"] = [params["industry_code"]]
        elif params.get("industry"):
            query_args["keyword"] = params["industry"]
        if source_type == "new_registered":
            query_args["established_date_range"] = {
                "startDate": start_date,
                "endDate": end_date,
            }
        first = fetcher.fetch("enterprise_find_companies", query_args, label="企业圈选:第1页")
        rows: list[dict[str, Any]] = []
        total_matched = 0
        if first and first.get("状态码") == "查询成功":
            data = first.get("数据") or {}
            total_matched = int(data.get("总数") or 0)
            rows.extend(data.get("列表") or [])
            if total_matched <= OVERVIEW_THRESHOLD and data.get("是否有下一页"):
                second = fetcher.fetch(
                    "enterprise_find_companies",
                    {**query_args, "page": 2},
                    label="企业圈选:第2页",
                )
                if second and second.get("状态码") == "查询成功":
                    rows.extend((second.get("数据") or {}).get("列表") or [])
        resolved = []
        seen = set()
        for row in rows:
            name = rb.clean_company_name(row.get("企业名称"))
            code = str(row.get("统一社会信用代码") or "").strip()
            key = code or name
            if name and key not in seen:
                seen.add(key)
                resolved.append({"name": name, "credit_code": code})
    elif source_type == "recent_financing":
        q: dict[str, Any] = {
            "start_date": start_date,
            "end_date": end_date,
            "page": 1,
            "page_size": 100,
        }
        if params.get("regions"):
            q["region"] = params["regions"][0]
        if params.get("industry_code"):
            q["industry_code"] = params["industry_code"]
            if params.get("industry_type"):
                q["industry_type"] = params["industry_type"]
        env = fetcher.fetch("pevc_search_financing_companies", q, label="近期融资企业圈选")
        rows = []
        if env and env.get("状态码") == "查询成功":
            data = env.get("数据") or {}
            rows = data.get("列表") if isinstance(data, dict) else (data if isinstance(data, list) else [])
        resolved = []
        seen = set()
        for row in rows or []:
            if not isinstance(row, dict):
                continue
            name = rb.clean_company_name(row.get("融资方") or row.get("企业名称"))
            code = str(row.get("统一社会信用代码") or "").strip()
            key = code or name
            if name and key not in seen:
                seen.add(key)
                resolved.append({"name": name, "credit_code": code})
        total_matched = len(resolved)
    else:
        raise ValueError(f"unsupported source_type: {source_type}")

    req_mode = params.get("mode", "auto")
    if req_mode == "overview" or (req_mode == "auto" and total_matched > OVERVIEW_THRESHOLD):
        effective_mode = "overview"
        resolved = resolved[:OVERVIEW_SAMPLE_LIMIT]
    else:
        effective_mode = "standard"
        resolved = resolved[:OVERVIEW_THRESHOLD]

    return resolved, total_matched, effective_mode, unresolved


def run_collection(
    work: Path,
    params: dict[str, Any],
    check_cancel: Callable[[], None],
    *,
    upstreams: RiskUpstreams | None = None,
) -> dict[str, Any]:
    """Execute the full three-stage collection and deterministic brief pipeline."""
    own_upstreams = upstreams is None
    client = upstreams or RiskUpstreams()
    try:
        fetcher = CachedFetcher(work, client, check_cancel)
        start_date = params["start_date"]
        end_date = params["end_date"]

        # Stage 1: Company set & entity alignment
        targets, total_matched, effective_mode, unresolved = _build_company_targets(
            params, fetcher, check_cancel
        )
        if not targets:
            raise ValueError("未能识别或筛选出任何有效监测企业，请检查企业名称或筛选条件。")

        # Stage 2: Concurrent lightweight scan for all targets
        def scan_company(target: dict[str, str]) -> dict[str, Any]:
            name = target["name"]
            code = target.get("credit_code", "")
            basic = fetcher.fetch(
                "enterprise_get_enterprise_basic",
                {"company_name": name},
                label=f"工商:{name}",
            )
            tags = fetcher.fetch(
                "enterprise_get_enterprise_tags",
                {"company_name": name},
                label=f"标签:{name}",
            )
            risk = fetcher.fetch(
                "enterprise_get_enterprise_risk",
                {
                    "company_name": name,
                    "risk_group": "ALL",
                    "date_range": {"startDate": start_date, "endDate": end_date},
                    "detail_limit": 20,
                },
                label=f"风险:{name}",
            )
            change = fetcher.fetch(
                "enterprise_get_enterprise_change_history",
                {
                    "company_name": name,
                    "credit_code": code,
                    "date_range": {"startDate": start_date, "endDate": end_date},
                },
                label=f"变更:{name}",
            )
            opinion_args: dict[str, Any] = {
                "company_name": name,
                "start_date": start_date,
                "end_date": end_date,
                "page": 1,
                "page_size": 20,
            }
            if code:
                opinion_args["credit_code"] = code
            opinion = fetcher.fetch(
                "research_search_opinion_events",
                opinion_args,
                label=f"舆情:{name}",
            )
            return rb.build_company_record(
                company_name=name,
                credit_code=code,
                basic_env=basic,
                tags_env=tags,
                risk_env=risk,
                change_env=change,
                opinion_env=opinion,
                start_date=start_date,
                end_date=end_date,
            )

        company_records: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            futs = [pool.submit(scan_company, t) for t in targets]
            for fut in as_completed(futs):
                check_cancel()
                company_records.append(fut.result())

        # Deterministic ordering & focus selection
        company_records.sort(key=lambda c: (-c["risk_score"], c["name"]))
        focus_limit = int(params.get("focus_limit") or 5)
        explicit_focus = [rb.clean_company_name(x) for x in (params.get("focus_companies") or [])]
        focus_names: list[str] = []
        name_to_rec = {c["name"]: c for c in company_records}
        for fn in explicit_focus:
            if fn in name_to_rec and fn not in focus_names:
                focus_names.append(fn)
        for rec in company_records:
            if len(focus_names) >= focus_limit:
                break
            if rec["name"] not in focus_names:
                focus_names.append(rec["name"])

        # Stage 3A: Deep-dive for focus companies
        def deep_scan(name: str) -> tuple[str, dict[str, Any]]:
            rec = name_to_rec[name]
            code = rec.get("credit_code", "")
            bundle = {
                "shareholders": fetcher.fetch(
                    "enterprise_get_enterprise_shareholders",
                    {"company_name": name, "credit_code": code},
                    label=f"股东:{name}",
                ),
                "controller": fetcher.fetch(
                    "enterprise_get_enterprise_controller_beneficial",
                    {"company_name": name, "credit_code": code},
                    label=f"实控人:{name}",
                ),
                "graphy": fetcher.fetch(
                    "enterprise_get_company_graphy",
                    {"company_name": name, "credit_code": code, "depth": 1, "limit": 20},
                    label=f"图谱:{name}",
                ),
                "outbound": fetcher.fetch(
                    "enterprise_get_enterprise_outbound_investment",
                    {"company_name": name, "credit_code": code, "page": 1, "page_size": 10},
                    label=f"对外投资:{name}",
                ),
                "financing": fetcher.fetch(
                    "enterprise_get_enterprise_financing_detail",
                    {"company_name": name, "credit_code": code, "page": 1, "page_size": 5},
                    label=f"融资:{name}",
                ),
                "ip": fetcher.fetch(
                    "enterprise_get_enterprise_intellectual_property",
                    {"company_name": name, "credit_code": code, "types": ["专利"], "top_n": 5},
                    label=f"知产:{name}",
                ),
                "opinion_analysis": fetcher.fetch(
                    "research_get_opinion_analysis",
                    {
                        "company_name": name,
                        "credit_code": code,
                        "start_date": start_date,
                        "end_date": end_date,
                    },
                    label=f"舆情聚合:{name}",
                ),
            }
            return name, rb.parse_deep_bundle(bundle)

        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, max(1, len(focus_names)))) as pool:
            futs = [pool.submit(deep_scan, fn) for fn in focus_names]
            for fut in as_completed(futs):
                check_cancel()
                fn, deep_parsed = fut.result()
                name_to_rec[fn]["deep"] = deep_parsed

        # Stage 3B: Industry background (internal policies + reports + optional qwen-enhanced-search)
        distinct_industries = sorted({c["industry_group"] for c in company_records})
        industry_backgrounds: dict[str, dict[str, Any]] = {}
        region_codes = params.get("region_codes") or []
        dominant_region = rb.infer_dominant_region(company_records, params.get("regions"))
        time_range = _period_to_time_range(start_date, end_date)
        ym_label = f"{end_date[:4]}年{int(end_date[5:7])}月"

        web_enabled = bool(getattr(client, "web_search_available", lambda: False)())
        web_lock = threading.Lock()
        web_calls_used = 0

        def try_web_search(query: str, *, label: str) -> dict[str, Any] | None:
            nonlocal web_calls_used
            if not web_enabled:
                return None
            with web_lock:
                if web_calls_used >= MAX_WEB_SEARCH_CALLS:
                    return None
                web_calls_used += 1
            return fetcher.fetch_raw(
                "qwen-enhanced-search_search_pro",
                {"query": query, "timeRange": time_range},
                label=label,
            )

        def fetch_industry_bg(ind_name: str) -> tuple[str, dict[str, Any]]:
            kw = ind_name.split("与")[0]
            pol_args: dict[str, Any] = {
                "keyword": kw,
                "publish_time_start": start_date,
                "publish_time_end": end_date,
                "page": 1,
                "page_size": 5,
            }
            if region_codes:
                pol_args["region_code"] = region_codes
            pol_env = fetcher.fetch(
                "research_policy_advance_search", pol_args, label=f"行业政策:{ind_name}"
            )
            rep_env = fetcher.fetch(
                "research_search_reports",
                {
                    "keyword": kw,
                    "report_type": ["行业定期报告", "行业动态分析", "产业观察", "行业分析", "行业事件点评"],
                    "publish_time_start": start_date,
                    "publish_time_end": end_date,
                    "page": 1,
                    "page_size": 5,
                },
                label=f"行业研报:{ind_name}",
            )
            policies = []
            if pol_env and pol_env.get("状态码") == "查询成功":
                for p in (pol_env.get("政策列表") or [])[:5]:
                    if isinstance(p, dict) and p.get("标题"):
                        policies.append(
                            {
                                "title": rb.clean_text(p.get("标题")),
                                "date": rb._parse_iso_date(p.get("发布时间")),
                                "org": rb.clean_text(p.get("发布机构") or p.get("来源")),
                                "level": rb.clean_text(p.get("政策级别")),
                                "doc_no": rb.clean_text(p.get("文号")),
                            }
                        )
            reports = []
            if rep_env and rep_env.get("状态码") == "查询成功":
                for r in (rep_env.get("报告列表") or [])[:5]:
                    if isinstance(r, dict) and r.get("标题"):
                        reports.append(
                            {
                                "title": rb.clean_text(r.get("标题")),
                                "date": rb._parse_iso_date(r.get("发布时间")),
                                "org": rb.clean_text(r.get("发布机构")),
                                "type": rb.clean_text(r.get("报告类型")),
                            }
                        )
            web_news: list[dict[str, str]] = []
            if web_enabled:
                raw_main = try_web_search(
                    f"{kw} {ym_label} 行业动态 政策 数据 龙头事件",
                    label=f"联网行业动态:{ind_name}",
                )
                web_news.extend(rb.extract_web_news(raw_main, max_items=3))
                if dominant_region and dominant_region != "重点监测区域" and len(web_news) < 3:
                    raw_reg = try_web_search(
                        f"{dominant_region} {kw} {ym_label} 产业政策 重点项目 动态",
                        label=f"联网区域动态:{ind_name}",
                    )
                    existing_titles = {w["title"] for w in web_news}
                    for item in rb.extract_web_news(raw_reg, max_items=2):
                        if item["title"] not in existing_titles and len(web_news) < 4:
                            web_news.append(item)
                            existing_titles.add(item["title"])
            return ind_name, {"policies": policies, "reports": reports, "web_news": web_news}

        with ThreadPoolExecutor(max_workers=min(4, max(1, len(distinct_industries)))) as pool:
            futs = [pool.submit(fetch_industry_bg, ind) for ind in distinct_industries[:8]]
            for fut in as_completed(futs):
                check_cancel()
                ind, bg = fut.result()
                industry_backgrounds[ind] = bg

        # Channel B: Optional web highlights for focus companies with sparse opinions or high risk
        focus_web_highlights: dict[str, list[dict[str, str]]] = {}
        if web_enabled and focus_names:
            eligible_focus = [
                fn
                for fn in focus_names
                if len(name_to_rec[fn]["opinion"]["events"]) < 2
                or name_to_rec[fn]["risk_level"] == "高"
            ]

            def fetch_focus_web(fn: str) -> tuple[str, list[dict[str, str]]]:
                raw = try_web_search(
                    f"{fn} {ym_label} 融资 诉讼 处罚 合作 动态",
                    label=f"联网重点企业:{fn}",
                )
                return fn, rb.extract_web_news(raw, max_items=2, max_summary_chars=120)

            with ThreadPoolExecutor(max_workers=min(4, max(1, len(eligible_focus)))) as pool:
                futs = [pool.submit(fetch_focus_web, fn) for fn in eligible_focus]
                for fut in as_completed(futs):
                    check_cancel()
                    fn, hl = fut.result()
                    if hl:
                        focus_web_highlights[fn] = hl

        web_search_used = any(
            bg.get("web_news") for bg in industry_backgrounds.values()
        ) or bool(focus_web_highlights)

        # Stage 3C: Optional new-registered company tracking (only when requested or source_type == new_registered)
        include_new = params.get("include_new_registered")
        if include_new is None:
            include_new = params["source_type"] == "new_registered"
        new_registered_data: dict[str, Any] | None = None
        if include_new and region_codes:
            nr_args: dict[str, Any] = {
                "region_codes": region_codes,
                "established_date_range": {"startDate": start_date, "endDate": end_date},
                "page": 1,
                "page_size": 100,
                "sort_by": "注册资本",
                "sort_order": "降序",
            }
            if params.get("industry_code"):
                nr_args["industry_codes"] = [params["industry_code"]]
            nr_env = fetcher.fetch(
                "enterprise_find_companies", nr_args, label="新注册企业追踪"
            )
            if nr_env and nr_env.get("状态码") == "查询成功":
                ndata = nr_env.get("数据") or {}
                nr_total = int(ndata.get("总数") or 0)
                nr_rows = ndata.get("列表") or []
                if nr_total > 0:
                    new_registered_data = rb.tier_new_registered(nr_total, nr_rows)

        # Stage 4: Build & persist bundle
        report_data, editorial_input, editorial_template = rb.build_report_bundle(
            params=params,
            companies=company_records,
            total_matched_count=total_matched,
            effective_mode=effective_mode,
            focus_names=focus_names,
            industry_backgrounds=industry_backgrounds,
            new_registered=new_registered_data,
            unresolved_companies=unresolved,
            failed_steps=fetcher.failed_steps,
            web_search_used=web_search_used,
            focus_web_highlights=focus_web_highlights,
        )

        stats_dir = work / "statistics"
        _write_json(stats_dir / "report-data.json", report_data)
        _write_json(stats_dir / "editorial-input.json", editorial_input)
        _write_json(stats_dir / "editorial.template.json", editorial_template)

        return {
            "status": "completed",
            "title": report_data["meta"]["title"],
            "period": report_data["meta"]["period"],
            "effective_mode": effective_mode,
            "total_matched_count": total_matched,
            "scanned_count": len(company_records),
            "focus_count": len(focus_names),
            "web_search_used": web_search_used,
            "unresolved_count": len(unresolved),
            "failed_step_count": len(fetcher.failed_steps),
            "materials": {
                "statistics_dir": "statistics",
                "editorial_input": "statistics/editorial-input.json",
                "editorial_template": "statistics/editorial.template.json",
            },
        }
    finally:
        if own_upstreams:
            client.close()
