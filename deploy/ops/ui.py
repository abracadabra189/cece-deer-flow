"""Shared HTML, formatting and layout for the operations console."""

from __future__ import annotations

import html
import json
import os
from datetime import date, datetime
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from fastapi.responses import HTMLResponse

TZ = ZoneInfo(os.environ.get("OPS_TZ", "Asia/Shanghai"))
MAX_DAYS = max(1, int(os.environ.get("OPS_MAX_DAYS", "90")))
ENV = os.environ.get("OPS_ENV", "").strip()
ORG_LABEL = os.environ.get("OPS_ORG_LABEL", "").strip() or "武汉经信局"
ORG_COMPANY = os.environ.get("OPS_ORG_COMPANY", "").strip() or "武汉市经济和信息化局"

# Operators want these accounts visually distinct everywhere. Match the email
# prefix (stable) and the name (readable) so both survive a mapping change.
WATCH_EMAIL_PREFIXES = {"sh00019", "sh00015", "sh00003"}
WATCH_NAMES = {"郑彬", "孔张屏", "张杰"}


def is_watched(email: Any, name: Any = "") -> bool:
    prefix = str(email or "").split("@", 1)[0].strip().lower()
    return prefix in WATCH_EMAIL_PREFIXES or str(name or "").strip() in WATCH_NAMES


