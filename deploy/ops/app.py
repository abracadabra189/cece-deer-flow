"""Read-only operations console for DeerFlow.

A standalone service: it does not import the harness or app packages, keeps a
single read-only PostgreSQL connection, and every request carries a statement
timeout. See README.md for deployment and the measured query costs.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import parse_qs, quote, urlencode

from auth import (
    COOKIE_NAME,
    COOKIE_SECURE,
    SESSION_HOURS,
    SESSION_SECRET,
    USERNAME,
    check_credentials,
    configured,
    make_token,
    verify_token,
)
from charts import ACTIVITY_STATUSES, MODEL_FAMILIES, activity_chart, bar_list, consumption_chart, line_chart
from db import DATABASE_URL, PAGE_LIMIT, cached, company_catalog, company_user_map, fetch, resolve_user_ids, user_code_map
from fastapi import FastAPI, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from pricing import CostEstimate, estimate_run_cost, estimate_usage_cost, fmt_cost, token_family_totals
from queries import (
    ERROR_DAILY,
    ERROR_GROUPS,
    ERROR_RECENT,
    HOME_RECENT_FAILURES,
    HOME_SUMMARY,
    OUTLIER_CALLS,
    OUTLIER_SECONDS,
    OUTLIER_STATS,
    OUTLIER_TOKENS,
    SKILL_ACTIVATIONS,
    SKILL_DESCRIBES,
    SKILL_DETAIL,
    SKILL_REFS,
    SKILLS,
    STALE_RUNS,
    TREND_DAILY,
    TREND_DURATIONS,
    TREND_PERCENTILES,
    build_runs_filter,
)
from skills import activation_label, category_label
from skills import display_name as skill_display_name
from thread_view import build_event_detail_payload, render_workbench
from ui import (
    ENV,
    MAX_DAYS,
    TZ,
    cards_row,
    clamp_days,
    clip,
    day_presets,
    error_box,
    esc,
    fmt_day,
    fmt_dt,
    fmt_duration,
    fmt_pct,
    fmt_relative,
    fmt_seconds,
    fmt_tokens,
    hbar,
    is_watched,
    kpi,
    origin_label,
    pretty_json,
    query_pairs,
    shell,
    stacked_bar,
    status_badge,
)

ORG_COMPANY = os.environ.get("OPS_ORG_COMPANY", "").strip() or "武汉市经济和信息化局"
ORG_LABEL = os.environ.get("OPS_ORG_LABEL", "").strip() or "武汉经信局"


def scope_hrefs(request: Request, org: int) -> tuple[str, str]:
    """Switcher targets: the current page with and without ``org=1``."""
    pairs = [(key, value) for key, value in request.query_params.multi_items() if key != "org"]
    base = request.url.path
    all_href = base + (f"?{urlencode(pairs)}" if pairs else "")
    org_href = base + "?" + urlencode(pairs + [("org", "1")])
    return all_href, org_href


def with_org(params: dict[str, Any], org: int) -> dict[str, Any]:
    return {**params, "org": "1"} if org else params


def narrow_ids(current: str | None, allowed: set[str]) -> str:
    """Intersect a resolved user list with another allowed set."""
    if current is None:
        return ",".join(sorted(allowed))
    return ",".join(uid for uid in current.split(",") if uid in allowed)


def page_bounds(total: int, page: int, limit: int) -> tuple[int, int, int]:
    """Clamp a page number and return ``(page, pages, offset)``."""
    pages = max(1, (total + limit - 1) // limit)
    page = min(max(page, 1), pages)
    return page, pages, (page - 1) * limit


def page_shell(
    request: Request,
    title: str,
    body: str,
    active: str,
    org: int,
    note: str = "",
) -> HTMLResponse:
    all_href, org_href = scope_hrefs(request, org)
    return shell(
        title,
        body,
        active,
        org=bool(org),
        org_note=note,
        all_href=all_href,
        org_href=org_href,
    )


async def org_member_ids() -> tuple[list[str], int]:
    ids, _, _, total = await company_user_map(ORG_COMPANY)
    return ids, total


def scope_note(ids: list[str], total: int) -> str:
    if not ids:
        return f"0 个匹配账号，st_mgr_user 中该公司有 {total} 人"
    return f"{len(ids)} 个匹配账号"


app = FastAPI(title="DeerFlow Ops", docs_url=None, redoc_url=None, openapi_url=None)

PUBLIC_PATHS = {"/login", "/logout", "/healthz", "/favicon.ico"}
_FAILURES: dict[str, list[float]] = {}
MAX_FAILURES = 5
WINDOW_SECONDS = 300


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _blocked(ip: str) -> bool:
    now = time.time()
    attempts = [stamp for stamp in _FAILURES.get(ip, []) if now - stamp < WINDOW_SECONDS]
    if attempts:
        _FAILURES[ip] = attempts
    else:
        _FAILURES.pop(ip, None)
    return len(attempts) >= MAX_FAILURES


def _record_failure(ip: str) -> None:
    now = time.time()
    attempts = [stamp for stamp in _FAILURES.get(ip, []) if now - stamp < WINDOW_SECONDS]
    attempts.append(now)
    _FAILURES[ip] = attempts


def safe_next(value: str) -> str:
    value = (value or "").strip()
    if not value.startswith("/") or value.startswith("//") or "\\" in value or "\r" in value or "\n" in value:
        return "/"
    return value


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if response.headers.get("content-type", "").startswith("text/html"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.middleware("http")
async def require_login(request: Request, call_next):
    path = request.url.path
    if path in PUBLIC_PATHS or request.method == "OPTIONS":
        return await call_next(request)
    if not configured():
        return RedirectResponse("/login", status_code=303)
    if verify_token(request.cookies.get(COOKIE_NAME, ""), SESSION_SECRET):
        return await call_next(request)
    if path.startswith("/api/"):
        return PlainTextResponse("unauthorized", status_code=401)
    target = path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(
        f"/login?next={quote(target, safe='/?=&')}",
        status_code=303,
    )


def login_page(error: str = "", next_url: str = "/") -> HTMLResponse:
    if not configured():
        error = "服务未配置登录账号（OPS_USERNAME、OPS_PASSWORD_HASH、OPS_SESSION_SECRET）。"
    body = f"""
<div class="login-wrap">
  <div class="login-card">
    <div class="login-brand">CeCeMate<small>OPS</small></div>
    <h1>登录运营台</h1>
    <div class="muted">只读 · 数据源 {esc(ENV) if ENV else "默认"}</div>
    {f'<div class="login-error">{esc(error)}</div>' if error else ""}
    <form method="post" action="/login">
      <input type="hidden" name="next" value="{esc(next_url)}">
      <label>账号<input name="username" autocomplete="username" autofocus required></label>
      <label>密码<input name="password" type="password" autocomplete="current-password" required></label>
      <button type="submit">登录</button>
    </form>
    <div class="login-note">仅限授权运营人员。登录状态保持 {SESSION_HOURS} 小时。</div>
  </div>
