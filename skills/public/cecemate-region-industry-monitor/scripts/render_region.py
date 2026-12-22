"""Deterministic offline HTML renderer with inline SVG charts and automated compliance gate."""

from __future__ import annotations

import argparse
import base64
import html
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from report_data import extract_investors, read_json, write_json

SKILL_ROOT = Path(__file__).resolve().parent.parent
VISUALS_DIR = SKILL_ROOT / "assets" / "visuals"
CSS_PATH = VISUALS_DIR / "report.css"


def _asset_data_uri(filename: str) -> str:
    """Read a local static visual asset and return a self-contained data URI."""
    path = VISUALS_DIR / filename
    if not path.is_file():
        return ""
    ext = path.suffix.lower()
    mime = {
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".svg": "image/svg+xml",
        ".webp": "image/webp",
    }.get(ext, "application/octet-stream")
    b64 = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"

# G2 + Mod 2 + Mod 7 + AI/meta compliance gate
FORBIDDEN_WORDS = (
    "MCP",
    "API",
    "endpoint",
    "工具调用",
    "子代理",
    "AI生成",
    "AI撰写",
    "大模型生成",
    "语言模型",
    "本报告由",
    "数据缺失",
    "接口未返回",
    "暂无数据",
    "无法获取",
    "有待补充",
    # Advisory / meta forbidden words ("应加快" checked via regex (?<!相)应加快 below)
    "建议",
    "应当",
    "举措",
    "抓手",
    # G2: banned negative qualitative words
    "偏弱",
    "薄弱",
    "最薄",
    "偏薄",
    "塔身薄",
    "短板",
    "是明显短板",
    "存在显著不足",
    "单极",
    "独大",
    "依赖型结构",
    "量质错位",
    "错位",
    # Mod 2 & Mod 7: banned legacy taxonomy/internal terms
    "一级分段",
    "新华特色产业链",
    "SELECTED",
    "平台产业链库",
)
FORBIDDEN_PERIOD_WORDS = ("本期", "本季度", "本月", "截至发稿")
CN_NUMS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")


class FigCounter:
    def __init__(self) -> None:
        self.n = 0
        self.records: list[tuple[int, str, str]] = []

    def next(self, title: str, source: str = "中经社行业洞察") -> tuple[int, str]:
        self.n += 1
        self.records.append((self.n, title, source))
        return self.n, f"<i>图表 {self.n}</i>{html.escape(title)}"


def _region_level_labels(region_level: Any, contrast_type: Any = None) -> tuple[str, str]:
    """1209(1): Return (kpi_subtitle, chart_level_tag); prefer actual contrast_type (e.g. 城市级 for municipalities)."""
    ct = str(contrast_type or "").strip()
    lv = ct or str(region_level or "").strip()
    if lv == "城市级":
        return "城市级对标", "城市级"
    if lv in ("地级市", "市级"):
        return "地级市对标", "地级市"
    if lv in ("省级", "直辖市"):
        return "省级区域对标", "省级"
    return "区县级对标", "区县级"


def _esc(val: Any) -> str:
    return html.escape(str(val)) if val is not None else "—"


def _fmt_num(val: Any, *, digits: int = 0) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    if digits == 0:
        return f"{int(round(val)):,}"
    return f"{val:,.{digits}f}"


def _fmt_pct(val: Any, *, digits: int = 1) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    return f"{val:.{digits}f}%"


def _fmt_score_grade(score: Any, grade: Any = None) -> str:
    """Mod 6 & Mod 20: Format as 90.21(A), 2 decimals, no space before paren; score-only if no grade."""
    if not isinstance(score, (int, float)):
        return "—"
    s = f"{score:.2f}"
    g = str(grade or "").strip()
    return f"{s}({g})" if g else s


def _fmt_tags(tags: list[Any] | None) -> str:
    """Mod 11: Join with '、'; truncate >3 tags to '前 3 个 + 等'."""
    cleaned = [str(t).strip() for t in (tags or []) if str(t).strip()]
    if not cleaned:
        return "—"
    if len(cleaned) > 3:
        return "、".join(cleaned[:3]) + "等"
    return "、".join(cleaned)


def _fmt_investors(investors: list[Any] | None) -> str:
    """Mod 15: Full names; show first 2 + '等 N 家' when > 2."""
    cleaned = [str(x).strip() for x in (investors or []) if str(x).strip()]
    if not cleaned:
        return "—"
    if len(cleaned) > 2:
        return f"{cleaned[0]}、{cleaned[1]}等 {len(cleaned)} 家"
    return "、".join(cleaned)


def _bar_rows(items: list[tuple[str, float, str]], *, bar_class: str = "p") -> str:
    if not items:
        return ""
    vmax = max((v for _, v, _ in items), default=0.0) or 1.0
    parts = []
    for label, val, disp in items:
        pct = max(2.0, min(100.0, (val / vmax) * 100.0)) if val > 0 else 0.0
        parts.append(
            f'<div class="bar-row">'
            f'<div class="lb">{_esc(label)}</div>'
            f'<div class="tr"><i class="{bar_class}" style="width:{pct:.1f}%"></i></div>'
            f'<div class="vl">{disp}</div>'
            f"</div>"
        )
    return "".join(parts)


def _svg_bar_chart(
    points: list[tuple[str, float]],
    *,
    unit: str = "",
    color: str = "#016ade",
    w: int = 520,
    h: int = 220,
) -> str:
    if not points:
        return ""
    # 1209(5): pad_r >= 52px so end value labels never clip; X-axis step-2 when > 5 points; font-size >= 10px
    # Reserve 14% top headroom (ch * 0.86) so bar-top labels always sit cleanly above the tallest bar
    pad_l, pad_r, pad_t, pad_b = 58, 52, 30, 38
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    vmax = max((v for _, v in points), default=0.0) or 1.0
    step = cw / max(1, len(points))
    bw = min(36.0, step * 0.56)

    parts = [
        f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>',
    ]
    plot_h = ch * 0.86
    for i in range(5):
        gy = pad_t + ch - plot_h * (4 - i) / 4
        gv = vmax * (4 - i) / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(
            f'<text x="{pad_l - 6}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv:,.1f}</text>'
        )
    if unit:
        parts.append(f'<text x="{pad_l}" y="15" font-size="10.5" fill="#465061">单位：{html.escape(unit)}</text>')
    x_step = 2 if len(points) > 5 else 1
    for idx, (lbl, val) in enumerate(points):
        bh = (val / vmax) * plot_h if val > 0 else 0.0
        x = pad_l + idx * step + (step - bw) / 2
        y = pad_t + ch - bh
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>')
        if idx % x_step == 0 or idx == len(points) - 1:
            parts.append(
                f'<text x="{x + bw / 2:.1f}" y="{y - 5:.1f}" text-anchor="middle" font-size="10" fill="#1a2230">{val:,.1f}</text>'
            )
            parts.append(
                f'<text x="{x + bw / 2:.1f}" y="{pad_t + ch + 18}" text-anchor="middle" font-size="10" fill="#465061">{html.escape(lbl)}</text>'
            )
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _svg_combo_bar_line_chart(
    points: list[tuple[str, float, int]],
    *,
    bar_label: str = "融资金额（亿元）",
    line_label: str = "融资事件数（次）",
    bar_color: str = "#489fff",
    line_color: str = "#0b4ea2",
    w: int = 760,
    h: int = 190,
) -> str:
    """Mod 13 & 14: Dual-axis 5-year VC financing trend (compact wide aspect ratio, bar=amount 亿元 + line=events 次)."""
    if not points:
        return ""
    pad_l, pad_r, pad_t, pad_b = 56, 54, 26, 30
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    plot_h = ch * 0.84
    max_amt = max((amt for _, amt, _ in points), default=0.0) or 1.0
    max_cnt = max((cnt for _, _, cnt in points), default=0) or 1
    step = cw / max(1, len(points))
    bw = min(54.0, step * 0.46)

    parts = [
        # Legend & Y-axis titles (tight above plot area)
        f'<rect x="{pad_l}" y="7" width="10" height="10" rx="2" fill="{bar_color}"/>',
        f'<text x="{pad_l + 15}" y="16" font-size="10.5" fill="#465061">{html.escape(bar_label)}</text>',
        f'<line x1="{w - pad_r - 125}" y1="12" x2="{w - pad_r - 109}" y2="12" stroke="{line_color}" stroke-width="2"/>',
        f'<circle cx="{w - pad_r - 117}" cy="12" r="3" fill="{line_color}"/>',
        f'<text x="{w - pad_r - 103}" y="16" font-size="10.5" fill="#465061">{html.escape(line_label)}</text>',
        f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>',
    ]
    for i in range(5):
        gy = pad_t + ch - plot_h * (4 - i) / 4
        gv_amt = max_amt * (4 - i) / 4
        gv_cnt = int(round(max_cnt * (4 - i) / 4))
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv_amt:,.1f}</text>')
        parts.append(f'<text x="{w - pad_r + 8}" y="{gy + 3.5:.1f}" text-anchor="start" font-size="10" fill="#8b94a3">{gv_cnt:,}</text>')

    line_coords: list[tuple[float, float, int]] = []
    for idx, (yr, amt, cnt) in enumerate(points):
        cx = pad_l + idx * step + step / 2
        bh = (amt / max_amt) * plot_h if amt > 0 else 0.0
        bx = cx - bw / 2
        by = pad_t + ch - bh
        parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{bar_color}" opacity="0.88"/>')
        parts.append(
            f'<text x="{cx:.1f}" y="{by - 5:.1f}" text-anchor="middle" font-size="10" fill="#282b2e">{amt:,.1f}</text>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{pad_t + ch + 18}" text-anchor="middle" font-size="10.5" fill="#465061">{html.escape(yr)}</text>'
        )
        ly = pad_t + ch - ((cnt / max_cnt) * plot_h if cnt > 0 else 0.0)
        line_coords.append((cx, ly, cnt))

    if len(line_coords) >= 2:
        d_path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y, _) in enumerate(line_coords))
        parts.append(f'<path d="{d_path}" fill="none" stroke="{line_color}" stroke-width="2.2"/>')
    for x, y, cnt in line_coords:
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="#fff" stroke="{line_color}" stroke-width="2"/>')
        parts.append(
            f'<text x="{x:.1f}" y="{y - 8:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="{line_color}">{cnt}次</text>'
        )
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block;max-width:780px;margin:0 auto;">{"".join(parts)}</svg>'