CSS = """
:root {
  color-scheme: light;
  --bg: #eaf0f7;
  --surface: #ffffff;
  --surface-2: #f5f8fb;
  --surface-3: #f0f7ff;
  --ink: #282b2e;
  --ink-2: #626a71;
  --muted: #8a949e;
  --line: #edf2f8;
  --line-strong: #dbe7f3;
  --blue: #016ade;
  --blue-2: #7cc8ff;
  --blue-soft: #e8f3ff;
  --ok: #1f8a5b;
  --ok-soft: #e6f7ef;
  --bad: #d14343;
  --bad-soft: #fdecec;
  --warn: #b7791f;
  --warn-soft: #fff5e1;
  --watch: #6a4bd6;
  --watch-soft: #f3efff;
  --shadow: 0 10px 30px rgba(15, 42, 86, .07);
  --shadow-lg: 0 18px 60px rgba(15, 42, 86, .12);
  --sans: "PingFang SC", "Microsoft YaHei", "Hiragino Sans GB", "Noto Sans SC", sans-serif;
  --mono: "SFMono-Regular", "Cascadia Code", "JetBrains Mono", "IBM Plex Mono", Consolas, monospace;
}
* { box-sizing: border-box; }
html { scroll-behavior: smooth; }
body {
  margin: 0; padding: 0 28px 64px;
  color: var(--ink);
  background:
    radial-gradient(1000px 520px at 85% -10%, rgba(1, 106, 222, .10), transparent 60%),
    radial-gradient(760px 420px at 0% 0%, rgba(124, 200, 255, .16), transparent 55%),
    var(--bg);
  font: 14px/1.55 var(--sans);
  -webkit-font-smoothing: antialiased;
}
.wrap { max-width: 1560px; margin: 0 auto; position: relative; z-index: 1; }
canvas#ops-bg-canvas {
  position: fixed; inset: 0; width: 100vw; height: 100vh; display: block;
  pointer-events: none; z-index: 0; opacity: .78;
  -webkit-mask-image: radial-gradient(ellipse 96% 92% at 50% 50%, #000 68%, transparent 100%);
  mask-image: radial-gradient(ellipse 96% 92% at 50% 50%, #000 68%, transparent 100%);
}
a { color: var(--blue); text-decoration: none; text-underline-offset: 3px; }
a:hover { color: #014ea6; text-decoration: underline; }
h1, h2 { font-family: var(--sans); font-weight: 700; letter-spacing: -.02em; }
h1 { font-size: 32px; line-height: 1.15; margin: 0 0 6px; }
h2 { font-size: 18px; margin: 26px 0 12px; }
.muted { color: var(--muted); font-size: 12px; }
.small { font-size: 12px; }
.nav { counter-reset: nav; position: sticky; top: 14px; z-index: 20;
  display: flex; flex-wrap: wrap; align-items: center; gap: 22px;
  padding: 14px 18px; margin: 18px 0 24px;
  background: rgba(255, 255, 255, .88); border: 1px solid rgba(226, 237, 248, .95);
  border-radius: 16px; box-shadow: var(--shadow); backdrop-filter: blur(14px); }
.nav .brand { display: inline-flex; align-items: center; font-size: 17px; font-weight: 700; letter-spacing: -.02em; }
.nav .brand::before { content: ""; display: inline-block; width: 9px; height: 9px; border-radius: 50%;
  margin-right: 9px; background: linear-gradient(135deg, var(--blue-2), var(--blue)); box-shadow: 0 0 0 4px rgba(1, 106, 222, .10); }
.nav .brand-sub { font-family: var(--mono); font-size: 9px; letter-spacing: .16em; color: var(--blue); margin-left: 7px; }
.nav a { position: relative; color: var(--ink-2); font-size: 12px; font-weight: 500; }
.nav .tabs { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 22px; }
.nav .tabs a::before { counter-increment: nav; content: "0" counter(nav); font-family: var(--mono); font-size: 9px; color: var(--blue); opacity: .55; margin-right: 5px; }
.nav a:hover { color: var(--blue); text-decoration: none; }
.nav .tabs a.active { color: var(--blue); font-weight: 600; }
.nav .tabs a.active::after { content: ""; position: absolute; left: 0; right: 0; bottom: -15px; height: 2px; border-radius: 2px;
  background: linear-gradient(90deg, var(--blue-2), var(--blue)); }
.scope { display: inline-flex; align-items: center; gap: 2px; padding: 3px;
  background: var(--surface-3); border: 1px solid var(--line-strong); border-radius: 999px; }
.scope a { font-size: 11px; font-weight: 500; color: var(--ink-2); padding: 4px 10px; border-radius: 999px; }
.scope a:hover { color: var(--blue); text-decoration: none; }
.scope a.active { background: var(--blue); color: #fff; box-shadow: 0 2px 6px rgba(1, 106, 222, .22); }
.scope-banner { display: flex; flex-wrap: wrap; align-items: center; gap: 8px;
  background: var(--surface); border: 1px solid var(--line-strong); border-left: 3px solid var(--watch);
  border-radius: 10px; padding: 9px 12px; font-size: 12px; color: var(--ink-2); margin-bottom: 16px; }
.scope-banner .dot { width: 6px; height: 6px; border-radius: 50%; background: var(--watch); box-shadow: 0 0 0 3px rgba(106, 75, 214, .14); }
.scope-banner b { color: var(--watch); }
.scope-banner a { margin-left: auto; font-size: 11px; white-space: nowrap; }
.subtabs { display: flex; flex-wrap: wrap; gap: 6px; margin: -8px 0 18px; }
.subtabs a { padding: 6px 12px; border-radius: 999px; border: 1px solid var(--line-strong);
  background: var(--surface); font-size: 12px; color: var(--ink-2); }
.subtabs a:hover { color: var(--blue); text-decoration: none; border-color: rgba(1, 106, 222, .35); }
.subtabs a.active { background: var(--blue); border-color: var(--blue); color: #fff; }
.pager { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin: 14px 0;
  font-size: 12px; color: var(--ink-2); }
.pager a { font-family: var(--mono); font-size: 11px; }
.pager .current { color: var(--muted); }
.nav .tag { display: inline-flex; align-items: center; gap: 5px; font-size: 11px; font-weight: 500;
  color: var(--ink-2); background: var(--surface-2); border: 1px solid var(--line-strong);
  border-radius: 999px; padding: 4px 10px; height: 30px; white-space: nowrap; }
.nav .tag::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: var(--ok); }
.nav-sep { width: 1px; height: 18px; background: var(--line-strong); margin: 0 2px; }
.nav-btn { display: inline-flex; align-items: center; gap: 6px; height: 32px; padding: 0 12px;
  border-radius: 999px; font-family: var(--sans); font-size: 12px; font-weight: 500;
  line-height: 1; white-space: nowrap; cursor: pointer; text-decoration: none;
  transition: background .15s ease, color .15s ease, border-color .15s ease; }
.nav-btn svg { width: 14px; height: 14px; flex-shrink: 0; }
.nav .nav-refresh { background: var(--surface); color: var(--ink); border: 1px solid var(--line-strong); box-shadow: none; }
.nav .nav-refresh:hover { background: var(--blue-soft); color: var(--blue); border-color: rgba(1, 106, 222, .35); }
.nav .nav-refresh.is-spinning svg { animation: nav-spin .7s linear infinite; }
@keyframes nav-spin { to { transform: rotate(360deg); } }
.nav .nav-exit { background: transparent; color: var(--ink-2); border: 1px solid transparent; }
.nav .nav-exit:hover { background: var(--bad-soft); color: var(--bad); border-color: rgba(209, 67, 67, .22); text-decoration: none; }
.login-wrap { min-height: calc(100vh - 160px); display: flex; align-items: center; justify-content: center; padding: 24px 0; }
.login-card { width: min(430px, 100%); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: 18px; padding: 34px 32px; box-shadow: var(--shadow-lg); }
.login-brand { font-size: 18px; font-weight: 700; margin-bottom: 22px; }
.login-brand::before { content: ""; display: inline-block; width: 9px; height: 9px; border-radius: 50%;
  margin-right: 9px; background: linear-gradient(135deg, var(--blue-2), var(--blue)); box-shadow: 0 0 0 4px rgba(1, 106, 222, .10); }
.login-brand small { font-family: var(--mono); font-size: 9px; letter-spacing: .16em; color: var(--blue); margin-left: 7px; }
.login-card h1 { font-size: 28px; margin-bottom: 6px; }
.login-card form { display: flex; flex-direction: column; gap: 14px; margin-top: 24px; }
.login-card label { display: flex; flex-direction: column; gap: 6px; font-size: 12px; color: var(--ink-2); }
.login-card input { width: 100%; padding: 10px 12px; }
.login-card button { width: 100%; padding: 11px; font-size: 13px; }
.login-error { background: var(--bad-soft); color: var(--bad); border: 1px solid rgba(209, 67, 67, .22);
  padding: 10px 12px; border-radius: 8px; font-size: 12px; margin-top: 14px; }
.login-note { margin-top: 16px; font-size: 11px; color: var(--muted); line-height: 1.6; }
.top { display: flex; align-items: flex-end; justify-content: space-between; gap: 16px; margin-bottom: 22px; }
.top h1::before { content: "OPS /"; display: block; font-family: var(--mono); font-size: 9px; letter-spacing: .2em;
  margin-bottom: 8px; background: linear-gradient(90deg, var(--blue-2), var(--blue)); -webkit-background-clip: text; background-clip: text; color: transparent; }
.top .muted { font-family: var(--mono); font-size: 10px; letter-spacing: .02em; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 14px; margin-bottom: 22px; }
.card { position: relative; overflow: hidden; display: flex; flex-direction: column; justify-content: center; gap: 5px;
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px; padding: 18px 18px 16px;
  box-shadow: var(--shadow); transition: transform .18s ease, box-shadow .18s ease; }
.card::before { content: ""; position: absolute; left: 14px; right: 14px; top: 0; height: 3px; border-radius: 0 0 3px 3px;
  background: linear-gradient(90deg, var(--blue-2), var(--blue)); opacity: .55; }
.card:first-child::before { opacity: 1; }
.card:hover { transform: translateY(-1px); box-shadow: var(--shadow-lg); }
.card .n { font-family: var(--mono); font-size: 28px; font-weight: 600; letter-spacing: -.04em; font-variant-numeric: tabular-nums; }
.card .k { font-size: 10px; letter-spacing: .08em; color: var(--ink-2); }
.cards a.card { color: var(--ink); text-decoration: none; }
.cards a.card:focus-visible, .home-details summary:focus-visible { outline: 2px solid var(--blue); outline-offset: 3px; }
.home-title { align-items: center; justify-content: flex-start; gap: 12px; margin-bottom: 16px; }
.home-title h1::before { display: none; }
.home-title > span { color: var(--muted); font: 11px var(--mono); }
.home-toolbar { position: relative; margin-bottom: 16px; padding: 10px 12px; background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: 12px; }
.home-period { display: flex; flex-wrap: wrap; gap: 2px; width: fit-content; max-width: calc(100% - 175px);
  padding: 3px; background: var(--surface-3); border-radius: 8px; }
.home-period a, .home-advanced > summary, .home-reset { display: inline-flex; align-items: center;
  min-height: 32px; padding: 5px 10px; border-radius: 6px; color: var(--ink-2); font-size: 12px; white-space: nowrap; text-decoration: none; }
.home-period a[aria-current="true"] { background: var(--blue-soft); color: var(--blue); font-weight: 700; }
.home-period a:hover, .home-advanced > summary:hover, .home-reset:hover { color: var(--blue); }
.home-period a:focus-visible, .home-advanced > summary:focus-visible, .home-reset:focus-visible {
  outline: 2px solid var(--blue); outline-offset: 2px; }
.home-advanced > summary { position: absolute; top: 13px; right: 62px; cursor: pointer;
  gap: 6px; list-style: none; border: 1px solid var(--line-strong); }
.home-advanced > summary::-webkit-details-marker { display: none; }
.home-advanced > summary::after { content: "▾"; }
.home-advanced[open] > summary::after { transform: rotate(180deg); }
.home-reset { position: absolute; top: 13px; right: 12px; }
form.home-filter-form { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) minmax(90px, 1fr) auto;
  align-items: end; margin: 12px 0 0; padding: 12px 0 2px; box-shadow: none; border: 0;
  border-top: 1px solid var(--line); border-radius: 0; animation: none; }
.home-filter-form :is(input, select) { width: 100%; min-height: 36px; }
.home-filter-form button { min-height: 36px; white-space: nowrap; }
.home-filter-state { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 10px; font-size: 12px; color: var(--ink-2); }
.home-filter-state span { padding: 3px 7px; border-radius: 5px; background: var(--surface-3); overflow-wrap: anywhere; }
.home-metrics .cards { grid-template-columns: repeat(4, minmax(0, 1fr)); margin-bottom: 16px; }
.home-metrics .card { min-height: 108px; justify-content: flex-start; }
.home-metrics .card::before { display: none; }
.home-metrics .card .k { order: -1; font-size: 12px; letter-spacing: normal; }
.home-metrics.has-failures .card:nth-child(3) .n { color: var(--bad); }
.home-panel { margin: 0 0 20px; padding: 14px 16px; background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: 12px; }
.home-panel-heading { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 8px 16px; margin: 0 0 10px; }
.home-panel-heading h2, .home-panel-heading p { margin: 0; }
.home-panel-links { display: flex; flex-wrap: wrap; gap: 8px 14px; font-size: 12px; }
.home-attention { margin: 0 0 10px; padding: 7px 10px; border-left: 2px solid var(--warn); background: var(--surface-3); }
.home-panel table { min-width: 450px; border-radius: 8px; box-shadow: none; }
.home-activity, .usage-charts { --home-users: #087569; --home-cost: #a83256; --home-open: #dadce0;
  --home-deepseek: #4d6bfe; --home-qwen: #615ced; --home-glm: #16a394; --home-other-model: #f29900; }
.charts.home-charts { grid-template-columns: minmax(0, 1fr); }
@media (min-width: 1120px) {
  .charts.home-charts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
.home-charts .chart-card { min-width: 0; padding: 15px 18px 12px; }
.home-chart-heading { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 4px 12px; }
.home-charts .chart-card h3 { font-size: 15px; }
.home-chart-heading .muted, .home-chart-note { font-size: 12px; }
.home-chart-note { margin: 6px 0 0; }
.home-charts .chart-legend { gap: 6px 10px; margin: 7px 0 9px; }
.home-charts .home-line-key { height: 2px; width: 13px; vertical-align: middle; background: var(--home-users); }
.home-charts .home-cost-key { background: var(--home-cost); }
.usage-charts .cache-chart { --line-color: #615ced; }
.usage-charts .cache-chart .home-line-key { background: var(--line-color); }
.home-charts .chart-scroll .chart-svg { min-width: 0; }
.home-charts .chart-svg text { font-size: 13px; }
.chart-day-link rect, .chart-day-target { fill: transparent; }
.chart-day-link:hover rect, .chart-day-link:focus-visible rect, .chart-day-target:hover { fill: var(--blue); fill-opacity: .08; }
.chart-day-link:focus-visible rect { stroke: var(--blue); stroke-width: 1; }
.home-details { margin: 8px 0 16px; }
.home-details summary { width: fit-content; cursor: pointer; padding: 5px 0; }
.home-details table { min-width: 640px; }
@media (max-width: 760px) {
  .home-toolbar { display: flow-root; padding-bottom: 8px; }
  .home-period { max-width: none; }
  .home-advanced { padding-top: 8px; }
  .home-advanced > summary { position: static; }
  .home-reset { position: static; float: right; margin-top: 8px; }
  .home-filter-form, .home-filter-state { clear: both; }
  form.home-filter-form { grid-template-columns: minmax(0, 1fr); }
  .home-metrics .cards { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .home-metrics .card { padding: 12px; }
  .home-charts .chart-scroll .chart-svg { min-width: 550px; }
}
.table-scroll { overflow-x: auto; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(360px, 1fr)); gap: 22px; }
.charts { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(520px, 100%), 1fr)); gap: 16px; margin-bottom: 6px; }
.chart-card { background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px;
  padding: 16px 16px 12px; box-shadow: var(--shadow); }
.chart-card h3 { font-size: 13px; margin: 0 0 2px; letter-spacing: -.01em; }
.chart-sub { font-size: 11px; color: var(--muted); margin-bottom: 10px; }
.chart-svg { width: 100%; height: auto; display: block; }
.chart-scroll { overflow-x: auto; }
.chart-scroll .chart-svg { min-width: 520px; }
.chart-legend { display: flex; flex-wrap: wrap; gap: 14px; margin-top: 8px; font-size: 11px; color: var(--ink-2); }
.chart-legend i { display: inline-block; width: 8px; height: 8px; border-radius: 2px; margin-right: 6px; }
.chart-empty { display: flex; align-items: center; justify-content: center; min-height: 160px; color: var(--muted); font-size: 12px; }
.chart-bars { display: flex; flex-direction: column; gap: 9px; padding: 8px 0 4px; }
.chart-bar-row { display: grid; grid-template-columns: minmax(72px, 38%) 1fr auto; align-items: center; gap: 10px; font-size: 12px; }
.chart-bar-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink-2); }
.chart-bar-track { height: 7px; border-radius: 4px; background: var(--surface-3); overflow: hidden; }
.chart-bar-fill { display: block; height: 100%; border-radius: 4px; }
.chart-bar-value { font-family: var(--mono); font-size: 10px; color: var(--ink-2); font-variant-numeric: tabular-nums; }
form.filters { display: flex; flex-wrap: wrap; gap: 12px; align-items: flex-start;
  position: relative; z-index: 5;
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px; padding: 14px 16px;
  margin-bottom: 22px; box-shadow: var(--shadow); }
form.filters label { display: flex; flex-direction: column; gap: 6px; font-size: 11px; color: var(--ink-2); }
form.list-filters { display: block; padding: 14px 16px 12px; }
.list-filter-period { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 16px;
  padding-bottom: 12px; margin-bottom: 12px; border-bottom: 1px solid var(--line); }
.list-filter-period:last-child { padding-bottom: 0; margin-bottom: 0; border-bottom: 0; }
.list-filter-period .presets { gap: 2px; padding: 3px; background: var(--surface-3); border-radius: 8px; }
.list-filter-period .presets a { padding: 6px 10px; border-radius: 6px; color: var(--ink-2); text-decoration: none; }
.list-filter-period .presets a:hover { color: var(--blue); }
.list-filter-period .presets a.active { background: var(--blue-soft); color: var(--blue); }
form.list-filters .list-filter-days { flex-direction: row; align-items: center; gap: 8px; }
.list-filter-days input { width: 76px; }
.list-filter-date { display: inline-flex; align-items: center; gap: 8px; padding: 5px 8px;
  border-radius: 6px; background: var(--blue-soft); color: var(--ink-2); font-size: 12px; }
.list-filter-fields { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 142px), 1fr));
  align-items: end; gap: 10px 12px; }
.list-filter-fields > * { min-width: 0; }
.list-filter-fields > label > :is(input:not([type="checkbox"]), select), .list-filter-fields .multi > summary { width: 100%; }
.list-filter-days input, .list-filter-fields > label > :is(input:not([type="checkbox"]), select), .list-filter-fields .multi > summary,
.list-filter-toggle, .list-filter-actions > * { min-height: 36px; }
.list-filter-fields .multi > summary { min-width: 0; max-width: none; padding-top: 9px; }
.list-filter-fields.user-filter-fields { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr) auto; }
.list-filter-fields.report-filter-fields { grid-template-columns: minmax(0, 2fr) minmax(0, 1fr); }
form.list-filters .list-filter-toggle { flex-direction: row; align-items: center; justify-self: start; gap: 7px;
  padding: 4px 6px; border-radius: 6px; cursor: pointer; font-size: 13px; white-space: nowrap; }
.list-filter-toggle:hover { background: var(--surface-2); }
.list-filter-toggle input { flex: none; width: 14px; height: 14px; margin: 0; padding: 0; accent-color: var(--blue); }
.list-filter-actions { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 8px; margin-left: auto; }
.list-filter-actions > * { display: inline-flex; align-items: center; justify-content: center; padding: 7px 12px; }
.list-filter-actions a { border: 1px solid var(--line-strong); border-radius: 8px; color: var(--ink-2); text-decoration: none; }
.list-filter-actions a:hover { background: var(--surface-2); color: var(--blue); }
.list-filter-actions button { background: var(--blue); box-shadow: none; }
.list-filter-actions button:hover { background: #0b5bd3; }
.list-filter-fields .multi-menu { width: 320px; min-width: 0; max-width: calc(100vw - 64px); }
@media (max-width: 800px) {
  .list-filter-fields .multi-menu { width: 100%; }
}
@media (max-width: 520px) {
  .list-filter-fields, .list-filter-fields.user-filter-fields, .list-filter-fields.report-filter-fields { grid-template-columns: minmax(0, 1fr); }
}
.filter-field { display: flex; flex-direction: column; gap: 6px; font-size: 11px; color: var(--ink-2); }
.multi { position: relative; }
.multi > summary { list-style: none; cursor: pointer; position: relative; min-width: 210px; max-width: 300px;
  padding: 8px 30px 8px 10px; background: #fff; border: 1px solid var(--line-strong); border-radius: 8px;
  font: 13px/1.2 var(--sans); color: var(--ink); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.multi > summary::-webkit-details-marker { display: none; }
.multi > summary::after { content: "▾"; position: absolute; right: 10px; top: 8px; color: var(--muted); }
.multi[open] > summary { border-color: var(--blue); box-shadow: 0 0 0 3px rgba(1, 106, 222, .10); }
.multi-menu { position: absolute; z-index: 40; top: calc(100% + 5px); left: 0; min-width: 320px; max-width: 420px;
  max-height: 380px; overflow: auto; background: #fff; border: 1px solid var(--line-strong);
  border-radius: 10px; box-shadow: var(--shadow-lg); padding: 8px; }
.multi-search { position: sticky; top: 0; z-index: 1; width: 100%; margin: 0 0 6px; padding: 7px 9px; font: 12px/1.2 var(--sans);
  border: 1px solid var(--line-strong); border-radius: 7px; background: #fff; color: var(--ink); }
.multi-search:focus { outline: none; border-color: var(--blue); box-shadow: 0 0 0 3px rgba(1, 106, 222, .10); }
.multi-head { display: flex; justify-content: space-between; align-items: center; padding: 2px 8px 8px; font-size: 10px; }
.multi-head a { font-size: 10px; }
.multi-status { padding: 0 8px 6px; font-size: 10px; color: var(--muted); }
.multi-menu .multi-option { display: flex; flex-direction: row; align-items: center; gap: 8px; padding: 7px 8px; border-radius: 6px;
  font-size: 12px; color: var(--ink-2); cursor: pointer; }
.multi-option:hover { background: var(--surface-3); }
.multi-option input { accent-color: var(--blue); }
.multi-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.multi-option .muted { margin-left: auto; font-size: 10px; }
input, select, button { font: 13px/1.2 var(--sans); padding: 8px 10px; border: 1px solid var(--line-strong); border-radius: 8px; background: #fff; color: var(--ink); }
input:focus, select:focus { outline: 3px solid rgba(1, 106, 222, .14); border-color: var(--blue); }
button { cursor: pointer; border: 0; border-radius: 8px; color: #fff; font-weight: 600;
  background: linear-gradient(135deg, var(--blue), #0b5bd3); box-shadow: 0 6px 16px rgba(1, 106, 222, .22); }
button:hover { background: linear-gradient(135deg, #0b5bd3, #014ea6); }
table { width: 100%; border-collapse: separate; border-spacing: 0; background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: 14px; overflow: hidden; font-size: 13px; box-shadow: var(--shadow); }
th, td { text-align: left; padding: 10px 12px; border-bottom: 1px solid var(--line); vertical-align: top; font-variant-numeric: tabular-nums; }
th { background: var(--surface-2); color: var(--ink-2); font-family: var(--mono); font-size: 9px; letter-spacing: .1em;
  text-transform: uppercase; font-weight: 600; white-space: nowrap; border-bottom: 1px solid var(--line-strong); }
tbody tr:last-child td { border-bottom: 0; }
tbody tr:nth-child(even) td { background: #fbfdff; }
tbody tr:hover td { background: var(--surface-3); }
tbody tr td.watch-cell { background: var(--watch-soft); box-shadow: inset 2px 0 0 var(--watch); }
tbody tr:hover td.watch-cell { background: #eae2ff; }
.watch-label { color: var(--watch); font-weight: 600; }
.watch-dot { display: inline-block; width: 5px; height: 5px; border-radius: 50%; background: var(--watch); box-shadow: 0 0 0 3px rgba(106, 75, 214, .14); margin-right: 6px; vertical-align: 1px; }
.nowrap { white-space: nowrap; }
.run-owner { width: 164px; min-width: 150px; max-width: 164px; overflow-wrap: anywhere; }
.run-owner strong { font-weight: 600; }
.run-owner .company { margin-top: 3px; color: var(--ink-2); font-size: 12px; }
.run-owner .muted { margin-top: 2px; font-size: 11px; }
.run-question { min-width: 300px; width: 40%; overflow-wrap: anywhere; }
.run-question .q { margin-top: 4px; }
.run-tools { max-width: 126px; overflow-wrap: anywhere; }
.diagnosis-tables.grid { grid-template-columns: repeat(auto-fit, minmax(min(400px, 100%), 1fr)); }
.diagnosis-tables > div { min-width: 0; overflow-x: auto; }
.q { color: var(--ink); }
.answer { color: var(--muted); font-size: 12px; margin-top: 3px; }
.badge { display: inline-block; padding: 3px 8px; border-radius: 999px; font-size: 10px; font-weight: 500; white-space: nowrap; border: 1px solid transparent; }
.ok { background: var(--ok-soft); color: var(--ok); border-color: rgba(31, 138, 91, .18); }
.bad { background: var(--bad-soft); color: var(--bad); border-color: rgba(209, 67, 67, .18); }
.run { background: var(--blue-soft); color: var(--blue); border-color: rgba(1, 106, 222, .18); }
.other { background: #eef2f6; color: var(--ink-2); border-color: var(--line-strong); }
.warn { background: var(--warn-soft); color: var(--warn); border-color: rgba(183, 121, 31, .18); }
.watch-badge { background: var(--watch-soft); color: var(--watch); border-color: rgba(106, 75, 214, .22); }
.msg { background: var(--surface); border: 1px solid var(--line-strong); border-left: 3px solid var(--line-strong);
  border-radius: 12px; padding: 14px 16px; margin-bottom: 10px; box-shadow: 0 4px 14px rgba(15, 42, 86, .04); }
.msg .who { font-family: var(--mono); font-size: 9px; letter-spacing: .05em; color: var(--muted); margin-bottom: 8px; }
.msg .body { white-space: pre-wrap; word-break: break-word; }
.msg.human { border-left-color: var(--blue); }
.msg.ai { border-left-color: var(--ok); }
.msg.tool { border-left-color: var(--warn); background: #fffdf7; }
.msg.error { border-left-color: var(--bad); background: #fff7f7; }
.msg.trace { border-left-color: var(--line-strong); background: var(--surface-2); }
details summary { cursor: pointer; color: var(--ink-2); font-size: 12px; }
pre { white-space: pre-wrap; word-break: break-word; background: var(--surface-2); padding: 10px; border-radius: 8px;
  font: 11px/1.5 var(--mono); color: var(--ink-2); }
.err { background: var(--bad-soft); border: 1px solid rgba(209, 67, 67, .22); color: var(--bad); padding: 12px 14px; border-radius: 10px; margin-bottom: 16px; }
.back { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin-bottom: 16px; font-size: 12px; color: var(--ink-2); }
.back-btn { display: inline-flex; align-items: center; gap: 5px; height: 30px; padding: 0 11px;
  border-radius: 999px; background: rgba(255, 255, 255, .9); color: var(--ink); font-size: 12px; font-weight: 500;
  border: 1px solid var(--line-strong); box-shadow: 0 1px 2px rgba(15, 42, 86, .04);
  transition: background .15s ease, color .15s ease, border-color .15s ease; }
.back-btn:hover { background: var(--blue-soft); color: var(--blue); border-color: rgba(1, 106, 222, .35); text-decoration: none; }
.back-btn svg { width: 14px; height: 14px; flex-shrink: 0; }
.crumb-trail { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.crumb-sep { color: var(--muted); opacity: .65; user-select: none; }
.crumb-link { color: var(--ink-2); font-weight: 500; }
.crumb-link:hover { color: var(--blue); text-decoration: none; }
.crumb-current { color: var(--ink); font-weight: 600; max-width: 420px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.trace { cursor: pointer; font: 10px var(--mono); color: var(--blue); border-bottom: 1px dashed rgba(1, 106, 222, .35); }
.hbar-wrap { background: #e6eef8; border-radius: 999px; height: 8px; overflow: hidden; min-width: 80px; }
.hbar { height: 8px; border-radius: 999px; }
label.inline { flex-direction: row; align-items: center; gap: 6px; }
.footer { margin-top: 48px; padding-top: 14px; border-top: 1px solid var(--line-strong);
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 16px; font-family: var(--mono); font-size: 9px;
  letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.nav-right { margin-left: auto; display: flex; align-items: center; gap: 6px; }
.presets { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; font-size: 11px; color: var(--muted); }
.presets a { color: var(--blue); }
.presets a.active { font-weight: 700; text-decoration: underline; }
.skip { position: absolute; left: -9999px; top: 12px; background: var(--surface); color: var(--ink);
  padding: 8px 12px; border-radius: 8px; box-shadow: var(--shadow); z-index: 100; }
.skip:focus { left: 16px; }
a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible {
  outline: 3px solid rgba(1, 106, 222, .25); outline-offset: 2px; }
@keyframes rise { from { opacity: 0; transform: translateY(7px); } to { opacity: 1; transform: none; } }
.top, .cards, form.filters, .grid, .charts, table, .msg { animation: rise .35s ease-out both; }
.cards .card:nth-child(2) { animation-delay: .03s; }
.cards .card:nth-child(3) { animation-delay: .06s; }
.cards .card:nth-child(4) { animation-delay: .09s; }
.cards .card:nth-child(5) { animation-delay: .12s; }
@media (max-width: 720px) {
  body { padding: 0 16px 48px; }
  .nav { top: 8px; gap: 12px; padding: 12px; }
  .nav .tag { display: none; }
  h1 { font-size: 26px; }
  .card .n { font-size: 24px; }
}
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
}
/* ADK-inspired split-pane conversation & waterfall workbench */
.tv-toolbar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px;
  padding: 10px 14px; margin: 14px 0 12px; background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: 12px; box-shadow: var(--shadow); font-size: 12px; }
.tv-toolbar-left, .tv-toolbar-right { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.tv-toggle { display: inline-flex; align-items: center; gap: 6px; color: var(--ink-2); cursor: pointer; user-select: none; }
.tv-toggle input { width: 14px; height: 14px; margin: 0; padding: 0; accent-color: var(--blue); }
.tv-btn-ghost { background: var(--surface-2); color: var(--ink-2); border: 1px solid var(--line-strong);
  box-shadow: none; padding: 5px 10px; border-radius: 8px; font-size: 12px; font-weight: 500; }
.tv-btn-ghost:hover { background: var(--blue-soft); color: var(--blue); border-color: rgba(1, 106, 222, .3); }
.tv-workbench { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(380px, 0.95fr); gap: 16px; align-items: start; }
.tv-workbench.is-collapsed { grid-template-columns: minmax(0, 1fr); }
.tv-workbench.is-collapsed .tv-inspector { display: none; }
.tv-chat-pane { min-width: 0; display: flex; flex-direction: column; gap: 16px; }
.tv-run-block { background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px;
  box-shadow: var(--shadow); overflow: hidden; }
.tv-run-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 12px;
  padding: 10px 14px; background: var(--surface-2); border-bottom: 1px solid var(--line-strong); }
.tv-run-title { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; font-size: 13px; }
.tv-run-id { font-family: var(--mono); font-size: 11px; color: var(--blue); background: var(--blue-soft);
  padding: 2px 6px; border-radius: 6px; }
.tv-run-meta { font-family: var(--mono); font-size: 11px; color: var(--muted); }
.tv-skill-pill { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 10px; font-weight: 500;
  background: var(--watch-soft); color: var(--watch); border: 1px solid rgba(106, 75, 214, .2); }
.tv-run-body { padding: 14px; display: flex; flex-direction: column; gap: 10px; }
.tv-msg { border: 1px solid var(--line-strong); border-radius: 12px; padding: 12px 14px; background: var(--surface);
  transition: border-color .15s ease, box-shadow .15s ease; cursor: pointer; }
.tv-msg:hover { border-color: rgba(1, 106, 222, .35); }
.tv-msg.is-selected, .tv-tool-chip.is-selected, .tv-inline-event.is-selected {
  border-color: var(--blue) !important; box-shadow: 0 0 0 3px rgba(1, 106, 222, .14) !important; }
.tv-msg.tv-human { background: #f4f9ff; border-color: #cfe3fb; border-left: 3px solid var(--blue); }
.tv-msg.tv-ai { background: var(--surface); border-left: 3px solid var(--ok); }
.tv-msg.tv-error { background: #fff7f7; border-color: rgba(209, 67, 67, .28); border-left: 3px solid var(--bad); }
.tv-msg.tv-subagent-msg { border-left-color: var(--watch); background: #faf8ff; }
.tv-msg-head { display: flex; flex-wrap: wrap; align-items: center; gap: 7px; margin-bottom: 7px; }
.tv-role { font-size: 11px; font-weight: 700; color: var(--ink-2); }
.tv-msg.tv-human .tv-role { color: var(--blue); }
.tv-msg.tv-ai .tv-role { color: var(--ok); }
.tv-msg.tv-error .tv-role { color: var(--bad); }
.tv-msg-meta { margin-left: auto; font-family: var(--mono); font-size: 10px; color: var(--muted); }
.tv-caller-pill, .tv-model-pill { font-family: var(--mono); font-size: 10px; padding: 1px 6px; border-radius: 5px;
  background: var(--surface-2); color: var(--ink-2); border: 1px solid var(--line-strong); }
.tv-msg-body { font-size: 13.5px; line-height: 1.62; color: var(--ink); word-break: break-word; }
.tv-text-seg { white-space: pre-wrap; }
.tv-code-wrap { position: relative; margin: 8px 0; }
.tv-code-lang { position: absolute; right: 8px; top: 6px; font-family: var(--mono); font-size: 9px;
  color: var(--muted); text-transform: uppercase; }
.tv-code { margin: 0; padding: 10px 12px; background: #f3f6fa; border: 1px solid var(--line-strong);
  border-radius: 8px; font: 11.5px/1.5 var(--mono); overflow-x: auto; white-space: pre; }
.tv-inline { font-family: var(--mono); font-size: 12px; padding: 1px 5px; border-radius: 4px;
  background: var(--surface-2); border: 1px solid var(--line); color: #0c4a8a; }
.tv-tags { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.tv-tag { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--blue-soft); color: var(--blue); }
.tv-tag-att { background: var(--surface-2); color: var(--ink-2); border: 1px solid var(--line-strong); }
.tv-trunc-note { margin-top: 8px; font-size: 11px; color: var(--blue); }
.tv-thinking { margin: 0 0 8px; padding: 7px 10px; background: var(--surface-2); border: 1px dashed var(--line-strong);
  border-radius: 8px; }
.tv-thinking summary { font-size: 12px; color: var(--ink-2); font-weight: 500; cursor: pointer; }
.tv-thinking-body { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--line);
  font-size: 12.5px; line-height: 1.55; color: var(--ink-2); }
.tv-tool-chips { display: flex; flex-wrap: wrap; gap: 7px; margin: 4px 0 8px; }
.tv-tool-chip { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; text-align: left;
  padding: 6px 10px; border-radius: 9px; background: #fffdf5; color: var(--ink);
  border: 1px solid rgba(183, 121, 31, .32); box-shadow: none; font: 12px/1.3 var(--sans); font-weight: 500; }
.tv-tool-chip:hover { background: var(--warn-soft); border-color: var(--warn); color: var(--ink); }
.tv-tool-chip.err { background: #fff6f6; border-color: rgba(209, 67, 67, .38); }
.tv-tool-chip.err:hover { background: var(--bad-soft); }
.tv-tool-chip.pending { background: var(--surface-2); border-color: var(--line-strong); }
.tv-chip-icon { font-family: var(--mono); font-weight: 700; font-size: 11px; color: var(--ok); }
.tv-tool-chip.err .tv-chip-icon { color: var(--bad); }
.tv-tool-chip.pending .tv-chip-icon { color: var(--muted); }
.tv-chip-name { font-family: var(--mono); font-size: 11.5px; font-weight: 600; color: var(--warn); white-space: nowrap; }
.tv-tool-chip.err .tv-chip-name { color: var(--bad); }
.tv-chip-sub { font-size: 10px; padding: 1px 5px; border-radius: 4px; background: var(--watch-soft); color: var(--watch); }
.tv-chip-args { font-family: var(--mono); font-size: 11px; color: var(--ink-2); overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap; max-width: 340px; }
.tv-chip-meta { font-family: var(--mono); font-size: 10px; color: var(--muted); white-space: nowrap; margin-left: 2px; }
.tv-orphan-tool { display: flex; }
.tv-inline-event { display: flex; align-items: center; gap: 8px; padding: 6px 10px; border-radius: 8px;
  background: var(--surface-2); border: 1px solid var(--line); font-size: 11.5px; color: var(--ink-2); cursor: pointer; }
.tv-inline-event:hover { border-color: rgba(1, 106, 222, .35); }
.tv-ev-tag { font-family: var(--mono); font-size: 10.5px; font-weight: 600; white-space: nowrap; }
.tv-ev-sum { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; min-width: 0; }
.tv-internal { display: none; }
.tv-workbench.show-internal .tv-internal { display: flex; }
.tv-workbench.show-internal article.tv-internal { display: block; }
/* Right Inspector */
.tv-inspector { position: sticky; top: 82px; max-height: calc(100vh - 102px); display: flex; flex-direction: column;
  background: var(--surface); border: 1px solid var(--line-strong); border-radius: 14px;
  box-shadow: var(--shadow); overflow: hidden; }
.tv-insp-tabs { display: flex; border-bottom: 1px solid var(--line-strong); background: var(--surface-2); padding: 6px 8px 0; gap: 4px; }
.tv-tab { background: transparent; color: var(--ink-2); box-shadow: none; border: 0; border-bottom: 2px solid transparent;
  border-radius: 8px 8px 0 0; padding: 7px 11px; font-size: 12px; font-weight: 600; }
.tv-tab:hover { background: rgba(1, 106, 222, .06); color: var(--blue); }
.tv-tab.active { background: var(--surface); color: var(--blue); border-bottom-color: var(--blue); }
.tv-insp-filters { display: flex; flex-wrap: wrap; gap: 5px; padding: 8px 10px; border-bottom: 1px solid var(--line); background: var(--surface); }
.tv-fchip { background: var(--surface-2); color: var(--ink-2); border: 1px solid var(--line-strong); box-shadow: none;
  border-radius: 999px; padding: 3px 9px; font-size: 11px; font-weight: 500; }
.tv-fchip:hover { color: var(--blue); border-color: rgba(1, 106, 222, .35); background: var(--blue-soft); }
.tv-fchip.active { background: var(--blue); color: #fff; border-color: var(--blue); }
.tv-insp-list { flex: 1 1 48%; min-height: 180px; overflow-y: auto; border-bottom: 1px solid var(--line-strong); }
.tv-panel { display: none; padding: 8px 10px; }
.tv-panel.active { display: block; }
.tv-wf-note { font-size: 11px; color: var(--muted); margin: 0 0 8px; }
.tv-wf-group { margin-bottom: 8px; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
.tv-wf-group-head { display: flex; align-items: center; gap: 8px; padding: 7px 10px; background: var(--surface-2);
  font-size: 11.5px; cursor: pointer; list-style: none; }
.tv-wf-group-head::-webkit-details-marker { display: none; }
.tv-wf-group-title { font-family: var(--mono); font-weight: 600; color: var(--ink); }
.tv-wf-group-meta { margin-left: auto; font-family: var(--mono); font-size: 10px; color: var(--muted); }
.tv-wf-list { display: flex; flex-direction: column; padding: 4px 0; }
.tv-wf-row { display: grid; grid-template-columns: minmax(130px, 46%) 1fr 48px; align-items: center; gap: 8px;
  width: 100%; padding: 5px 10px; background: transparent; color: var(--ink); border: 0; border-radius: 0;
  box-shadow: none; text-align: left; font: 11.5px/1.3 var(--sans); font-weight: 400; }
.tv-wf-row:hover { background: var(--surface-3); color: var(--ink); }
.tv-wf-row.is-selected { background: var(--blue-soft); }
.tv-wf-label { display: flex; align-items: center; gap: 5px; min-width: 0; }
.tv-wf-label.depth-2 { padding-left: 14px; }
.tv-wf-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tv-wf-seq { font-family: var(--mono); font-size: 9.5px; color: var(--muted); flex-shrink: 0; }
.tv-wf-track { position: relative; height: 10px; border-radius: 5px; background: var(--surface-2); overflow: hidden; }
.tv-wf-bar { position: absolute; top: 1px; bottom: 1px; min-width: 4px; border-radius: 4px; background: var(--blue); }
.tv-wf-bar.kind-human { background: #1f8a5b; }
.tv-wf-bar.kind-ai { background: #016ade; }
.tv-wf-bar.kind-tool { background: #d9822b; }
.tv-wf-bar.kind-subagent { background: #6a4bd6; }
.tv-wf-bar.kind-middleware { background: #1c9379; }
.tv-wf-bar.kind-context, .tv-wf-bar.kind-workspace, .tv-wf-bar.kind-trace { background: #7a8fa6; }
.tv-wf-bar.kind-error, .tv-wf-bar.is-err { background: var(--bad); }
.tv-wf-dur { font-family: var(--mono); font-size: 10px; color: var(--muted); text-align: right; white-space: nowrap; }
.tv-ev-dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; flex-shrink: 0; background: #7a8fa6; }
.tv-ev-dot.kind-human { background: #1f8a5b; }
.tv-ev-dot.kind-ai { background: #016ade; }
.tv-ev-dot.kind-tool { background: #d9822b; }
.tv-ev-dot.kind-subagent { background: #6a4bd6; }
.tv-ev-dot.kind-middleware { background: #1c9379; }
.tv-ev-dot.kind-error { background: var(--bad); }
.tv-ev-row { display: grid; grid-template-columns: 36px 86px 1fr auto; align-items: center; gap: 6px;
  width: 100%; padding: 6px 8px; border: 0; border-bottom: 1px solid var(--line); border-radius: 0;
  background: transparent; color: var(--ink); box-shadow: none; text-align: left; font: 11.5px/1.3 var(--sans); font-weight: 400; }
.tv-ev-row:hover { background: var(--surface-3); color: var(--ink); }
.tv-ev-row.is-selected { background: var(--blue-soft); }
.tv-ev-seq { font-family: var(--mono); font-size: 10px; color: var(--muted); }
.tv-ev-kind { display: inline-flex; align-items: center; gap: 4px; font-family: var(--mono); font-size: 10px;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.tv-ev-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink-2); }
.tv-ev-time { font-family: var(--mono); font-size: 10px; color: var(--muted); white-space: nowrap; }
.tv-run-item { padding: 8px 10px; border: 1px solid var(--line); border-radius: 9px; margin-bottom: 7px; cursor: pointer; }
.tv-run-item:hover { background: var(--surface-3); border-color: rgba(1, 106, 222, .3); }
.tv-run-item.is-current { border-left: 3px solid var(--blue); }
.tv-run-item-top { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; margin-bottom: 4px; }
.tv-run-item-stat { margin-left: auto; font-family: var(--mono); font-size: 10px; color: var(--muted); }
.tv-run-item-q { font-size: 12px; color: var(--ink); margin-bottom: 2px; }
.tv-run-item-err { margin-top: 4px; font-size: 11px; color: var(--bad); }
.tv-side-sec { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--line); }
.tv-side-sec h4 { margin: 0 0 6px; font-size: 12px; color: var(--ink-2); }
.tv-kv-row { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 5px 6px;
  font-size: 12px; border-radius: 6px; }
.tv-kv-btn { width: 100%; background: transparent; color: var(--ink); border: 0; box-shadow: none; font-weight: 400; text-align: left; }
.tv-kv-btn:hover { background: var(--surface-3); color: var(--blue); }
/* Inspector Event Detail */
.tv-detail { flex: 1 1 52%; min-height: 200px; display: flex; flex-direction: column; overflow: hidden; background: #fbfdff; }
.tv-detail-head { display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 8px 10px; border-bottom: 1px solid var(--line); background: var(--surface-2); }
.tv-detail-title { font-family: var(--mono); font-size: 11px; font-weight: 600; color: var(--ink);
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.tv-detail-actions { display: flex; align-items: center; gap: 4px; flex-shrink: 0; }
.tv-dtab, .tv-dcopy { background: var(--surface); color: var(--ink-2); border: 1px solid var(--line-strong);
  box-shadow: none; border-radius: 6px; padding: 3px 8px; font-size: 11px; font-weight: 500; }
.tv-dtab:hover, .tv-dcopy:hover { color: var(--blue); border-color: var(--blue); background: var(--blue-soft); }
.tv-dtab.active { background: var(--blue); color: #fff; border-color: var(--blue); }
.tv-detail-body { flex: 1; overflow-y: auto; padding: 10px; font-size: 12px; }
.tv-detail-sec { margin-bottom: 10px; }
.tv-detail-sec-label { font-family: var(--mono); font-size: 10px; letter-spacing: .06em; text-transform: uppercase;
  color: var(--muted); margin-bottom: 4px; }
.tv-detail-kv { display: grid; grid-template-columns: 96px 1fr; gap: 4px 8px; font-size: 11.5px; }
.tv-detail-kv dt { color: var(--muted); font-family: var(--mono); }
.tv-detail-kv dd { margin: 0; color: var(--ink); word-break: break-all; }
.tv-detail-body pre { margin: 4px 0 0; max-height: 360px; overflow: auto; }
.tv-loading { color: var(--blue); font-size: 11px; margin-bottom: 6px; }
@media (max-width: 1100px) {
  .tv-workbench { grid-template-columns: minmax(0, 1fr); }
  .tv-inspector { position: static; max-height: 760px; }
}
/* Frosted glass surface blending over the CeCeMate 3D letter nebula */
.card, .login-card, .home-toolbar, .home-panel, .chart-card, form.filters, table,
.msg, .scope-banner, .tv-toolbar, .tv-run-block, .tv-inspector {
  background: rgba(255, 255, 255, .88);
  backdrop-filter: blur(10px);
  -webkit-backdrop-filter: blur(10px);
}
tbody tr:nth-child(even) td { background: rgba(251, 253, 255, .68); }
tbody tr:hover td { background: rgba(240, 247, 255, .86); }
"""