</div>
"""
    return shell("登录", body, show_nav=False, show_footer=False)


@app.get("/login", response_class=HTMLResponse)
async def login_get(request: Request, next: str = "") -> Response:
    if configured() and verify_token(request.cookies.get(COOKIE_NAME, ""), SESSION_SECRET):
        return RedirectResponse("/", status_code=303)
    return login_page(next_url=safe_next(next))


@app.post("/login")
async def login_post(request: Request):
    if not configured():
        return login_page(error="服务未配置登录账号。", next_url="/")
    body = (await request.body()).decode("utf-8", "replace")
    form = parse_qs(body)
    username = (form.get("username") or [""])[0]
    password = (form.get("password") or [""])[0]
    next_url = safe_next((form.get("next") or ["/"])[0])
    ip = _client_ip(request)
    if _blocked(ip):
        return login_page(error="尝试次数过多，请 5 分钟后再试。", next_url=next_url)
    if not check_credentials(username, password):
        _record_failure(ip)
        return login_page(error="用户名或密码错误。", next_url=next_url)
    _FAILURES.pop(ip, None)
    response = RedirectResponse(next_url, status_code=303)
    response.set_cookie(
        COOKIE_NAME,
        make_token(SESSION_SECRET, USERNAME),
        max_age=SESSION_HOURS * 3600,
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
        path="/",
    )
    return response


@app.get("/logout")
async def logout() -> RedirectResponse:
    response = RedirectResponse("/login", status_code=303)
    response.delete_cookie(COOKIE_NAME, path="/")
    return response


THREAD_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")

ORIGINS = [
    ("", "全部"),
    ("interactive", "Web"),
    ("schedule", "定时任务"),
    ("im_channel", "IM"),
    ("mcp_notification", "MCP"),
    ("extension", "扩展"),
    ("github", "GitHub"),
]


def origin_options(selected: str) -> str:
    return "".join(f'<option value="{value}" {"selected" if selected == value else ""}>{label}</option>' for value, label in ORIGINS)


def display_user(user_id: str, emails: dict[str, str], names: dict[str, str]) -> str:
    return names.get(user_id) or emails.get(user_id) or user_id or "—"


def watch_span(label: str, watched: bool) -> str:
    if not watched:
        return esc(label)
    return f'<span class="watch-label"><span class="watch-dot"></span>{esc(label)}</span>'


def watch_cell(watched: bool, base: str = "nowrap") -> str:
    """Class attribute for the user-name cell.

    Only that one cell is tinted: a whole red row made every number look
    suspect and hid the zebra striping that separates adjacent runs.
    """
    classes = " ".join(part for part in (base, "watch-cell" if watched else "") if part)
    return f' class="{classes}"' if classes else ""


def watch_badge(watched: bool) -> str:
    return '<span class="badge watch-badge" style="margin-left:8px">关注</span>' if watched else ""


def fmt_cost_tick(value: float) -> str:
    """Compact axis label for the cost chart (no thousands separator)."""
    if value <= 0:
        return "0"
    if value >= 10:
        return f"¥{value:.0f}"
    if value >= 1:
        return f"¥{value:.1f}".replace(".0", "")
    if value >= 0.1:
        return f"¥{value:.2f}".rstrip("0").rstrip(".")
    precision = 3 if value >= 0.001 else 9
    return f"¥{value:.{precision}f}".rstrip("0").rstrip(".")


def fmt_seconds_tick(value: float) -> str:
    """Compact axis label for latency: 45s, 3m, 1.2h."""
    if value <= 0:
        return "0"
    if value < 60:
        return f"{value:.0f}s"
    if value < 3600:
        return f"{value / 60:.1f}m".replace(".0m", "m")
    return f"{value / 3600:.1f}h".replace(".0h", "h")


def user_labels(row: dict[str, Any], emails: dict[str, str], names: dict[str, str]) -> tuple[str, str, bool]:
    """Display the person's name; fall back to email, then the user ID.

    The MySQL code is deliberately not shown: names are what operators use.
    """
    user_id = str(row.get("user_id") or "")
    email = emails.get(user_id) or str(row.get("email") or "")
    name = names.get(user_id, "")
    return name or email or user_id or "—", email if name and email else "", is_watched(email, name)


async def _tool_counts(run_ids: list[str]) -> dict[str, list[tuple[str, int]]]:
    ids = ",".join(run_ids)
    rows = await fetch(
        """
        SELECT run_id, (content::jsonb) ->> 'name' AS tool, count(*) AS n
        FROM run_events
        WHERE run_id = ANY(string_to_array(:ids, ','))
          AND event_type = 'llm.tool.result'
          AND pg_input_is_valid(content, 'jsonb')
        GROUP BY 1, 2
        ORDER BY 1, n DESC
        """,
        ids=ids,
    )
    result: dict[str, list[tuple[str, int]]] = {}
    for row in rows:
        tool = str(row["tool"] or "").strip()
        if tool:
            result.setdefault(str(row["run_id"]), []).append((tool, int(row["n"])))
    return result


async def _error_types(run_ids: list[str]) -> dict[str, str]:
    ids = ",".join(run_ids)
    rows = await fetch(
        """
        SELECT DISTINCT ON (run_id) run_id, event_metadata::jsonb ->> 'error_type' AS error_type
        FROM run_events
        WHERE run_id = ANY(string_to_array(:ids, ','))
          AND event_type IN ('run.error', 'llm.error')
        ORDER BY run_id, seq
        """,
        ids=ids,
    )
    return {str(row["run_id"]): str(row["error_type"]) for row in rows if row["error_type"]}


def extract_skill_usages(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["event_type"] != "llm.ai.response":
            continue
        try:
            payload = json.loads(event["content"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        usages = (payload.get("additional_kwargs") or {}).get("skill_usages") or []
        if not isinstance(usages, list):
            continue
        for usage in usages:
            if isinstance(usage, dict) and usage.get("name"):
                seen.setdefault(str(usage["name"]), usage)
    return list(seen.values())


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz() -> PlainTextResponse:
    if not DATABASE_URL:
        return PlainTextResponse("missing OPS_DATABASE_URL", status_code=503)
    try:
        await fetch("SELECT 1 AS ok")
    except Exception as exc:  # noqa: BLE001 - surfaced as a health failure
        return PlainTextResponse(f"unhealthy: {type(exc).__name__}", status_code=503)
    return PlainTextResponse("ok")


@app.get("/api/companies")
async def api_companies(q: str = "", limit: int = Query(50, ge=1, le=100)) -> JSONResponse:
    """Search the company catalog for the run-list multi-select."""
    catalog = await cached(("company_catalog",), 300, company_catalog)
    needle = q.strip().lower()
    items = [(name, count) for name, count in catalog if needle in name.lower()] if needle else catalog
    return JSONResponse(
        {
            "items": [{"name": name, "count": count} for name, count in items[:limit]],
            "total": len(items),
        },
        headers={"Cache-Control": "private, max-age=60"},
    )


@app.get("/api/threads/{thread_id}/events/{seq}")
async def api_thread_event_detail(thread_id: str, seq: int) -> JSONResponse:
    """Return full (untruncated) structured and raw content for one run event."""
    if not THREAD_ID_RE.match(thread_id) or seq < 0:
        return JSONResponse({"error": "invalid thread_id or seq"}, status_code=400)
    rows = await fetch(
        """
        SELECT seq, run_id, event_type, category, content, event_metadata, created_at
        FROM run_events
        WHERE thread_id = :tid AND seq = :seq
        LIMIT 1
        """,
        tid=thread_id,
        seq=seq,
    )
    if not rows:
        return JSONResponse({"error": "not found"}, status_code=404)
    return JSONResponse(
        build_event_detail_payload(rows[0]),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/runs", response_class=HTMLResponse)
async def index(
    request: Request,
    user: str = "",
    who: str = "",
    days: int = Query(7),
    status: str = "",
    origin: str = "",
    company: list[str] = Query(default=[]),
    q: str = "",
    details: int = 0,
    org: int = 0,
    page: int = Query(1),
    day: date | None = None,
) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        codes, emails, names, companies_by_id = await user_code_map()
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            who_ids = narrow_ids(who_ids, set(org_ids))
        if company:
            selected = set(company)
            who_ids = narrow_ids(who_ids, {uid for uid, name in companies_by_id.items() if name in selected})
        where_sql, params = build_runs_filter(days=days, user=user, who_ids=who_ids, status=status, origin=origin, q=q)
        if day is not None:
            where_sql += " AND timezone(:run_tz, r.created_at)::date = :run_day"
            params.update(run_tz=TZ.key, run_day=day)
        stats = (
            await fetch(
                f"""
                SELECT count(*) AS runs,
                       count(*) FILTER (WHERE r.status IN ('error', 'timeout', 'interrupted')) AS failed,
                       coalesce(sum(r.total_tokens), 0) AS tokens,
                       count(DISTINCT r.user_id) AS users,
                       count(DISTINCT r.thread_id) AS threads
                FROM runs r
                WHERE {where_sql}
                """,
                **params,
            )
        )[0]
        total_runs = int(stats["runs"] or 0)
        page, pages, offset = page_bounds(total_runs, page, PAGE_LIMIT)
        params["limit"] = PAGE_LIMIT
        params["offset"] = offset
        rows = await fetch(
            f"""
            SELECT r.run_id, r.thread_id, r.user_id, r.status, r.model_name,
                   r.total_tokens, r.total_input_tokens, r.total_output_tokens,
                   r.token_usage_by_model, r.llm_call_count, r.assistant_id,
                   r.created_at, r.updated_at, r.first_human_message,
                   r.last_ai_message, r.error, r.origin_kind,
                   r.metadata_json ->> 'deerflow_trace_id' AS trace_id,
                   t.display_name, u.email
            FROM runs r
            LEFT JOIN threads_meta t ON t.thread_id = r.thread_id
            LEFT JOIN users u ON u.id = r.user_id
            WHERE {where_sql}
            ORDER BY r.created_at DESC
            LIMIT :limit OFFSET :offset
            """,
            **params,
        )
        run_ids = [str(row["run_id"]) for row in rows]
        tools_by_run: dict[str, list[tuple[str, int]]] = {}
        errors_by_run: dict[str, str] = {}
        tools_failed = False
        if run_ids:
            if details:
                try:
                    tools_by_run = await cached(("tools", tuple(run_ids)), 60, lambda: _tool_counts(run_ids))
                except Exception:  # noqa: BLE001 - keep the list usable
                    tools_failed = True
            try:
                errors_by_run = await cached(("errors", tuple(run_ids)), 60, lambda: _error_types(run_ids))
            except Exception:  # noqa: BLE001 - optional enrichment
                errors_by_run = {}
    except Exception as exc:  # noqa: BLE001 - rendered in the page
        return page_shell(request, "运营台", error_box(exc), "runs", org)

    cards = cards_row(
        [
            kpi(f"runs（近 {days} 天）", int(stats["runs"] or 0)),
            kpi("失败 / 中断", int(stats["failed"] or 0)),
            kpi("tokens", fmt_tokens(stats["tokens"])),
            kpi("用户", int(stats["users"] or 0)),
            kpi("会话", int(stats["threads"] or 0)),
        ]
    )

    body_rows = []
    for row in rows:
        run_id = str(row["run_id"])
        question = clip(row["first_human_message"], 140) or "(无问题文本)"
        answer = clip(row["last_ai_message"], 90)
        error = clip(row["error"], 120)
        label, secondary, watched = user_labels(row, emails, names)
        company_name = companies_by_id.get(str(row["user_id"]), "")
        tools = " ".join(f"{tool}×{count}" for tool, count in tools_by_run.get(run_id, [])[:4])
        if not details:
            tools_cell = '<span class="muted">未加载</span>'
        elif tools:
            tools_cell = esc(clip(tools, 36))
        else:
            tools_cell = '<span class="muted">加载失败</span>' if tools_failed else "—"
        error_type = errors_by_run.get(run_id, "")
        cost = estimate_run_cost(row, TZ)
        cost_cell = f'<span title="{esc(cost.detail)}">{esc(fmt_cost(cost))}</span>'
        trace_id = str(row["trace_id"] or "")
        assistant = str(row["assistant_id"] or "")
        assistant_note = f'<div class="muted">{esc(assistant)}</div>' if assistant and assistant != "lead_agent" else ""
        run_cell = f'<a href="/runs/{esc(run_id)}{"?org=1" if org else ""}" title="{esc(run_id)}">{esc(run_id[:8])}…</a>'
        trace_cell = f'<code class="trace" data-copy="{esc(trace_id)}" title="{esc(trace_id)}">{esc(trace_id[:8])}…</code>' if trace_id else '<span class="muted">—</span>'
        body_rows.append(
            f"""<tr>
  <td class="nowrap">{fmt_dt(row["created_at"])}<div class="muted">{esc(origin_label(row["origin_kind"]))}</div></td>
  <td{watch_cell(watched)}><span title="{esc(secondary or label)}">{watch_span(label, watched)}</span>
      {f'<div class="muted">{esc(secondary)}</div>' if secondary else ""}</td>
  <td class="nowrap" title="{esc(company_name)}">{esc(clip(company_name, 20) or "—")}</td>
  <td><a href="/threads/{esc(row["thread_id"])}{"?org=1" if org else ""}">{esc(clip(row["display_name"], 40) or "(未命名会话)")}</a>
      <div class="q">{esc(question)}</div>
      {f'<div class="answer">答：{esc(answer)}</div>' if answer else ""}
      {f'<div class="answer">错误：{esc(error)}</div>' if error else ""}
  </td>
  <td class="nowrap">{status_badge(row["status"])}
      {f'<div class="muted">{esc(error_type)}</div>' if error_type else ""}</td>
  <td class="nowrap"><div class="muted">run</div>{run_cell}<div class="muted">trace</div>{trace_cell}</td>
  <td class="nowrap">{fmt_duration(row["created_at"], row["updated_at"])}</td>
  <td class="nowrap" title="in {fmt_tokens(row["total_input_tokens"])} / out {fmt_tokens(row["total_output_tokens"])}">{fmt_tokens(row["total_tokens"])}</td>
  <td class="nowrap">{cost_cell}</td>
  <td>{tools_cell or "—"}</td>
  <td class="nowrap">{esc(row["model_name"] or "—")}{assistant_note}</td>
