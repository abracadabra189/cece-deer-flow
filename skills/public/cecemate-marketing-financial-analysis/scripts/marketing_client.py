"""Upstream Streamable HTTP MCP client and allowlisted dispatcher for marketing financial analysis."""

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

# Strict 14-tool allowlist verified against dev172 MCP servers
ALLOWED: dict[str, tuple[str, str]] = {
    # Entity disambiguation
    "search_enterprise_by_name": ("entity_resolve", "search_enterprise_by_name"),
    # Enterprise basic & governance
    "get_enterprise_basic": ("enterprise", "get_enterprise_basic"),
    "get_enterprise_tags": ("enterprise", "get_enterprise_tags"),
    "get_enterprise_shareholders": ("enterprise", "get_enterprise_shareholders"),
    "get_enterprise_management": ("enterprise", "get_enterprise_management"),
    "get_enterprise_controller_beneficial": ("enterprise", "get_enterprise_controller_beneficial"),
    "get_company_graphy": ("enterprise", "get_company_graphy"),
    # Financial & supply chain (core)
    "get_enterprise_finance_report": ("enterprise", "get_enterprise_finance_report"),
    "get_enterprise_supply_chain": ("enterprise", "get_enterprise_supply_chain"),
    # Banking & credit marketing signals
    "get_enterprise_credit_line": ("enterprise", "get_enterprise_credit_line"),
    "get_enterprise_credit_rating": ("enterprise", "get_enterprise_credit_rating"),
    "get_enterprise_financing_stats": ("enterprise", "get_enterprise_financing_stats"),
    # Risk & public dynamics
    "get_enterprise_risk": ("enterprise", "get_enterprise_risk"),
    "get_enterprise_announcement": ("enterprise", "get_enterprise_announcement"),
    "get_enterprise_opinion": ("enterprise", "get_enterprise_opinion"),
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

    def _post(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        notification: bool = False,
    ) -> Any:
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
                "clientInfo": {"name": "cecemate-marketing-financial", "version": "1.0.0"},
            },
        )
        self._post("notifications/initialized", notification=True)
        self.initialized = True

    def call(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.ensure_initialized()
        return self._post("tools/call", {"name": tool_name, "arguments": arguments})


class UpstreamDispatcher:
    """Thread-safe allowlisted dispatcher reading endpoints from MARKETING_MCP_CONFIG."""

    def __init__(self, config_path: Path | str | None = None, *, timeout: float = 35.0) -> None:
        resolved = Path(config_path) if config_path else Path(os.environ["MARKETING_MCP_CONFIG"])
        deployment = json.loads(resolved.read_text(encoding="utf-8-sig"))
        if deployment.get("mcpInterceptors"):
            raise ValueError("upstream MCP interceptors require Gateway-native dispatch")
        self._servers: dict[str, dict[str, Any]] = deployment.get("mcpServers") or {}
        self._timeout = timeout
        self._local = threading.local()

    def _session_for(self, server_name: str) -> McpHttpSession:
        sessions: dict[str, McpHttpSession] = getattr(self._local, "sessions", None) or {}
        self._local.sessions = sessions
        if server_name in sessions:
            return sessions[server_name]
        cfg = self._servers.get(server_name)
        if not isinstance(cfg, dict) or not cfg.get("enabled"):
            raise ValueError(f"upstream MCP server not enabled: {server_name}")
        if cfg.get("type") != "http" or not cfg.get("url"):
            raise ValueError(f"upstream MCP server must be streamable http: {server_name}")
        if any(cfg.get(k) for k in _FORBIDDEN_SERVER_KEYS):
            raise ValueError(f"authenticated upstream server not supported in worker: {server_name}")
        session = McpHttpSession(str(cfg["url"]), timeout=self._timeout)
        sessions[server_name] = session
        return session

    def call(self, alias: str, arguments: dict[str, Any], *, retries: int = 4) -> dict[str, Any]:
        if alias not in ALLOWED:
            raise ValueError(f"tool not in allowlist: {alias}")
        server_name, upstream_tool = ALLOWED[alias]
        last_error: Exception | None = None
        for attempt in range(retries):
            try:
                return self._session_for(server_name).call(upstream_tool, arguments)
            except (OSError, HTTPException, TimeoutError) as exc:
                last_error = exc
                sessions = getattr(self._local, "sessions", None)
                if isinstance(sessions, dict):
                    sessions.pop(server_name, None)
                if attempt + 1 < retries:
                    sleep(0.6 * (2**attempt))
        raise OSError(f"upstream MCP call failed after {retries} attempts ({alias}): {last_error}")