def _svg_line_chart(
    labels: list[str],
    series: list[tuple[str, list[float | None], str]],
    *,
    unit: str = "",
    w: int = 520,
    h: int = 220,
) -> str:
    if not labels or not series:
        return ""
    vals = [v for _, pts, _ in series for v in pts if isinstance(v, (int, float))]
    if not vals:
        return ""

    # Detect extreme scale divergence between 2 series (e.g. gross margin 68% vs net margin -26176%) -> auto dual Y-axis
    use_dual_y = False
    s0_vals = [v for v in series[0][1] if isinstance(v, (int, float))] if len(series) >= 1 else []
    s1_vals = [v for v in series[1][1] if isinstance(v, (int, float))] if len(series) == 2 else []
    if len(series) == 2 and s0_vals and s1_vals:
        s0_span = max(1.0, max(s0_vals) - min(0.0, min(s0_vals)))
        s1_span = max(1.0, max(s1_vals) - min(0.0, min(s1_vals)))
        if max(s0_span, s1_span) > min(s0_span, s1_span) * 10.0:
            use_dual_y = True

    def _range_of(vlist: list[float]) -> tuple[float, float, float]:
        lo = min(0.0, min(vlist))
        hi = max(vlist) or 1.0
        if hi <= lo:
            hi = lo + 1.0
        return lo, hi, hi - lo

    if use_dual_y:
        l_min, l_max, l_span = _range_of(s0_vals)
        r_min, r_max, r_span = _range_of(s1_vals)
        l_ticks = [f"{l_max - l_span * i / 4:.1f}" for i in range(5)]
        r_ticks = [f"{r_max - r_span * i / 4:.1f}" for i in range(5)]
        pad_l = max(56, max(len(t) for t in l_ticks) * 6 + 16)
        pad_r = max(58, max(len(t) for t in r_ticks) * 6 + 18)
    else:
        l_min, l_max, l_span = _range_of(vals)
        r_min, r_max, r_span = l_min, l_max, l_span
        l_ticks = [f"{l_max - l_span * i / 4:.1f}" for i in range(5)]
        r_ticks = []
        pad_l = max(56, max(len(t) for t in l_ticks) * 6 + 16)
        pad_r = 52

    pad_t, pad_b = 30, 38
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    n = max(1, len(labels) - 1)

    parts = [f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>']
    for i in range(5):
        gy = pad_t + ch * i / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 6}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{l_ticks[i]}</text>')
        if use_dual_y:
            parts.append(f'<text x="{w - pad_r + 6}" y="{gy + 3.5:.1f}" text-anchor="start" font-size="10" fill="{series[1][2]}">{r_ticks[i]}</text>')

    lx = pad_l
    for s_idx, (name, _, col) in enumerate(series):
        disp_name = f"{name}（{'右轴' if s_idx == 1 else '左轴'}）" if use_dual_y else name
        parts.append(f'<rect x="{lx}" y="8" width="9" height="9" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{lx + 13}" y="16" font-size="10.5" fill="#465061">{html.escape(disp_name)}</text>')
        lx += 14 + len(disp_name) * 11 + 12
    if unit:
        parts.append(f'<text x="{w - pad_r}" y="16" text-anchor="end" font-size="10.5" fill="#465061">单位：{html.escape(unit)}</text>')

    x_step = 2 if len(labels) > 5 else 1
    for i, lbl in enumerate(labels):
        x = pad_l + (i / n) * cw if len(labels) > 1 else pad_l + cw / 2
        if i % x_step == 0 or i == len(labels) - 1:
            parts.append(f'<text x="{x:.1f}" y="{pad_t + ch + 18}" text-anchor="middle" font-size="10" fill="#465061">{html.escape(lbl)}</text>')

    for s_idx, (_, pts, col) in enumerate(series):
        s_lo, s_sp = (r_min, r_span) if (use_dual_y and s_idx == 1) else (l_min, l_span)
        coords = []
        for i, v in enumerate(pts):
            if not isinstance(v, (int, float)):
                continue
            x = pad_l + (i / n) * cw if len(labels) > 1 else pad_l + cw / 2
            y = pad_t + ch - ((v - s_lo) / s_sp) * ch
            coords.append((x, y, v))
        if len(coords) >= 2:
            d = " ".join(f"{'M' if idx == 0 else 'L'}{x:.1f},{y:.1f}" for idx, (x, y, _) in enumerate(coords))
            parts.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        for x, y, _ in coords:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.8" fill="{col}"/>')
        if coords:
            ex, ey, ev = coords[-1]
            dy = -7 if s_idx == 0 else 13
            parts.append(
                f'<text x="{ex:.1f}" y="{max(pad_t + 10, min(pad_t + ch - 2, ey + dy)):.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="{col}">{ev:.1f}</text>'
            )
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _svg_stage_timeline(nodes: list[dict[str, Any]], *, w: int = 720, h: int = 176) -> str:
    """v9.0 Ch1(2): Horizontal industry development stage timeline SVG with safe margins and multi-line wrapping."""
    valid = [n for n in (nodes or []) if isinstance(n, dict) and n.get("stage") and n.get("period")][:5]
    if len(valid) < 2:
        return ""
    pad_x = max(92, min(115, int(w / (len(valid) * 2 + 1))))
    cw = w - pad_x * 2
    cy = 58
    colors = ["#489fff", "#1178e9", "#016ade", "#0b4ea2", "#5c8ed6"]
    parts = [f'<line x1="{pad_x}" y1="{cy}" x2="{w - pad_x}" y2="{cy}" stroke="#cfd6e0" stroke-width="3" stroke-linecap="round"/>']
    step = cw / max(1, len(valid) - 1)
    chars_per_line = 11 if len(valid) <= 3 else 9
    for i, node in enumerate(valid):
        cx = pad_x + i * step
        col = colors[i % len(colors)]
        period = str(node.get("period") or "")[:14]
        stage = str(node.get("stage") or "")[:12]
        ev_raw = str(node.get("event") or "").strip()
        lines: list[str] = []
        while ev_raw and len(lines) < 3:
            if len(ev_raw) <= chars_per_line:
                lines.append(ev_raw)
                ev_raw = ""
            elif len(lines) == 2:
                lines.append(ev_raw[: chars_per_line - 1] + "…")
                ev_raw = ""
            else:
                lines.append(ev_raw[:chars_per_line])
                ev_raw = ev_raw[chars_per_line:]
        parts.append(f'<circle cx="{cx:.1f}" cy="{cy}" r="7" fill="#fff" stroke="{col}" stroke-width="3"/>')
        parts.append(f'<text x="{cx:.1f}" y="{cy - 24}" text-anchor="middle" font-size="11.5" font-weight="700" fill="{col}">{html.escape(stage)}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{cy - 10}" text-anchor="middle" font-size="10" fill="#8b94a3">{html.escape(period)}</text>')
        if lines:
            tspans = "".join(
                f'<tspan x="{cx:.1f}" dy="{"0" if li == 0 else "15"}">{html.escape(ln)}</tspan>'
                for li, ln in enumerate(lines)
            )
            parts.append(f'<text x="{cx:.1f}" y="{cy + 24}" text-anchor="middle" font-size="10.5" fill="#1a2230">{tspans}</text>')
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _svg_scale_trend_forecast(points: list[dict[str, Any]], *, unit: str = "亿元", w: int = 760, h: int = 195) -> str:
    """v9.0 Ch1(3): Scale trend SVG with compact aspect ratio (supports both full-width and 2-col figgrid), solid historical + dashed forecast ('E')."""
    valid = []
    for p in (points or []):
        if isinstance(p, dict) and p.get("year") and isinstance(p.get("value"), (int, float)) and p["value"] > 0:
            valid.append((str(p["year"]), float(p["value"]), bool(p.get("is_forecast"))))
    if len(valid) < 2:
        return ""
    pad_l, pad_r, pad_t, pad_b = (54, 22, 26, 30) if w <= 480 else (58, 44, 26, 30)
    cw, ch = w - pad_l - pad_r, h - pad_t - pad_b
    plot_h = ch * 0.84
    vmax = max(v for _, v, _ in valid) or 1.0
    step = cw / max(1, len(valid))
    bw = min(44.0 if w <= 480 else 48.0, step * 0.44)
    parts = [
        f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>',
        f'<text x="{pad_l}" y="15" font-size="10.5" fill="#465061">单位：{html.escape(unit)}（虚线及 E 标注为机构预测）</text>',
    ]
    for i in range(5):
        gy = pad_t + ch - plot_h * (4 - i) / 4
        gv = vmax * (4 - i) / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv:,.1f}</text>')
    coords = []
    for idx, (yr, val, is_f) in enumerate(valid):
        cx = pad_l + idx * step + step / 2
        bh = (val / vmax) * plot_h
        by = pad_t + ch - bh
        fill_col = "#7bb8f5" if is_f else "#016ade"
        dash = ' stroke-dasharray="4 3" stroke="#016ade" fill-opacity="0.35"' if is_f else ""
        parts.append(f'<rect x="{cx - bw / 2:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{fill_col}"{dash}/>')
        lbl_yr = f"{yr}E" if is_f and not yr.endswith("E") else yr
        parts.append(f'<text x="{cx:.1f}" y="{by - 5:.1f}" text-anchor="middle" font-size="10" fill="#282b2e">{val:,.1f}</text>')
        parts.append(f'<text x="{cx:.1f}" y="{pad_t + ch + 18}" text-anchor="middle" font-size="10" fill="#465061">{html.escape(lbl_yr)}</text>')
        coords.append((cx, by, is_f))
    for i in range(len(coords) - 1):
        x1, y1, _ = coords[i]
        x2, y2, f2 = coords[i + 1]
        sdash = ' stroke-dasharray="5 4"' if f2 else ""
        parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#0b4ea2" stroke-width="2"{sdash}/>')
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block;max-width:780px;margin:0 auto;">{"".join(parts)}</svg>'


def _svg_donut_chart(segments: list[dict[str, Any]], *, w: int = 440) -> str:
    """v9.0 Ch1(3): Compact global regional market share donut SVG (1:1 in 2-col figgrid, capped when solo)."""
    import math

    valid = [
        (str(s.get("name") or ""), float(s["pct"]))
        for s in (segments or [])
        if isinstance(s, dict) and s.get("name") and isinstance(s.get("pct"), (int, float)) and s["pct"] > 0
    ][:6]
    if len(valid) < 2:
        return ""
    total = sum(v for _, v in valid) or 100.0
    n_seg = len(valid)
    h = max(172, 26 + n_seg * 24 + 22)
    cx, cy, r_out, r_in = 92.0, h / 2.0, 66.0, 38.0
    colors = ["#016ade", "#1178e9", "#489fff", "#7bb8f5", "#a9d1fa", "#0b4ea2"]
    parts = []
    angle = -math.pi / 2
    legend_top = cy - (n_seg * 24) / 2.0 + 16.0
    for i, (name, val) in enumerate(valid):
        sweep = (val / total) * 2 * math.pi
        end_a = angle + sweep
        large = 1 if sweep > math.pi else 0
        x1, y1 = cx + r_out * math.cos(angle), cy + r_out * math.sin(angle)
        x2, y2 = cx + r_out * math.cos(end_a), cy + r_out * math.sin(end_a)
        x3, y3 = cx + r_in * math.cos(end_a), cy + r_in * math.sin(end_a)
        x4, y4 = cx + r_in * math.cos(angle), cy + r_in * math.sin(angle)
        col = colors[i % len(colors)]
        d_arc = f"M{x1:.1f},{y1:.1f} A{r_out},{r_out} 0 {large},1 {x2:.1f},{y2:.1f} L{x3:.1f},{y3:.1f} A{r_in},{r_in} 0 {large},0 {x4:.1f},{y4:.1f} Z"
        parts.append(f'<path d="{d_arc}" fill="{col}" stroke="#fff" stroke-width="1.5"/>')
        ly = legend_top + i * 24
        parts.append(f'<rect x="192" y="{ly - 9:.1f}" width="11" height="11" rx="2" fill="{col}"/>')
        parts.append(f'<text x="209" y="{ly:.1f}" font-size="11" fill="#282b2e">{html.escape(name)}</text>')
        parts.append(f'<text x="{w - 14}" y="{ly:.1f}" text-anchor="end" font-size="11" font-weight="600" fill="#0b4ea2">{val:.1f}%</text>')
        angle = end_a
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block;max-width:540px;margin:0 auto;">{"".join(parts)}</svg>'