</tr>"""
        )
    if not body_rows:
        body_rows.append('<tr><td colspan="11" class="muted">没有匹配的运行记录。可以扩大时间范围，或重置筛选。</td></tr>')

    base_params: dict[str, Any] = {"days": days}
    for key, value in (("user", user), ("who", who), ("status", status), ("origin", origin), ("q", q)):
        if value:
            base_params[key] = value
    if company:
        base_params["company"] = company
    if org:
        base_params["org"] = "1"
    if day is not None:
        base_params["day"] = day.isoformat()
    detail_href = "/runs?" + urlencode(query_pairs({**base_params, "details": 1}))
    hide_href = "/runs?" + urlencode(query_pairs({**base_params, "details": 0}))
    preset_params = {key: value for key, value in base_params.items() if key != "days"}
    preset_params["details"] = details
    clear_day_params = {key: value for key, value in base_params.items() if key != "day"}
    clear_day_href = "/runs?" + urlencode(query_pairs({**clear_day_params, "details": details}))
    day_filter = (
        f'<input type="hidden" name="day" value="{day.isoformat()}">'
        f'<span class="list-filter-date">仅看 {day.isoformat()} <a href="{esc(clear_day_href)}">清除日期</a></span>'
        if day is not None
        else ""
    )

    who_notice = ""
    if org and not org_ids:
        who_notice = f'<div class="err">st_mgr_user 中「{esc(ORG_COMPANY)}」有 {org_total} 人，但当前数据库没有匹配的登录账号。</div>'
    elif company and not who_ids:
        who_notice = '<div class="err">所选公司没有匹配的登录账号。</div>'
    elif who.strip() and not who_ids:
        who_notice = f'<div class="err">没有匹配「{esc(who)}」的用户（按名字 / 编码 / 邮箱匹配）</div>'

    catalog = await cached(("company_catalog",), 300, company_catalog)
    if catalog:
        company_counts = dict(catalog)
    else:
        company_counts = {}
        for name in companies_by_id.values():
            if name:
                company_counts[name] = company_counts.get(name, 0) + 1
    if org:
        org_companies = {companies_by_id.get(uid, "") for uid in org_ids}
        company_counts = {name: count for name, count in company_counts.items() if name in org_companies}
    selected_companies = list(dict.fromkeys(company))
    selected_set = set(selected_companies)
    if not selected_companies:
        company_summary = "全部公司"
    elif len(selected_companies) == 1:
        company_summary = clip(selected_companies[0], 16)
    else:
        company_summary = f"已选 {len(selected_companies)} 家公司"
    sorted_companies = sorted(company_counts.items(), key=lambda item: (-item[1], item[0]))
    top_companies = [(name, count) for name, count in sorted_companies if name not in selected_set][:15]
    initial_companies = [(name, company_counts.get(name, 0)) for name in selected_companies] + top_companies

    def company_option(name: str, count: int) -> str:
        checked = " checked" if name in selected_set else ""
        return f'<label class="multi-option"><input type="checkbox" data-company="{esc(name)}" data-count="{count}"{checked}><span class="multi-name">{esc(name)}</span><span class="muted">{count}</span></label>'

    company_options = "".join(company_option(name, count) for name, count in initial_companies) or ('<div class="muted" style="padding:8px">没有可选公司</div>')
    company_initial_json = json.dumps(
        [{"name": name, "count": count, "selected": name in selected_set} for name, count in initial_companies],
        ensure_ascii=False,
    ).replace("<", "\\u003c")
    company_hidden = "".join(f'<input type="hidden" name="company" value="{esc(name)}">' for name in selected_companies)
    clear_pairs = [(key, value) for key, value in request.query_params.multi_items() if key != "company"]
    clear_company_href = request.url.path + (f"?{urlencode(clear_pairs)}" if clear_pairs else "")

    tool_header = f'<a href="{esc(hide_href)}">隐藏详情</a>' if details else f'<a href="{esc(detail_href)}">加载详情</a>'

    def pager_href(number: int) -> str:
        return "/runs?" + urlencode(query_pairs({**base_params, "details": details, "page": number}))

    pager_parts = [f"<span>共 {total_runs} 条 · 第 {page}/{pages} 页</span>"]
    if page > 1:
        pager_parts.append(f'<a href="{pager_href(1)}">« 第一页</a>')
        pager_parts.append(f'<a href="{pager_href(page - 1)}">‹ 上一页</a>')
    if page < pages:
        pager_parts.append(f'<a href="{pager_href(page + 1)}">下一页 ›</a>')
        pager_parts.append(f'<a href="{pager_href(pages)}">最后一页 »</a>')
    pager = f'<div class="pager">{"".join(pager_parts)}</div>'

    body = f"""
<div class="top">
  <div><h1>运行记录</h1><div class="muted">只读 · 页面生成 {datetime.now(TZ).strftime("%Y-%m-%d %H:%M")}</div></div>
</div>
{cards}
{who_notice}
<form class="filters list-filters" method="get" aria-label="筛选运行记录">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <input type="hidden" name="user" value="{esc(user)}">
  <div class="list-filter-period" role="group" aria-label="时间范围与筛选操作">
    {day_presets(days, preset_params, None)}
    <label class="list-filter-days">自定义天数<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}"></label>
    {day_filter}
    <div class="list-filter-actions">
      <a href="/runs{'?org=1' if org else ''}">重置筛选</a>
      <button type="submit">应用筛选</button>
    </div>
  </div>
  <div class="list-filter-fields">
  <label>姓名 / 编码 / 邮箱<input name="who" value="{esc(who)}" placeholder="如 张三 / sh02311"></label>
  <div class="filter-field"><span>公司</span>
    <details class="multi">
      <summary data-company-summary>{esc(company_summary)}</summary>
      <div class="multi-menu">
        <div class="multi-head"><span class="muted">可多选 · 不选为全部</span><a href="{esc(clear_company_href)}">清除公司筛选</a></div>
        <input class="multi-search" type="search" placeholder="搜索 {len(company_counts)} 家公司" data-company-search autocomplete="off">
        <div class="multi-status" data-company-total="{len(company_counts)}" data-company-status>Top 15 · 输入关键词搜索全部 {len(company_counts)} 家</div>
        <div data-company-options>{company_options}</div>
        <div hidden data-company-values>{company_hidden}</div>
        <script type="application/json" id="company-initial">{company_initial_json}</script>
      </div>
    </details>
  </div>
  <label>状态
    <select name="status">
      <option value="" {"selected" if not status else ""}>全部</option>
      <option value="success" {"selected" if status == "success" else ""}>成功</option>
      <option value="failure" {"selected" if status == "failure" else ""}>失败 / 超时</option>
      <option value="failed" {"selected" if status == "failed" else ""}>失败 / 中断</option>
      <option value="running" {"selected" if status == "running" else ""}>运行中</option>
      <option value="error" {"selected" if status == "error" else ""}>仅错误</option>
      <option value="timeout" {"selected" if status == "timeout" else ""}>仅超时</option>
      <option value="interrupted" {"selected" if status == "interrupted" else ""}>仅中断</option>
    </select>
  </label>
  <label>来源<select name="origin">{origin_options(origin)}</select></label>
  <label>关键词<input name="q" value="{esc(q)}" placeholder="搜索问题 / 回答"></label>
  <label>工具详情
    <select name="details">
      <option value="1" {"selected" if details else ""}>显示（较慢）</option>
      <option value="0" {"selected" if not details else ""}>隐藏（默认）</option>
    </select>
  </label>
  </div>
</form>
<div style="overflow-x:auto">
<table>
<thead><tr><th>时间</th><th>用户</th><th title="st_mgr_user.company">公司</th><th>会话 / 问题</th><th>状态</th>
<th>run / trace</th><th>耗时</th><th>tokens</th><th>成本</th><th>工具 {tool_header}</th><th>模型</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody>
</table>
</div>
{pager}
<div class="muted" style="margin-top:8px">每页 {PAGE_LIMIT} 条；筛选条件会保留在分页链接里。点击 run 看这一轮的完整事件，点击 trace 可复制。工具详情默认隐藏（约有 60 秒缓存），需要时切到“显示”。</div>
"""
    return page_shell(request, "运营台", body, "runs", org, scope_note(org_ids, org_total))


@app.get("/users", response_class=HTMLResponse)
async def users(request: Request, days: int = Query(7), who: str = "", org: int = 0, user: str = "", origin: str = "", active: int = 0) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        codes, emails, names, _ = await user_code_map()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            org_ids, org_total = await org_member_ids()
            who_ids = narrow_ids(who_ids, set(org_ids))
        where_sql, params = build_runs_filter(days=days, origin=origin)
        rows = await fetch(
            f"""
            SELECT u.id, u.email, u.system_role, u.disabled, u.created_at,
                   count(r.run_id) AS runs,
                   coalesce(sum(r.total_tokens), 0) AS tokens,
                   count(*) FILTER (WHERE r.status IN ('error', 'timeout', 'interrupted')) AS failed,
                   max(r.created_at) AS last_run
            FROM users u
            LEFT JOIN runs r ON r.user_id = u.id AND {where_sql}
            WHERE (:user = '' OR u.id = :user)
              AND (CAST(:who_ids AS text) IS NULL OR u.id = ANY(string_to_array(:who_ids, ',')))
            GROUP BY u.id, u.email, u.system_role, u.disabled, u.created_at
            HAVING (NOT :active OR count(r.run_id) > 0)
            ORDER BY runs DESC, last_run DESC NULLS LAST
            LIMIT 500
            """,
            **params, user=user, who_ids=who_ids, active=bool(active),
        )
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "用户", error_box(exc), "users", org)

    drilldown = urlencode(query_pairs(with_org({"days": days, "origin": origin}, org)))
    body_rows = []
    for row in rows:
        user_id = str(row["id"])
        email = str(row["email"] or "")
        name = names.get(user_id, "")
        label = name or email or user_id
        watched = is_watched(email, name)
        detail = email if name and email else ""
        secondary = f'<div class="muted">{esc(detail)}</div>' if detail else ""
        body_rows.append(
            f"""<tr>
  <td{watch_cell(watched, "")}><a href="/runs?user={esc(user_id)}&amp;{esc(drilldown)}">{watch_span(label, watched)}</a>{secondary}</td>
  <td class="nowrap">{esc(row["system_role"])}</td>
  <td class="nowrap">{"已禁用" if row["disabled"] else "正常"}</td>
  <td class="nowrap">{int(row["runs"] or 0)}</td>
  <td class="nowrap">{fmt_tokens(row["tokens"])}</td>
  <td class="nowrap"><a href="/runs?user={esc(user_id)}&amp;status=failed&amp;{esc(drilldown)}">{int(row["failed"] or 0)}</a></td>
  <td class="nowrap" title="{fmt_dt(row["last_run"])}">{fmt_relative(row["last_run"])}</td>
</tr>"""
        )
    if not body_rows:
        body_rows.append(f'<tr><td colspan="7" class="muted">{"没有匹配的用户；试试姓名、邮箱或编码。" if who.strip() else "没有用户。"}</td></tr>')

    body = f"""
<div class="top"><h1>用户</h1><div class="muted">近 {days} 天 · 按活跃度排序</div></div>
<form class="filters list-filters" method="get" aria-label="筛选用户">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <input type="hidden" name="user" value="{esc(user)}">
  <div class="list-filter-period" role="group" aria-label="时间范围与筛选操作">
    {day_presets(days, with_org({"who": who, "user": user, "origin": origin, "active": active or ""}, org), None)}
    <label class="list-filter-days">自定义天数<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}"></label>
    <div class="list-filter-actions">
      <a href="/users{'?org=1' if org else ''}">重置筛选</a>
      <button type="submit">应用筛选</button>
    </div>
  </div>
  <div class="list-filter-fields user-filter-fields">
    <label>姓名 / 编码 / 邮箱<input name="who" value="{esc(who)}" placeholder="如 张三 / sh02311"></label>
    <label>来源<select name="origin">{origin_options(origin)}</select></label>
    <label class="list-filter-toggle"><input name="active" type="checkbox" value="1" {"checked" if active else ""}>仅活跃用户</label>
  </div>
