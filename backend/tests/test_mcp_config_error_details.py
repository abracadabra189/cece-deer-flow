"""MCP config 500s keep host paths out of the response detail.

An ``OSError`` raised while the router resolves, reads or writes
``extensions_config.json`` names the absolute host path in ``str(e)``. The
custom-agent and user-profile routes already return a fixed detail for exactly
this reason (#7255, and ``routers/AGENTS.md`` states the rule); the five MCP
mutation routes still concatenated the exception text into the 500 body, so a
caller learned where ``DEER_FLOW_HOME`` lives on the server.

Each test drives one handler to the write step and asserts the response carries
a fixed detail while the exception itself never reaches the caller. The full
error still goes to the server log.
"""

from __future__ import annotations

import logging
from pathlib import Path

import httpx
import pytest
from fastapi import HTTPException, Request

from app.gateway.routers import mcp as mcp_router
from app.gateway.routers import mcp_user_oauth
from app.gateway.routers.mcp import (
    McpConfigUpdateRequest,
    McpServerConfigResponse,
    McpServerConfigUpdateRequest,
    McpServerStateUpdateRequest,
    create_mcp_servers,
    delete_mcp_server,
    update_mcp_configuration,
    update_mcp_server,
    update_mcp_server_state,
)

pytestmark = pytest.mark.asyncio

HOST_PATH = "/srv/private/deer-flow/extensions_config.json"