def _svg_hbar_chart(items: list[dict[str, Any]], *, unit: str = "%", w: int = 440) -> str:
    """v9.0 Ch1(3): Compact domestic competitive pattern horizontal bar SVG with dynamic height."""
    valid = [
        (str(it.get("name") or "")[:14], float(it["value"]))
        for it in (items or [])
        if isinstance(it, dict) and it.get("name") and isinstance(it.get("value"), (int, float)) and it["value"] > 0
    ][:6]
    if len(valid) < 2:
        return ""
    vmax = max(v for _, v in valid) or 1.0
    pad_l, pad_r, pad_t = 124, 62, 16
    row_h = 28.0
    h = max(120, int(pad_t + len(valid) * row_h + 12))
    cw = w - pad_l - pad_r
    parts = []
    for i, (name, val) in enumerate(valid):
        y = pad_t + i * row_h
        bw = (val / vmax) * cw
        col = "#016ade" if i == 0 else ("#1178e9" if i == 1 else "#489fff")
        parts.append(f'<text x="{pad_l - 8}" y="{y + 14:.1f}" text-anchor="end" font-size="10.5" fill="#282b2e">{html.escape(name)}</text>')
        parts.append(f'<rect x="{pad_l}" y="{y + 3:.1f}" width="{bw:.1f}" height="15" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{pad_l + bw + 6:.1f}" y="{y + 14:.1f}" font-size="10.5" font-weight="600" fill="#0b4ea2">{val:.1f}{html.escape(unit)}</text>')
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block;max-width:540px;margin:0 auto;">{"".join(parts)}</svg>'


def _render_ptree(tree: dict[str, Any]) -> str:
    l1_list = tree.get("下级节点") or []
    if not l1_list:
        return ""
    shown_l1 = l1_list[:6]
    cols_html = []
    for l1 in shown_l1:
        l1_name = l1.get("节点名称") or ""
        l1_cnt = _fmt_num(l1.get("企业数量"))
        rows = []
        leaf_count = 0
        extra_count = 0
        extra_sum = 0
        for l2 in l1.get("下级节点") or []:
            l2_kids = l2.get("下级节点") or []
            tri = '<span class="tri">▾</span>' if l2_kids else ""
            rows.append(
                f'<div class="tn d1"><span class="nm">{tri}{_esc(l2.get("节点名称"))}</span>'
                f'<span class="num">{_fmt_num(l2.get("企业数量"))}</span></div>'
            )
            for l3 in l2_kids:
                l3_kids = l3.get("下级节点") or []
                if leaf_count >= 12 and not l3_kids:
                    extra_count += 1
                    extra_sum += int(l3.get("企业数量") or 0)
                    continue
                tri3 = '<span class="tri">▾</span>' if l3_kids else ""
                rows.append(
                    f'<div class="tn d2"><span class="nm">{tri3}{_esc(l3.get("节点名称"))}</span>'
                    f'<span class="num">{_fmt_num(l3.get("企业数量"))}</span></div>'
                )
                if not l3_kids:
                    leaf_count += 1
                for l4 in l3_kids[:6]:
                    if leaf_count >= 12:
                        extra_count += 1
                        extra_sum += int(l4.get("企业数量") or 0)
                        continue
                    rows.append(
                        f'<div class="tn d3"><span class="nm">{_esc(l4.get("节点名称"))}</span>'
                        f'<span class="num">{_fmt_num(l4.get("企业数量"))}</span></div>'
                    )
                    leaf_count += 1
        if extra_count > 0:
            rows.append(
                f'<div class="tn d2"><span class="nm">其余 {extra_count} 个节点合计</span>'
                f'<span class="num">{_fmt_num(extra_sum)}</span></div>'
            )
        cols_html.append(
            f'<div class="ptree-col">'
            f'<div class="ptree-hd">{_esc(l1_name)}<b>{l1_cnt} 家</b></div>'
            f'<div class="ptree-th"><span>产业节点</span><span>企业数</span></div>'
            f'<div class="ptree-body">{"".join(rows)}</div>'
            f"</div>"
        )
    return f'<div class="ptree" style="grid-template-columns:repeat({len(shown_l1)},1fr)">{"".join(cols_html)}</div>'


def _cn_sub(idx: int) -> str:
    return f"（{CN_NUMS[idx]}）" if idx < len(CN_NUMS) else f"（{idx + 1}）"


def _find_editorial_hits(editorial: dict[str, Any], word: str) -> list[str]:
    hits: list[str] = []
    for k, v in editorial.items():
        if isinstance(v, str) and word in v:
            idx = v.index(word)
            snippet = v[max(0, idx - 18) : idx + len(word) + 18]
            hits.append(f"{k}:「...{snippet}...」")
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    for sk, sv in item.items():
                        if isinstance(sv, str) and word in sv:
                            idx = sv.index(word)
                            snippet = sv[max(0, idx - 15) : idx + len(word) + 15]
                            hits.append(f"{k}[{i}].{sk}:「...{snippet}...」")
    return hits[:3]


def _check_compliance(
    html_text: str,
    cover_html: str,
    expected_figs: int,
    editorial: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    body_only = re.sub(r"<style>.*?</style>", "", html_text, flags=re.S)
    body_only = re.sub(r"<script>.*?</script>", "", body_only, flags=re.S)
    # Exclude fixed platform grade definition table (.def) from G2 negative-word scanning
    scan_html = re.sub(r'<div class="def">.*?</table></div>', "", body_only, flags=re.S)
    main_plain = re.sub(r"<[^>]+>", " ", scan_html)

    for w in FORBIDDEN_WORDS + FORBIDDEN_PERIOD_WORDS:
        if w in main_plain:
            locs = _find_editorial_hits(editorial or {}, w)
            loc_str = f"（定位：{'; '.join(locs)}）" if locs else ""
            violations.append({"code": "forbidden_word", "detail": f"正文出现禁用词「{w}」{loc_str}"})
    if re.search(r"(?<!相)应加快", main_plain):
        locs = _find_editorial_hits(editorial or {}, "应加快")
        loc_str = f"（定位：{'; '.join(locs)}）" if locs else ""
        violations.append({"code": "forbidden_word", "detail": f"正文出现禁用词「应加快」{loc_str}"})

    # 1209(2): Unified term 产业评分 (forbid 综合评分 / 行业洞察平台综合评分 / 产业产业评分)
    for bad_score_term in ("行业洞察平台综合评分", "平台综合评分", "产业产业评分", "综合评分"):
        if bad_score_term in main_plain:
            locs = _find_editorial_hits(editorial or {}, bad_score_term)
            loc_str = f"（定位：{'; '.join(locs)}）" if locs else ""
            violations.append({"code": "score_term_unify", "detail": f"评分表述须统一为「产业评分」，命中「{bad_score_term}」{loc_str}"})

    # 1209(7): Forbid self-contradicting rank/lead phrases
    if re.search(r"列第\s*1\s*位[^。；\n]{0,30}仅次于", main_plain):
        violations.append({"code": "rank_contradiction", "detail": "「列第 1 位」与「仅次于」在同一句自相矛盾，请引用 ch4.rank_facts.reference_sentence"})
    for bad_rank_phrase in ("行业最高分实例", "个区县同业中", "个地级市同业中", "个省级同业中"):
        if bad_rank_phrase in main_plain:
            violations.append({"code": "rank_phrase", "detail": f"位次表述不规范，命中「{bad_rank_phrase}」"})

    # 1209(9): Unified source line 资料来源：中经社行业洞察 (no 系统 / 政策库 / trailing parens)
    for src_html in re.findall(r'<div class="fig-src">(.*?)</div>', body_only, flags=re.S):
        src_plain = re.sub(r"<[^>]+>", "", src_html).strip()
        if re.search(r"资料来源：中经社行业洞察(?:系统|政策库|\s*[（(])", src_plain):
            violations.append(
                {
                    "code": "source_line_format",
                    "detail": f"资料来源行须统一为「资料来源：中经社行业洞察」，不得带「系统」「政策库」或括号说明（实际：{src_plain[:40]}）",
                }
            )
            break

    cover_plain = re.sub(r"<[^>]+>", " ", cover_html)
    if re.search(r"XHICC\d+|dz_[a-zA-Z0-9_]+|\b\d{6}\b", cover_plain):
        violations.append({"code": "cover_internal_id", "detail": "封面包含产业编码或区域代码等内部标识"})

    fig_nums = [int(m) for m in re.findall(r"<i>图表\s+(\d+)</i>", html_text)]
    if fig_nums != list(range(1, expected_figs + 1)):
        violations.append(
            {
                "code": "figure_numbering",
                "detail": f"图表编号不连续：实际 {fig_nums}，期望 1..{expected_figs}",
            }
        )
    if "{{" in body_only or "}}" in body_only:
        violations.append({"code": "unfilled_placeholder", "detail": "存在未替换的占位符"})
    return violations


def _strip_md(text: str) -> str:
    """Strip inline Markdown markers (**, __, `, leading # headings) so raw syntax never leaks into HTML."""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"^\s*#{1,6}\s+", "", s)
    return s.replace("**", "").strip(" \u3000")


def _pick_ed(editorial: dict[str, Any], *keys: str, default: str = "") -> str:
    for k in keys:
        val = editorial.get(k)
        if isinstance(val, str) and val.strip():
            return _strip_md(val)
    return default