</form>
<div class="table-scroll"><table>
<thead><tr><th style="width:240px">用户</th><th>角色</th><th>状态</th><th>runs</th><th>tokens</th><th>失败</th><th>最近活跃</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody>
</table></div>
"""
    return page_shell(request, "用户", body, "users", org, scope_note(org_ids, org_total))


def abnormal_tabs(days: int, who: str, user: str, origin: str, org: int, active: str) -> str:
    base: dict[str, Any] = {"days": days}
    for key, value in (("who", who), ("user", user), ("origin", origin)):
        if value:
            base[key] = value
    if org:
        base["org"] = "1"
    links = []
    for view, label in (("failures", "失败 / 错误"), ("performance", "性能异常 / 卡死")):
        attrs = ' class="active"' if view == active else ""
        links.append(f'<a href="/abnormal?{urlencode(query_pairs({**base, "view": view}))}"{attrs}>{label}</a>')
    return f'<div class="subtabs">{"".join(links)}</div>'


def redirect_with(request: Request, path: str, **extra: str) -> RedirectResponse:
    pairs = [(key, value) for key, value in request.query_params.multi_items() if key not in extra]
    pairs.extend((key, str(value)) for key, value in extra.items() if value)
    return RedirectResponse(f"{path}?{urlencode(pairs)}" if pairs else path, status_code=307)


@app.get("/abnormal", response_class=HTMLResponse)
async def abnormal(
    request: Request,
    days: int = Query(7),
    who: str = "",
    user: str = "",
    origin: str = "",
    org: int = 0,
    view: str = "failures",
) -> HTMLResponse:
    if view == "performance":
        return await outliers_view(request, days=days, who=who, user=user, origin=origin, org=org)
    return await errors_view(request, days=days, who=who, user=user, origin=origin, org=org)


@app.get("/errors")
async def errors_redirect(request: Request) -> RedirectResponse:
    return redirect_with(request, "/abnormal", view="failures")


@app.get("/outliers")
async def outliers_redirect(request: Request) -> RedirectResponse:
    return redirect_with(request, "/abnormal", view="performance")


async def errors_view(
    request: Request,
    days: int = Query(7),
    who: str = "",
    user: str = "",
    origin: str = "",
    org: int = 0,
) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        codes, emails, names, _ = await user_code_map()
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            allowed = set(org_ids)
            who_ids = ",".join(uid for uid in (who_ids or "").split(",") if uid in allowed) if who_ids is not None else ",".join(org_ids)
        where_sql, params = build_runs_filter(days=days, user=user, who_ids=who_ids, origin=origin)
        groups = await cached(("err_groups", days, user, who_ids, origin), 60, lambda: fetch(ERROR_GROUPS.replace("__WHERE__", where_sql), **params))
        recent = await cached(("err_recent", days, user, who_ids, origin), 60, lambda: fetch(ERROR_RECENT.replace("__WHERE__", where_sql), **params))
        daily = await cached(("err_daily", days, user, who_ids, origin), 60, lambda: fetch(ERROR_DAILY.replace("__WHERE__", where_sql), **params))
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "异常", error_box(exc), "abnormal", org)

    total_bad = sum(int(row["bad"] or 0) for row in daily)
    total_runs = sum(int(row["total"] or 0) for row in daily)
    cards = cards_row(
        [
            kpi("失败 / 中断", total_bad),
            kpi("失败率", fmt_pct(total_bad, total_runs)),
            kpi("错误类型", len(groups)),
            kpi("runs", total_runs),
        ]
    )

    group_rows = []
    for row in groups:
        group_rows.append(
            f"""<tr>
  <td>{esc(clip(row["error_type"], 80))}</td>
  <td class="nowrap">{int(row["runs"] or 0)}</td>
  <td class="nowrap">{int(row["users"] or 0)}</td>
  <td class="nowrap">{fmt_dt(row["last_seen"])}</td>
  <td class="nowrap">{f'<a href="/runs/{esc(row["sample_run"])}{"?org=1" if org else ""}">示例</a>' if row["sample_run"] else "—"}</td>
</tr>"""
        )
    if not group_rows:
        group_rows.append(f'<tr><td colspan="5" class="muted">近 {days} 天没有失败</td></tr>')

    daily_rows = []
    for row in daily:
        bad = int(row["bad"] or 0)
        total = int(row["total"] or 0)
        daily_rows.append(
            f"""<tr>
  <td class="nowrap">{fmt_day(row["day"])}</td>
  <td class="nowrap">{total}</td>
  <td class="nowrap">{stacked_bar(total - bad, bad)}
      <span class="muted">{bad} 失败</span></td>
  <td class="nowrap">{fmt_pct(bad, total)}</td>
</tr>"""
        )

    recent_rows = []
    for row in recent:
        label, _, watched = user_labels(row, emails, names)
        cost = estimate_run_cost(row, TZ)
        recent_rows.append(
            f"""<tr>
  <td class="nowrap">{fmt_dt(row["created_at"])}</td>
  <td{watch_cell(watched)}>{watch_span(label, watched)}</td>
  <td><a href="/runs/{esc(row["run_id"])}{"?org=1" if org else ""}">{esc(clip(row["first_human_message"], 100) or "(无问题文本)")}</a>
      <div class="answer">{esc(clip(row["error"], 140))}</div></td>
  <td class="nowrap">{esc(clip(row["error_type"], 40) or "—")}</td>
  <td class="nowrap">{status_badge(row["status"])}</td>
  <td class="nowrap">{esc(row["model_name"] or "—")}</td>
  <td class="nowrap">{fmt_cost(cost)}</td>
</tr>"""
        )
    if not recent_rows:
        recent_rows.append(f'<tr><td colspan="7" class="muted">近 {days} 天没有失败。</td></tr>')

    body = f"""
<div class="top"><h1>异常</h1><div class="muted">近 {days} 天 · 失败与中断</div></div>
{abnormal_tabs(days, who, user, origin, org, "failures")}
{cards}
<form class="filters" method="get">
  <input type="hidden" name="view" value="failures">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <input type="hidden" name="user" value="{esc(user)}">
  <label>天数{day_presets(days, with_org({"user": user, "who": who, "origin": origin}, org), "/abnormal?view=failures")}<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" style="width:80px"></label>
  <label>名字 / 编码 / 邮箱<input name="who" value="{esc(who)}" style="width:200px"></label>
  <label>来源<select name="origin">{origin_options(origin)}</select></label>
  <button type="submit">筛选</button>
</form>
<div class="grid">
  <div>
    <h2>按错误类型</h2>
    <table><thead><tr><th>错误</th><th>runs</th><th>用户</th><th>最近</th><th>示例</th></tr></thead>
    <tbody>{"".join(group_rows)}</tbody></table>
  </div>
  <div>
    <h2>按天失败</h2>
    <table><thead><tr><th>日期</th><th>runs</th><th>成功 / 失败</th><th>失败率</th></tr></thead>
    <tbody>{"".join(daily_rows) or '<tr><td colspan="4" class="muted">窗口内没有 run。</td></tr>'}</tbody></table>
  </div>
</div>
<h2>最近失败</h2>
<div style="overflow-x:auto"><table>
<thead><tr><th>时间</th><th>用户</th><th>问题 / 错误</th><th>类型</th><th>状态</th><th>模型</th><th>成本</th></tr></thead>
<tbody>{"".join(recent_rows)}</tbody></table></div>
"""
    return page_shell(request, "异常", body, "abnormal", org, scope_note(org_ids, org_total))


async def outliers_view(request: Request, days: int = Query(7), who: str = "", user: str = "", org: int = 0, origin: str = "") -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        codes, emails, names, _ = await user_code_map()
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            allowed = set(org_ids)
            who_ids = ",".join(uid for uid in (who_ids or "").split(",") if uid in allowed) if who_ids is not None else ",".join(org_ids)
        where_sql, params = build_runs_filter(days=days, user=user, who_ids=who_ids, origin=origin)
        stats = (await cached(("out_stats", days, user, who_ids, origin), 60, lambda: fetch(OUTLIER_STATS.replace("__WHERE__", where_sql), **params)))[0]
        by_tokens = await cached(("out_tokens", days, user, who_ids, origin), 60, lambda: fetch(OUTLIER_TOKENS.replace("__WHERE__", where_sql), **params))
        by_seconds = await cached(("out_seconds", days, user, who_ids, origin), 60, lambda: fetch(OUTLIER_SECONDS.replace("__WHERE__", where_sql), **params))
        by_calls = await cached(("out_calls", days, user, who_ids, origin), 60, lambda: fetch(OUTLIER_CALLS.replace("__WHERE__", where_sql), **params))
        percentiles = await cached(("out_pct", days, user, who_ids, origin), 60, lambda: fetch(TREND_PERCENTILES.replace("__WHERE__", where_sql), **params, tz=TZ.key))
        duration_buckets = await cached(("out_durations", days, user, who_ids, origin), 60, lambda: fetch(TREND_DURATIONS.replace("__WHERE__", where_sql), **params))
        stale = await cached(("out_stale", days, user, who_ids, origin), 60, lambda: fetch(STALE_RUNS.replace("__WHERE__", where_sql), **params))
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "异常", error_box(exc), "abnormal", org)

    cards = cards_row(
        [
            kpi("最大 tokens", fmt_tokens(stats["max_tokens"])),
            kpi("最长耗时", fmt_seconds(stats["max_seconds"])),
            kpi("最多调用", int(stats["max_calls"] or 0)),
            kpi("疑似卡死", int(stats["stale"] or 0)),
        ]
    )

    def table(rows: list[dict[str, Any]]) -> str:
        body_rows = []
        for row in rows:
            label, _, watched = user_labels(row, emails, names)
            cost = estimate_run_cost(row, TZ)
            body_rows.append(
                f"""<tr>
  <td class="nowrap">{fmt_dt(row["created_at"])}</td>
  <td{watch_cell(watched)}>{watch_span(label, watched)}</td>
  <td><a href="/runs/{esc(row["run_id"])}{"?org=1" if org else ""}">{esc(clip(row["first_human_message"], 90) or "(无问题文本)")}</a></td>
  <td class="nowrap">{status_badge(row["status"])}</td>
  <td class="nowrap">{fmt_tokens(row["total_tokens"])}</td>
  <td class="nowrap">{fmt_cost(cost)}</td>
  <td class="nowrap">{int(row["llm_call_count"] or 0)}</td>
  <td class="nowrap">{fmt_duration(row["created_at"], row["updated_at"])}</td>
</tr>"""
            )
        if not body_rows:
            body_rows.append('<tr><td colspan="8" class="muted">没有符合条件的数据；试试放宽天数。</td></tr>')
        return f"""<div style="overflow-x:auto"><table>
<thead><tr><th>时间</th><th>用户</th><th>问题</th><th>状态</th><th>tokens</th><th>成本</th><th>调用</th><th>耗时</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody></table></div>"""

    chronological = list(reversed(percentiles))
    percentiles_chart = line_chart(
        [fmt_day(row["day"]) for row in chronological],
        [(label, [float(row[key]) for row in chronological], color)
         for label, key, color in (("P50", "p50", "var(--blue)"), ("P95", "p95", "var(--warn)"))],
        y_fmt=fmt_seconds_tick, value_fmt=fmt_seconds_tick, aria_label="成功运行耗时",
    )
    bucket_labels = ("<10 秒", "10–30 秒", "30–60 秒", "1–3 分钟", "3–10 分钟", "≥10 分钟")
    durations = [0] * len(bucket_labels)
    for row in duration_buckets:
        durations[int(row["bucket"])] = int(row["runs"])
    duration_chart = bar_list([(label, count, "") for label, count in zip(bucket_labels, durations, strict=True)])
    sample_count = sum(durations)

    body = f"""