BG_LETTERS_JS = r"""<script>
(() => {
  const canvas = document.getElementById('ops-bg-canvas');
  if (!canvas) return;
  const ctx = canvas.getContext('2d', { alpha: true });
  if (!ctx) return;

  const PALETTE = [
    [64, 134, 248],
    [98, 158, 255],
    [132, 138, 252],
    [156, 126, 252],
  ];
  const UNIQUE_GLYPHS = ['C', 'e', 'M', 'a', 't'];
  const BRAND_GLYPH_SEQ = [0, 1, 0, 1, 2, 3, 4, 1]; // C e C e M a t e
  const reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  let width = 0;
  let height = 0;
  let dpr = 1;
  let inputFocused = false;
  let rafId = 0;
  let lastTime = 0;

  const smoothFactor = (speed, dt) => 1 - Math.exp(-speed * dt);
  const peripheralSoften = (sx, sy) => {
    const nx = (sx - width * 0.5) / Math.max(1, width * 0.46);
    const ny = (sy - height * 0.5) / Math.max(1, height * 0.46);
    const d = Math.hypot(nx, ny);
    const t = Math.max(0, Math.min(1, (d - 0.32) / 0.68));
    const smooth = t * t * (3 - 2 * t);
    return 1 - smooth * 0.74;
  };

  const letters3d = {
    pointer: { x: 0, y: 0, tx: 0, ty: 0, active: false, presence: 0 },
    cam: { rotX: 0, rotY: 0, tRotX: 0, tRotY: 0 },
    calmFactor: 1,
    items: [],
    pulses: [],
    ripples: [],
    nextPulseAt: 0,
    atlas: null,
    cellPx: 64,

    paintAtlas() {
      const cell = this.cellPx;
      if (!this.atlas) {
        this.atlas = document.createElement('canvas');
        this.atlas.width = cell * UNIQUE_GLYPHS.length;
        this.atlas.height = cell * 5;
      }
      const a = this.atlas.getContext('2d');
      a.clearRect(0, 0, this.atlas.width, this.atlas.height);
      a.textAlign = 'center';
      a.textBaseline = 'middle';

      for (let row = 0; row < 5; row++) {
        const isNeutral = row === 0;
        const col = isNeutral ? [174, 189, 219] : PALETTE[row - 1];
        a.fillStyle = `rgb(${col[0]},${col[1]},${col[2]})`;
        for (let g = 0; g < UNIQUE_GLYPHS.length; g++) {
          const ch = UNIQUE_GLYPHS[g];
          const isUpper = ch === 'C' || ch === 'M';
          const weight = isNeutral ? 500 : 700;
          const fontSize = isUpper ? 34 : 31;
          a.font = `${weight} ${fontSize}px "SF Pro Display", "Segoe UI", -apple-system, BlinkMacSystemFont, sans-serif`;
          a.fillText(ch, (g + 0.5) * cell, (row + 0.5) * cell);
        }
      }
    },

    resize() {
      width = window.innerWidth;
      height = window.innerHeight;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);

      this.items = [];
      const spacing = width < 768 ? 50 : 56;
      const cols = Math.ceil((width * 1.16) / spacing);
      const rows = Math.ceil((height * 1.16) / spacing);
      const offX = ((cols - 1) * spacing) / 2;
      const offY = ((rows - 1) * spacing) / 2;

      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const stagger = (r % 2) * (spacing * 0.48);
          const bx = c * spacing - offX + stagger + (Math.random() - 0.5) * 14;
          const by = r * spacing - offY + (Math.random() - 0.5) * 14;
          const bz = (Math.random() - 0.5) * 190;
          const glyphIdx = BRAND_GLYPH_SEQ[(c + r * 3) % BRAND_GLYPH_SEQ.length];
          this.items.push({
            bx, by, bz,
            x: bx, y: by, z: bz,
            glyphIdx,
            tilt: (Math.random() - 0.5) * 0.16,
            baseTilt: (Math.random() - 0.5) * 0.14,
            pitch: 0,
            phase: Math.random() * Math.PI * 2,
            energy: 0,
            colorRow: ((c + r) % 4) + 1,
          });
        }
      }
      if (!this.pointer.active) {
        this.pointer.x = this.pointer.tx = width * 0.5;
        this.pointer.y = this.pointer.ty = height * 0.5;
      }
      this.paintAtlas();
    },

    render(now, dt) {
      if (!reducedMotion && now >= this.nextPulseAt && this.pulses.length < 2) {
        this.nextPulseAt = now + 4200 + Math.random() * 3400;
        const side = Math.random() < 0.5 ? -1 : 1;
        this.pulses.push({
          x: side * (width * (0.24 + Math.random() * 0.22)),
          y: (Math.random() - 0.5) * height * 0.65,
          radius: 0,
          maxRadius: 270,
          strength: 0.45,
        });
      }

      const ptrEase = smoothFactor(11, dt);
      this.pointer.x += (this.pointer.tx - this.pointer.x) * ptrEase;
      this.pointer.y += (this.pointer.ty - this.pointer.y) * ptrEase;
      this.pointer.presence += ((this.pointer.active ? 1 : 0) - this.pointer.presence) * smoothFactor(5, dt);

      const camEase = smoothFactor(2.8, dt);
      this.cam.rotX += (this.cam.tRotX - this.cam.rotX) * camEase;
      this.cam.rotY += (this.cam.tRotY - this.cam.rotY) * camEase;
      this.calmFactor += ((inputFocused ? 0.55 : 1) - this.calmFactor) * smoothFactor(4, dt);

      for (let i = this.ripples.length - 1; i >= 0; i--) {
        this.ripples[i].radius += 380 * dt;
        this.ripples[i].strength *= Math.exp(-2.3 * dt);
        if (this.ripples[i].strength < 0.02) this.ripples.splice(i, 1);
      }
      for (let i = this.pulses.length - 1; i >= 0; i--) {
        this.pulses[i].radius += 90 * dt;
        this.pulses[i].strength *= Math.exp(-0.92 * dt);
        if (this.pulses[i].strength < 0.02 || this.pulses[i].radius > this.pulses[i].maxRadius) {
          this.pulses.splice(i, 1);
        }
      }

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, canvas.width, canvas.height);

      const px = this.pointer.x - width * 0.5;
      const py = this.pointer.y - height * 0.5;
      const focusRadius = 250;
      const focusRadiusSq = focusRadius * focusRadius;
      const posEase = smoothFactor(5.8, dt);
      const rotEase = smoothFactor(5.0, dt);
      const energyEase = smoothFactor(5.6, dt);

      const cosY = Math.cos(this.cam.rotY);
      const sinY = Math.sin(this.cam.rotY);
      const cosX = Math.cos(this.cam.rotX);
      const sinX = Math.sin(this.cam.rotX);
      const halfW = width * 0.5;
      const halfH = height * 0.5;
      const focal = 760;
      const cell = this.cellPx;
      const baseDraw = 30;
      const halfDraw = baseDraw * 0.5;

      for (let i = 0; i < this.items.length; i++) {
        const p = this.items[i];
        const ambientZ = reducedMotion ? 0 : Math.sin(now * 0.00045 + p.bx * 0.0032 + p.by * 0.0032 + p.phase) * 11;
        let targetX = p.bx;
        let targetY = p.by;
        let targetZ = p.bz + ambientZ;
        let targetTilt = p.baseTilt + (reducedMotion ? 0 : Math.sin(now * 0.0005 + p.phase) * 0.06);
        let targetPitch = 0;
        let targetEnergy = 0;

        if (!reducedMotion && this.pointer.presence > 0.01) {
          const dx = p.bx - px;
          const dy = p.by - py;
          const distSq = dx * dx + dy * dy;
          if (distSq < focusRadiusSq) {
            const dist = Math.sqrt(distSq) || 0.001;
            const u = 1 - dist / focusRadius;
            const smooth = u * u * (3 - 2 * u) * this.pointer.presence;
            targetZ += smooth * 195 * this.calmFactor;
            targetX += ((dx / dist) * 24 - (dy / dist) * 8) * smooth * this.calmFactor;
            targetY += ((dy / dist) * 24 + (dx / dist) * 8) * smooth * this.calmFactor;
            targetTilt = Math.max(-0.34, Math.min(0.34, (dx / focusRadius) * 0.42 * smooth));
            targetPitch = Math.min(0.28, (dist / focusRadius) * 0.32 * smooth);
            targetEnergy = Math.max(targetEnergy, smooth * this.calmFactor);
          }
        }

        for (let k = 0; k < this.pulses.length; k++) {
          const pl = this.pulses[k];
          const d = Math.hypot(p.bx - pl.x, p.by - pl.y);
          const band = Math.abs(d - pl.radius);
          if (band < 75) {
            const w = Math.cos((band / 75) * Math.PI * 0.5) * pl.strength * this.calmFactor;
            targetZ += w * 75;
            targetEnergy = Math.max(targetEnergy, w * 0.62);
          }
        }

        for (let r = 0; r < this.ripples.length; r++) {
          const rp = this.ripples[r];
          const d = Math.hypot(p.bx - rp.x, p.by - rp.y);
          const band = Math.abs(d - rp.radius);
          if (band < 90) {
            const w = Math.cos((band / 90) * Math.PI * 0.5) * rp.strength;
            targetZ += w * 145;
            targetEnergy = Math.max(targetEnergy, w * 0.9);
          }
        }

        p.x += (targetX - p.x) * posEase;
        p.y += (targetY - p.y) * posEase;
        p.z += (targetZ - p.z) * posEase;
        p.tilt += (targetTilt - p.tilt) * rotEase;
        p.pitch += (targetPitch - p.pitch) * rotEase;
        p.energy += (targetEnergy - p.energy) * energyEase;

        const x1 = p.x * cosY - p.z * sinY;
        const z1 = p.z * cosY + p.x * sinY;
        const y2 = p.y * cosX - z1 * sinX;
        const z2 = z1 * cosX + p.y * sinX;
        const scale = focal / Math.max(140, focal - z2);
        const sx = halfW + x1 * scale;
        const sy = halfH + y2 * scale;

        if (sx < -40 || sx > width + 40 || sy < -40 || sy > height + 40) continue;

        const soften = peripheralSoften(sx, sy);
        const depthFactor = Math.max(0.28, Math.min(1.65, scale));
        const baseAlpha = 0.14 * depthFactor * (0.65 + 0.35 * soften);
        const litAlpha = Math.min(0.86, p.energy * 0.84 * soften);
        if (baseAlpha < 0.015 && litAlpha < 0.015) continue;

        const scY = scale * (0.88 + p.energy * 0.34) * dpr;
        const scX = scY * (1 - p.pitch * 0.35);
        const cosT = Math.cos(p.tilt);
        const sinT = Math.sin(p.tilt);
        ctx.setTransform(
          cosT * scX,
          sinT * scX,
          -sinT * scY,
          cosT * scY,
          sx * dpr,
          sy * dpr
        );

        const srcX = p.glyphIdx * cell;
        if (baseAlpha >= 0.015 && litAlpha < 0.7) {
          ctx.globalAlpha = baseAlpha * (1 - litAlpha * 0.7);
          ctx.drawImage(this.atlas, srcX, 0, cell, cell, -halfDraw, -halfDraw, baseDraw, baseDraw);
        }
        if (litAlpha >= 0.015) {
          ctx.globalAlpha = litAlpha;
          ctx.drawImage(this.atlas, srcX, p.colorRow * cell, cell, cell, -halfDraw, -halfDraw, baseDraw, baseDraw);
        }
      }
      ctx.globalAlpha = 1;
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    },
  };

  const loop = (now) => {
    const dt = lastTime ? Math.min(0.05, (now - lastTime) / 1000) : 0.016;
    lastTime = now;
    letters3d.render(now, dt);
    rafId = window.requestAnimationFrame(loop);
  };

  const start = () => {
    if (reducedMotion) {
      letters3d.render(performance.now(), 0.016);
      return;
    }
    if (!rafId) {
      lastTime = 0;
      rafId = window.requestAnimationFrame(loop);
    }
  };

  const stop = () => {
    if (rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = 0;
    }
  };

  let resizeTimer = 0;
  window.addEventListener('resize', () => {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(() => {
      letters3d.resize();
      if (reducedMotion) letters3d.render(performance.now(), 0.016);
    }, 120);
  });

  if (!reducedMotion) {
    window.addEventListener('pointermove', (e) => {
      const x = e.clientX;
      const y = e.clientY;
      const nx = (x / Math.max(1, width) - 0.5) * 2;
      const ny = (y / Math.max(1, height) - 0.5) * 2;
      letters3d.pointer.tx = x;
      letters3d.pointer.ty = y;
      letters3d.pointer.active = true;
      letters3d.cam.tRotY = nx * 0.055;
      letters3d.cam.tRotX = -ny * 0.045;
    }, { passive: true });

    window.addEventListener('pointerdown', (e) => {
      if (e.target && e.target.closest('input, textarea, select')) return;
      letters3d.ripples.push({
        x: e.clientX - width * 0.5,
        y: e.clientY - height * 0.5,
        radius: 0,
        strength: 0.9,
      });
    }, { passive: true });

    window.addEventListener('pointerleave', () => {
      letters3d.pointer.active = false;
      letters3d.cam.tRotX = 0;
      letters3d.cam.tRotY = 0;
    });

    document.addEventListener('focusin', (e) => {
      if (e.target && e.target.matches('input, textarea, select')) inputFocused = true;
    });
    document.addEventListener('focusout', () => {
      inputFocused = false;
    });
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) stop();
      else start();
    });
  }

  letters3d.resize();
  start();
})();
</script>"""