@pytest.mark.parametrize(
    "scenario, expected_status",
    [
        ("ok", 200),
        ("anonymous", 401),
        ("expired", 401),
        ("missing-csrf", 403),
        ("missing-phone", 412),
        ("profile-error", 503),
        ("bad-config", 503),
        ("redirect", 502),
        ("timeout", 502),
        ("empty-token", 502),
        ("platform-rejected", 502),
    ],
)
async def test_platform_login_exchange(scenario, expected_status, monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import parse_qs, urlsplit

    from fastapi import FastAPI

    from app.gateway import auth_middleware, csrf_middleware, deps
    from app.gateway.routers import mcp_platform_login

    monkeypatch.setenv("MCP_PLATFORM_API_URL", "http://platform.test:9722")
    monkeypatch.setenv("MCP_PLATFORM_PAGE_URL", "https://platform.test/?lang=zh")
    if scenario == "bad-config":
        monkeypatch.setenv("MCP_PLATFORM_PAGE_URL", "invalid")

    async def profile(user_id):
        assert user_id == "current-user"
        if scenario == "profile-error":
            raise OSError(HOST_PATH)
        if scenario == "missing-phone":
            return None
        return "13800138000"

    upstream_calls = []

    def upstream(request):
        upstream_calls.append(request.url.path)
        assert request.url.path == "/mcp-user/auth/loginMobile"
        assert request.read() == b'{"mobile":"13800138000"}'
        if scenario == "timeout":
            raise httpx.ReadTimeout("upstream timeout")
        return httpx.Response(
            302 if scenario == "redirect" else 200,
            json={
                "code": 200,
                "success": scenario != "platform-rejected",
                "data": {"token": "" if scenario == "empty-token" else "a+b&c"},
            },
        )

    transport = httpx.MockTransport(upstream)
    client_class = httpx.AsyncClient
    monkeypatch.setattr(mcp_platform_login, "_read_phone", profile)
    monkeypatch.setattr(mcp_platform_login, "_platform_client", lambda: client_class(transport=transport))

    app = FastAPI()
    app.include_router(mcp_platform_login.router)

    async def resolve_session(request):
        assert request.cookies["access_token"] == "test-session"
        if scenario == "expired":
            raise HTTPException(401, "expired")
        return SimpleNamespace(id="current-user", role="user")

    monkeypatch.setattr(deps, "get_current_user_from_request", resolve_session)
    monkeypatch.setattr(auth_middleware, "is_auth_disabled", lambda: False)
    monkeypatch.setattr(csrf_middleware, "is_auth_disabled", lambda: False)
    app.add_middleware(auth_middleware.AuthMiddleware)
    app.add_middleware(csrf_middleware.CSRFMiddleware)
    cookies = {} if scenario == "anonymous" else {"access_token": "test-session"}
    headers = {}
    if scenario not in {"anonymous", "expired", "missing-csrf"}:
        cookies["csrf_token"] = "test-csrf"
        headers["X-CSRF-Token"] = "test-csrf"
    async with client_class(transport=httpx.ASGITransport(app=app), base_url="http://gateway.test", cookies=cookies) as client:
        response = await client.post("/api/mcp/login", headers=headers)
    assert response.status_code == expected_status
    if expected_status == 200:
        assert response.headers["cache-control"] == "no-store"
        assert parse_qs(urlsplit(response.json()["url"]).query) == {
            "lang": ["zh"],
            "ticket": ["a+b&c"],
            "redirect": ["catalog"],
        }
    elif expected_status == 502:
        assert response.json() == {"detail": "MCP 平台登录失败，请稍后重试"}
    elif expected_status == 401:
        assert response.json() == {"detail": "请先登录"}
    assert len(upstream_calls) == (1 if expected_status in {200, 502} else 0)


@pytest.fixture
def written_config(tmp_path: Path, monkeypatch) -> Path:
    """A minimal extensions config the handlers can load before the write fails."""
    config_path = tmp_path / "extensions_config.json"
    config_path.write_text(
        '{"mcpServers": {"remote": {"enabled": true, "type": "http", "url": "https://example.test/mcp"}}, "skills": {}}',
        encoding="utf-8",
    )
    monkeypatch.setenv("DEER_FLOW_EXTENSIONS_CONFIG_PATH", str(config_path))

    async def _noop_admin(_request, **_kwargs) -> None:
        return None

    monkeypatch.setattr(mcp_router, "require_admin_user", _noop_admin)
    return config_path


@pytest.fixture
def failing_write(monkeypatch):
    """Fail the commit with an OSError whose message names an absolute host path."""

    def _raise(path, data, **_kwargs):
        raise PermissionError(13, "Permission denied", HOST_PATH)

    monkeypatch.setattr(mcp_router, "atomic_write_extensions_config", _raise)


def _assert_fixed_detail(exc: HTTPException, expected: str) -> None:
    assert exc.status_code == 500
    assert exc.detail == expected, f"detail must be fixed text, got {exc.detail!r}"
    assert HOST_PATH not in str(exc.detail)


async def test_update_mcp_configuration_hides_the_host_path(written_config, failing_write, caplog) -> None:
    body = McpConfigUpdateRequest(mcp_servers={"remote": McpServerConfigResponse(type="http", url="https://example.test/mcp")})

    with caplog.at_level(logging.ERROR, logger="app.gateway.routers.mcp"):
        with pytest.raises(HTTPException) as excinfo:
            await update_mcp_configuration(request=None, body=body)

    _assert_fixed_detail(excinfo.value, "Failed to update MCP configuration")
    assert HOST_PATH in caplog.text, "the full error must stay in the server log"


async def test_create_mcp_servers_hides_the_host_path(written_config, failing_write, caplog) -> None:
    body = McpConfigUpdateRequest(mcp_servers={"added": McpServerConfigResponse(type="http", url="https://example.test/mcp")})

    with caplog.at_level(logging.ERROR, logger="app.gateway.routers.mcp"):
        with pytest.raises(HTTPException) as excinfo:
            await create_mcp_servers(request=None, body=body)

    _assert_fixed_detail(excinfo.value, "Failed to add MCP servers")
    assert HOST_PATH in caplog.text


async def test_update_mcp_server_hides_the_host_path(written_config, failing_write, caplog) -> None:
    body = McpServerConfigUpdateRequest(server_name="remote", server=McpServerConfigResponse(type="http", url="https://example.test/mcp"))

    with caplog.at_level(logging.ERROR, logger="app.gateway.routers.mcp"):
        with pytest.raises(HTTPException) as excinfo:
            await update_mcp_server(request=None, body=body)

    _assert_fixed_detail(excinfo.value, "Failed to update MCP server")
    assert HOST_PATH in caplog.text


async def test_delete_mcp_server_hides_the_host_path(written_config, failing_write, caplog) -> None:
    with caplog.at_level(logging.ERROR, logger="app.gateway.routers.mcp"):
        with pytest.raises(HTTPException) as excinfo:
            await delete_mcp_server(request=None, server_name="remote")

    _assert_fixed_detail(excinfo.value, "Failed to delete MCP server")
    assert HOST_PATH in caplog.text


async def test_update_mcp_server_state_hides_the_host_path(written_config, failing_write, caplog) -> None:
    body = McpServerStateUpdateRequest(server_name="remote", enabled=False)

    with caplog.at_level(logging.ERROR, logger="app.gateway.routers.mcp"):
        with pytest.raises(HTTPException) as excinfo:
            await update_mcp_server_state(request=None, body=body)

    _assert_fixed_detail(excinfo.value, "Failed to update MCP server state")
    assert HOST_PATH in caplog.text


async def test_user_oauth_callback_logs_only_the_failure_type(monkeypatch, caplog) -> None:
    def failing_store():
        raise ConnectionError("private storage details")

    monkeypatch.setattr(mcp_user_oauth, "_store", failing_store)
    state = "s" * 43
    request = Request(
        {
            "type": "http",
            "path": "/api/mcp/user-oauth/callback",
            "query_string": f"state={state}&code=private-code".encode(),
            "headers": [(b"cookie", f"df_mcp_{state}=browser-nonce".encode())],
        }
    )

    response = await mcp_user_oauth.callback(request, owner="alice")

    assert response.status_code == 303
    assert "mcp_oauth=failed" in response.headers["location"]
    assert "ConnectionError" in caplog.text
    assert all(value not in caplog.text for value in ("private storage details", "private-code", state, "browser-nonce"))