<div class="top"><h1>异常</h1><div class="muted">近 {days} 天 · 大 run、长 run、疑似卡死</div></div>
{abnormal_tabs(days, who, user, origin, org, "performance")}
{cards}
<form class="filters" method="get">
  <input type="hidden" name="view" value="performance">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <input type="hidden" name="user" value="{esc(user)}">
  <label>天数{day_presets(days, with_org({"user": user, "who": who, "origin": origin}, org), "/abnormal?view=performance")}<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" style="width:80px"></label>
  <label>名字 / 编码 / 邮箱<input name="who" value="{esc(who)}" style="width:200px"></label>
  <label>来源<select name="origin">{origin_options(origin)}</select></label>
  <button type="submit">筛选</button>
</form>
<div class="charts">
  <section class="chart-card"><h3>成功运行耗时</h3><p class="muted">样本 {sample_count} 次 · 蓝色 P50 / 橙色 P95</p><div class="chart-scroll">{percentiles_chart}</div></section>
  <section class="chart-card"><h3>耗时分布</h3><p class="muted">成功样本 {sample_count} 次</p>{duration_chart}</section>
</div>
<h2>按 tokens</h2>{table(by_tokens)}
<h2>按耗时</h2>{table(by_seconds)}
<h2>按模型调用次数</h2>{table(by_calls)}
<h2 id="stale-runs">长时间未更新 / 超长运行</h2>{table(stale)}
"""
    return page_shell(request, "异常", body, "abnormal", org, scope_note(org_ids, org_total))


@app.get("/", response_class=HTMLResponse)
async def trends(
    request: Request,
    days: int = Query(7),
    who: str = "",
    user: str = "",
    origin: str = "",
    org: int = 0,
) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    filters = with_org({"days": days, "who": who, "user": user, "origin": origin}, org)

    try:
        codes, emails, names, _ = await user_code_map()
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            who_ids = narrow_ids(who_ids, set(org_ids))
        where_sql, params = build_runs_filter(days=days, user=user, who_ids=who_ids, origin=origin)
        cache_scope = (days, user, who_ids, origin)
        summary = (await cached(("home_summary", *cache_scope), 60, lambda: fetch(HOME_SUMMARY.replace("__WHERE__", where_sql), **params)))[0]
        daily = await cached(("home_daily", *cache_scope), 60, lambda: fetch(TREND_DAILY.replace("__WHERE__", where_sql), **params, tz=TZ.key))
        failures = await cached(("home_failures", *cache_scope), 60, lambda: fetch(HOME_RECENT_FAILURES.replace("__WHERE__", where_sql), **params))
        cost_rows = await cached(
            ("home_cost", *cache_scope),
            60,
            lambda: fetch(
                f"""SELECT r.created_at, r.total_input_tokens, r.total_output_tokens, r.total_tokens,
                           r.token_usage_by_model, r.model_name
                    FROM runs r WHERE {where_sql}""",
                **params,
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "首页", error_box(exc), "trends", org)

    def href(path: str, **extra: Any) -> str:
        return f"{path}?{urlencode(query_pairs({**filters, **extra}))}"

    total = sum(row["runs"] for row in daily)
    failed = sum(row["bad"] for row in daily)
    finished = sum(row["finished"] for row in daily)
    interrupted = sum(row["interrupted"] for row in daily)
    costs_by_day: dict[date, CostEstimate] = {}
    models_by_day: dict[date, dict[str, int]] = {}
    for row in cost_rows:
        run_date = row["created_at"].astimezone(TZ).date()
        model_totals = models_by_day.setdefault(run_date, {})
        for family, tokens in token_family_totals(row).items():
            model_totals[family] = model_totals.get(family, 0) + tokens
        estimate = estimate_run_cost(row, TZ)
        previous = costs_by_day.get(run_date)
        if previous is not None:
            estimate = CostEstimate(previous.total + estimate.total, previous.complete and estimate.complete, False, "")
        costs_by_day[run_date] = estimate
    cost = CostEstimate(round(sum(e.total for e in costs_by_day.values()), 6), all(e.complete for e in costs_by_day.values()), False, "")
    cards = cards_row([
        kpi("活跃用户", summary["users"], "区间内去重", href("/users", active=1)),
        kpi("运行次数", total, f"中断 {interrupted} 次", href("/runs")),
        kpi("失败与超时", failed, f"已结束 {finished} 次" if finished else "暂无已结束运行", href("/runs", status="failure")),
        kpi("估算成本", fmt_cost(cost), "模型用量估算", href("/usage")),
    ])

    recent = []
    for row in failures:
        label, _, watched = user_labels(row, emails, names)
        detail_url = f"/runs/{quote(str(row['run_id']), safe='')}" + ("?org=1" if org else "")
        recent.append(f"""<tr>
  <td class="nowrap">{fmt_dt(row["created_at"])}</td>
  <td{watch_cell(watched)}>{watch_span(label, watched)}</td>
  <td><a href="{esc(detail_url)}">{esc(clip(row["title"], 60))}</a></td>
  <td>{status_badge(row["status"])} {esc(clip(row["error"], 120))}</td>
</tr>""")
    if not recent:
        recent.append('<tr><td colspan="4" class="muted">所选范围内没有失败或超时。</td></tr>')
    stale = int(summary["stale"] or 0)
    stale_url = href("/abnormal", view="performance") + "#stale-runs"
    attention = f'<p class="home-attention"><a href="{esc(stale_url)}">有 {stale} 次未结束的运行超过 30 分钟没有更新</a></p>' if stale else ""

    today = datetime.now(TZ).date()
    by_day = {row["day"]: row for row in daily}
    dates = [today - timedelta(days=offset) for offset in range(days, -1, -1)]
    counts = [by_day.get(day, {}) for day in dates]
    labels = [fmt_day(day) if day != today else "今日" for day in dates]
    day_links = [href("/runs", day=day.isoformat()) for day in dates]
    activity = [
        (row.get("ok", 0), row.get("bad", 0), row.get("interrupted", 0), row.get("runs", 0) - row.get("finished", 0))
        for row in counts
    ]
    run_chart = activity_chart(labels, activity, [row.get("users", 0) for row in counts], day_links)
    daily_costs = [costs_by_day.get(day, CostEstimate(0, True, False, "")) for day in dates]
    daily_models = [models_by_day.get(day, {}) for day in dates]
    spend_chart = consumption_chart(
        labels,
        daily_models,
        [estimate.total if estimate.complete or estimate.total else None for estimate in daily_costs],
        [fmt_cost(estimate) if estimate.complete or estimate.total else "未定价" for estimate in daily_costs],
        [not estimate.complete for estimate in daily_costs],
        cost_tick=fmt_cost_tick,
        token_tick=fmt_tokens,
    )
    activity_legend = "".join(f'<span><i style="background:{color}"></i>{label}</span>' for label, color in ACTIVITY_STATUSES)
    model_legend = "".join(
        f'<span><i style="background:{color}"></i>{label}</span>'
        for key, label, color in MODEL_FAMILIES
        if any(day.get(key) for day in daily_models)
    )
    daily_rows = [
        f'<tr><td><a href="{esc(link)}">{fmt_day(day)}</a></td><td>{row.get("runs", 0)}</td>'
        f'<td>{row.get("ok", 0)}</td><td>{row.get("bad", 0)}</td><td>{row.get("interrupted", 0)}</td>'
        f'<td>{row.get("runs", 0) - row.get("finished", 0)}</td><td>{row.get("users", 0)}</td>'
        f'<td>{fmt_tokens(sum(models.values()))}</td><td>{esc(fmt_cost(estimate))}</td></tr>'
        for day, row, link, estimate, models in reversed(list(zip(dates, counts, day_links, daily_costs, daily_models, strict=True)))
    ]
    filter_labels = [
        f"近 {days} 天" if days not in (7, 14, 30) else "",
        f"用户 {who.strip()}" if who.strip() else ("指定用户" if user else ""),
        f"来源 {origin_label(origin)}" if origin else "",
    ]
    selected = "".join(f'<span>{esc(label)}</span>' for label in filter_labels if label)
    active_text = f'<div class="home-filter-state"><b>当前筛选</b>{selected}</div>' if selected else ""
    preset_links = []
    for period in (7, 14, 30):
        current = ' aria-current="true"' if days == period else ""
        preset_links.append(f'<a href="{esc(href("/", days=period))}"{current}>近 {period} 天</a>')
    reset_href = "/?org=1" if org else "/"
    body = f"""
<div class="top home-title"><h1>CeCeMate 运营台</h1><span>{esc(ENV or "224")}</span></div>
<section class="home-toolbar" aria-label="首页筛选">
  <div class="home-period" role="group" aria-label="统计时间">{''.join(preset_links)}</div>
  <a class="home-reset" href="{reset_href}">重置</a>
  <details class="home-advanced">
    <summary>更多筛选</summary>
    <form class="filters home-filter-form" method="get">
      {'<input type="hidden" name="org" value="1">' if org else ""}
      <input type="hidden" name="user" value="{esc(user)}">
      <label>姓名 / 编码 / 邮箱<input name="who" value="{esc(who)}"></label>
      <label>来源<select name="origin">{origin_options(origin)}</select></label>
      <label>自定义天数<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" required></label>
      <button type="submit">应用筛选</button>
    </form>
  </details>
  {active_text}
</section>
<div class="home-metrics{' has-failures' if failed else ''}">{cards}</div>
<section class="home-panel" aria-labelledby="home-recent-issues">
  <div class="home-panel-heading">
    <h2 id="home-recent-issues">最近异常</h2>
    <div class="home-panel-links"><a href="{esc(href('/runs', status='failure'))}">查看全部失败与超时</a><a href="{esc(href('/abnormal'))}">前往异常排查</a></div>
  </div>
  {attention}
  <div class="table-scroll"><table>
  <thead><tr><th>开始时间</th><th>用户</th><th>会话</th><th>状态与原因</th></tr></thead>
  <tbody>{"".join(recent)}</tbody></table></div>
</section>
<section class="home-activity" aria-labelledby="home-daily-use">
<div class="home-panel-heading">
  <h2 id="home-daily-use">每日使用情况</h2>
  <p class="muted">近 {days} 天 · 首尾日期可能只含部分数据 · 今日截至当前</p>
</div>
<div class="charts home-charts">
  <section class="chart-card" aria-labelledby="home-run-chart">
    <div class="home-chart-heading"><h3 id="home-run-chart">运行与活跃</h3><span class="muted">点选日期查看运行记录</span></div>
    <div class="chart-legend">{activity_legend}<span><i class="home-line-key"></i>活跃用户</span></div>
    <div class="chart-scroll">{run_chart}</div>
  </section>
  <section class="chart-card" aria-labelledby="home-cost-chart">
    <div class="home-chart-heading"><h3 id="home-cost-chart">每日消耗</h3><span class="muted">按运行开始日期统计</span></div>
    <div class="chart-legend">{model_legend}<span><i class="home-line-key home-cost-key"></i>估算成本</span></div>
    <div class="chart-scroll">{spend_chart}</div>
    {'<p class="muted home-chart-note">空心点表示部分用量未定价，金额为已计价部分。无可计价金额的日期以断点表示。</p>' if not cost.complete else ""}
  </section>
