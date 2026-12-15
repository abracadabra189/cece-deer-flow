"""Exchange an authenticated CeCeMate user's stored phone for an MCP ticket."""

import logging
import os
import re

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

from app.gateway.auth_disabled import AUTH_SOURCE_SESSION
from app.gateway.csrf_middleware import MCP_PLATFORM_LOGIN_PATH, csrf_token_error
from app.gateway.routers.external_users import EXTERNAL_PHONE_PREFERENCE_KEY
from deerflow.persistence.engine import get_session_factory
from deerflow.persistence.user.preferences import UserPreferencesRepository

router = APIRouter(tags=["mcp"])
logger = logging.getLogger(__name__)
_LOGIN_ERROR = "MCP 平台登录失败，请稍后重试"


def _configured_url(name: str) -> httpx.URL:
    try:
        url = httpx.URL(os.environ.get(name, "").strip())
    except httpx.InvalidURL:
        raise HTTPException(503, "MCP 平台地址未配置") from None
    if url.scheme not in {"http", "https"} or not url.host or url.userinfo:
        raise HTTPException(503, "MCP 平台地址未配置")
    return url


async def _read_phone(user_id: str) -> object:
    sessions = get_session_factory()
    if sessions is None:
        raise RuntimeError("User profile storage is unavailable")
    profile = await UserPreferencesRepository(sessions).get(user_id)
    return profile.get(EXTERNAL_PHONE_PREFERENCE_KEY)


def _platform_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=httpx.Timeout(5.0, connect=3.0), follow_redirects=False, trust_env=False)


@router.post(MCP_PLATFORM_LOGIN_PATH)
async def login_mcp_platform(request: Request, response: Response) -> dict[str, str]:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "请先登录")
    if getattr(request.state, "auth_source", None) != AUTH_SOURCE_SESSION:
        raise HTTPException(403, "MCP 平台登录需要浏览器会话")
    if error := csrf_token_error(request):
        raise HTTPException(403, error)

    try:
        phone = await _read_phone(str(user.id))
    except Exception as exc:
        logger.warning("MCP platform profile lookup failed (%s)", type(exc).__name__)
        raise HTTPException(503, "用户资料查询暂不可用") from None
    if not isinstance(phone, str) or not re.fullmatch(r"1[3-9][0-9]{9}", phone):
        raise HTTPException(412, "当前账号未绑定有效手机号")

    api_url = _configured_url("MCP_PLATFORM_API_URL")
    page_url = _configured_url("MCP_PLATFORM_PAGE_URL")
    endpoint = api_url.copy_with(path=api_url.path.rstrip("/") + "/mcp-user/auth/loginMobile", query=None, fragment=None)
    try:
        async with _platform_client() as client:
            upstream = await client.post(endpoint, json={"mobile": phone})
            upstream.raise_for_status()
            payload = upstream.json()
    except (httpx.HTTPError, ValueError):
        raise HTTPException(502, _LOGIN_ERROR) from None

    if not isinstance(payload, dict) or payload.get("code") != 200 or payload.get("success") is not True:
        raise HTTPException(502, _LOGIN_ERROR)
    data = payload.get("data")
    token = data.get("token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token.strip():
        raise HTTPException(502, _LOGIN_ERROR)

    response.headers["Cache-Control"] = "no-store"
    login_url = page_url.copy_set_param("ticket", token).copy_set_param(
        "redirect", "catalog"
    )
    return {"url": str(login_url)}