INSPECTOR_JS = r"""<script>
(() => {
  const dataNode = document.getElementById('ops-inspector-data');
  const workbench = document.getElementById('tv-workbench');
  if (!dataNode || !workbench) return;

  let payload = { thread_id: '', events: [] };
  try {
    payload = JSON.parse(dataNode.textContent || '{}');
  } catch (error) {
    return;
  }

  const threadId = payload.thread_id || '';
  const events = Array.isArray(payload.events) ? payload.events : [];
  const bySeq = new Map(events.map((ev) => [Number(ev.seq), ev]));
  const fullCache = new Map();

  const eventsList = document.getElementById('tv-events-list');
  const detailTitle = document.getElementById('tv-detail-title');
  const detailBody = document.getElementById('tv-detail-body');
  const copyBtn = document.getElementById('tv-detail-copy');
  const filtersBar = document.getElementById('tv-insp-filters');
  const showInternal = document.getElementById('tv-show-internal');
  const toggleThinking = document.getElementById('tv-toggle-thinking');
  const toggleInspector = document.getElementById('tv-toggle-inspector');

  let activeTab = 'trace';
  let activeFilter = 'all';
  let detailMode = 'structured';
  let selectedSeq = null;
  let thinkingExpanded = false;

  const setSelectedClass = (selector, attr, seq) => {
    document.querySelectorAll(selector).forEach((el) => {
      const match = Number(el.getAttribute(attr)) === seq;
      el.classList.toggle('is-selected', match);
    });
  };

  const renderEventsList = () => {
    if (!eventsList) return;
    eventsList.replaceChildren();
    const filtered = events.filter((ev) => activeFilter === 'all' || ev.kind === activeFilter);
    if (!filtered.length) {
      const empty = document.createElement('div');
      empty.className = 'muted';
      empty.style.padding = '12px';
      empty.textContent = '当前过滤条件下没有事件。';
      eventsList.appendChild(empty);
      return;
    }
    filtered.forEach((ev) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'tv-ev-row' + (Number(ev.seq) === selectedSeq ? ' is-selected' : '');
      btn.dataset.evSeq = String(ev.seq);

      const seqSpan = document.createElement('span');
      seqSpan.className = 'tv-ev-seq';
      seqSpan.textContent = `#${ev.seq}`;

      const kindSpan = document.createElement('span');
      kindSpan.className = 'tv-ev-kind';
      const dot = document.createElement('span');
      dot.className = `tv-ev-dot kind-${ev.kind}`;
      const kLabel = document.createElement('span');
      kLabel.textContent = ev.label;
      kindSpan.append(dot, kLabel);

      const textSpan = document.createElement('span');
      textSpan.className = 'tv-ev-text';
      textSpan.textContent = ev.summary || ev.event_type;

      const timeSpan = document.createElement('span');
      timeSpan.className = 'tv-ev-time';
      timeSpan.textContent = ev.offset_str || ev.ts_str || '';

      btn.append(seqSpan, kindSpan, textSpan, timeSpan);
      btn.addEventListener('click', () => selectEvent(Number(ev.seq), { scrollChat: true }));
      eventsList.appendChild(btn);
    });
  };

  const applyFilter = () => {
    document.querySelectorAll('[data-wf-seq]').forEach((row) => {
      const kind = row.getAttribute('data-wf-kind') || '';
      row.style.display = (activeFilter === 'all' || kind === activeFilter) ? '' : 'none';
    });
    renderEventsList();
  };

  const addSec = (parent, title, node) => {
    const sec = document.createElement('div');
    sec.className = 'tv-detail-sec';
    const lab = document.createElement('div');
    lab.className = 'tv-detail-sec-label';
    lab.textContent = title;
    sec.append(lab, node);
    parent.appendChild(sec);
  };

  const addPre = (parent, title, text) => {
    const pre = document.createElement('pre');
    pre.textContent = text;
    addSec(parent, title, pre);
  };

  const renderDetail = (ev, loadingFull = false) => {
    if (!detailBody || !detailTitle || !ev) return;
    detailTitle.textContent = `#${ev.seq} · ${ev.event_type} · ${ev.dt_str || ''}`;
    detailBody.replaceChildren();

    if (loadingFull) {
      const note = document.createElement('div');
      note.className = 'tv-loading';
      note.textContent = `内容较长（${ev.content_len} 字符），正在加载完整数据…`;
      detailBody.appendChild(note);
    }

    if (detailMode === 'raw') {
      const pre = document.createElement('pre');
      pre.textContent = ev.raw || '';
      detailBody.appendChild(pre);
      return;
    }

    const s = ev.structured || {};
    const dl = document.createElement('dl');
    dl.className = 'tv-detail-kv';
    const pairs = [
      ['event_type', ev.event_type],
      ['category', ev.category],
      ['caller', s.caller || ev.caller || 'main'],
      ['时间', `${ev.dt_str || ''} (${ev.ts_str || ''})`],
      ['大小', `${ev.content_len || 0} 字符`],
    ];
    if (s.model) pairs.push(['model', s.model]);
    if (s.tool_name) pairs.push(['tool', s.tool_name]);
    if (s.tool_call_id) pairs.push(['call_id', s.tool_call_id]);
    if (s.tool_status) pairs.push(['status', s.tool_status]);
    if (ev.duration_str) pairs.push(['估算耗时', ev.duration_str]);

    pairs.forEach(([k, v]) => {
      const dt = document.createElement('dt');
      dt.textContent = k;
      const dd = document.createElement('dd');
      dd.textContent = String(v ?? '');
      dl.append(dt, dd);
    });
    addSec(detailBody, '基本信息', dl);

    if (s.reasoning) {
      addPre(detailBody, 'Thinking / Reasoning', s.reasoning);
    }
    if (Array.isArray(s.tool_calls) && s.tool_calls.length) {
      s.tool_calls.forEach((call, idx) => {
        const header = `Tool Call #${idx + 1}: ${call.name}${call.id ? ` (${call.id})` : ''}`;
        addPre(detailBody, header, call.args || '{}');
      });
    }
    if (s.text) {
      addPre(detailBody, 'Content', s.text);
    }
    if (s.usage && Object.keys(s.usage).length) {
      addPre(detailBody, 'Token Usage', JSON.stringify(s.usage, null, 2));
    }
    if (Array.isArray(s.skill_usages) && s.skill_usages.length) {
      addPre(detailBody, 'Skills Loaded', JSON.stringify(s.skill_usages, null, 2));
    }
    if (s.metadata && Object.keys(s.metadata).length) {
      addPre(detailBody, 'Event Metadata', JSON.stringify(s.metadata, null, 2));
    }
  };

  const fetchFullEvent = async (seq) => {
    if (!threadId) return;
    if (fullCache.has(seq)) {
      if (selectedSeq === seq) renderDetail(fullCache.get(seq), false);
      return;
    }
    try {
      const resp = await fetch(`/api/threads/${encodeURIComponent(threadId)}/events/${seq}`);
      if (!resp.ok) throw new Error(String(resp.status));
      const full = await resp.json();
      const base = bySeq.get(seq) || {};
      const merged = { ...base, ...full, truncated: false };
      fullCache.set(seq, merged);
      bySeq.set(seq, merged);
      if (selectedSeq === seq) renderDetail(merged, false);
    } catch (error) {
      if (selectedSeq === seq) {
        const warn = document.createElement('div');
        warn.className = 'muted';
        warn.textContent = '完整内容加载失败，当前显示截断预览。';
        detailBody.prepend(warn);
      }
    }
  };

  const selectEvent = (seq, opts = {}) => {
    const ev = bySeq.get(seq);
    if (!ev) return;
    selectedSeq = seq;

    if (workbench.classList.contains('is-collapsed') && opts.openInspector) {
      workbench.classList.remove('is-collapsed');
      if (toggleInspector) {
        toggleInspector.textContent = '收起调试面板';
        toggleInspector.setAttribute('aria-expanded', 'true');
      }
    }

    setSelectedClass('[data-wf-seq]', 'data-wf-seq', seq);
    setSelectedClass('[data-ev-seq]', 'data-ev-seq', seq);
    setSelectedClass('[data-inspect-seq]', 'data-inspect-seq', seq);

    if (opts.scrollInspector) {
      const target = activeTab === 'events'
        ? document.querySelector(`[data-ev-seq="${seq}"]`)
        : document.querySelector(`[data-wf-seq="${seq}"]`);
      if (target) {
        const group = target.closest('details');
        if (group) group.open = true;
        target.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      }
    }
    if (opts.scrollChat) {
      const chatEl = document.querySelector(`.tv-chat-pane [data-inspect-seq="${seq}"]`);
      if (chatEl) {
        if (chatEl.classList.contains('tv-internal') && !workbench.classList.contains('show-internal')) {
          workbench.classList.add('show-internal');
          if (showInternal) showInternal.checked = true;
        }
        chatEl.scrollIntoView({ block: 'center', behavior: 'smooth' });
      }
    }

    renderDetail(ev, Boolean(ev.truncated));
    if (ev.truncated) fetchFullEvent(seq);
  };

  // Tabs
  document.querySelectorAll('.tv-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      activeTab = tab.dataset.tab || 'trace';
      document.querySelectorAll('.tv-tab').forEach((t) => {
        const on = t === tab;
        t.classList.toggle('active', on);
        t.setAttribute('aria-selected', on ? 'true' : 'false');
      });
      document.querySelectorAll('.tv-panel').forEach((p) => {
        p.classList.toggle('active', p.dataset.panel === activeTab);
      });
      if (filtersBar) {
        filtersBar.style.display = activeTab === 'runs' ? 'none' : '';
      }
    });
  });

  // Kind filter chips
  document.querySelectorAll('.tv-fchip').forEach((chip) => {
    chip.addEventListener('click', () => {
      activeFilter = chip.dataset.filter || 'all';
      document.querySelectorAll('.tv-fchip').forEach((c) => c.classList.toggle('active', c === chip));
      applyFilter();
    });
  });

  // Detail view mode switch
  document.querySelectorAll('.tv-dtab').forEach((btn) => {
    btn.addEventListener('click', () => {
      detailMode = btn.dataset.dmode || 'structured';
      document.querySelectorAll('.tv-dtab').forEach((b) => b.classList.toggle('active', b === btn));
      if (selectedSeq !== null) renderDetail(bySeq.get(selectedSeq), false);
    });
  });

  // Copy detail raw JSON
  if (copyBtn) {
    copyBtn.addEventListener('click', async () => {
      if (selectedSeq === null) return;
      const ev = bySeq.get(selectedSeq);
      if (!ev) return;
      try {
        await navigator.clipboard.writeText(ev.raw || '');
        const prev = copyBtn.textContent;
        copyBtn.textContent = '已复制';
        setTimeout(() => { copyBtn.textContent = prev; }, 1200);
      } catch (error) {
        copyBtn.textContent = '复制失败';
      }
    });
  }

  // Waterfall row click
  document.querySelectorAll('[data-wf-seq]').forEach((row) => {
    row.addEventListener('click', () => {
      selectEvent(Number(row.getAttribute('data-wf-seq')), { scrollChat: true });
    });
  });

  // Left chat pane click (delegated so tool chips take precedence over parent article)
  workbench.addEventListener('click', (event) => {
    if (event.target.closest('summary, a, .tv-inspector')) return;
    const chip = event.target.closest('[data-inspect-seq]');
    if (!chip) return;
    const seq = Number(chip.getAttribute('data-inspect-seq'));
    if (!Number.isNaN(seq)) {
      selectEvent(seq, { scrollInspector: true, openInspector: true });
    }
  });

  // Runs tab jump
  document.querySelectorAll('[data-jump-run]').forEach((item) => {
    item.addEventListener('click', (event) => {
      if (event.target.closest('a')) return;
      const rid = item.getAttribute('data-jump-run');
      const section = document.getElementById(`run-${rid}`);
      if (section) section.scrollIntoView({ block: 'start', behavior: 'smooth' });
    });
  });

  // Toolbar toggles
  if (showInternal) {
    showInternal.addEventListener('change', () => {
      workbench.classList.toggle('show-internal', showInternal.checked);
    });
  }
  if (toggleThinking) {
    toggleThinking.addEventListener('click', () => {
      thinkingExpanded = !thinkingExpanded;
      document.querySelectorAll('.tv-thinking').forEach((d) => { d.open = thinkingExpanded; });
      toggleThinking.textContent = thinkingExpanded ? '收起全部思考' : '展开全部思考';
    });
  }
  if (toggleInspector) {
    toggleInspector.addEventListener('click', () => {
      const collapsed = workbench.classList.toggle('is-collapsed');
      toggleInspector.textContent = collapsed ? '展开调试面板' : '收起调试面板';
      toggleInspector.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
    });
  }

  renderEventsList();
  if (events.length) {
    selectEvent(Number(events[0].seq), {});
  }
})();
</script>"""


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def pretty_json(value: Any) -> str:
    try:
        return json.dumps(value, ensure_ascii=False, indent=2, default=str)
    except (TypeError, ValueError):
        return str(value)