</div>
<details class="home-details">
  <summary>查看每日明细</summary>
  <div class="table-scroll"><table>
  <thead><tr><th>日期</th><th>运行次数</th><th>成功</th><th>失败 / 超时</th><th>中断</th><th>未结束</th><th>活跃用户</th><th>Token</th><th>估算成本</th></tr></thead>
  <tbody>{"".join(daily_rows)}</tbody></table></div>
</details>
</section>
"""
    return page_shell(request, "首页", body, "trends", org, scope_note(org_ids, org_total))


@app.get("/trends")
async def trends_redirect(request: Request) -> RedirectResponse:
    return redirect_with(request, "/")


@app.get("/usage", response_class=HTMLResponse)
async def usage(request: Request, days: int = Query(30), org: int = 0, who: str = "", user: str = "", origin: str = "") -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        codes, emails, names, _ = await user_code_map()
        who_ids = resolve_user_ids(who, codes, emails, names) if who.strip() else None
        if org:
            org_ids, org_total = await org_member_ids()
            who_ids = narrow_ids(who_ids, set(org_ids))
        where_sql, params = build_runs_filter(days=days, user=user, who_ids=who_ids, origin=origin)
        rows = await cached(
            ("usage_rows", days, user, who_ids, origin),
            60,
            lambda: fetch(
                f"""
                SELECT r.run_id, r.thread_id, r.user_id, r.status, r.model_name,
                       r.total_tokens, r.total_input_tokens, r.total_output_tokens,
                       r.token_usage_by_model, r.created_at
                FROM runs r
                WHERE {where_sql}
                ORDER BY r.created_at DESC
                LIMIT 5000
                """,
                **params,
            ),
        )
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "用量", error_box(exc), "usage", org)

    today = datetime.now(TZ).date()
    day_keys = [today - timedelta(days=offset) for offset in range(days, -1, -1)]
    daily: dict[Any, dict[str, float]] = {day: {"tokens": 0, "input": 0, "output": 0, "cache": 0, "runs": 0, "cost": 0.0, "complete": True} for day in day_keys}
    models: dict[str, dict[str, Any]] = {}
    users: dict[str, dict[str, Any]] = {}
    total_tokens = total_input = total_output = total_cache = 0
    total_runs = 0
    total_cost = 0.0
    cost_complete = True

    for row in rows:
        created = row["created_at"]
        if not isinstance(created, datetime):
            continue
        day = created.astimezone(TZ).date()
        bucket = daily.get(day)
        if bucket is None:
            continue
        uid = str(row["user_id"] or "")
        tokens = int(row["total_tokens"] or 0)
        input_tokens = int(row["total_input_tokens"] or 0)
        output_tokens = int(row["total_output_tokens"] or 0)
        usage_map = row["token_usage_by_model"] or {}
        cache_tokens = 0
        if isinstance(usage_map, dict):
            for usage in usage_map.values():
                if isinstance(usage, dict):
                    cache_tokens += max(int(usage.get("cache_read_tokens") or 0), 0)
        cost = estimate_run_cost(row, TZ)
        total_cost += cost.total
        cost_complete = cost_complete and cost.complete

        bucket["tokens"] += tokens
        bucket["input"] += input_tokens
        bucket["output"] += output_tokens
        bucket["cache"] += cache_tokens
        bucket["runs"] += 1
        bucket["cost"] += cost.total
        bucket["complete"] = bool(bucket["complete"]) and cost.complete

        user = users.setdefault(uid, {"tokens": 0, "input": 0, "output": 0, "cache": 0, "runs": 0, "cost": 0.0, "complete": True})
        user["tokens"] += tokens
        user["input"] += input_tokens
        user["output"] += output_tokens
        user["cache"] += cache_tokens
        user["runs"] += 1
        user["cost"] += cost.total
        user["complete"] = user["complete"] and cost.complete

        if isinstance(usage_map, dict) and usage_map:
            for model, usage in usage_map.items():
                if not isinstance(usage, dict):
                    continue
                entry = models.setdefault(
                    str(model),
                    {"tokens": 0, "input": 0, "output": 0, "cache": 0, "runs": 0, "cost": 0.0, "complete": True},
                )
                usage_tokens = int(usage.get("total_tokens") or 0)
                usage_input = max(int(usage.get("input_tokens") or 0), 0)
                usage_output = max(int(usage.get("output_tokens") or 0), 0)
                if not usage_tokens:
                    usage_tokens = usage_input + usage_output
                usage_cache = min(max(int(usage.get("cache_read_tokens") or 0), 0), usage_input)
                model_cost, priced = estimate_usage_cost(str(model), usage, created, TZ)
                entry["tokens"] += usage_tokens
                entry["input"] += usage_input
                entry["output"] += usage_output
                entry["cache"] += usage_cache
                entry["runs"] += 1
                entry["cost"] += model_cost
                entry["complete"] = entry["complete"] and priced
        else:
            model = str(row["model_name"] or "unknown")
            entry = models.setdefault(
                model,
                {"tokens": 0, "input": 0, "output": 0, "cache": 0, "runs": 0, "cost": 0.0, "complete": True},
            )
            entry["tokens"] += tokens
            entry["input"] += input_tokens
            entry["output"] += output_tokens
            entry["runs"] += 1
            entry["cost"] += cost.total
            entry["complete"] = entry["complete"] and cost.complete

        total_tokens += tokens
        total_input += input_tokens
        total_output += output_tokens
        total_cache += cache_tokens
        total_runs += 1

    cost_summary = CostEstimate(total=round(total_cost, 6), complete=cost_complete, idle=False, detail="")
    cards = cards_row(
        [
            kpi("总 tokens", fmt_tokens(total_tokens)),
            kpi("输入（含缓存）", fmt_tokens(total_input)),
            kpi("输出", fmt_tokens(total_output)),
            kpi("缓存命中率", fmt_pct(total_cache, total_input)),
            kpi("runs", total_runs),
            kpi("估算成本", fmt_cost(cost_summary)),
            kpi("活跃用户", len(users)),
        ]
    )

    labels = [fmt_day(day) for day in day_keys]
    totals = [daily[day]["tokens"] for day in day_keys]
    inputs = [daily[day]["input"] for day in day_keys]
    outputs = [daily[day]["output"] for day in day_keys]
    caches = [daily[day]["cache"] for day in day_keys]
    costs = [daily[day]["cost"] for day in day_keys]
    token_chart = line_chart(
        labels,
        [("总 tokens", totals, "var(--blue)")],
        area=True,
        y_fmt=fmt_tokens,
        value_fmt=fmt_tokens,
        aria_label="每日 Token 总量",
    )
    io_chart = line_chart(
        labels,
        [
            ("输入", inputs, "var(--blue)"),
            ("输出", outputs, "var(--warn)"),
            ("缓存命中", caches, "var(--watch)"),
        ],
        y_fmt=fmt_tokens,
        value_fmt=fmt_tokens,
        aria_label="每日输入输出",
    )
    cost_chart = line_chart(
        labels,
        [("成本", costs, "var(--watch)")],
        y_fmt=fmt_cost_tick,
        value_fmt=lambda value: fmt_cost(CostEstimate(total=value, complete=cost_complete, idle=False, detail="")),
        area=True,
        aria_label="每日成本",
    )
    model_bars = bar_list(
        [(model, int(entry["tokens"]), f"{int(entry['runs'])} runs") for model, entry in sorted(models.items(), key=lambda item: -item[1]["tokens"])[:8]],
        color="var(--blue)",
        value_fmt=fmt_tokens,
        empty="窗口内没有模型用量",
    )

    model_rows = []
    max_model_tokens = max((int(entry["tokens"]) for entry in models.values()), default=0)
    for model, entry in sorted(models.items(), key=lambda item: -item[1]["tokens"]):
        model_cost = CostEstimate(total=round(float(entry["cost"]), 6), complete=bool(entry["complete"]), idle=False, detail="")
        model_rows.append(
            f"""<tr>
  <td>{esc(model)}</td>
  <td class="nowrap">{int(entry["runs"])}</td>
  <td class="nowrap">{fmt_tokens(entry["input"])}</td>
  <td class="nowrap">{fmt_tokens(entry["output"])}</td>
  <td class="nowrap">{fmt_tokens(entry["cache"])}</td>
  <td class="nowrap">{fmt_tokens(entry["tokens"])} <span class="muted">{fmt_pct(entry["tokens"], total_tokens)}</span>
      {hbar(entry["tokens"], max_model_tokens, "var(--blue)")}</td>
  <td class="nowrap">{fmt_cost(model_cost)}</td>
</tr>"""
        )
    if not model_rows:
        model_rows.append('<tr><td colspan="7" class="muted">窗口内没有模型用量。</td></tr>')

    user_rows = []
    for uid, entry in sorted(users.items(), key=lambda item: -item[1]["tokens"])[:20]:
        email = emails.get(uid, "")
        name = names.get(uid) or email or uid
        watched = is_watched(email, name)
        user_cost = CostEstimate(total=round(float(entry["cost"]), 6), complete=bool(entry["complete"]), idle=False, detail="")
        user_rows.append(
            f"""<tr>
  <td{watch_cell(watched)}><a href="/runs?user={esc(uid)}{"&org=1" if org else ""}">{watch_span(name, watched)}</a>{f'<div class="muted">{esc(email)}</div>' if email and email != name else ""}</td>
  <td class="nowrap">{int(entry["runs"])}</td>
  <td class="nowrap">{fmt_tokens(entry["tokens"])}</td>
  <td class="nowrap">{fmt_tokens(entry["input"])}</td>
  <td class="nowrap">{fmt_tokens(entry["output"])}</td>
  <td class="nowrap">{fmt_tokens(entry["cache"])}</td>
  <td class="nowrap">{fmt_cost(user_cost)}</td>
</tr>"""
        )
    if not user_rows:
        user_rows.append('<tr><td colspan="7" class="muted">窗口内没有用户用量。</td></tr>')

    daily_rows = []
    for day in reversed(day_keys):
        entry = daily[day]
        daily_rows.append(
            f"""<tr>
  <td class="nowrap">{fmt_day(day)}</td>
  <td class="nowrap">{int(entry["runs"])}</td>
  <td class="nowrap">{fmt_tokens(entry["input"])}</td>
  <td class="nowrap">{fmt_tokens(entry["output"])}</td>
  <td class="nowrap">{fmt_tokens(entry["cache"])}</td>
  <td class="nowrap">{fmt_tokens(entry["tokens"])}</td>
  <td class="nowrap">{fmt_cost(CostEstimate(total=round(float(entry["cost"]), 6), complete=bool(entry["complete"]), idle=False, detail=""))}</td>
</tr>"""
        )

    charts_html = f"""
