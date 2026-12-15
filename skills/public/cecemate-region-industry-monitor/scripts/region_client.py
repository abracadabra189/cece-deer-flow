"""Upstream Streamable HTTP MCP client and allowlisted dispatcher for region-industry collection."""

from __future__ import annotations

import json
import os
import threading
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

MAX_RESPONSE_BYTES = 8 * 1024 * 1024

# Strict allowlist: internal alias -> (server_name_in_extensions_config, upstream_tool_name)
ALLOWED: dict[str, tuple[str, str]] = {
    # Scope / NER
    "search_region_by_name": ("entity_resolve", "search_region_by_name"),
    "search_industry_by_name": ("entity_resolve", "search_industry_by_name"),
    "search_park_by_name": ("entity_resolve", "search_park_by_name"),
    "search_enterprise_by_name": ("entity_resolve", "search_enterprise_by_name"),
    # Industry core
    "get_industry_detail": ("industry", "get_industry_detail"),
    "get_industry_evaluation": ("industry", "get_industry_evaluation"),
    "get_industry_company_portrait": ("industry", "get_industry_company_portrait"),
    "get_industry_innovation": ("industry", "get_industry_innovation"),
    "get_industry_listed_financial": ("industry", "get_industry_listed_financial"),
    "get_industry_chain_tree": ("industry", "get_industry_chain_tree"),
    "get_industry_score_region_contrast": ("industry", "get_industry_score_region_contrast"),
    "get_industry_score_node_contrast": ("industry", "get_industry_score_node_contrast"),
    # Financing
    "get_industry_financing_overview": ("industry", "get_industry_financing_overview"),
    "get_industry_financing_trend": ("industry", "get_industry_financing_trend"),
    "get_industry_financing_events": ("industry", "get_industry_financing_events"),
    "get_industry_investors": ("industry", "get_industry_investors"),
    # Policy
    "get_industry_policy_list": ("industry", "get_industry_policy_list"),
    "get_industry_policy_detail": ("industry", "get_industry_policy_detail"),
    "policy_advance_search": ("research", "policy_advance_search"),
    # Enterprise & Opinion
    "find_companies": ("enterprise", "find_companies"),
    "get_enterprise_basic": ("enterprise", "get_enterprise_basic"),
    "get_enterprise_tags": ("enterprise", "get_enterprise_tags"),
    "search_opinion_events": ("research", "search_opinion_events"),
    # External authoritative web search (v9.0 Ch1 & Ch6)
    "search_pro": ("qwen-enhanced-search", "search_pro"),
}

_HEADER_AUTH_SERVERS = {"qwen-enhanced-search"}

_FORBIDDEN_SERVER_KEYS = (
    "oauth",
    "agent_auth",
    "user_oauth",
    "user_auth",
    "headers_from_context",
)