def clip(value: Any, limit: int = 160) -> str:
    text_value = "" if value is None else str(value)
    text_value = " ".join(text_value.split())
    if len(text_value) <= limit:
        return text_value
    return text_value[:limit] + "…"


def fmt_dt(value: Any) -> str:
    if not isinstance(value, datetime):
        return "—"
    return value.astimezone(TZ).strftime("%m-%d %H:%M")


def fmt_day(value: Any) -> str:
    if isinstance(value, (datetime, date)):
        return value.strftime("%m-%d")
    return str(value)


def fmt_duration(start: Any, end: Any) -> str:
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        return "—"
    seconds = max(0, int((end - start).total_seconds()))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def fmt_seconds(value: Any) -> str:
    try:
        seconds = max(0, int(float(value or 0)))
    except (TypeError, ValueError):
        return "—"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def fmt_tokens(value: Any) -> str:
    try:
        number = int(value or 0)
    except (TypeError, ValueError):
        return "—"
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f}M"
    if number >= 1_000:
        return f"{number / 1_000:.1f}K"
    return str(number)


def fmt_pct(part: Any, total: Any) -> str:
    try:
        p = float(part or 0)
        t = float(total or 0)
    except (TypeError, ValueError):
        return "—"
    if t <= 0:
        return "—"
    return f"{p / t * 100:.1f}%"