<div class="charts">
  <div class="chart-card">
    <h3>每日 Token 总量</h3>
    <div class="chart-sub">全部模型合计</div>
    <div class="chart-scroll">{token_chart}</div>
    <div class="chart-legend"><span><i style="background:var(--blue)"></i>tokens</span></div>
  </div>
  <div class="chart-card">
    <h3>输入 / 输出 / 缓存</h3>
    <div class="chart-sub">缓存为命中部分，已包含在输入中</div>
    <div class="chart-scroll">{io_chart}</div>
    <div class="chart-legend"><span><i style="background:var(--blue)"></i>输入</span><span><i style="background:var(--warn)"></i>输出</span><span><i style="background:var(--watch)"></i>缓存命中</span></div>
  </div>
  <div class="chart-card">
    <h3>每日成本</h3>
    <div class="chart-sub">按 run 开始时间计价 · 合计 {esc(fmt_cost(cost_summary))}</div>
    <div class="chart-scroll">{cost_chart}</div>
    <div class="chart-legend"><span><i style="background:var(--watch)"></i>估算成本（≥ 含未定价模型）</span></div>
  </div>
  <div class="chart-card">
    <h3>模型用量</h3>
    <div class="chart-sub">按 tokens · Top {min(8, len(models))}</div>
    {model_bars}
  </div>
</div>
"""

    body = f"""
<div class="top"><h1>用量与成本</h1><div class="muted">近 {days} 天 · Token 与估算成本</div></div>
{cards}
<form class="filters" method="get">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <input type="hidden" name="user" value="{esc(user)}">
  <label>姓名 / 编码 / 邮箱<input name="who" value="{esc(who)}"></label>
  <label>来源<select name="origin">{origin_options(origin)}</select></label>
  <label>天数{day_presets(days, with_org({"who": who, "user": user, "origin": origin}, org), "/usage")}<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" style="width:80px"></label>
  <button type="submit">刷新</button>
</form>
{charts_html}
<h2>按模型</h2>
<div style="overflow-x:auto"><table>
<thead><tr><th>模型</th><th>runs</th><th>输入</th><th>输出</th><th>缓存</th><th>tokens</th><th>成本</th></tr></thead>
<tbody>{"".join(model_rows)}</tbody></table></div>
<h2>按用户（Top 20）</h2>
<div style="overflow-x:auto"><table>
<thead><tr><th>用户</th><th>runs</th><th>tokens</th><th>输入</th><th>输出</th><th>缓存</th><th>成本</th></tr></thead>
<tbody>{"".join(user_rows)}</tbody></table></div>
<h2>按天</h2>
<div style="overflow-x:auto"><table>
<thead><tr><th>日期</th><th>runs</th><th>输入</th><th>输出</th><th>缓存</th><th>tokens</th><th>成本</th></tr></thead>
<tbody>{"".join(daily_rows)}</tbody></table></div>
<div class="muted" style="margin-top:10px">统计来自 runs 的 token_usage_by_model；不含子 Agent 批处理记录。成本为估算，≥ 表示含未定价模型。</div>
"""
    return page_shell(request, "用量", body, "usage", org, scope_note(org_ids, org_total))


@app.get("/org")
async def org_redirect() -> RedirectResponse:
    return RedirectResponse("/?org=1", status_code=307)


@app.get("/skills", response_class=HTMLResponse)
async def skills(request: Request, days: int = Query(30), org: int = 0) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    try:
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = ",".join(org_ids) if org else None
        total, *usage = await cached(("skills", days, who_ids), 60, lambda: fetch(SKILLS, days=days, who_ids=who_ids))
        refs = await cached(("skill_refs", days, who_ids), 60, lambda: fetch(SKILL_REFS, days=days, who_ids=who_ids))
        acts = await cached(("skill_acts", days, who_ids), 60, lambda: fetch(SKILL_ACTIVATIONS, days=days, who_ids=who_ids))
        describes = (await cached(("skill_describes", days, who_ids), 60, lambda: fetch(SKILL_DESCRIBES, days=days, who_ids=who_ids)))[0]
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "技能", error_box(exc), "skills", org)

    ref_map = {str(row["skill"]): int(row["runs"] or 0) for row in refs}
    act_map = {str(row["skill"]): int(row["runs"] or 0) for row in acts}
    top_runs = max((int(row["runs"] or 0) for row in usage), default=0)
    total_loaded = int(total["runs"] or 0)
    cards = cards_row(
        [
            kpi("加载轮次", total_loaded),
            kpi("技能数", int(total["skills"] or 0)),
            kpi("Top 技能占比", fmt_pct(top_runs, total_loaded)),
            kpi("技能发现（describe）", int(describes["n"] or 0)),
        ]
    )

    body_rows = []
    for row in usage:
        skill = str(row["skill"])
        display = skill_display_name(skill)
        label = quote(skill, safe="")
        description = clip(row["description"], 120)
        raw = f'<div class="muted">{esc(skill)}</div>' if display != skill else ""
        body_rows.append(
            f"""<tr>
  <td><a href="/skills/{label}{"?org=1" if org else ""}" title="{esc(description)}">{esc(display)}</a>{raw}</td>
  <td class="nowrap">{esc(category_label(row["category"]))}</td>
  <td class="nowrap">{esc(activation_label(row["activation"]))}</td>
  <td class="nowrap">{int(row["runs"] or 0)}</td>
  <td>{hbar(row["runs"], top_runs, "var(--blue)")}</td>
  <td class="nowrap">{ref_map.get(skill, 0)}</td>
  <td class="nowrap">{act_map.get(skill, 0)}</td>
  <td class="nowrap">{fmt_dt(row["last_used"])}</td>
</tr>"""
        )
    if not body_rows:
        body_rows.append(f'<tr><td colspan="8" class="muted">近 {days} 天没有技能加载记录（auto-* 已排除）。</td></tr>')

    body = f"""
<div class="top"><h1>技能使用</h1><div class="muted">近 {days} 天 · 按实际加载统计</div></div>
{cards}
<form class="filters" method="get">
  {'<input type="hidden" name="org" value="1">' if org else ""}
  <label>天数{day_presets(days, with_org({}, org), "/skills")}<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" style="width:80px"></label>
  <button type="submit">刷新</button>
</form>
<table>
<thead><tr><th>技能</th><th>分类</th><th>激活方式</th><th>使用轮次</th><th>占比</th><th>用户指定（@）</th><th>激活记录</th><th>最近使用</th></tr></thead>
<tbody>{"".join(body_rows)}</tbody>
</table>
<div class="muted" style="margin-top:8px">
已排除 auto-* 自动生成技能。自动 = 模型自行判断并加载；手动 = 用户用 / 或 @ 指定。<br>
用户指定（@） = 用户消息里的显式引用；激活记录 = 中间件记录的激活次数。<br>
“加载”来自 additional_kwargs.skill_usages，同一次 run 内会去重，子 Agent 不计入。
</div>
"""
    return page_shell(request, "技能", body, "skills", org, scope_note(org_ids, org_total))


@app.get("/skills/{name}", response_class=HTMLResponse)
async def skill_detail(request: Request, name: str, days: int = Query(30), org: int = 0) -> HTMLResponse:
    days = clamp_days(days)
    org_ids: list[str] = []
    org_total = 0
    if not SKILL_NAME_RE.match(name):
        return page_shell(request, "技能", '<div class="err">非法的技能名</div>', "skills", org)
    try:
        if org:
            org_ids, org_total = await org_member_ids()
        who_ids = ",".join(org_ids) if org else None
        rows = await cached(("skill_detail", name, days, who_ids), 60, lambda: fetch(SKILL_DETAIL, days=days, skill=name, who_ids=who_ids))
        _, emails, names, _ = await user_code_map()
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "技能", error_box(exc), "skills", org)

    display = skill_display_name(name)
    subtitle = f"{name} · 近 {days} 天" if display != name else f"近 {days} 天"
    if not rows:
        return page_shell(request, "技能", f'<div class="err">近 {days} 天没有「{esc(display)}」的加载记录</div>', "skills", org)

    per_day: dict[str, int] = {}
    per_user: dict[str, int] = {}
    watched_labels: set[str] = set()
    for row in rows:
        day = str(row["created_at"].date()) if row["created_at"] else "—"
        per_day[day] = per_day.get(day, 0) + 1
        uid = str(row["user_id"] or "")
        label = display_user(uid, emails, names)
        per_user[label] = per_user.get(label, 0) + 1
        if is_watched(emails.get(uid), names.get(uid)):
            watched_labels.add(label)

    max_day = max(per_day.values(), default=0)
    day_rows = [f"<tr><td class='nowrap'>{esc(day)}</td><td class='nowrap'>{count}</td><td>{hbar(count, max_day, 'var(--blue)')}</td></tr>" for day, count in sorted(per_day.items())]
    user_rows = []
    for label, count in sorted(per_user.items(), key=lambda item: -item[1]):
        watched = label in watched_labels
        user_rows.append(f"<tr><td{watch_cell(watched, '')}>{watch_span(label, watched)}</td><td>{count}</td></tr>")
    run_rows = []
    for row in rows[:100]:
        uid = str(row["user_id"] or "")
        label = display_user(uid, emails, names)
        watched = is_watched(emails.get(uid), names.get(uid))
        run_rows.append(
            f"""<tr>
  <td class="nowrap">{fmt_dt(row["created_at"])}</td>
  <td{watch_cell(watched)}>{watch_span(label, watched)}</td>
  <td class="nowrap">{esc(category_label(row["category"]))}</td>
  <td class="nowrap">{esc(activation_label(row["activation"]))}</td>
  <td class="nowrap"><a href="/runs/{esc(row["run_id"])}{"?org=1" if org else ""}">{esc(row["run_id"][:8])}…</a></td>
</tr>"""
        )

    cards = cards_row(
        [
            kpi("使用轮次", len(rows)),
            kpi("用户数", len(per_user)),
            kpi("活跃天数", len(per_day)),
            kpi("最近使用", fmt_dt(rows[0]["created_at"])),
        ]
    )
    body = f"""
<div class="back"><a href="/skills{"?org=1" if org else ""}">← 返回技能</a></div>
<div class="top"><h1>{esc(display)}</h1><div class="muted">{esc(subtitle)}</div></div>
{cards}
<div class="grid">
  <div><h2>按天</h2><table><thead><tr><th>日期</th><th>runs</th><th></th></tr></thead><tbody>{"".join(day_rows)}</tbody></table></div>
  <div><h2>按用户</h2><table><thead><tr><th style="width:220px">用户</th><th>runs</th></tr></thead>
  <tbody>{"".join(user_rows)}</tbody></table></div>
