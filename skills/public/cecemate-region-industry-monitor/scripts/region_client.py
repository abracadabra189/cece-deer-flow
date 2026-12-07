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
}

_FORBIDDEN_SERVER_KEYS = (
    "headers",
    "oauth",
    "agent_auth",
    "user_oauth",
    "user_auth",
    "headers_from_context",
)


class McpHttpSession:
    """Minimal Streamable HTTP JSON-RPC session for an unauthenticated internal MCP server."""

    def __init__(self, url: str, *, timeout: float = 30.0) -> None:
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

    def _endpoint_for(self, server: str) -> str:
        settings = self._servers.get(server)
        if not isinstance(settings, dict):
            raise KeyError(f"upstream MCP server not configured: {server}")
        if (
            not settings.get("enabled", True)
            or settings.get("type") != "http"
            or not settings.get("url")
            or any(settings.get(key) for key in _FORBIDDEN_SERVER_KEYS)
        ):
            raise ValueError(f"upstream {server} must be an enabled unauthenticated HTTP MCP server")
        return str(settings["url"])

    def _session_for(self, server: str) -> McpHttpSession:
        sessions: dict[str, McpHttpSession] = getattr(self._local, "sessions", None) or {}
        self._local.sessions = sessions
        if server not in sessions:
            sessions[server] = McpHttpSession(self._endpoint_for(server), timeout=self._timeout)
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