def fmt_relative(value: Any) -> str:
    if not isinstance(value, datetime):
        return "—"
    now = datetime.now(TZ)
    seconds = max(0, int((now - value.astimezone(TZ)).total_seconds()))
    if seconds < 60:
        return "刚刚"
    if seconds < 3600:
        return f"{seconds // 60} 分钟前"
    if seconds < 86_400:
        return f"{seconds // 3600} 小时前"
    if seconds < 7 * 86_400:
        return f"{seconds // 86_400} 天前"
    return fmt_dt(value)


def query_pairs(params: dict[str, Any]) -> list[tuple[str, str]]:
    """Flatten a filter dict, expanding list values into repeated parameters."""
    pairs: list[tuple[str, str]] = []
    for key, value in params.items():
        if value is None or value == "":
            continue
        if isinstance(value, (list, tuple)):
            pairs.extend((key, str(item)) for item in value if item not in (None, ""))
        else:
            pairs.append((key, str(value)))
    return pairs


def filter_period(days: int, params: dict[str, Any], path: str, day_filter: str = "") -> str:
    base = {key: value for key, value in params.items() if key != "days" and value is not None and value != ""}
    links = []
    for value, label in ((1, "近 1 天"), (7, "近 7 天"), (30, "近 30 天")):
        attrs = ' class="active" aria-current="true"' if days == value else ""
        query = urlencode(query_pairs(base) + [("days", value)])
        links.append(f'<a href="?{esc(query)}"{attrs}>{label}</a>')
    scope = urlencode(query_pairs({key: base.get(key) for key in ("view", "org")}))
    reset_href = f"{path}?{scope}" if scope else path
    return f"""
  <div class="list-filter-period" role="group" aria-label="时间范围与筛选操作">
    <span class="presets">{"".join(links)}</span>
    <label class="list-filter-days">自定义天数<input name="days" type="number" min="1" max="{MAX_DAYS}" value="{days}" required></label>
    {day_filter}
    <div class="list-filter-actions">
      <a href="{esc(reset_href)}">重置筛选</a>
      <button type="submit">应用筛选</button>
    </div>
  </div>"""