</div>
<h2>最近 run</h2>
<div style="overflow-x:auto"><table>
<thead><tr><th>时间</th><th>用户</th><th>分类</th><th>激活</th><th>run</th></tr></thead>
<tbody>{"".join(run_rows)}</tbody></table></div>
"""
    return page_shell(request, display, body, "skills", org, scope_note(org_ids, org_total))


@app.get("/runs/{run_id}", response_class=HTMLResponse)
async def run_detail(request: Request, run_id: str, org: int = 0) -> HTMLResponse:
    if not RUN_ID_RE.match(run_id):
        return page_shell(request, "Run", '<div class="err">非法的 run ID</div>', "runs", org)
    try:
        rows = await fetch(
            """
            SELECT r.*, t.display_name, u.email
            FROM runs r
            LEFT JOIN threads_meta t ON t.thread_id = r.thread_id
            LEFT JOIN users u ON u.id = r.user_id
            WHERE r.run_id = :rid
            """,
            rid=run_id,
        )
        if not rows:
            return page_shell(request, "Run", f'<div class="err">找不到 run {esc(run_id)}</div>', "runs", org)
        run = rows[0]
        thread_id = str(run["thread_id"])
        events = await fetch(
            """
            SELECT seq, run_id, event_type, category, content, event_metadata, created_at
            FROM run_events
            WHERE thread_id = :tid AND run_id = :rid
            ORDER BY seq
            """,
            tid=thread_id,
            rid=run_id,
        )
        _, emails, names, _ = await user_code_map()
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "Run", error_box(exc), "runs", org)

    label, secondary, watched = user_labels(run, emails, names)
    owner_note = f"{label}（{secondary}）" if secondary else label
    cost = estimate_run_cost(run, TZ)
    trace_id = str((run.get("metadata_json") or {}).get("deerflow_trace_id") or "")
    duration = fmt_duration(run["created_at"], run["updated_at"])
    assistant = str(run.get("assistant_id") or "")
    trace_cell = f'<code class="trace" data-copy="{esc(trace_id)}" title="{esc(trace_id)}">{esc(trace_id)}</code>' if trace_id else '<span class="muted">—</span>'
    run_cell = f'<code class="trace" data-copy="{esc(run_id)}" title="{esc(run_id)}">{esc(run_id)}</code>'

    cards = cards_row(
        [
            kpi("耗时", duration),
            kpi("tokens", fmt_tokens(run["total_tokens"]), f"{fmt_tokens(run['total_input_tokens'])} in / {fmt_tokens(run['total_output_tokens'])} out"),
            kpi("模型调用", int(run["llm_call_count"] or 0)),
            kpi("消息数", int(run["message_count"] or 0)),
            kpi("模型", run["model_name"] or "—"),
            kpi("估算成本", fmt_cost(cost)),
        ]
    )

    error_items: list[str] = []
    if run["error"]:
        error_items.append(
            f"""<div class="msg error">
  <div class="who">runs.error · stop_reason {esc(run["stop_reason"] or "—")}</div>
  <div class="body">{esc(clip(run["error"], 4000))}</div>
</div>"""
        )
    for event in events:
        if event["event_type"] not in ("run.error", "llm.error"):
            continue
        metadata = event["event_metadata"] or {}
        detail_lines = [f"{key}: {metadata.get(key)}" for key in ("error_type", "provider", "model", "caller", "request_chars", "request_message_count", "request_started_at") if metadata.get(key) is not None]
        detail = "\n".join(detail_lines) or clip(event["content"], 2000)
        error_items.append(
            f"""<div class="msg error">
  <div class="who">{esc(event["event_type"])} · seq {int(event["seq"])} · {fmt_dt(event["created_at"])}</div>
  <div class="body">{esc(detail)}</div>
  <details><summary>原始 metadata</summary><pre>{esc(pretty_json(metadata))}</pre></details>
</div>"""
        )
    error_block = ("<h2>错误</h2>" + "".join(error_items)) if error_items else ""

    loaded = extract_skill_usages(events)
    skill_rows = []
    for usage in loaded:
        raw_name = str(usage.get("name") or "—")
        display = skill_display_name(raw_name)
        raw = f'<div class="muted">{esc(raw_name)}</div>' if display != raw_name else ""
        skill_rows.append(
            f"""<tr>
  <td>{esc(display)}{raw}</td>
  <td class="nowrap">{esc(category_label(usage.get("category")))}</td>
  <td class="nowrap">{esc(activation_label(usage.get("activation")))}</td>
  <td class="muted">{esc(clip(usage.get("path"), 80))}</td>
</tr>"""
        )
    skills_block = (
        "<h2>本轮加载的技能</h2>"
        "<table><thead><tr><th>技能</th><th>分类</th><th>激活方式</th><th>路径</th></tr></thead>"
        f"<tbody>{''.join(skill_rows)}</tbody></table>"
        '<div class="muted" style="margin-top:6px">自动 = 模型自行加载；手动 = 用户用 / 或 @ 指定。</div>'
        if skill_rows
        else ""
    )

    workbench_html = render_workbench(
        thread_id=thread_id,
        runs=[run],
        all_runs=[run],
        raw_events=events,
        org=org,
        single_run_mode=True,
    )

    title = f"Run {run_id[:12]}"
    body = f"""
<div class="back"><a href="/runs{"?org=1" if org else ""}">← 返回运营台</a> · <a href="/threads/{esc(thread_id)}{"?org=1" if org else ""}">完整会话</a></div>
<div class="top">
  <div><h1>{esc(title)}</h1>
    <div class="muted">用户 {esc(owner_note)} · 会话 {esc(thread_id)} · {fmt_dt(run["created_at"])}</div>
    <div class="muted">run {run_cell} · trace {trace_cell}</div>
    {f'<div class="muted">agent {esc(assistant)} · 来源 {esc(origin_label(run["origin_kind"]))}</div>' if assistant else ""}
  </div>
  <div>{status_badge(run["status"])}{watch_badge(watched)}</div>
</div>
{cards}
<div class="muted" style="margin:-10px 0 16px">成本估算：{esc(cost.detail)}（按 run 开始时间判定峰/闲时）</div>
{error_block}
{skills_block}
<h2>对话与调用链瀑布流（{len(events)} 条事件）</h2>
{workbench_html}
"""
    return page_shell(request, title, body, "runs", org)


@app.get("/threads/{thread_id}", response_class=HTMLResponse)
async def thread(request: Request, thread_id: str, page: int = Query(1), org: int = 0) -> HTMLResponse:
    if not THREAD_ID_RE.match(thread_id):
        return page_shell(request, "会话", '<div class="err">非法的会话 ID</div>', "runs", org)
    runs_per_page = 20
    try:
        meta_rows = await fetch(
            """
            SELECT t.display_name, t.user_id, t.created_at, t.status, u.email
            FROM threads_meta t
            LEFT JOIN users u ON u.id = t.user_id
            WHERE t.thread_id = :tid
            """,
            tid=thread_id,
        )
        all_runs = await fetch(
            """
            SELECT run_id, thread_id, user_id, status, model_name, origin_kind,
                   total_tokens, total_input_tokens, total_output_tokens, token_usage_by_model,
                   llm_call_count, message_count, first_human_message, error, stop_reason,
                   created_at, updated_at
            FROM runs
            WHERE thread_id = :tid AND operation_kind = 'run'
            ORDER BY created_at ASC, run_id ASC
            """,
            tid=thread_id,
        )
        total_runs = len(all_runs)
        page, total_pages, offset = page_bounds(total_runs, page, runs_per_page)
        page_runs = all_runs[offset : offset + runs_per_page]
        if page_runs:
            run_ids_csv = ",".join(str(r["run_id"]) for r in page_runs)
            events = await fetch(
                """
                SELECT seq, run_id, event_type, category, content, event_metadata, created_at
                FROM run_events
                WHERE thread_id = :tid
                  AND run_id = ANY(string_to_array(:run_ids, ','))
                ORDER BY seq
                LIMIT 1000
                """,
                tid=thread_id,
                run_ids=run_ids_csv,
            )
        else:
            events = await fetch(
                """
                SELECT seq, run_id, event_type, category, content, event_metadata, created_at
                FROM run_events
                WHERE thread_id = :tid
                ORDER BY seq
                LIMIT 200
                """,
                tid=thread_id,
            )
        _, emails, names, _ = await user_code_map()
    except Exception as exc:  # noqa: BLE001
        return page_shell(request, "会话", error_box(exc), "runs", org)

    meta = meta_rows[0] if meta_rows else None
    title = (meta["display_name"] if meta else None) or thread_id
    owner_id = str(meta["user_id"] or "") if meta else ""
    owner_email = emails.get(owner_id) or (meta["email"] if meta else "") or ""
    owner_name = names.get(owner_id, "")
    owner = owner_name or owner_email or owner_id or "—"
    owner_note = f"{owner_name}（{owner_email}）" if owner_name and owner_email else owner
    watched = is_watched(owner_email, owner_name)

    ok_runs = sum(1 for r in all_runs if r.get("status") == "success")
    bad_runs = sum(1 for r in all_runs if r.get("status") in ("error", "timeout", "interrupted"))
    total_tokens = sum(int(r.get("total_tokens") or 0) for r in all_runs)
    total_in = sum(int(r.get("total_input_tokens") or 0) for r in all_runs)
    total_out = sum(int(r.get("total_output_tokens") or 0) for r in all_runs)
    total_cost_amount = 0.0
    all_complete = True
    for r in all_runs:
        est = estimate_run_cost(r, TZ)
        total_cost_amount += est.total
        if not est.complete:
            all_complete = False
    cost_text = fmt_cost(CostEstimate(total_cost_amount, all_complete, False, "")) if all_runs else "—"

    summary_cards = (
        cards_row(
            [
                kpi("总轮次", total_runs, f"成功 {ok_runs} · 异常 {bad_runs}"),
                kpi("总 Tokens", fmt_tokens(total_tokens), f"{fmt_tokens(total_in)} in / {fmt_tokens(total_out)} out"),
                kpi("本页事件", len(events), f"第 {page}/{total_pages} 页（每页 {runs_per_page} 轮）"),
                kpi("累计估算成本", cost_text, "按各轮开始时间峰/闲时估算"),
            ]
        )
        if all_runs
        else ""
    )

    def thread_page_href(number: int) -> str:
        pairs: list[tuple[str, str]] = [("page", str(number))]
        if org:
            pairs.append(("org", "1"))
        return f"/threads/{quote(thread_id, safe='')}?" + urlencode(pairs)

    pager = ""
    if total_pages > 1:
        pager_parts = [f"<span>共 {total_runs} 轮 · 第 {page}/{total_pages} 页</span>"]
        if page > 1:
            pager_parts.append(f'<a href="{thread_page_href(1)}">« 首页</a>')
            pager_parts.append(f'<a href="{thread_page_href(page - 1)}">‹ 上一页</a>')
        if page < total_pages:
            pager_parts.append(f'<a href="{thread_page_href(page + 1)}">下一页 ›</a>')
            pager_parts.append(f'<a href="{thread_page_href(total_pages)}">末页 »</a>')
        pager = f'<div class="pager">{"".join(pager_parts)}</div>'

    workbench_html = render_workbench(
        thread_id=thread_id,
        runs=page_runs,
        all_runs=all_runs,
        raw_events=events,
        org=org,
        single_run_mode=False,
        pager_html=pager,
    )
    tid_cell = f'<code class="trace" data-copy="{esc(thread_id)}" title="{esc(thread_id)}">{esc(thread_id)}</code>'
    body = f"""
<div class="back"><a href="/runs{"?org=1" if org else ""}">← 返回运营台</a></div>
<div class="top">
  <div><h1>{esc(clip(title, 80))}</h1>
  <div class="muted">用户 {esc(owner_note)} {watch_badge(watched)} · 会话 {tid_cell} · 创建于 {fmt_dt(meta["created_at"]) if meta else "—"}</div></div>
  <div>{status_badge(meta["status"]) if (meta and meta.get("status")) else ""}</div>
</div>
{summary_cards}
{workbench_html}
"""
    return page_shell(request, title, body, "runs", org)