def render_html(data_dir: Path, editorial: dict[str, Any], output_path: Path) -> dict[str, Any]:
    ch01 = read_json(data_dir / "分章材料" / "ch01.json")
    ch02 = read_json(data_dir / "分章材料" / "ch02.json")
    ch03 = read_json(data_dir / "分章材料" / "ch03.json")
    ch04 = read_json(data_dir / "分章材料" / "ch04.json")
    ch05 = read_json(data_dir / "分章材料" / "ch05.json")
    ext_ev_path = data_dir / "分章材料" / "external_evidence.json"
    ext_ev_doc = read_json(ext_ev_path) if ext_ev_path.is_file() else {"enabled": False, "items": []}
    ev_by_id: dict[str, dict[str, Any]] = {
        str(item.get("id")): item
        for item in (ext_ev_doc.get("items") or [])
        if isinstance(item, dict) and item.get("id")
    }
    meta_path = data_dir / "分章材料" / "meta.json"
    meta = read_json(meta_path) if meta_path.is_file() else read_json(data_dir / "分章材料" / "appendix.json")
    checks = read_json(data_dir / "缺项.json")
    tree = read_json(data_dir / "chart_data" / "chain_tree.json")

    scope = meta["scope"]
    deleted = set(checks.get("deleted_sections") or [])
    coords = ch01["basic_coords"]
    region_name = scope["region_name"]
    full_region_name = scope.get("full_region_name") or region_name
    industry_name = scope["industry_name"]
    as_of_str = scope["as_of"]
    d = date.fromisoformat(as_of_str)
    ym_str = f"{d.year} 年 {d.month} 月"
    as_of_cn = f"{d.year} 年 {d.month} 月 {d.day} 日"
    report_title = f"{region_name}{industry_name}产业发展监测报告"
    kpi_bench_label, level_tag = _region_level_labels(scope.get("region_level"), ch04.get("contrast_type"))

    css = CSS_PATH.read_text(encoding="utf-8") if CSS_PATH.is_file() else ""
    cover_bg_uri = _asset_data_uri("cover_bg.webp") or _asset_data_uri("cover_bg.jpg")
    footer_bg_uri = _asset_data_uri("footer_bg.webp") or _asset_data_uri("footer_bg.jpg")
    logo_icon_uri = _asset_data_uri("logo_icon.png")
    logo_wm_uri = _asset_data_uri("logo_wordmark.svg")
    brand_logo_html = (
        '<div class="brand-logo">'
        + (f'<img class="logo-ic" src="{logo_icon_uri}" alt="">' if logo_icon_uri else "")
        + (f'<img class="logo-wm" src="{logo_wm_uri}" alt="行业洞察">' if logo_wm_uri else "<span>行业洞察</span>")
        + "</div>"
    )
    figs = FigCounter()

    def _ext_source_html(source_label: str | None, evidence_id: str | None) -> str:
        ev = ev_by_id.get(str(evidence_id or "").strip())
        lbl = _strip_md(str(source_label or "")).strip() or (str(ev.get("hostname") or "").strip() if ev else "")
        if ev and ev.get("url"):
            return (
                f'资料来源：{_esc(lbl or "公开权威资料")}'
                f'（<a class="ext-link" href="{_esc(ev["url"])}" target="_blank" rel="noopener noreferrer">原文链接</a>）'
            )
        return f"资料来源：{_esc(lbl)}" if lbl else "资料来源：公开权威资料"

    def _ext_inline_cite(source_label: str | None, evidence_id: str | None) -> str:
        ev = ev_by_id.get(str(evidence_id or "").strip())
        lbl = _strip_md(str(source_label or "")).strip() or (str(ev.get("hostname") or "").strip() if ev else "")
        if ev and ev.get("url"):
            return (
                f'（{_esc(lbl or "公开资料")} · '
                f'<a class="ext-link" href="{_esc(ev["url"])}" target="_blank" rel="noopener noreferrer">原文</a>）'
            )
        return f"（{_esc(lbl)}）" if lbl else ""

    # Cover (1:1 Figma glassmorphism azure header: Logo + 数据截至日期 top bar, 2-line title on left)
    cover_bg_img = f'<img class="cover-bg" src="{cover_bg_uri}" alt="">' if cover_bg_uri else ""
    cover_html = (
        '<header class="cover">'
        f"{cover_bg_img}"
        '<div class="cover-fade"></div>'
        '<div class="cover-bar">'
        f"{brand_logo_html}"
        f'<div class="cover-date">数据截至 {_esc(as_of_cn)}</div>'
        "</div>"
        '<div class="cover-titles">'
        f"<h1>{_esc(region_name)}{_esc(industry_name)}</h1>"
        '<div class="cover-sub">产业发展监测报告</div>'
        "</div>"
        "</header>"
    )

    # Visible chapters under 1209 v9.0 6-chapter architecture (NO Appendix)
    ch1_intro_quote = _pick_ed(editorial, "ch1_intro_quote")
    ch1_intro_paras = [
        _strip_md(str(p)).strip()
        for p in (editorial.get("ch1_intro_paragraphs") or [])
        if str(p or "").strip()
    ]
    ch1_hist_global = _pick_ed(editorial, "ch1_history_global")
    ch1_hist_china = _pick_ed(editorial, "ch1_history_china")
    ch1_stage_nodes = [
        x for x in (editorial.get("ch1_stage_nodes") or []) if isinstance(x, dict) and (x.get("stage") or x.get("period"))
    ]
    ch1_scale_global_cards = [
        x for x in (editorial.get("ch1_scale_global_cards") or []) if isinstance(x, dict) and x.get("value")
    ]
    ch1_scale_china_cards = [
        x for x in (editorial.get("ch1_scale_china_cards") or []) if isinstance(x, dict) and x.get("value")
    ]
    ch1_pat_global = _pick_ed(editorial, "ch1_pattern_global_text")
    ch1_pat_china = _pick_ed(editorial, "ch1_pattern_china_text")
    ch1_forecast = _pick_ed(editorial, "ch1_forecast_text")

    has_ch0 = "ch1_overview" not in deleted and bool(
        ch1_intro_quote
        or ch1_intro_paras
        or ch1_hist_global
        or ch1_hist_china
        or ch1_scale_global_cards
        or ch1_scale_china_cards
        or ch1_pat_global
        or ch1_pat_china
    )
    has_ch2 = "ch4_policy" not in deleted and bool(
        ch02.get("national_policies") or ch02.get("local_policies")
    )
    has_ch4 = "ch3_benchmark" not in deleted and bool(ch04.get("ranking_rows"))
    ch6_ind_news = [
        x for x in (editorial.get("ch6_industry_news") or []) if isinstance(x, dict) and x.get("title")
    ][:12]
    ch6_reg_news = [
        x for x in (editorial.get("ch6_region_news") or []) if isinstance(x, dict) and x.get("title")
    ][:10]
    has_ch5_ind = "ch5_industry_news" not in deleted and bool(ch6_ind_news)
    has_ch5_reg = "ch5_region_news" not in deleted and bool(ch6_reg_news)
    has_ch5_comp = "ch5_company_news" not in deleted and bool(
        editorial.get("ch5_selected_opinions") or ch05.get("company_opinions")
    )
    has_ch5 = has_ch5_ind or has_ch5_reg or has_ch5_comp

    toc_entries: list[tuple[str, str, str, str]] = []
    ch_seq = 1
    ch0_num = ch0_cn = ""
    if has_ch0:
        ch0_num = f"{ch_seq:02d}"
        ch0_cn = CN_NUMS[ch_seq - 1]
        toc_entries.append(("s0", ch0_num, f"{ch0_cn}、产业总览", "产业简介、发展历程与全球及国内市场格局"))
        ch_seq += 1

    ch2_num = ch2_cn = ""
    if has_ch2:
        ch2_num = f"{ch_seq:02d}"
        ch2_cn = CN_NUMS[ch_seq - 1]
        toc_entries.append(("s2", ch2_num, f"{ch2_cn}、产业政策指引", "国家与地方层面宏观及产业指导政策"))
        ch_seq += 1

    ch1_num = f"{ch_seq:02d}"
    ch1_cn = CN_NUMS[ch_seq - 1]
    toc_entries.append(("s1", ch1_num, f"{ch1_cn}、区域产业概况", "产业链结构、区域产业分布与园区承载格局"))
    ch_seq += 1

    ch3_num = f"{ch_seq:02d}"
    ch3_cn = CN_NUMS[ch_seq - 1]
    toc_entries.append(("s3", ch3_num, f"{ch3_cn}、区域产业活跃度监测", "核心环节、主体资质、上市财务与资金动态"))
    ch_seq += 1

    ch4_num = ch4_cn = ""
    if has_ch4:
        ch4_num = f"{ch_seq:02d}"
        ch4_cn = CN_NUMS[ch_seq - 1]
        toc_entries.append(("s4", ch4_num, f"{ch4_cn}、区域产业对标分析", "产业评分及分维度、重点指标与重点环节对标"))
        ch_seq += 1

    ch5_num = ch5_cn = ""
    if has_ch5:
        ch5_num = f"{ch_seq:02d}"
        ch5_cn = CN_NUMS[ch_seq - 1]
        ch5_title = (
            f"{ch5_cn}、产业热点资讯及重点企业动向"
            if (has_ch5_ind or has_ch5_reg)
            else f"{ch5_cn}、重点企业动向"
        )
        toc_entries.append(("s5", ch5_num, ch5_title, "产业热点资讯、重点区域与代表企业经营动态"))

    toc_page = (
        '<section class="tocpage">'
        '<div class="tocpage-hd">目　录<span>CONTENTS</span></div>'
        '<div class="toc-list">'
        + "".join(
            f'<a href="#{aid}"><b>{num}</b><span class="t">{_esc(t)}</span><span class="d">{_esc(desc)}</span></a>'
            for aid, num, t, desc in toc_entries
        )
        + "</div></section>"
    )
    sticky_nav = (
        '<nav class="toc">'
        + "".join(
            f'<a href="#{aid}"><b>{num}</b>{_esc(t.split("、")[-1])}</a>'
            for aid, num, t, _ in toc_entries
        )
        + "</nav>"
    )

    # ---------------- Chapter 1 (v9.0): 产业总览 (Pure external authoritative sources, NO local data) ----------------
    c0_parts: list[str] = []
    if has_ch0:
        c0_sub = 0
        c0_parts.extend([
            '<section class="chapter" id="s0">',
            f'<div class="ch-head"><div class="num">{ch0_num}</div><h2>{ch0_cn}、产业总览</h2><div class="en">INDUSTRY OVERVIEW</div></div>',
        ])
        # (一) 产业简介
        if ch1_intro_quote or ch1_intro_paras:
            c0_parts.append(f"<h3>{_cn_sub(c0_sub)}产业简介</h3>")
            c0_sub += 1
            if ch1_intro_quote:
                c0_parts.append(f'<div class="intro-quote">{_esc(ch1_intro_quote)}</div>')
            for para in ch1_intro_paras:
                c0_parts.append(f"<p>{_esc(para)}</p>")

        # (二) 产业发展历程
        if ch1_hist_global or ch1_hist_china or ch1_stage_nodes:
            c0_parts.append(f"<h3>{_cn_sub(c0_sub)}产业发展历程</h3>")
            c0_sub += 1
            if ch1_hist_global:
                c0_parts.append(f"<p>{_esc(ch1_hist_global)}</p>")
            if ch1_hist_china:
                c0_parts.append(f"<p>{_esc(ch1_hist_china)}</p>")
            if ch1_stage_nodes:
                tl_svg = _svg_stage_timeline(ch1_stage_nodes)
                if tl_svg:
                    first_ev_id = next((n.get("evidence_id") for n in ch1_stage_nodes if n.get("evidence_id")), None)
                    _, ft_tl = figs.next(f"{industry_name}产业发展阶段演进示意图", "公开权威资料")
                    c0_parts.append(
                        f'<div class="fig"><div class="fig-title">{ft_tl}</div>'
                        f"{tl_svg}"
                        f'<div class="fig-src">{_ext_source_html("公开权威资料整理", first_ev_id)}</div></div>'
                    )

        # (三) 产业规模与市场格局
        scale_trend_obj = editorial.get("ch1_scale_trend") if isinstance(editorial.get("ch1_scale_trend"), dict) else {}
        global_share_obj = editorial.get("ch1_global_share") if isinstance(editorial.get("ch1_global_share"), dict) else {}
        china_pat_obj = editorial.get("ch1_china_pattern") if isinstance(editorial.get("ch1_china_pattern"), dict) else {}
        if (
            ch1_scale_global_cards
            or ch1_scale_china_cards
            or scale_trend_obj.get("points")
            or global_share_obj.get("segments")
            or china_pat_obj.get("items")
            or ch1_pat_global
            or ch1_pat_china
            or ch1_forecast
        ):
            c0_parts.append(f"<h3>{_cn_sub(c0_sub)}产业规模与市场格局</h3>")
            c0_sub += 1
            if ch1_scale_global_cards or ch1_scale_china_cards:
                g_cards_html = "".join(
                    '<div class="scale-card">'
                    f'<div class="sv">{_esc(c.get("value"))}</div>'
                    f'<div class="sl">{_esc(c.get("label"))}</div>'
                    f'<div class="sn">{_esc(c.get("note"))}</div>'
                    "</div>"
                    for c in ch1_scale_global_cards[:3]
                )
                c_cards_html = "".join(
                    '<div class="scale-card">'
                    f'<div class="sv">{_esc(c.get("value"))}</div>'
                    f'<div class="sl">{_esc(c.get("label"))}</div>'
                    f'<div class="sn">{_esc(c.get("note"))}</div>'
                    "</div>"
                    for c in ch1_scale_china_cards[:3]
                )
                dual_style = ' style="grid-template-columns:1fr"' if (bool(g_cards_html) ^ bool(c_cards_html)) else ""
                c0_parts.append(
                    f'<div class="scale-dual"{dual_style}>'
                    + (
                        f'<div class="scale-box"><div class="scale-box-hd">全球市场规模核心指标</div><div class="scale-cards">{g_cards_html}</div></div>'
                        if g_cards_html
                        else ""
                    )
                    + (
                        f'<div class="scale-box"><div class="scale-box-hd">中国市场规模核心指标</div><div class="scale-cards">{c_cards_html}</div></div>'
                        if c_cards_html
                        else ""
                    )
                    + "</div>"
                )
            st_pts = [
                p for p in (scale_trend_obj.get("points") or [])
                if isinstance(p, dict) and p.get("year") and isinstance(p.get("value"), (int, float)) and float(p.get("value")) > 0
            ]
            gs_segs = [
                s for s in (global_share_obj.get("segments") or [])
                if isinstance(s, dict) and s.get("name") and isinstance(s.get("pct"), (int, float)) and float(s.get("pct")) > 0
            ]
            cp_items = [
                it for it in (china_pat_obj.get("items") or [])
                if isinstance(it, dict) and it.get("name") and isinstance(it.get("value"), (int, float)) and float(it.get("value")) > 0
            ]
            has_st = len(st_pts) >= 2
            has_gs = len(gs_segs) >= 2
            has_cp = len(cp_items) >= 2
            pair_st_with_pat = has_st and (int(has_gs) + int(has_cp) == 1)

            st_fig_html = ""
            if has_st:
                st_svg = (
                    _svg_scale_trend_forecast(st_pts, unit=str(scale_trend_obj.get("unit") or "亿元"), w=440, h=200)
                    if pair_st_with_pat
                    else _svg_scale_trend_forecast(st_pts, unit=str(scale_trend_obj.get("unit") or "亿元"))
                )
                if st_svg:
                    _, ft_st = figs.next(
                        str(scale_trend_obj.get("title") or f"{industry_name}市场规模走势与预测"),
                        str(scale_trend_obj.get("source_label") or "公开权威资料"),
                    )
                    st_fig_html = (
                        f'<div class="fig"><div class="fig-title">{ft_st}</div>'
                        f"{st_svg}"
                        f'<div class="fig-src">{_ext_source_html(scale_trend_obj.get("source_label"), scale_trend_obj.get("evidence_id"))}</div></div>'
                    )
            if st_fig_html and not pair_st_with_pat:
                c0_parts.append(st_fig_html)
            if ch1_pat_global:
                c0_parts.append(f"<p>{_esc(ch1_pat_global)}</p>")
            if ch1_pat_china:
                c0_parts.append(f"<p>{_esc(ch1_pat_china)}</p>")
            pat_figs: list[str] = []
            if st_fig_html and pair_st_with_pat:
                pat_figs.append(st_fig_html)
            if has_gs:
                donut_svg = _svg_donut_chart(gs_segs)
                if donut_svg:
                    _, ft_dn = figs.next(
                        str(global_share_obj.get("title") or f"全球{industry_name}区域市场格局"),
                        str(global_share_obj.get("source_label") or "公开权威资料"),
                    )
                    pat_figs.append(
                        f'<div class="fig"><div class="fig-title">{ft_dn}</div>'
                        f"{donut_svg}"
                        f'<div class="fig-src">{_ext_source_html(global_share_obj.get("source_label"), global_share_obj.get("evidence_id"))}</div></div>'
                    )
            if has_cp:
                hbar_svg = _svg_hbar_chart(cp_items, unit=str(china_pat_obj.get("unit") or "%"))
                if hbar_svg:
                    _, ft_hb = figs.next(
                        str(china_pat_obj.get("title") or f"中国{industry_name}市场竞争格局"),
                        str(china_pat_obj.get("source_label") or "公开权威资料"),
                    )
                    pat_figs.append(
                        f'<div class="fig"><div class="fig-title">{ft_hb}</div>'
                        f"{hbar_svg}"
                        f'<div class="fig-src">{_ext_source_html(china_pat_obj.get("source_label"), china_pat_obj.get("evidence_id"))}</div></div>'
                    )
            if len(pat_figs) == 2:
                c0_parts.append(f'<div class="figgrid">{"".join(pat_figs)}</div>')
            elif pat_figs:
                c0_parts.extend(pat_figs)
            if ch1_forecast:
                c0_parts.append(f"<p>{_esc(ch1_forecast)}</p>")

        c0_parts.append("</section>")

    # ---------------- Chapter 2: 产业政策指引 (No sub-sections, no charts, unified 资料来源：中经社行业洞察) ----------------
    c2_parts: list[str] = []
    if has_ch2:
        c2_parts.extend([
            '<section class="chapter" id="s2">',
            f'<div class="ch-head"><div class="num">{ch2_num}</div><h2>{ch2_cn}、产业政策指引</h2><div class="en">POLICY</div></div>',
        ])
        pol_narr = _pick_ed(editorial, "ch2_policy_narrative", "ch4_policy_narrative")
        if pol_narr:
            c2_parts.append(f"<p>{_esc(pol_narr)}</p>")
        sel_pols = editorial.get("ch2_selected_policies") or editorial.get("ch4_selected_policies") or (
            ch02.get("national_policies", []) + ch02.get("local_policies", [])
        )
        nat_pols = sorted(
            [p for p in sel_pols if p.get("group") == "national"],
            key=lambda x: str(x.get("date") or ""),
            reverse=True,
        )[:5]
        loc_pols = sorted(
            [p for p in sel_pols if p.get("group") != "national"],
            key=lambda x: str(x.get("date") or ""),
            reverse=True,
        )[:5]
        _, ft_pol = figs.next(f"{region_name}{industry_name}近两年重点产业政策清单")
        idx = 1
        p_rows: list[str] = []
        if nat_pols:
            p_rows.append('<tr class="grp"><td colspan="5">国家层面</td></tr>')
            for p in nat_pols:
                core = _strip_md(str(p.get("core_summary") or "")) or f"{p.get('issuer') or ''}印发《{p.get('title') or ''}》，明确产业发展支持方向。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(_strip_md(str(p.get("title") or "")))}</td>'
                    f'<td class="nw">{_esc(p.get("date") or "—")}</td>'
                    f'<td>{_esc(p.get("issuer") or "—")}</td>'
                    f'<td>{_esc(core)}</td></tr>'
                )
                idx += 1
        if loc_pols:
            p_rows.append('<tr class="grp"><td colspan="5">地方层面</td></tr>')
            for p in loc_pols:
                core = _strip_md(str(p.get("core_summary") or "")) or f"{p.get('issuer') or ''}印发《{p.get('title') or ''}》，推进本地产业链协同发展。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(_strip_md(str(p.get("title") or "")))}</td>'
                    f'<td class="nw">{_esc(p.get("date") or "—")}</td>'
                    f'<td>{_esc(p.get("issuer") or "—")}</td>'
                    f'<td>{_esc(core)}</td></tr>'
                )
                idx += 1
        c2_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_pol}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>政策标题</th><th class="nw">发布日期</th><th>发布机构</th><th>核心内容</th>'
            f'</tr></thead><tbody>{"".join(p_rows)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            "</section>"
        )

    # ---------------- Chapter 3 (v9.0): 区域产业概况 (Hosts 3 local KPI cards + merged 产业链结构 + 区域产业分布 + 园区分布) ----------------
    c1_sub = 0
    c1_parts = [
        '<section class="chapter" id="s1">',
        f'<div class="ch-head"><div class="num">{ch1_num}</div><h2>{ch1_cn}、区域产业概况</h2><div class="en">REGIONAL OVERVIEW</div></div>',
    ]
    lead_text = _pick_ed(
        editorial,
        "ch1_lead",
        default=(
            f"截至 {as_of_cn}，{full_region_name}{industry_name}产业集聚企业 {_fmt_num(coords.get('local_total'))} 家，"
            f"占全国比重 {_fmt_pct(coords.get('national_share_pct'))}；产业评分 "
            f"{_fmt_num(coords.get('score'), digits=2)} 分（{coords.get('grade') or '—'} 级），在全国 "
            f"{coords.get('national_denom') or '—'} 个同层级地区中居第 {coords.get('national_rank') or '—'} 位。"
        ),
    )
    c1_parts.append(f'<p class="lead">{_esc(lead_text)}</p>')
    # 1209(1)+(2): 3 local KPI cards with 产业评分与等级 & explicit region-level benchmark label
    c1_parts.append(
        '<div class="kpis">'
        f'<div class="kpi"><div class="k">本地产业企业数</div><div class="v">{_fmt_num(coords.get("local_total"))}<small>家</small></div>'
        f'<div class="s">占全国 {_fmt_pct(coords.get("national_share_pct"))}</div></div>'
        f'<div class="kpi"><div class="k">产业评分与等级</div><div class="v">{_fmt_num(coords.get("score"), digits=2)}<small>{_esc(coords.get("grade"))} 级</small></div>'
        f'<div class="s">评价年份 {_esc(coords.get("eval_year"))}</div></div>'
        f'<div class="kpi"><div class="k">全国同层级位次</div><div class="v">第 {_esc(coords.get("national_rank"))}<small>/ {_esc(coords.get("national_denom"))}</small></div>'
        f'<div class="s">{_esc(kpi_bench_label)}</div></div>'
        "</div>"
    )

    # 3(1) 产业链结构 (Merged Definition + Structure; NO L1 card, ONLY hierarchy tree + L1 summary line)
    c1_parts.append(f"<h3>{_cn_sub(c1_sub)}产业链结构</h3>")
    c1_sub += 1
    struct_narr = _pick_ed(editorial, "ch1_structure_narrative")
    if struct_narr:
        c1_parts.append(f"<p>{_esc(struct_narr)}</p>")
    elif ch01.get("definition_brief"):
        c1_parts.append(f"<p>{_esc(ch01['definition_brief'])}</p>")
    l1_segs = ch01.get("l1_segments") or []
    if l1_segs:
        l1_summary = "、".join(
            f"{s.get('name')} {_fmt_num(s.get('local_count'))} 家（{_fmt_pct(s.get('local_share_pct'))}）"
            for s in l1_segs
        )
        c1_parts.append(f"<p class=\"grade-note\">一级环节分布概览：{l1_summary}（企业因多标签归属，各环节之和可大于本地企业总数）。</p>")
    if tree:
        _, ftitle = figs.next(f"{region_name}{industry_name}产业链层级结构树")
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f"{_render_ptree(tree)}"
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    # 3(2) 区域产业分布 (1209(3): District reports compare city-wide districts with 3 cols, NO 占比)
    reg_dist = ch01.get("region_distribution") or []
    is_district_report = bool(ch01.get("is_district_report"))
    parent_city_name = str(ch01.get("city_name") or ch01.get("parent_city_name") or "")
    if "ch1_region_dist" not in deleted and reg_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}区域产业分布</h3>")
        c1_sub += 1
        top_reg = reg_dist[0]
        if is_district_report:
            default_reg_lead = (
                f"从{parent_city_name or '所属地级市'}全市区域分布来看，{top_reg.get('name')}集聚企业 "
                f"{_fmt_num(top_reg.get('count'))} 家，居全市各区县前列。"
            )
            dist_fig_title = f"{parent_city_name or region_name}{industry_name}区域产业分布"
        else:
            default_reg_lead = (
                f"从区域分布来看，{top_reg.get('name')}集聚企业 {_fmt_num(top_reg.get('count'))} 家、"
                f"占本地比重 {_fmt_pct(top_reg.get('ratio_pct'))}，居各下辖区域首位。"
            )
            dist_fig_title = f"{region_name}{industry_name}区域产业分布"
        reg_lead = _pick_ed(editorial, "ch1_region_lead", "ch1_region_judgment", default=default_reg_lead)
        c1_parts.append(f"<p>{_esc(reg_lead)}</p>")
        max_rcnt = max((int(r.get("count") or 0) for r in reg_dist if not r.get("is_other")), default=1) or 1
        _, ftitle = figs.next(dist_fig_title)
        r_rows_html = []
        for r in reg_dist:
            cnt = int(r.get("count") or 0)
            sg = "—" if r.get("is_other") else _fmt_score_grade(r.get("score"), r.get("grade"))
            row_cls = "hl" if r.get("is_local") else ("grp" if r.get("is_other") else "")
            if is_district_report:
                r_rows_html.append(
                    f'<tr class="{row_cls}">'
                    f"<td>{_esc(r.get('name'))}</td>"
                    f'<td class="n">{_fmt_num(cnt)}</td>'
                    f'<td class="n">{_esc(sg)}</td>'
                    "</tr>"
                )
            else:
                bar_w = max(2.0, min(100.0, cnt / max_rcnt * 100.0)) if cnt > 0 and not r.get("is_other") else 0.0
                bar_span = (
                    f'<span class="mb-tr"><i style="width:{bar_w:.1f}%"></i></span>'
                    if not r.get("is_other")
                    else ""
                )
                ratio_cell = f'<div class="mini-bar">{bar_span}<span>{_fmt_pct(r.get("ratio_pct"))}</span></div>'
                r_rows_html.append(
                    f'<tr class="{row_cls}">'
                    f"<td>{_esc(r.get('name'))}</td>"
                    f'<td class="n">{_fmt_num(cnt)}</td>'
                    f'<td class="n">{ratio_cell}</td>'
                    f'<td class="n">{_esc(sg)}</td>'
                    "</tr>"
                )
        reg_thead = (
            '<th>区域</th><th class="n">企业数</th><th class="n">产业评分(评级)</th>'
            if is_district_report
            else '<th>区域</th><th class="n">企业数</th><th class="n">占比</th><th class="n">产业评分(评级)</th>'
        )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f'<div class="tbl-wrap"><table><thead><tr>{reg_thead}</tr></thead>'
            f'<tbody>{"".join(r_rows_html)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    # 3(3) 园区分布
    park_dist = ch01.get("park_distribution") or []
    hide_park_ratio = bool(ch01.get("hide_park_ratio"))
    if "ch1_park_dist" not in deleted and park_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}园区分布</h3>")
        c1_sub += 1
        top_pk = park_dist[0]
        park_lead = _pick_ed(
            editorial,
            "ch1_park_lead",
            "ch1_park_judgment",
            default=(
                f"园区载体方面，{top_pk.get('name')}承载本产业企业 {_fmt_num(top_pk.get('count'))} 家，"
                f"居本地重点园区前列。"
            ),
        )
        c1_parts.append(f"<p>{_esc(park_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}重点园区承载分布")
        rows_html = []
        for p in park_dist[:10]:
            ratio_td = "" if hide_park_ratio else f'<td class="n">{_fmt_pct(p.get("ratio_pct"))}</td>'
            rows_html.append(
                "<tr>"
                f"<td>{_esc(p.get('name'))}</td>"
                f"<td>{_esc(p.get('level'))}</td>"
                f'<td class="n">{_fmt_num(p.get("count"))}</td>'
                f'<td class="n">{_fmt_num(p.get("park_total"))}</td>'
                f"{ratio_td}"
                "</tr>"
            )
        ratio_th = "" if hide_park_ratio else '<th class="n">占比</th>'
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            f'<th>园区名称</th><th>园区级别</th><th class="n">本产业企业数</th><th class="n">园区企业总数</th>{ratio_th}'
            f'</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    c1_parts.append("</section>")

    # ---------------- Chapter 4 (v9.0): 区域产业活跃度监测 ----------------
    c3_sub = 0
    c3_parts = [
        '<section class="chapter" id="s3">',
        f'<div class="ch-head"><div class="num">{ch3_num}</div><h2>{ch3_cn}、区域产业活跃度监测</h2><div class="en">ACTIVITY</div></div>',
    ]

    # 4(1) 产业环节活跃度
    core_segs = ch03.get("core_segments") or []
    if "ch2_segments" not in deleted and core_segs:
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}产业环节活跃度</h3>")
        c3_sub += 1
        top_seg = max(core_segs, key=lambda x: int(x.get("local_count") or 0))
        seg_lead = _pick_ed(
            editorial,
            "ch3_segment_lead",
            "ch2_segment_judgment",
            default=(
                f"核心环节分布方面，{full_region_name}{industry_name}产业在上游与中游核心环节集聚明显，"
                f"其中「{top_seg.get('core_name')}」下「{top_seg.get('sub_name')}」本地企业达 "
                f"{_fmt_num(top_seg.get('local_count'))} 家，占全国比重 {_fmt_pct(top_seg.get('national_share_pct'))}。"
            ),
        )
        c3_parts.append(f"<p>{_esc(seg_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}核心环节与主要细分节点企业分布（最多 20 个节点）")
        seg_rows_html: list[str] = []
        for s in core_segs[:20]:
            rspan = int(s.get("rowspan") or 0)
            cg = int(s.get("group_idx") or 0) % 4
            core_td = (
                f'<td class="core-cell cg-{cg}" rowspan="{rspan}">{_esc(s.get("core_name"))}</td>'
                if rspan > 0
                else ""
            )
            seg_rows_html.append(
                "<tr>"
                f"{core_td}"
                f"<td>{_esc(s.get('sub_name'))}</td>"
                f'<td class="n">{_fmt_num(s.get("local_count"))}</td>'
                f'<td class="n">{_fmt_num(s.get("prov_count"))}</td>'
                f'<td class="n">{_fmt_pct(s.get("prov_share_pct"))}</td>'
                f'<td class="n">{_fmt_num(s.get("national_count"))}</td>'
                f'<td class="n">{_fmt_pct(s.get("national_share_pct"))}</td>'
                "</tr>"
            )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>核心环节</th><th>主要细分节点</th><th class="n">本地企业数</th><th class="n">本省企业数</th>'
            '<th class="n">占本省比例</th><th class="n">全国企业数</th><th class="n">占全国比例</th>'
            f'</tr></thead><tbody>{"".join(seg_rows_html)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    # 4(2) 主体活跃度
    c3_parts.append(f"<h3>{_cn_sub(c3_sub)}主体活跃度</h3>")
    c3_sub += 1
    qrows = ch03.get("quality_entities") or []
    subj_overview = _pick_ed(
        editorial,
        "ch3_subject_overview",
        "ch2_quality_judgment",
        default=(
            f"以本地企业总数占全国 {_fmt_pct(coords.get('national_share_pct'))} 为基准，"
            f"{full_region_name}在十一类优质市场主体培育方面呈现多层次梯队格局。"
        ),
    )
    c3_parts.append(f"<p>{_esc(subj_overview)}</p>")

    _, ftitle = figs.next(f"{region_name}{industry_name}十一类优质主体分布")
    q_html = "".join(
        "<tr>"
        f"<td>{_esc(q.get('name'))}</td>"
        f'<td class="n">{_fmt_num(q.get("local"))}</td>'
        f'<td class="n">{_fmt_num(q.get("prov"))}</td>'
        f'<td class="n">{_fmt_pct(q.get("prov_share_pct"))}</td>'
        f'<td class="n">{_fmt_num(q.get("national"))}</td>'
        f'<td class="n">{_fmt_pct(q.get("share_pct"))}</td>'
        "</tr>"
        for q in qrows
    )
    c3_parts.append(
        f'<div class="fig"><div class="fig-title">{ftitle}</div>'
        '<div class="tbl-wrap"><table><thead><tr>'
        '<th>主体类型</th><th class="n">本地企业数</th><th class="n">本省企业数</th>'
        '<th class="n">占本省比例</th><th class="n">全国企业数</th><th class="n">占全国比例</th>'
        f"</tr></thead><tbody>{q_html}</tbody></table></div>"
        '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
    )

    # 1209(4): 所在区->所在地区, 成立年份->成立日期 (YYYY-MM-DD), 优质标签 preserving exact level prefixes
    companies = ch03.get("companies") or []
    if companies:
        comp_lead = _pick_ed(editorial, "ch3_company_lead", "ch2_company_judgment")
        if comp_lead:
            c3_parts.append(f"<p>{_esc(comp_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}重点企业清单")
        comp_rows = "".join(
            "<tr>"
            f'<td class="n">{idx}</td>'
            f"<td>{_esc(c.get('name'))}</td>"
            f"<td>{_esc(c.get('district'))}</td>"
            f'<td class="n">{_esc(c.get("registered_capital"))}</td>'
            f'<td class="n nw">{_esc(c.get("established_date") or c.get("established_year") or "—")}</td>'
            f"<td>{_esc(_fmt_tags(c.get('qualifications')))}</td>"
            "</tr>"
            for idx, c in enumerate(companies[:20], 1)
        )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>企业名称</th><th>所在地区</th><th class="n">注册资本</th><th class="n nw">成立日期</th><th>优质标签</th>'
            f"</tr></thead><tbody>{comp_rows}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    # Structure (capital & age side-by-side)
    cap_dist = ch03.get("capital_distribution") or []
    age_dist = ch03.get("age_distribution") or []
    if cap_dist or age_dist:
        struct_lead = _pick_ed(editorial, "ch3_structure_lead", "ch2_structure_judgment")
        if struct_lead:
            c3_parts.append(f"<p>{_esc(struct_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}企业注册资本与经营年限分布")
        cap_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in cap_dist],
            bar_class="p",
        )
        age_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in age_dist],
            bar_class="a",
        )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="cols2">'
            f'<div><div class="ch">注册资本分布</div>{cap_bars}</div>'
            f'<div><div class="ch">经营年限分布</div>{age_bars}</div>'
            "</div>"
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )

    # Innovation narrative (skip fallback sentence when all 3 counts are missing)
    innov = ch03.get("innovation_local") or {}
    innov_narr = _pick_ed(editorial, "ch3_innovation_narrative", "ch2_innovation_narrative")
    if innov_narr:
        c3_parts.append(f"<p>{_esc(innov_narr)}</p>")
    elif any(innov.get(k) is not None for k in ("专利总量", "软件著作权总量", "商标总量")):
        c3_parts.append(
            f"<p>创新产出方面，截至 {_esc(innov.get('年份') or d.year)} 年，{full_region_name}{industry_name}产业累计专利 "
            f"{_fmt_num(innov.get('专利总量'))} 件、软件著作权 {_fmt_num(innov.get('软件著作权总量'))} 件、"
            f"商标 {_fmt_num(innov.get('商标总量'))} 件。</p>"
        )

    # 4(3) 产业财务分析 (1209(5): 2x2 grid, pad_r=52, single unit 亿元, 1-decimal ticks)
    fin_rows = ch03.get("listed_financial_trend") or []
    if "ch2_financial" not in deleted and fin_rows:
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}产业财务分析</h3>")
        c3_sub += 1
        fin_lead = _pick_ed(
            editorial,
            "ch3_financial_lead",
            "ch2_financial_judgment",
            default=f"上市企业财务指标反映{full_region_name}{industry_name}龙头主体的营收规模与盈利、营运、偿债综合表现。",
        )
        c3_parts.append(f"<p>{_esc(fin_lead)}</p>")
        recent = fin_rows[-8:]
        labels = [str(r.get("报告期") or r.get("年份") or r.get("日期") or "") for r in recent]
        raw_revs = [float(r.get("营业总收入") or r.get("营收总额") or 0) for r in recent]
        max_rev = max(raw_revs) if raw_revs else 0.0
        fin_note = str(ch03.get("listed_financial_note") or "")
        if "万元" in fin_note or max_rev >= 100000.0:
            rev_scale = 10000.0
        elif ("元" in fin_note and "亿元" not in fin_note) or max_rev >= 1e7:
            rev_scale = 1e8
        else:
            rev_scale = 1.0
        rev_pts = [(lbl, val / rev_scale) for lbl, val in zip(labels, raw_revs)]
        gm_vals = [float(r["平均销售毛利率"]) if isinstance(r.get("平均销售毛利率"), (int, float)) else None for r in recent]
        nm_vals = [float(r["平均销售净利率"]) if isinstance(r.get("平均销售净利率"), (int, float)) else None for r in recent]
        to_vals = [float(r["总资产周转率"]) if isinstance(r.get("总资产周转率"), (int, float)) else None for r in recent]
        dr_vals = [float(r["平均资产负债率"]) if isinstance(r.get("平均资产负债率"), (int, float)) else None for r in recent]

        _, ft1 = figs.next(f"{region_name}{industry_name}上市企业营业总收入走势")
        _, ft2 = figs.next(f"{region_name}{industry_name}上市企业盈利能力走势")
        _, ft3 = figs.next(f"{region_name}{industry_name}上市企业营运能力走势")
        _, ft4 = figs.next(f"{region_name}{industry_name}上市企业偿债能力走势")
        c3_parts.append(
            '<div class="figgrid">'
            f'<div class="fig"><div class="fig-title">{ft1}</div>{_svg_bar_chart(rev_pts, unit="亿元", color="#016ade")}<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            f'<div class="fig"><div class="fig-title">{ft2}</div>{_svg_line_chart(labels, [("毛利率", gm_vals, "#016ade"), ("净利率", nm_vals, "#489fff")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            f'<div class="fig"><div class="fig-title">{ft3}</div>{_svg_line_chart(labels, [("总资产周转率", to_vals, "#016ade")], unit="次")}<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            f'<div class="fig"><div class="fig-title">{ft4}</div>{_svg_line_chart(labels, [("资产负债率", dr_vals, "#d96b52")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            "</div>"
        )

    # 4(4) 资金活跃度
    fin_ov = ch03.get("financing_overview") or {}
    fin_tr = ch03.get("financing_trend") or {}
    fin_events = ch03.get("financing_events") or []
    inv = ch03.get("investors") or {}
    active_inv_rows = ch03.get("active_investors") or extract_investors(inv)
    if "ch2_financing" not in deleted and (fin_ov.get("事件数") or fin_tr.get("历年趋势") or fin_events or active_inv_rows):
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}资金活跃度</h3>")
        c3_sub += 1
        fin_year = str(fin_ov.get("年份") or d.year)
        f_lead = _pick_ed(
            editorial,
            "ch3_financing_lead",
            "ch2_financing_judgment",
            default=(
                f"{fin_year} 年（截至 {as_of_str}），{full_region_name}{industry_name}产业共披露融资事件 "
                f"{_fmt_num(fin_ov.get('事件数'))} 笔，多元资本渠道持续赋能产业链主体发展。"
            ),
        )
        c3_parts.append(f"<p>{_esc(f_lead)}</p>")
        c3_parts.append(
            '<div class="callout">'
            '<div class="callout-hd">口径说明</div>'
            "<ul>"
            f"<li><strong>统计期间</strong>：{fin_year}-01-01 至 {as_of_str}（数据截至日）。</li>"
            "<li><strong>事件口径</strong>：仅统计已公开披露的融资事件；未披露金额的事件计入事件数、不计入金额。</li>"
            "<li><strong>金额口径</strong>：原始单位为万元，正文与趋势图折算为亿元，保留 1—2 位小数。</li>"
            "<li><strong>类型口径</strong>：融资类型含创投、股票、债券、应收账款、租赁、信托、银行借款、其他；近 5 年趋势图仅统计创投类事件。</li>"
            f"<li><strong>主体口径</strong>：融资企业按注册地归属本地；活跃投资机构按「{fin_year} 年累计投资全国企业次数」统计，不限本地。</li>"
            "<li><strong>交叉提示</strong>：同一事件可对应多个投资方，事件数与金额不按投资方拆分累加。</li>"
            "</ul></div>"
        )
        ftypes = fin_ov.get("融资类型分布") or []
        famt = fin_ov.get("金额区间分布") or []
        if ftypes or famt:
            _, ft_fin = figs.next(f"{region_name}{industry_name}融资类型与金额区间分布（{fin_year} 年）")
            t_bars = _bar_rows(
                [(str(x.get("融资类型") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in ftypes],
                bar_class="p",
            )
            a_bars = _bar_rows(
                [(str(x.get("区间标签") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in famt],
                bar_class="a",
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_fin}</div>'
                f'<div class="cols2"><div><div class="ch">融资类型分布（共 {_fmt_num(fin_ov.get("事件数"))} 笔）</div>{t_bars}</div>'
                f'<div><div class="ch">金额区间分布</div>{a_bars}</div></div>'
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )
        yearly = (fin_tr.get("历年趋势") or [])[-5:]
        if yearly:
            _, ft_tr = figs.next(f"{region_name}{industry_name}近 5 年创投融资趋势")
            tr_unit = str(fin_tr.get("金额单位") or fin_tr.get("口径说明") or "")
            raw_amts = [float(y.get("金额") or 0) for y in yearly]
            max_raw_amt = max(raw_amts) if raw_amts else 0.0
            amt_div = 10000.0 if ("万元" in tr_unit or max_raw_amt >= 50000.0) else 1.0
            combo_pts = [
                (
                    str(
                        y.get("年份")
                        or y.get("年度")
                        or y.get("统计年份")
                        or y.get("时间")
                        or y.get("year")
                        or (d.year - len(yearly) + 1 + y_i)
                    ),
                    float(y.get("金额") or 0) / amt_div,
                    int(y.get("事件数") or 0),
                )
                for y_i, y in enumerate(yearly)
            ]
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_tr}</div>'
                f"{_svg_combo_bar_line_chart(combo_pts)}"
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )
        if fin_events:
            _, ft_ev = figs.next(f"{region_name}{industry_name}融资事件明细（近 10 条）")
            ev_html = "".join(
                "<tr>"
                f'<td class="n">{idx}</td>'
                f"<td>{_esc(e.get('company'))}</td>"
                f'<td class="nw">{_esc(e.get("round") or "—")}</td>'
                f'<td class="nw">{_esc(e.get("date") or "—")}</td>'
                f'<td class="n">{_fmt_num(e.get("amount_wan"), digits=2) if isinstance(e.get("amount_wan"), (int, float)) and e.get("amount_wan") > 0 else "未披露"}</td>'
                f"<td>{_esc(_fmt_investors(e.get('investors')))}</td>"
                f'<td class="n">{_fmt_pct(e.get("equity_ratio"), digits=2) if isinstance(e.get("equity_ratio"), (int, float)) else "—"}</td>'
                "</tr>"
                for idx, e in enumerate(fin_events[:10], 1)
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_ev}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>融资企业</th><th class="nw">融资轮次</th><th class="nw">融资日期</th>'
                '<th class="n">融资金额（万元）</th><th>投资方</th><th class="n">投资持股比例</th>'
                f"</tr></thead><tbody>{ev_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )
        if active_inv_rows:
            _, ft_inv = figs.next(f"活跃投资机构（{fin_year} 年累计投资全国企业次数）")
            i_html = "".join(
                "<tr>"
                f'<td class="n">{idx}</td>'
                f"<td>{_esc(x.get('name'))}</td>"
                f'<td class="nw">{_esc(x.get("type") or "其他")}</td>'
                f'<td class="nw">{_esc(x.get("latest_date") or "—")}</td>'
                f'<td class="n">{(_fmt_num(x.get("event_count")) + " 次") if isinstance(x.get("event_count"), (int, float)) else "—"}</td>'
                "</tr>"
                for idx, x in enumerate(active_inv_rows[:10], 1)
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_inv}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>投资机构</th><th class="nw">机构类型</th>'
                '<th class="nw">最新投资时间</th><th class="n">投资事件数</th>'
                f"</tr></thead><tbody>{i_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )

    c3_parts.append("</section>")

    # ---------------- Chapter 5 (v9.0): 区域产业对标分析 ----------------
    c4_parts: list[str] = []
    if has_ch4:
        c4_sub = 0
        c4_parts.extend([
            '<section class="chapter" id="s4">',
            f'<div class="ch-head"><div class="num">{ch4_num}</div><h2>{ch4_cn}、区域产业对标分析</h2><div class="en">BENCHMARK</div></div>',
        ])
        # 5(1) 产业评分及分维度对标分析 (1209(8): DELETE grade definition table & long boilerplate; 1209(1): level tag; 1209(7): rank_facts default)
        c4_parts.append(f"<h3>{_cn_sub(c4_sub)}产业评分及分维度对标分析</h3>")
        c4_sub += 1
        rank_facts = ch04.get("rank_facts") or {}
        score_lead = _pick_ed(
            editorial,
            "ch4_score_lead",
            "ch3_score_judgment",
            default=str(rank_facts.get("reference_sentence") or ""),
        )
        if score_lead:
            c4_parts.append(f"<p>{_esc(score_lead)}</p>")
        c4_parts.append(
            '<p class="grade-note">注：产业评分满分为 100 分，等级划分为 A（85—100 分）、B（70—84 分）、'
            'C（60—69 分）、D（50—59 分）、E（0—49 分）。</p>'
        )

        r_rows = ch04.get("ranking_rows") or []
        _, ft_rank = figs.next(
            f"全国同层级（{level_tag}）{industry_name}产业评分及分维度对标（前 {min(15, len(r_rows))} 位）"
        )
        rk_html = "".join(
            f'<tr class="{"hl" if str(r.get("区域代码") or "") == scope["region_code"] else ""}">'
            f'<td class="n">{_esc(r.get("全国排名"))}</td>'
            f"<td>{_esc(r.get('full_name') or r.get('区域名称'))}</td>"
            f'<td class="n">{_fmt_num(r.get("产业综合得分"), digits=2)}</td>'
            f"<td>{_esc(r.get('产业等级'))}</td>"
            f'<td class="n">{_fmt_num(r.get("产业规模得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("优质企业得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("创新能力得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("融资能力得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("产业效益得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("成长能力得分"), digits=2)}</td>'
            "</tr>"
            for r in r_rows[:15]
        )
        c4_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_rank}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">位次</th><th>地区</th><th class="n">产业评分</th><th>产业评级</th>'
            '<th class="n">产业规模</th><th class="n">优质企业</th><th class="n">创新能力</th>'
            '<th class="n">融资能力</th><th class="n">产业效益</th><th class="n">成长能力</th>'
            f"</tr></thead><tbody>{rk_html}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
        )
        six_post = _pick_ed(editorial, "ch4_score_post_six_dims", "ch3_dim_judgment")
        if six_post:
            c4_parts.append(f"<p>{_esc(six_post)}</p>")

        # 5(2) 重点指标对标 (1209(6): fixed 9-item priority order, DELETE 国家级专利（累计）)
        peers = ch04.get("benchmark_peers") or []
        if peers:
            c4_parts.append(f"<h3>{_cn_sub(c4_sub)}重点指标对标</h3>")
            c4_sub += 1
            metric_lead = _pick_ed(
                editorial,
                "ch4_metric_lead",
                "ch3_metric_judgment",
                default=f"横向对比对标五地核心指标，{full_region_name}在{industry_name}产业企业规模与重点创新主体储备方面表现突出。",
            )
            c4_parts.append(f"<p>{_esc(metric_lead)}</p>")
            _, ft_met = figs.next(f"{region_name}与对标地区{industry_name}重点指标绝对值对比")
            qmap_local = {q["name"]: q.get("local") for q in qrows}
            p_cols = peers[:4]
            headers = "".join(f'<th class="n">{_esc(p.get("region_name"))}</th>' for p in p_cols)
            metric_defs = [
                ("产业企业数", coords.get("local_total"), "company_total"),
                ("私募创投企业", qmap_local.get("私募创投企业"), "pevc"),
                ("高新技术企业", qmap_local.get("高新技术企业"), "high_tech"),
                ("科技型中小企业", qmap_local.get("科技型中小企业"), "tech_sme"),
                ("专精特新中小企业", qmap_local.get("专精特新中小企业"), "specialized_sme"),
                (
                    "专精特新小巨人企业",
                    qmap_local.get("专精特新小巨人") if qmap_local.get("专精特新小巨人") is not None else qmap_local.get("专精特新小巨人企业"),
                    "little_giant",
                ),
                (
                    "A股上市企业",
                    qmap_local.get("A股上市") if qmap_local.get("A股上市") is not None else qmap_local.get("A股上市企业"),
                    "a_share",
                ),
                ("企业技术中心", qmap_local.get("企业技术中心"), "tech_center"),
                ("标准制定企业", qmap_local.get("标准制定企业"), "standard_setter"),
            ]
            m_html = "".join(
                "<tr>"
                f"<td>{mname}</td>"
                f'<td class="n hl-col">{_fmt_num(lval)}</td>'
                + "".join(f'<td class="n">{_fmt_num(p.get(pkey))}</td>' for p in p_cols)
                + "</tr>"
                for mname, lval, pkey in metric_defs
            )
            c4_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_met}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                f'<th>指标</th><th class="n hl-col">{_esc(full_region_name)}</th>{headers}'
                f"</tr></thead><tbody>{m_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )

        # 5(3) 重点环节对标
        node_rows = ch04.get("core_node_contrast") or []
        if node_rows:
            c4_parts.append(f"<h3>{_cn_sub(c4_sub)}重点环节对标</h3>")
            c4_sub += 1
            node_lead = _pick_ed(
                editorial,
                "ch4_node_lead",
                "ch3_node_judgment",
                default=f"在{industry_name}核心环节横向评分对比中，{full_region_name}在多个上游及中游核心细分节点保持领先优势。",
            )
            c4_parts.append(f"<p>{_esc(node_lead)}</p>")
            p_cols = peers[:4]
            local_rc = str(scope["region_code"])
            peer_headers = "".join(f'<th class="n">{_esc(p.get("region_name"))}</th>' for p in p_cols)
            _, ft_nd = figs.next(f"{region_name}与对标地区核心环节评分对比")
            nd_rows_html: list[str] = []
            for nr in node_rows[:20]:
                rspan = int(nr.get("rowspan") or 0)
                cg = int(nr.get("group_idx") or 0) % 4
                core_td = (
                    f'<td class="core-cell cg-{cg}" rowspan="{rspan}">{_esc(nr.get("core_name"))}</td>'
                    if rspan > 0
                    else ""
                )
                rs_map = nr.get("region_scores") or {}
                loc_e = rs_map.get(local_rc) or {}
                peer_tds = "".join(
                    f'<td class="n">{_esc(_fmt_score_grade((rs_map.get(str(p.get("region_code") or "")) or {}).get("score"), (rs_map.get(str(p.get("region_code") or "")) or {}).get("grade")))}</td>'
                    for p in p_cols
                )
                nd_rows_html.append(
                    "<tr>"
                    f"{core_td}"
                    f"<td>{_esc(nr.get('sub_name'))}</td>"
                    f'<td class="n hl-col">{_esc(_fmt_score_grade(loc_e.get("score"), loc_e.get("grade")))}</td>'
                    f"{peer_tds}"
                    "</tr>"
                )
            c4_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_nd}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                f'<th>核心环节</th><th>主要细分节点</th><th class="n hl-col">{_esc(full_region_name)}</th>{peer_headers}'
                f'</tr></thead><tbody>{"".join(nd_rows_html)}</tbody></table></div>'
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )
        c4_parts.append("</section>")

    # ---------------- Chapter 6 (v9.0): 产业热点资讯及重点企业动向 (3 sub-sections, unified 4-col table) ----------------
    c5_parts: list[str] = []
    if has_ch5:
        c5_sub = 0
        ch5_heading = (
            f"{ch5_cn}、产业热点资讯及重点企业动向"
            if (has_ch5_ind or has_ch5_reg)
            else f"{ch5_cn}、重点企业动向"
        )
        c5_parts.extend([
            '<section class="chapter" id="s5">',
            f'<div class="ch-head"><div class="num">{ch5_num}</div><h2>{ch5_heading}</h2><div class="en">DYNAMICS</div></div>',
        ])
        # (一) 产业资讯热点 (external search_pro)
        if has_ch5_ind:
            c5_parts.append(f"<h3>{_cn_sub(c5_sub)}产业资讯热点</h3>")
            c5_sub += 1
            ind_narr = _pick_ed(editorial, "ch6_industry_news_narrative")
            if ind_narr:
                c5_parts.append(f"<p>{_esc(ind_narr)}</p>")
            sorted_ind = sorted(ch6_ind_news, key=lambda x: str(x.get("date") or ""), reverse=True)[:12]
            _, ft_ind = figs.next(f"{industry_name}产业热点资讯清单", "公开权威媒体")
            ind_rows = "".join(
                f'<tr><td class="n">{i}</td>'
                f'<td>{_esc(_strip_md(str(x.get("title") or "")))}</td>'
                f'<td class="nw">{_esc(x.get("date") or "—")}</td>'
                f'<td>{_esc(_strip_md(str(x.get("core_summary") or "")))}'
                f'{_ext_inline_cite(x.get("source"), x.get("evidence_id"))}</td></tr>'
                for i, x in enumerate(sorted_ind, 1)
            )
            c5_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_ind}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>标题</th><th class="nw">发布日期</th><th>核心内容</th>'
                f"</tr></thead><tbody>{ind_rows}</tbody></table></div>"
                '<div class="fig-src">资料来源：公开权威媒体与行业机构整理</div></div>'
            )

        # (二) 重点区域动向 (external search_pro)
        if has_ch5_reg:
            c5_parts.append(f"<h3>{_cn_sub(c5_sub)}重点区域动向</h3>")
            c5_sub += 1
            reg_narr = _pick_ed(editorial, "ch6_region_news_narrative")
            if reg_narr:
                c5_parts.append(f"<p>{_esc(reg_narr)}</p>")
            sorted_reg = sorted(ch6_reg_news, key=lambda x: str(x.get("date") or ""), reverse=True)[:10]
            _, ft_reg = figs.next(f"{region_name}及重点对标地区{industry_name}产业动向清单", "公开政务与权威媒体")
            reg_rows = "".join(
                f'<tr><td class="n">{i}</td>'
                f'<td>{_esc(_strip_md(str(x.get("title") or "")))}</td>'
                f'<td class="nw">{_esc(x.get("date") or "—")}</td>'
                f'<td>{_esc(_strip_md(str(x.get("core_summary") or "")))}'
                f'{_ext_inline_cite(x.get("source"), x.get("evidence_id"))}</td></tr>'
                for i, x in enumerate(sorted_reg, 1)
            )
            c5_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_reg}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>标题</th><th class="nw">发布日期</th><th>核心内容</th>'
                f"</tr></thead><tbody>{reg_rows}</tbody></table></div>"
                '<div class="fig-src">资料来源：地方政务公开信息与权威媒体整理</div></div>'
            )

        # (三) 重点企业动向 (internal search_opinion_events, unified 4-col order: 序号 / 标题 / 发布日期 / 核心内容)
        if has_ch5_comp:
            if has_ch5_ind or has_ch5_reg:
                c5_parts.append(f"<h3>{_cn_sub(c5_sub)}重点企业动向</h3>")
                c5_sub += 1
            op_narr = _pick_ed(editorial, "ch5_company_news_narrative")
            if op_narr:
                c5_parts.append(f"<p>{_esc(op_narr)}</p>")
            sel_ops = editorial.get("ch5_selected_opinions") or ch05.get("company_opinions") or []
            sel_ops = sorted(sel_ops, key=lambda x: str(x.get("date") or ""), reverse=True)[:12]
            _, ft_op = figs.next(f"{region_name}{industry_name}重点企业近一年动态清单")
            op_rows = "".join(
                f'<tr><td class="n">{i}</td>'
                f"<td>{_esc(_strip_md(str(o.get('title') or '')))}</td>"
                f'<td class="nw">{_esc(o.get("date") or "—")}</td>'
                f'<td>{_esc(_strip_md(str(o.get("core_summary") or o.get("summary") or "")))}'
                f'{("（" + _esc(o.get("source")) + "）") if o.get("source") and o.get("source") not in str(o.get("core_summary") or "") else ""}</td></tr>'
                for i, o in enumerate(sel_ops, 1)
            )
            c5_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_op}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>标题</th><th class="nw">发布日期</th><th>核心内容</th>'
                f"</tr></thead><tbody>{op_rows}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察</div></div>'
            )
        c5_parts.append("</section>")

    footer_bg_img = f'<img class="footer-bg" src="{footer_bg_uri}" alt="">' if footer_bg_uri else ""
    footer_html = (
        '<footer class="report-footer">'
        f"{footer_bg_img}"
        '<div class="footer-fade"></div>'
        '<div class="footer-bar">'
        f"{brand_logo_html}"
        f'<div class="cover-date">{_esc(ym_str)}</div>'
        "</div>"
        "</footer>"
    )

    toc_script = (
        "<script>(function(){"
        "var nav=document.querySelector('nav.toc'),tocPage=document.querySelector('.tocpage');"
        "if(!nav)return;"
        "var links=Array.prototype.slice.call(nav.querySelectorAll('a[href^=\"#\"]'));"
        "var secs=links.map(function(a){return document.getElementById(a.getAttribute('href').slice(1));}).filter(Boolean);"
        "var ticking=false;"
        "function update(){"
        "ticking=false;"
        "var show=tocPage?(tocPage.getBoundingClientRect().bottom<=0):(window.scrollY>360);"
        "nav.classList.toggle('is-visible',show);"
        "var cur='';"
        "for(var i=0;i<secs.length;i++){if(secs[i].getBoundingClientRect().top<=88)cur=secs[i].id;}"
        "if(!cur&&secs.length&&show)cur=secs[0].id;"
        "links.forEach(function(a){a.classList.toggle('active',a.getAttribute('href')==='#'+cur);});"
        "}"
        "function onScroll(){if(!ticking){ticking=true;requestAnimationFrame(update);}}"
        "window.addEventListener('scroll',onScroll,{passive:true});"
        "window.addEventListener('resize',onScroll,{passive:true});"
        "update();"
        "})();</script>"
    )

    full_html = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n<meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(report_title)}（{_esc(ym_str)}）</title>\n"
        f"<style>\n{css}\n</style>\n</head>\n<body>\n<div class=\"page\">\n"
        f"{cover_html}\n{toc_page}\n{sticky_nav}\n"
        f'{"".join(c0_parts)}\n{"".join(c2_parts)}\n{"".join(c1_parts)}\n'
        f'{"".join(c3_parts)}\n{"".join(c4_parts)}\n{"".join(c5_parts)}\n{footer_html}\n'
        f"</div>\n{toc_script}\n</body>\n</html>\n"
    )

    violations = _check_compliance(full_html, cover_html, figs.n, editorial)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(full_html, encoding="utf-8")

    status = "ready" if not violations else "violations"
    receipt = {
        "status": status,
        "output": str(output_path),
        "figure_count": figs.n,
        "deleted_sections": sorted(deleted),
        "violations": violations,
    }
    if status == "ready":
        receipt["next_action"] = (
            f"已通过全部合规自检并生成最终 HTML，请立即调用 present_files(filepaths=['{output_path}']) 交付，"
            "禁止运行任何额外的 bash 文件检查命令。"
        )
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Published region-* workspace directory")
    parser.add_argument("output_html", type=Path, help="Target HTML output path")
    parser.add_argument("--editorial", type=Path, default=None, help="Path to editorial.json")
    parser.add_argument("--receipt-dir", type=Path, default=None, help="Optional directory to write render receipt")
    args = parser.parse_args()

    editorial = read_json(args.editorial) if args.editorial and args.editorial.is_file() else {}
    receipt = render_html(args.data_dir, editorial, args.output_html)
    if args.receipt_dir:
        write_json(args.receipt_dir / "render_receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    if receipt["status"] != "ready":
        parser.exit(1)


if __name__ == "__main__":
    main()