def clamp_days(days: int) -> int:
    return max(1, min(MAX_DAYS, days))


def like(value: str) -> str:
    return f"%{value.strip()}%"


def origin_label(value: Any) -> str:
    return {"schedule": "定时任务", "im_channel": "IM", "github": "GitHub", "extension": "扩展", "mcp_notification": "MCP"}.get(str(value or ""), "Web")


def status_badge(status: Any) -> str:
    value = str(status or "unknown")
    if value == "success":
        cls = "ok"
    elif value in {"error", "timeout", "interrupted"}:
        cls = "bad"
    elif value in {"pending", "running"}:
        cls = "run"
    else:
        cls = "other"
    label = {"success": "成功", "error": "失败", "timeout": "超时", "interrupted": "中断", "pending": "排队", "running": "运行中"}.get(value, value)
    return f'<span class="badge {cls}">{esc(label)}</span>'


def error_box(exc: Exception) -> str:
    return f'<div class="err"><b>查询失败</b><br>{esc(type(exc).__name__)}: {esc(exc)}<br><span class="muted">请检查数据库连接、VPN 或 statement_timeout。</span></div>'


def hbar(value: Any, maximum: Any, color: str = "var(--blue)", width: int = 140) -> str:
    try:
        v = float(value or 0)
        m = float(maximum or 0)
    except (TypeError, ValueError):
        v, m = 0.0, 0.0
    pct = 0 if m <= 0 else max(2, min(100, int(v / m * 100)))
    return f'<div class="hbar-wrap" style="width:{width}px;display:inline-block;vertical-align:middle"><div class="hbar" style="width:{pct}%;background:{color}"></div></div>'


