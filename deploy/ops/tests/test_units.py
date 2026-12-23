"""Unit tests for the operations console.

These run without a database. They cover the shared formatters, the filter
builder and the skill-usage parser; page rendering is exercised manually against
the read-only database.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import auth as auth_module  # noqa: E402
import app as ops_app  # noqa: E402
import charts as charts_module  # noqa: E402
import skills as skills_module  # noqa: E402
from db import resolve_user_ids  # noqa: E402
from starlette.requests import Request  # noqa: E402
from pricing import estimate_run_cost, fmt_cost, token_family_totals  # noqa: E402
from queries import build_runs_filter  # noqa: E402
from ui import (  # noqa: E402
    clamp_days,
    clip,
    fmt_day,
    fmt_duration,
    fmt_pct,
    fmt_seconds,
    fmt_tokens,
    query_pairs,
)

from app import (  # noqa: E402
    app,
    extract_skill_usages,
    fmt_cost_tick,
    fmt_seconds_tick,
    narrow_ids,
    page_bounds,
    safe_next,
    scope_note,
    watch_cell,
    with_org,
)


def test_home_renders_small_volume_summary_and_preserves_scope(monkeypatch) -> None:
    today = datetime.now(ops_app.TZ).date()
    cache_keys = []

    async def mappings():
        return {"owner": "operator"}, {}, {"owner": "测试用户"}, {}

    async def org_ids():
        return ["owner"], 1

    async def cached(key, ttl, factory):
        cache_keys.append(key)
        return await factory()

    async def fetch(sql, **params):
        assert params["days"] == 7 and params["who_ids"] == "owner" and params["origin"] == "schedule"
        assert "r.origin_kind = :origin" in sql and "r.user_id = ANY" in sql
        if " AS stale" in sql:
            query = "home_summary"
        elif " AS finished" in sql:
            query = "home_daily"
        elif "LIMIT 5" in sql:
            assert "t.display_name" in sql
            query = "home_failures"
        else:
            assert "r.token_usage_by_model" in sql
            query = "home_cost"
        return {
            "home_summary": [{"users": 1, "stale": 1}],
            "home_daily": [
                {"day": today, "runs": 4, "ok": 1, "bad": 1, "interrupted": 1, "finished": 3, "users": 1, "tokens": 2000},
                {"day": today - timedelta(days=2), "runs": 1, "ok": 1, "bad": 0, "interrupted": 0, "finished": 1, "users": 1},
            ],
            "home_failures": [
                {"run_id": "failure-1", "created_at": datetime.now(ops_app.TZ), "status": "error", "error": "<failure>", "user_id": "owner", "title": "测试报告"},
            ],
            "home_cost": [
                {
                    "created_at": datetime.now(ops_app.TZ),
                    "total_tokens": 2000,
                    "model_name": "deepseek-v4.1-flash-1017",
                    "token_usage_by_model": {
                        "deepseek-v4.1-flash-1017": {"total_tokens": 1500, "input_tokens": 1000, "output_tokens": 500},
                        "qwen3.8-flash": {"input_tokens": 300, "output_tokens": 200},
                    },
                },
            ],
        }[query]

    monkeypatch.setattr(ops_app, "user_code_map", mappings)
    monkeypatch.setattr(ops_app, "org_member_ids", org_ids)
    monkeypatch.setattr(ops_app, "cached", cached)
    monkeypatch.setattr(ops_app, "fetch", fetch)
    request = Request({"type": "http", "path": "/", "headers": [], "query_string": b"days=7&origin=schedule&org=1"})
    response = asyncio.run(ops_app.trends(request, days=7, origin="schedule", org=1))
    page = response.body.decode()

    assert len(cache_keys) == 4 and all(key[1:] == (7, "", "owner", "schedule") for key in cache_keys)
    assert '<div class="n">1</div><div class="k">活跃用户</div>' in page
    assert '<div class="n">1</div><div class="k">失败与超时</div>' in page
    assert "已结束 4 次" in page and "中断 1 次" in page
    assert "/runs/failure-1?org=1" in page and "&lt;failure&gt;" in page
    assert "/users?days=7&amp;origin=schedule&amp;org=1&amp;active=1" in page
    assert "/usage?days=7&amp;origin=schedule&amp;org=1" in page
    assert "/abnormal?days=7&amp;origin=schedule&amp;org=1&amp;view=performance#stale-runs" in page
    assert '/?days=14&amp;origin=schedule&amp;org=1">近 14 天</a>' in page
    assert 'aria-current="true">近 7 天</a>' in page
    assert '<a class="home-reset" href="/?org=1">重置</a>' in page
    assert '<details class="home-advanced">' in page and "应用筛选" in page
    assert "当前筛选" in page and "来源 定时任务" in page
    assert page.count('class="chart-card"') == 2
    assert f'?days=7&amp;origin=schedule&amp;org=1&amp;day={today.isoformat()}' in page
    assert "今日 · 运行 4 次 · 成功 1 · 失败 / 超时 1 · 中断 1 · 未结束 1" in page
    assert "今日 · Token 2,000 · DeepSeek 1,500 · Qwen 500 · 估算成本" in page
    assert f'>{(today - timedelta(days=1)):%m-%d}</a></td><td>0</td>' in page


def test_list_filters_preserve_scope_and_other_filters_when_changing_dates(monkeypatch) -> None:
    async def mappings():
        return {"owner": "operator"}, {}, {}, {"owner": "示例公司"}

    async def org_ids():
        return ["owner"], 1

    async def cached(key, ttl, factory):
        assert key == ("company_catalog",)
        return [("示例公司", 1)]

    async def fetch(sql, **params):
        if "FROM runs r" in sql and "FROM users u" not in sql:
            assert "timezone(:run_tz, r.created_at)::date = :run_day" in sql
            assert params["run_day"] == date(2026, 12, 21) and params["run_tz"] == ops_app.TZ.key
        if "count(DISTINCT r.thread_id)" in sql:
            return [{"runs": 0, "failed": 0, "tokens": 0, "users": 0, "threads": 0}]
        return []

    class FilterLinks(HTMLParser):
        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "a" and attrs.get("href", "").startswith("?"):
                shortcuts.append(parse_qs(urlsplit(attrs["href"]).query))

    monkeypatch.setattr(ops_app, "user_code_map", mappings)
    monkeypatch.setattr(ops_app, "org_member_ids", org_ids)
    monkeypatch.setattr(ops_app, "cached", cached)
    monkeypatch.setattr(ops_app, "fetch", fetch)
    for path, view, extra, expected in (
        (
            "/runs", ops_app.index,
            {"company": ["示例公司"], "status": "timeout", "details": 1, "page": 1, "day": date(2026, 12, 21)},
            {"company": ["示例公司"], "status": ["timeout"], "details": ["1"], "day": ["2026-12-21"]},
        ),
        ("/users", ops_app.users, {"active": 1}, {"active": ["1"]}),
    ):
        request = Request({"type": "http", "path": path, "headers": [], "query_string": b"org=1"})
        response = asyncio.run(view(request, days=7, who="operator", origin="schedule", org=1, **extra))
        page = response.body.decode()
        shortcuts = []
        FilterLinks().feed(page)
        assert {"days": ["30"], "who": ["operator"], "origin": ["schedule"], "org": ["1"], **expected} in shortcuts
        assert f'<a href="{path}?org=1">重置筛选</a>' in page
        assert '<button type="submit">应用筛选</button>' in page
        if path == "/runs":
            assert 'type="hidden" name="day" value="2026-12-21"' in page
            assert '&amp;org=1&amp;details=1">清除日期</a>' in page


def test_report_filters_preserve_user_and_diagnosis_view(monkeypatch) -> None:
    async def mappings():
        return {}, {}, {}, {}

    async def cached(key, ttl, factory):
        assert key[0] == "usage_rows"
        return [{
            "user_id": "owner", "created_at": datetime.now(ops_app.TZ), "model_name": "unknown",
            "total_tokens": 110, "total_input_tokens": 100, "total_output_tokens": 10,
            "token_usage_by_model": {"unknown": {"total_tokens": 110, "cache_read_tokens": 30}},
        }]

    monkeypatch.setattr(ops_app, "user_code_map", mappings)
    monkeypatch.setattr(ops_app, "cached", cached)
    request = Request({"type": "http", "path": "/usage", "headers": [], "query_string": b"user=owner"})
    page = asyncio.run(ops_app.usage(request, days=7, user="owner")).body.decode()
    assert 'name="user" value="owner"' in page
    assert 'href="?user=owner&amp;days=30"' in page
    assert "缓存命中率 30.0%" in page
    assert "每日 Token 用量与估算成本" in page

    form = ops_app.report_filters(7, "operator", "owner", "schedule", 1, view="performance")
    assert 'name="view" value="performance"' in form
    assert 'href="/abnormal?view=performance&amp;org=1">重置筛选' in form
    assert "view=performance&amp;org=1&amp;days=30" in form


def test_fmt_duration() -> None:
    start = datetime(2026, 1, 1, 12, 0, 0)
    assert fmt_duration(start, start + timedelta(seconds=42)) == "42s"
    assert fmt_duration(start, start + timedelta(seconds=192)) == "3m12s"
    assert fmt_duration(start, start + timedelta(seconds=3900)) == "1h05m"
    assert fmt_duration(None, start) == "—"


def test_fmt_tokens_and_pct() -> None:
    assert fmt_tokens(999) == "999"
    assert fmt_tokens(12_000) == "12.0K"
    assert fmt_tokens(2_500_000) == "2.5M"
    assert fmt_pct(1, 4) == "25.0%"
    assert fmt_pct(1, 0) == "—"
    assert fmt_seconds(192) == "3m12s"


def test_clip_and_days() -> None:
    assert clip("  a \n b  ") == "a b"
    assert clip("abcdef", 3) == "abc…"
    assert clamp_days(0) == 1
    assert clamp_days(10_000) <= 90


def test_fmt_day_accepts_date() -> None:
    assert fmt_day(date(2026, 11, 26)) == "11-26"
    assert fmt_day(datetime(2026, 11, 26, 12, 0)) == "11-26"


def test_password_hash_roundtrip() -> None:
    encoded = auth_module.hash_password("cecemate1211", iterations=1000)
    assert encoded.startswith("pbkdf2_sha256$1000$")
    assert auth_module.verify_password("cecemate1211", encoded)
    assert not auth_module.verify_password("wrong", encoded)
    assert not auth_module.verify_password("cecemate1211", "garbage")
    assert not auth_module.verify_password("cecemate1211", "md5$1$aa$bb")


def test_session_token_roundtrip_and_tamper() -> None:
    secret = "test-secret"
    token = auth_module.make_token(secret, "roottt", hours=1, now=1_000_000)
    assert auth_module.verify_token(token, secret, now=1_000_100) == "roottt"
    # Expired.
    assert auth_module.verify_token(token, secret, now=1_000_000 + 3601) is None
    # Wrong secret or altered payload.
    assert auth_module.verify_token(token, "other-secret", now=1_000_100) is None
    assert auth_module.verify_token(token[:-1] + ("0" if token[-1] != "0" else "1"), secret, now=1_000_100) is None
    assert auth_module.verify_token("nonsense", secret, now=1_000_100) is None


def test_safe_next_rejects_external_redirect() -> None:
    assert safe_next("/runs/abc?x=1") == "/runs/abc?x=1"
    assert safe_next("//evil.example") == "/"
    assert safe_next("/\\evil.example") == "/"
    assert safe_next("https://evil.example") == "/"
    assert safe_next("") == "/"


def test_filter_builder() -> None:
    where, params = build_runs_filter(
        days=7,
        user="u1",
        who_ids="u2,u3",
        status="error",
        origin="interactive",
        model="deepseek",
        q="合同",
    )
    assert "r.user_id = :user" in where
    assert "r.user_id = ANY(string_to_array(:who_ids, ','))" in where
    assert "r.status = :status" in where
    assert "r.origin_kind IS NULL" in where
    assert "r.model_name ILIKE :model" in where
    assert params["who_ids"] == "u2,u3"
    assert params["model"] == "%deepseek%"
    assert params["q"] == "%合同%"

    where2, params2 = build_runs_filter(days=1, who_ids=None)
    assert "who_ids" not in params2
    assert "operation_kind = 'run'" in where2

    where3, _ = build_runs_filter(days=1, status="failed")
    assert "r.status IN ('error', 'timeout', 'interrupted')" in where3


def test_resolve_user_ids() -> None:
    codes = {"u1": "sh001"}
    emails = {"u1": "sh001@users.deerflow.internal", "u2": "781907885@qq.com"}
    names = {"u1": "张三"}
    assert resolve_user_ids("张三", codes, emails, names) == "u1"
    assert resolve_user_ids("sh001", codes, emails, names) == "u1"
    assert resolve_user_ids("781907885", codes, emails, names) == "u2"
    assert resolve_user_ids("nobody", codes, emails, names) == ""
    assert resolve_user_ids("", codes, emails, names) == ""


def test_watch_cell_tints_only_the_name_cell() -> None:
    assert watch_cell(False) == ' class="nowrap"'
    assert watch_cell(False, "") == ""
    assert watch_cell(True) == ' class="nowrap watch-cell"'
    assert watch_cell(True, "") == ' class="watch-cell"'


def test_scope_helpers() -> None:
    assert with_org({"a": "1"}, 0) == {"a": "1"}
    assert with_org({"a": "1"}, 1) == {"a": "1", "org": "1"}
    assert scope_note(["u1", "u2"], 10) == "2 个匹配账号"
    assert scope_note([], 142).startswith("0 个匹配账号")
    assert "142" in scope_note([], 142)


def test_query_pairs_and_narrow_ids() -> None:
    assert query_pairs({"company": ["a", "b"], "days": 7, "empty": ""}) == [
        ("company", "a"),
        ("company", "b"),
        ("days", "7"),
    ]
    assert narrow_ids(None, {"b", "a"}) == "a,b"
    assert narrow_ids("a,c", {"a"}) == "a"
    assert narrow_ids("a", set()) == ""


def test_page_bounds_clamps() -> None:
    assert page_bounds(0, 5, 200) == (1, 1, 0)
    assert page_bounds(511, 1, 200) == (1, 3, 0)
    assert page_bounds(511, 2, 200) == (2, 3, 200)
    assert page_bounds(511, 99, 200) == (3, 3, 400)


def test_extract_skill_usages_dedupes() -> None:
    def ai(usages):
        return {
            "event_type": "llm.ai.response",
            "content": json.dumps({"additional_kwargs": {"skill_usages": usages}}),
        }

    events = [
        ai([{"name": "a", "category": "public"}, {"name": "b"}]),
        ai([{"name": "a", "category": "public"}]),
        {"event_type": "llm.human.input", "content": "{}"},
        {"event_type": "llm.ai.response", "content": "not json"},
    ]
    usages = extract_skill_usages(events)
    assert [u["name"] for u in usages] == ["a", "b"]


def test_pricing_peak_idle_cache_and_unpriced() -> None:
    tz = ZoneInfo("Asia/Shanghai")

    def row(hour: int, usages: dict) -> dict:
        return {"created_at": datetime(2026, 1, 1, hour, 0, tzinfo=tz), "token_usage_by_model": usages}

    full = {"deepseek-v4.1-flash-1017": {"input_tokens": 1_000_000, "output_tokens": 1_000_000}}
    peak = estimate_run_cost(row(10, full), tz)
    assert round(peak.total, 6) == 10.0
    idle = estimate_run_cost(row(23, full), tz)
    assert round(idle.total, 6) == 5.0

    cached = estimate_run_cost(
        row(10, {"deepseek-v4.1-flash-1017": {"input_tokens": 1_000_000, "output_tokens": 0, "cache_read_tokens": 1_000_000}}),
        tz,
    )
    assert round(cached.total, 6) == 0.04

    unpriced = estimate_run_cost(
        row(10, {"unpriced-custom-model": {"input_tokens": 1_000_000, "output_tokens": 0}}),
        tz,
    )
    assert unpriced.complete is False
    assert fmt_cost(unpriced) == "—"


def test_pricing_qwen_flat_and_cache_creation() -> None:
    tz = ZoneInfo("Asia/Shanghai")

    def row(hour: int, usage: dict) -> dict:
        return {"created_at": datetime(2026, 1, 1, hour, 0, tzinfo=tz), "token_usage_by_model": {"qwen3.8-flash": usage}}

    assert round(estimate_run_cost(row(10, {"input_tokens": 1_000_000}), tz).total, 6) == 0.8
    assert round(estimate_run_cost(row(23, {"input_tokens": 1_000_000}), tz).total, 6) == 0.8
    assert round(estimate_run_cost(row(10, {"output_tokens": 1_000_000}), tz).total, 6) == 2.7
    assert (
        round(
            estimate_run_cost(
                row(10, {"input_tokens": 1_000_000, "cache_read_tokens": 1_000_000}),
                tz,
            ).total,
            6,
        )
        == 0.1
    )
    created = estimate_run_cost(
        row(10, {"input_tokens": 1_000_000, "cache_creation_tokens": 1_000_000}),
        tz,
    )
    assert round(created.total, 6) == 1.25
    assert created.complete is True


def test_skills_page_reuses_aggregate_and_displays_distinct_run_total(monkeypatch) -> None:
    calls = []

    async def org_ids():
        return ["owner"], 1

    async def cached(key, ttl, factory):
        return await factory()

    async def fetch(sql, **params):
        calls.append(sql)
        assert params == {"days": 7, "who_ids": "owner"}
        if sql == ops_app.SKILLS:
            return [
                {"runs": 3, "skills": 2},
                {"skill": "first", "runs": 2, "category": "public", "description": "", "activation": "slash", "last_used": None},
                {"skill": "second", "runs": 2, "category": "custom", "description": "", "activation": "automatic", "last_used": None},
            ]
        return [{"n": 1}] if sql == ops_app.SKILL_DESCRIBES else []

    monkeypatch.setattr(ops_app, "org_member_ids", org_ids)
    monkeypatch.setattr(ops_app, "cached", cached)
    monkeypatch.setattr(ops_app, "fetch", fetch)
    request = Request({"type": "http", "path": "/skills", "headers": [], "query_string": b"days=7&org=1"})
    page = asyncio.run(ops_app.skills(request, days=7, org=1)).body.decode()
    assert calls == [ops_app.SKILLS, ops_app.SKILL_REFS, ops_app.SKILL_ACTIVATIONS, ops_app.SKILL_DESCRIBES]
    assert '<div class="n">3</div><div class="k">加载轮次</div>' in page
    assert '<div class="n">2</div><div class="k">技能数</div>' in page
    assert "/skills/first?org=1" in page
    assert 'href="?org=1&amp;days=30"' in page
    assert 'href="/skills?org=1">重置筛选' in page
    assert '<button type="submit">应用筛选</button>' in page


def test_skill_labels_and_frontmatter(tmp_path) -> None:
    assert skills_module.activation_label("automatic") == "自动"
    assert skills_module.activation_label("slash") == "手动"
    assert skills_module.activation_label("automatic,slash") == "自动、手动"
    assert skills_module.category_label("public") == "公共"

    path = tmp_path / "demo" / "SKILL.md"
    path.parent.mkdir()
    path.write_text("---\nname: demo\ndisplay_name: 演示技能\ndescription: x\n---\n# Demo\n", encoding="utf-8")
    assert skills_module._parse(path) == ("demo", "演示技能")


def test_routes_registered() -> None:
    paths = {route.path for route in app.routes}
    expected = {
        "/",
        "/runs",
        "/users",
        "/abnormal",
        "/errors",
        "/outliers",
        "/trends",
        "/skills",
        "/usage",
        "/org",
        "/api/companies",
        "/skills/{name}",
        "/runs/{run_id}",
        "/threads/{thread_id}",
        "/healthz",
        "/login",
        "/logout",
    }
    assert expected <= paths


def test_charts_render_and_escape() -> None:
    empty = charts_module.activity_chart([], [], [], [])
    assert "chart-empty" in empty

    svg = charts_module.activity_chart(
        ["<12-01>", "今日"], [(3, 1, 0, 0), (5, 0, 0, 2)], [2, 4],
        ["/runs?days=7&day=2026-12-01", "/runs?day=2026-12-02"],
    )
    assert svg.startswith("<svg")
    assert svg.count("<rect") == 6
    assert "&lt;12-01&gt; · 运行 4 次 · 成功 3 · 失败 / 超时 1" in svg
    assert 'href="/runs?days=7&amp;day=2026-12-01"' in svg
    assert "未结束 2 · 活跃用户 4 人" in svg

    bars = charts_module.bar_list([("<b>x</b>", 5, "10 tokens")])
    assert "&lt;b&gt;x&lt;/b&gt;" in bars
    assert "width:100.0%" in bars
    assert charts_module.bar_list([]).count("chart-empty") == 1


def test_consumption_chart_marks_partial_prices_and_breaks_across_unpriced_days() -> None:
    svg = charts_module.consumption_chart(
        ["12-19", "12-20", "今日"],
        [{"deepseek": 2_000}, {"qwen": 2_500, "unknown": 500}, {"glm": 4_000}],
        [0.1, None, 0.4],
        ["≥¥0.100", "未定价", "¥0.400"],
        [True, True, False],
        cost_tick=fmt_cost_tick,
        token_tick=fmt_tokens,
    )
    line = svg.split('<path d="')[1].split('"')[0]
    assert line.count("M") == 2 and "L" not in line
    assert 'fill="white" stroke="var(--home-cost)"' in svg
    assert "12-20 · Token 3,000 · Qwen 2,500 · 未归属 500 · 估算成本 未定价" in svg
    assert 'fill="var(--home-qwen)"' in svg
    assert 'fill="var(--home-glm)"' in svg


def test_cache_chart_counts_input_once_and_breaks_when_no_input() -> None:
    svg = charts_module.cache_chart(
        ["A", "B", "C"], [1000, 0, 200], [100, 10, 50], [400, 0, 0], token_tick=str,
    )
    assert "A · Token 1,100 · 未命中输入 600 · 命中输入 400 · 输出 100 · 缓存命中率 40.0%" in svg
    assert "B · Token 10 · 输出 10 · 缓存命中率 —" in svg
    assert "C · Token 250 · 未命中输入 200 · 输出 50 · 缓存命中率 0.0%" in svg
    assert svg.count("<circle") == 2
    assert " L" not in svg.split('<path d="', 1)[1].split('"', 1)[0]


def test_model_family_attribution_reconciles_to_run_total() -> None:
    usage = {
        "deepseek-v4.1-flash-1017": {"total_tokens": 60},
        "deepseek-v4.1-flash-1214": {"input_tokens": 10, "output_tokens": 5},
        "qwen4-max": {"total_tokens": 20},
    }
    assert token_family_totals({"total_tokens": 100, "token_usage_by_model": usage}) == {"deepseek": 75, "qwen": 20, "unknown": 5}
    assert token_family_totals({"total_tokens": 10, "token_usage_by_model": usage}) == {"unknown": 10}
    assert token_family_totals({"total_tokens": 100, "model_name": "ZHIPU/GLM-5.3-Flash"}) == {"glm": 100}


def test_line_chart_breaks_on_missing_points() -> None:
    svg = charts_module.line_chart(
        ["12-01", "12-02", "12-03", "12-04", "12-05"],
        [("p50", [10.0, 20.0, None, 30.0, 40.0], "#000")],
        y_fmt=str,
        value_fmt=str,
    )
    assert svg.count("<path") == 2
    assert svg.count("<circle") == 4
    assert svg.count("<title>") == 4


def test_chart_axis_rounded() -> None:
    top, ticks = charts_module._axis(7, integer=True, fmt=charts_module._fmt_int)
    assert top == 8
    assert [label for _, label in ticks] == ["0", "2", "4", "6", "8"]

    top, ticks = charts_module._axis(0, integer=True, fmt=charts_module._fmt_int)
    assert top == 1
    assert [label for _, label in ticks] == ["0", "1"]


def test_tick_formatters() -> None:
    assert fmt_cost_tick(0) == "0"
    assert fmt_cost_tick(0.001) == "¥0.001"
    assert fmt_cost_tick(0.25) == "¥0.25"
    assert fmt_cost_tick(2.0) == "¥2"
    assert fmt_cost_tick(24.0) == "¥24"
    assert fmt_seconds_tick(45) == "45s"
    assert fmt_seconds_tick(90) == "1.5m"
    assert fmt_seconds_tick(3600) == "1h"


def test_thread_view_parses_messages_pairs_tools_and_renders_waterfall() -> None:
    import thread_view as tv

    t0 = datetime(2026, 12, 22, 10, 0, 0, tzinfo=ops_app.TZ)
    run = {
        "run_id": "run-abc-0001",
        "thread_id": "thread-0001",
        "status": "success",
        "model_name": "deepseek-v3",
        "origin_kind": None,
        "total_tokens": 1200,
        "total_input_tokens": 800,
        "total_output_tokens": 400,
        "token_usage_by_model": None,
        "created_at": t0,
        "updated_at": t0 + timedelta(seconds=6),
        "first_human_message": "查询报表",
        "error": None,
        "stop_reason": None,
    }
    raw_events = [
        {
            "seq": 1,
            "run_id": "run-abc-0001",
            "event_type": "llm.human.input",
            "category": "message",
            "content": json.dumps(
                {
                    "content": "帮我看 <script>alert(1)</script> 报表",
                    "additional_kwargs": {"skill_references": ["sql-analyst"]},
                },
                ensure_ascii=False,
            ),
            "event_metadata": {},
            "created_at": t0,
        },
        {
            "seq": 2,
            "run_id": "run-abc-0001",
            "event_type": "middleware:skill_activation",
            "category": "middleware",
            "content": json.dumps({"changes": {"skill_name": "sql-analyst"}}, ensure_ascii=False),
            "event_metadata": {"caller": "middleware:skill_activation"},
            "created_at": t0 + timedelta(seconds=1),
        },
        {
            "seq": 3,
            "run_id": "run-abc-0001",
            "event_type": "llm.ai.response",
            "category": "message",
            "content": json.dumps(
                {
                    "content": "",
                    "additional_kwargs": {
                        "reasoning_content": "先查数据库",
                        "skill_usages": [{"name": "sql-analyst", "category": "public", "activation": "manual"}],
                    },
                    "tool_calls": [{"id": "call_1", "name": "run_sql", "args": {"sql": "SELECT 1"}}],
                },
                ensure_ascii=False,
            ),
            "event_metadata": {"model": "deepseek-v3"},
            "created_at": t0 + timedelta(seconds=2),
        },
        {
            "seq": 4,
            "run_id": "run-abc-0001",
            "event_type": "llm.tool.result",
            "category": "message",
            "content": json.dumps(
                {"tool_call_id": "call_1", "name": "run_sql", "content": "rows: [1]"},
                ensure_ascii=False,
            ),
            "event_metadata": {},
            "created_at": t0 + timedelta(seconds=4),
        },
        {
            "seq": 5,
            "run_id": "run-abc-0001",
            "event_type": "llm.ai.response",
            "category": "message",
            "content": json.dumps({"content": "结果是 **1**。\n```sql\nSELECT 1\n```"}, ensure_ascii=False),
            "event_metadata": {"model": "deepseek-v3"},
            "created_at": t0 + timedelta(seconds=6),
        },
    ]

    html_out = tv.render_workbench(
        thread_id="thread-0001",
        runs=[run],
        all_runs=[run],
        raw_events=raw_events,
    )

    assert "<script>alert(1)</script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out
    assert "💭 思考过程" in html_out
    assert 'class="tv-tool-chip ok" data-inspect-seq="4" data-call-seq="3"' in html_out
    assert "tv-orphan-tool" not in html_out
    assert 'data-tab="trace">Trace 瀑布流</button>' in html_out
    assert 'class="tv-panel active" data-panel="trace"' in html_out
    assert 'data-wf-seq="4"' in html_out
    assert "depth-2" in html_out
    assert "<strong>1</strong>" in html_out
    assert '<pre class="tv-code"><code>SELECT 1\n</code></pre>' in html_out

    # Embedded JSON payload must parse cleanly and not break out of <script>.
    json_str = html_out.split('<script type="application/json" id="ops-inspector-data">', 1)[1].split("</script>", 1)[0]
    parsed = json.loads(json_str)
    assert parsed["thread_id"] == "thread-0001"
    assert len(parsed["events"]) == 5
    assert parsed["events"][3]["duration_str"] == "2.0s"


def test_thread_page_run_page_and_event_detail_api(monkeypatch) -> None:
    t0 = datetime(2026, 12, 22, 11, 0, 0, tzinfo=ops_app.TZ)
    big_output = "X" * 9000
    run_row = {
        "run_id": "run-12345678",
        "thread_id": "thread-12345678",
        "user_id": "u1",
        "email": "u1@example.com",
        "display_name": "测试调试会话",
        "status": "success",
        "model_name": "deepseek-v3",
        "origin_kind": None,
        "assistant_id": "lead_agent",
        "metadata_json": {"deerflow_trace_id": "trace-99"},
        "total_tokens": 500,
        "total_input_tokens": 300,
        "total_output_tokens": 200,
        "token_usage_by_model": None,
        "llm_call_count": 1,
        "message_count": 2,
        "first_human_message": "你好",
        "error": None,
        "stop_reason": None,
        "created_at": t0,
        "updated_at": t0 + timedelta(seconds=3),
    }
    event_rows = [
        {
            "seq": 10,
            "run_id": "run-12345678",
            "event_type": "llm.tool.result",
            "category": "message",
            "content": json.dumps({"tool_call_id": "c1", "name": "bash", "content": big_output}),
            "event_metadata": {"caller": "main"},
            "created_at": t0 + timedelta(seconds=2),
        }
    ]

    async def fake_mappings():
        return {}, {"u1": "u1@example.com"}, {"u1": "测试员"}, {}

    async def fake_fetch(sql, **params):
        if "FROM threads_meta" in sql:
            return [{"display_name": "测试调试会话", "user_id": "u1", "created_at": t0, "status": "idle", "email": "u1@example.com"}]
        if "FROM runs" in sql:
            return [run_row]
        if "WHERE thread_id = :tid AND seq = :seq" in sql:
            return event_rows if params.get("seq") == 10 else []
        if "FROM run_events" in sql:
            return event_rows
        return []

    monkeypatch.setattr(ops_app, "user_code_map", fake_mappings)
    monkeypatch.setattr(ops_app, "fetch", fake_fetch)

    req_thread = Request({"type": "http", "path": "/threads/thread-12345678", "headers": [], "query_string": b"org=1"})
    resp_thread = asyncio.run(ops_app.thread(req_thread, "thread-12345678", page=1, org=1))
    html_thread = resp_thread.body.decode()
    assert "测试调试会话" in html_thread
    assert "Trace 瀑布流" in html_thread
    assert "/runs/run-12345678?org=1" in html_thread
    assert '"truncated": true' in html_thread

    req_run = Request({"type": "http", "path": "/runs/run-12345678", "headers": [], "query_string": b""})
    resp_run = asyncio.run(ops_app.run_detail(req_run, "run-12345678", org=0))
    html_run = resp_run.body.decode()
    assert "对话与调用链瀑布流" in html_run
    assert 'data-wf-seq="10"' in html_run

    # Event detail lazy API
    resp_bad = asyncio.run(ops_app.api_thread_event_detail("bad id!", 1))
    assert resp_bad.status_code == 400
    resp_missing = asyncio.run(ops_app.api_thread_event_detail("thread-12345678", 999))
    assert resp_missing.status_code == 404
    resp_ok = asyncio.run(ops_app.api_thread_event_detail("thread-12345678", 10))
    assert resp_ok.status_code == 200
    detail_payload = json.loads(resp_ok.body.decode())
    assert detail_payload["truncated"] is False
    assert detail_payload["structured"]["text"] == big_output
    assert big_output in detail_payload["raw"]


def test_shell_includes_cecemate_letter_background_on_all_pages() -> None:
    from ui import shell

    for show_nav in (True, False):
        page = shell("Test", "<p>body</p>", show_nav=show_nav, show_footer=show_nav).body.decode()
        assert '<canvas id="ops-bg-canvas" aria-hidden="true"></canvas>' in page
        assert "const UNIQUE_GLYPHS = ['C', 'e', 'M', 'a', 't'];" in page
        assert "backdrop-filter: blur(10px);" in page
        assert "--home-qwen: #615ced;" in page
        if show_nav:
            assert 'class="nav-btn nav-refresh"' in page
            assert 'class="nav-btn nav-exit"' in page
            assert '<span class="nav-sep"' in page


def test_pricing_qwen4_max_flat_and_cache_creation_tiers() -> None:
    shanghai = ZoneInfo("Asia/Shanghai")
    # Standard input + cache hit + output (flat rate regardless of hour)
    base_row = {
        "created_at": datetime(2026, 12, 23, 3, 0, tzinfo=shanghai),
        "token_usage_by_model": {
            "qwen4-max-2026-01": {
                "input_tokens": 1_000_000,
                "cache_read_tokens": 400_000,
                "output_tokens": 200_000,
            }
        },
    }
    est = estimate_run_cost(base_row, shanghai)
    # miss = 0.6M * 10 = 6.0; cache_read = 0.4M * 0.5 = 0.2; output = 0.2M * 30 = 6.0 -> 12.2
    assert est.complete is True
    assert est.total == 12.2
    assert est.detail.startswith("统一价")

    # Explicit 5m and 1h cache creation tiers
    tiered_row = {
        "created_at": datetime(2026, 12, 23, 14, 0, tzinfo=shanghai),
        "token_usage_by_model": {
            "qwen4-max": {
                "input_tokens": 1_000_000,
                "cache_read_tokens": 200_000,
                "cache_creation_5m_tokens": 300_000,
                "cache_creation_1h_tokens": 100_000,
                "output_tokens": 100_000,
            }
        },
    }
    est_tiered = estimate_run_cost(tiered_row, shanghai)
    # miss = 0.4M * 10 = 4.0; read = 0.2M * 0.5 = 0.1; 5m = 0.3M * 12.5 = 3.75; 1h = 0.1M * 20 = 2.0; out = 0.1M * 30 = 3.0 -> 12.85
    assert est_tiered.complete is True
    assert est_tiered.total == 12.85
    assert "缓存创建 0.400M" in est_tiered.detail

    # Generic cache_creation_tokens falls back to 5m rate (12.5)
    fallback_row = {
        "created_at": datetime(2026, 12, 23, 14, 0, tzinfo=shanghai),
        "token_usage_by_model": {
            "qwen4-max": {
                "input_tokens": 1_000_000,
                "cache_creation_tokens": 200_000,
                "output_tokens": 0,
            }
        },
    }
    est_fb = estimate_run_cost(fallback_row, shanghai)
    # miss = 0.8M * 10 = 8.0; 5m = 0.2M * 12.5 = 2.5 -> 10.5
    assert est_fb.total == 10.5