class McpHttpSession:
    """Minimal Streamable HTTP JSON-RPC session for allowlisted MCP servers."""

    def __init__(
        self,
        url: str,
        *,
        timeout: float = 30.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.timeout = timeout
        self.url = urlsplit(url)
        if (
            self.url.scheme not in ("http", "https")
            or not self.url.hostname
            or self.url.username is not None
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError(f"invalid upstream MCP endpoint: {url}")
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if extra_headers:
            self.headers.update(extra_headers)
        self.request_id = 0
        self.initialized = False

    def _post(self, method: str, params: dict[str, Any] | None = None, *, notification: bool = False) -> Any:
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
                json.dumps(message, ensure_ascii=False).encode("utf-8"),
                headers=self.headers,
            )
            with conn.getresponse() as response:
                if 500 <= response.status <= 599 or response.status == 429:
                    raise OSError(f"MCP HTTP {response.status} during {method}")
                expected = 202 if notification else 200
                if response.status != expected:
                    body = response.read(500).decode("utf-8", errors="replace")
                    raise ValueError(f"MCP HTTP {response.status} during {method}: {body}")
                session_id = response.getheader("Mcp-Session-Id")
                if session_id:
                    self.headers["Mcp-Session-Id"] = session_id
                if notification:
                    response.read()
                    return None
                payload = self._read_reply(response)
        finally:
            conn.close()
        if "error" in payload:
            raise ValueError(f"MCP rejected {method}: {payload['error']}")
        if not isinstance(payload.get("result"), dict):
            raise ValueError(f"missing MCP result for {method}")
        return payload["result"]

    def _read_reply(self, response: Any) -> dict[str, Any]:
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
            while remaining > 0 and monotonic() < deadline:
                line = response.readline(remaining + 1)
                if not line:
                    break
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError("MCP SSE response exceeds size limit")
                if line.startswith(b"data:"):
                    data_lines.append(line[5:].lstrip().rstrip(b"\r\n"))
                elif not line.strip() and data_lines:
                    payload = json.loads(b"\n".join(data_lines).decode("utf-8"))
                    if isinstance(payload, dict) and payload.get("id") == self.request_id:
                        return payload
                    data_lines.clear()
        raise ValueError("no matching MCP response")

    def ensure_initialized(self) -> None:
        if self.initialized:
            return
        self._post(
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "cecemate-region-industry", "version": "7.0.0"},
            },
        )
        self._post("notifications/initialized", notification=True)
        self.initialized = True

    def call(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.ensure_initialized()
        return self._post("tools/call", {"name": tool_name, "arguments": arguments})


class UpstreamDispatcher:
    """Thread-safe allowlisted dispatcher reading endpoints from REGION_MCP_CONFIG."""

    def __init__(self, config_path: Path | str | None = None, *, timeout: float = 35.0) -> None:
        resolved = Path(config_path) if config_path else Path(os.environ["REGION_MCP_CONFIG"])
        deployment = json.loads(resolved.read_text(encoding="utf-8-sig"))
        if deployment.get("mcpInterceptors"):
            raise ValueError("upstream MCP interceptors require Gateway-native dispatch")
        self._servers: dict[str, dict[str, Any]] = deployment.get("mcpServers") or {}
        self._timeout = timeout
        self._local = threading.local()

    def _resolve_headers(self, server: str, settings: dict[str, Any]) -> dict[str, str]:
        raw_headers = settings.get("headers")
        if not raw_headers:
            return {}
        if server not in _HEADER_AUTH_SERVERS:
            raise ValueError(f"headers not allowed for upstream server: {server}")
        resolved: dict[str, str] = {}
        for k, v in raw_headers.items():
            val = str(v or "").strip()
            if val.startswith("$"):
                env_name = val[1:]
                val = os.environ.get(env_name, "").strip()
                if not val and k.lower() == "authorization" and server == "qwen-enhanced-search":
                    ds_key = os.environ.get("DASHSCOPE_API_KEY", "").strip()
                    if ds_key:
                        val = ds_key if ds_key.lower().startswith("bearer ") else f"Bearer {ds_key}"
                if not val:
                    raise ValueError(f"missing auth env for {server}: {env_name}")
            if k.lower() == "authorization" and val and not val.lower().startswith("bearer "):
                val = f"Bearer {val}"
            resolved[str(k)] = val
        return resolved

    def _endpoint_and_headers_for(self, server: str) -> tuple[str, dict[str, str]]:
        settings = self._servers.get(server)
        if not isinstance(settings, dict):
            raise KeyError(f"upstream MCP server not configured: {server}")
        if (
            not settings.get("enabled", True)
            or settings.get("type") != "http"
            or not settings.get("url")
            or any(settings.get(key) for key in _FORBIDDEN_SERVER_KEYS)
        ):
            raise ValueError(f"upstream {server} must be an enabled HTTP MCP server")
        return str(settings["url"]), self._resolve_headers(server, settings)

    def is_server_available(self, server: str) -> bool:
        try:
            self._endpoint_and_headers_for(server)
            return True
        except Exception:  # noqa: BLE001
            return False

    def _session_for(self, server: str) -> McpHttpSession:
        sessions: dict[str, McpHttpSession] = getattr(self._local, "sessions", None) or {}
        self._local.sessions = sessions
        if server not in sessions:
            endpoint, extra_headers = self._endpoint_and_headers_for(server)
            sessions[server] = McpHttpSession(endpoint, timeout=self._timeout, extra_headers=extra_headers)
        return sessions[server]

    def call(self, alias: str, arguments: dict[str, Any], *, retries: int = 1) -> dict[str, Any]:
        if alias not in ALLOWED:
            raise ValueError(f"tool not in allowlist: {alias}")
        server, tool_name = ALLOWED[alias]
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                session = self._session_for(server)
                return session.call(tool_name, arguments)
            except (OSError, HTTPException, ValueError) as exc:
                last_error = exc
                sessions: dict[str, McpHttpSession] = getattr(self._local, "sessions", {})
                sessions.pop(server, None)
                if attempt < retries and isinstance(exc, (OSError, HTTPException)):
                    sleep(0.6 * (attempt + 1))
                    continue
                raise
        raise RuntimeError(f"unreachable: {last_error}")