def stacked_bar(ok: int, bad: int, width: int = 140) -> str:
    total = max(1, int(ok) + int(bad))
    ok_pct = int(ok) / total * 100
    bad_pct = int(bad) / total * 100
    return f'<div class="hbar-wrap" style="width:{width}px;display:flex"><div class="hbar" style="width:{ok_pct}%;background:var(--ok)"></div><div class="hbar" style="width:{bad_pct}%;background:var(--bad)"></div></div>'


NAV_ITEMS = [
    ("trends", "/", "首页"),
    ("runs", "/runs", "运行记录"),
    ("users", "/users", "用户"),
    ("skills", "/skills", "技能使用"),
    ("abnormal", "/abnormal", "异常排查"),
    ("usage", "/usage", "用量与成本"),
]


_ICON_REFRESH = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>'
)
_ICON_LOGOUT = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/>'
    '<polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/></svg>'
)
_ICON_BACK = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
    '<path d="M19 12H5"/><path d="m12 19-7-7 7-7"/></svg>'
)


def breadcrumb_bar(back_href: str, back_label: str, trail: list[tuple[str, str | None]]) -> str:
    """Render a pill back button paired with a structured breadcrumb trail."""
    parts: list[str] = []
    for idx, (label, href) in enumerate(trail):
        if idx > 0:
            parts.append('<span class="crumb-sep" aria-hidden="true">/</span>')
        if href:
            parts.append(f'<a class="crumb-link" href="{esc(href)}">{esc(label)}</a>')
        else:
            parts.append(f'<span class="crumb-current" title="{esc(label)}">{esc(label)}</span>')
    trail_html = f'<span class="crumb-trail">{"".join(parts)}</span>' if parts else ""
    return (
        '<nav class="back" aria-label="返回与位置">'
        f'<a class="back-btn" href="{esc(back_href)}">{_ICON_BACK}<span>{esc(back_label)}</span></a>'
        f"{trail_html}"
        "</nav>"
    )


def nav(
    active: str = "",
    org: bool = False,
    all_href: str = "/",
    org_href: str = "/?org=1",
) -> str:
    links = []
    for key, href, label in NAV_ITEMS:
        target = f"{href}?org=1" if org else href
        attrs = ' class="active" aria-current="page"' if key == active else ""
        links.append(f'<a href="{target}"{attrs}>{label}</a>')
    env = f" · {ENV}" if ENV else ""
    all_class = ' class="active"' if not org else ""
    org_class = ' class="active"' if org else ""
    return (
        '<nav class="nav" aria-label="主导航">'
        '<span class="brand">CeCeMate<span class="brand-sub">OPS</span></span>'
        '<span class="scope" role="group" aria-label="监控范围">'
        f'<a href="{esc(all_href)}"{all_class}>全部用户</a>'
        f'<a href="{esc(org_href)}"{org_class}>{esc(ORG_LABEL)}</a>'
        "</span>"
        f'<span class="tabs">{"".join(links)}</span>'
        f'<span class="nav-right"><span class="tag" title="当前为只读数据库视图">只读{esc(env)}</span>'
        f'<button type="button" class="nav-btn nav-refresh" onclick="this.classList.add(\'is-spinning\');location.reload()" aria-label="刷新数据" title="重新加载当前页数据">{_ICON_REFRESH}<span>刷新</span></button>'
        '<span class="nav-sep" aria-hidden="true"></span>'
        f'<a class="nav-btn nav-exit" href="/logout" title="退出运营台登录">{_ICON_LOGOUT}<span>退出</span></a></span>'
        "</nav>"
    )


def shell(
    title: str,
    body: str,
    active: str = "",
    show_nav: bool = True,
    show_footer: bool = True,
    org: bool = False,
    org_note: str = "",
    all_href: str = "/",
    org_href: str = "/?org=1",
) -> HTMLResponse:
    nav_html = nav(active, org, all_href, org_href) if show_nav else ""
    banner = ""
    if org and show_nav:
        note = f" · {esc(org_note)}" if org_note else ""
        banner = f'<div class="scope-banner"><span class="dot"></span>当前范围 <b>{esc(ORG_LABEL)}</b> · {esc(ORG_COMPANY)}{note}<a href="{esc(all_href)}">查看全部 →</a></div>'
    footer_html = (
        f'<footer class="footer"><span>DeerFlow Ops · read-only{f" · {esc(ENV)}" if ENV else ""}</span><span>页面生成 {datetime.now(TZ).strftime("%Y-%m-%d %H:%M")} · 聚合缓存 ≤60 秒 · 成本为估算，≥ 含未定价模型</span></footer>'
        if show_footer
        else ""
    )
    return HTMLResponse(
        f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{esc(title)}</title>
<style>{CSS}</style>
</head>
<body>
<canvas id="ops-bg-canvas" aria-hidden="true"></canvas>
<a class="skip" href="#main">跳到主要内容</a>
<div class="wrap">
{nav_html}
<main id="main">{banner}{body}</main>
{footer_html}
</div>
<script>
document.addEventListener('click', async (event) => {{
  const target = event.target.closest('[data-copy]');
  if (!target) return;
  try {{
    await navigator.clipboard.writeText(target.dataset.copy);
    const previous = target.textContent;
    target.textContent = '已复制';
    setTimeout(() => {{ target.textContent = previous; }}, 1200);
  }} catch (error) {{
    target.textContent = target.dataset.copy;
  }}
}});
document.addEventListener('click', (event) => {{
  document.querySelectorAll('details.multi[open]').forEach((node) => {{
    if (!node.contains(event.target)) node.open = false;
  }});
}});
(() => {{
  const list = document.querySelector('[data-company-options]');
  const values = document.querySelector('[data-company-values]');
  const summary = document.querySelector('[data-company-summary]');
  const status = document.querySelector('[data-company-status]');
  const search = document.querySelector('[data-company-search]');
  const dataNode = document.getElementById('company-initial');
  if (!list || !values || !summary || !status || !search || !dataNode) return;
  let initial = [];
  try {{
    initial = JSON.parse(dataNode.textContent || '[]');
  }} catch (error) {{
    initial = [];
  }}
  const total = Number(status.dataset.companyTotal || 0);
  const selected = new Set(initial.filter((item) => item.selected).map((item) => item.name));
  const counts = new Map(initial.map((item) => [item.name, item.count]));
  let timer = 0;
  let request = 0;

  const syncHidden = () => {{
    values.replaceChildren();
    selected.forEach((name) => {{
      const input = document.createElement('input');
      input.type = 'hidden';
      input.name = 'company';
      input.value = name;
      values.appendChild(input);
    }});
    if (selected.size === 0) summary.textContent = '全部公司';
    else if (selected.size === 1) summary.textContent = [...selected][0];
    else summary.textContent = `已选 ${{selected.size}} 家公司`;
  }};

  const render = (items) => {{
    list.replaceChildren();
    if (!items.length) {{
      const empty = document.createElement('div');
      empty.className = 'muted';
      empty.style.padding = '8px';
      empty.textContent = '没有可选公司';
      list.appendChild(empty);
      return;
    }}
    items.forEach((item) => {{
      const label = document.createElement('label');
      label.className = 'multi-option';
      const box = document.createElement('input');
      box.type = 'checkbox';
      box.dataset.company = item.name;
      box.checked = selected.has(item.name);
      box.addEventListener('change', () => {{
        if (box.checked) selected.add(item.name);
        else selected.delete(item.name);
        counts.set(item.name, item.count);
        syncHidden();
      }});
      const name = document.createElement('span');
      name.className = 'multi-name';
      name.textContent = item.name;
      const count = document.createElement('span');
      count.className = 'muted';
      count.textContent = String(item.count);
      label.append(box, name, count);
      list.appendChild(label);
    }});
  }};

  const withSelected = (results) => {{
    const seen = new Set();
    const items = [];
    selected.forEach((name) => {{
      items.push({{ name, count: counts.get(name) || 0 }});
      seen.add(name);
    }});
    results.forEach((item) => {{
      if (!seen.has(item.name)) {{
        items.push(item);
        seen.add(item.name);
      }}
    }});
    return items;
  }};

  const runSearch = async (query) => {{
    const seq = ++request;
    status.textContent = '搜索中…';
    try {{
      const response = await fetch(`/api/companies?q=${{encodeURIComponent(query)}}`);
      if (!response.ok) throw new Error(String(response.status));
      const payload = await response.json();
      if (seq !== request) return;
      const results = Array.isArray(payload.items) ? payload.items : [];
      results.forEach((item) => counts.set(item.name, item.count));
      render(withSelected(results));
      status.textContent = payload.total > results.length
        ? `找到 ${{payload.total}} 家，显示前 ${{results.length}} 家`
        : `找到 ${{payload.total}} 家`;
    }} catch (error) {{
      if (seq !== request) return;
      status.textContent = '搜索失败，请重试';
    }}
  }};

  search.addEventListener('input', () => {{
    request += 1;
    window.clearTimeout(timer);
    const query = search.value.trim();
    timer = window.setTimeout(() => {{
      if (!query) {{
        render(withSelected(initial));
        status.textContent = `Top 15 · 输入关键词搜索全部 ${{total}} 家`;
      }} else {{
        runSearch(query);
      }}
    }}, 250);
  }});
  search.addEventListener('keydown', (event) => {{
    if (event.key === 'Enter') event.preventDefault();
  }});

  render(initial);
  syncHidden();
}})();
</script>
{INSPECTOR_JS}
{BG_LETTERS_JS}
</body>
</html>""",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "X-Robots-Tag": "noindex, nofollow",
            "Referrer-Policy": "no-referrer",
        },
    )


def cards_row(items: list[str]) -> str:
    return f'<div class="cards">{"".join(items)}</div>'


def kpi(label: str, value: Any, note: str = "", href: str = "") -> str:
    note_html = f'<div class="muted">{esc(note)}</div>' if note else ""
    content = f'<div class="n">{esc(value)}</div><div class="k">{esc(label)}</div>{note_html}'
    if href:
        return f'<a class="card" href="{esc(href)}">{content}</a>'
    return f'<div class="card">{content}</div>'
