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
.wrap { max-width: 1560px; margin: 0 auto; }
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
.nav .tag { font-family: var(--mono); font-size: 9px; letter-spacing: .12em; color: var(--blue);
  background: var(--blue-soft); border: 1px solid rgba(1, 106, 222, .16); border-radius: 999px; padding: 4px 9px; }
.nav-exit { font-family: var(--mono); font-size: 9px; letter-spacing: .08em; color: var(--muted); }
.nav-exit:hover { color: var(--bad); text-decoration: none; }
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
.home-activity { --home-users: #087569; --home-cost: #a83256; --home-open: #93a5bb;
  --home-deepseek: #1973cb; --home-qwen: #7545ae; --home-glm: #1c9379; --home-other-model: #58708f; }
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
  .list-filter-fields, .list-filter-fields.user-filter-fields { grid-template-columns: minmax(0, 1fr); }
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
.back { margin-bottom: 16px; font-family: var(--mono); font-size: 10px; letter-spacing: .04em; }
.trace { cursor: pointer; font: 10px var(--mono); color: var(--blue); border-bottom: 1px dashed rgba(1, 106, 222, .35); }
.hbar-wrap { background: #e6eef8; border-radius: 999px; height: 8px; overflow: hidden; min-width: 80px; }
.hbar { height: 8px; border-radius: 999px; }
label.inline { flex-direction: row; align-items: center; gap: 6px; }
.footer { margin-top: 48px; padding-top: 14px; border-top: 1px solid var(--line-strong);
  display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 16px; font-family: var(--mono); font-size: 9px;
  letter-spacing: .08em; text-transform: uppercase; color: var(--muted); }
.nav-right { margin-left: auto; display: flex; align-items: center; gap: 8px; }
.nav-refresh { padding: 5px 10px; border-radius: 999px; background: var(--surface); color: var(--blue);
  border: 1px solid var(--line-strong); box-shadow: none; font-size: 11px; font-weight: 600; }
.nav-refresh:hover { background: var(--blue-soft); border-color: var(--blue); }
.presets { display: flex; flex-wrap: wrap; gap: 7px; align-items: center; font-size: 11px; color: var(--muted); }
.presets a { color: var(--blue); }
.presets a.active { font-weight: 700; text-decoration: underline; }
.presets .sep { color: var(--line-strong); }
.presets .reset { color: var(--muted); }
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
"""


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


def day_presets(days: int, params: dict[str, Any], reset_href: str | None = "/", *, presets: tuple[tuple[int, str], ...] = ((1, "今天"), (7, "7天"), (30, "30天"))) -> str:
    base = {key: value for key, value in params.items() if key != "days" and value is not None and value != ""}
    links = []
    for value, label in presets:
        attrs = ' class="active" aria-current="true"' if days == value else ""
        query = urlencode(query_pairs(base) + [("days", value)])
        links.append(f'<a href="?{esc(query)}"{attrs}>{label}</a>')
    if reset_href is not None:
        if base.get("org"):
            separator = "&" if "?" in reset_href else "?"
            reset_href = f"{reset_href}{separator}org=1"
        links.append(f'<span class="sep">·</span><a class="reset" href="{esc(reset_href)}">重置</a>')
    return f'<span class="presets">{"".join(links)}</span>'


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
        f'<span class="nav-right"><span class="tag">READ ONLY{esc(env)}</span>'
        '<a class="nav-exit" href="/logout">退出</a>'
        '<button type="button" class="nav-refresh" onclick="location.reload()" aria-label="刷新数据">刷新</button></span>'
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
