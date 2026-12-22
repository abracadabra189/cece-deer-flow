"""Inline SVG charts for the trends page.

The console runs without internet and has no JavaScript dependencies, so every
chart is rendered as SVG on the server. Hover details come from ``<title>``
elements; the underlying numbers stay in the tables below the charts.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from html import escape

WIDTH = 760
PAD_L = 54
PAD_R = 14
PAD_T = 12
PAD_B = 28
GRID = "#e7eff8"
TEXT = "#7d8ea3"
HOME_RIGHT = 54
ACTIVITY_STATUSES = (
    ("成功", "var(--blue)"),
    ("失败 / 超时", "var(--bad)"),
    ("中断", "var(--warn)"),
    ("未结束", "var(--home-open)"),
)
MODEL_FAMILIES = (
    ("deepseek", "DeepSeek", "var(--home-deepseek)"),
    ("qwen", "Qwen", "var(--home-qwen)"),
    ("glm", "GLM", "var(--home-glm)"),
    ("other", "其他模型", "var(--home-other-model)"),
    ("unknown", "未归属", "var(--home-open)"),
)


def _fmt_int(value: float) -> str:
    return f"{int(round(value))}"


def _fmt_num(value: float) -> str:
    if value >= 1000:
        return f"{value / 1000:.1f}".rstrip("0").rstrip(".") + "K"
    if value >= 100:
        return f"{value:.0f}"
    return f"{value:g}"


def _nice_step(raw: float, integer: bool) -> float:
    """Round a tick interval up to 1, 2, (2.5), 5 or 10 times a power of ten."""
    if raw <= 0:
        return 1
    base = 10.0 ** math.floor(math.log10(raw))
    for factor in (1, 2, 5, 10) if integer else (1, 2, 2.5, 5, 10):
        if raw <= factor * base:
            return factor * base
    return 10 * base


def _axis(
    max_value: float,
    *,
    integer: bool,
    fmt: Callable[[float], str],
) -> tuple[float, list[tuple[float, str]]]:
    """Return the rounded top of the axis and its ticks, including zero."""
    value = max(max_value, 0)
    if value <= 0:
        return 1, [(0, fmt(0)), (1, fmt(1))]
    if integer:
        value = max(value, 1)
    step = _nice_step(value / 4, integer)
    if integer:
        step = max(1.0, step)
    top = step * math.ceil(value / step)
    ticks: list[tuple[float, str]] = []
    current = 0.0
    while current <= top + step * 0.001:
        ticks.append((current, fmt(current)))
        current += step
    return top, ticks


def _grid(top: float, ticks: Sequence[tuple[float, str]], plot_h: float, pad_right: int = PAD_R) -> str:
    parts = []
    for value, label in ticks:
        y = PAD_T + plot_h - (value / top) * plot_h
        parts.append(f'<line x1="{PAD_L}" y1="{y:.1f}" x2="{WIDTH - pad_right}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{PAD_L - 8}" y="{y + 3:.1f}" text-anchor="end" fill="{TEXT}" font-size="10">{escape(label)}</text>')
    return "".join(parts)


def _x_labels(labels: Sequence[str], n: int, height: int, *, pad_right: int = PAD_R, include_last: bool = False) -> str:
    if n == 0:
        return ""
    slot = (WIDTH - PAD_L - pad_right) / n
    every = max(1, math.ceil(n / 7))
    parts = []
    for index, label in enumerate(labels):
        last = include_last and index == n - 1
        if not last and (index % every or (include_last and n - 1 - index < every)):
            continue
        x = PAD_L + slot * (index + 0.5)
        parts.append(f'<text x="{x:.1f}" y="{height - 8}" text-anchor="middle" fill="{TEXT}" font-size="10">{escape(label)}</text>')
    return "".join(parts)


def _empty(message: str = "窗口内没有数据") -> str:
    return f'<div class="chart-empty">{escape(message)}</div>'


def line_chart(
    labels: Sequence[str],
    series: Sequence[tuple[str, Sequence[float | None], str]],
    *,
    height: int = 196,
    y_fmt: Callable[[float], str] = _fmt_num,
    value_fmt: Callable[[float], str] = _fmt_num,
    area: bool = False,
    integer: bool = False,
    aria_label: str = "每日趋势",
) -> str:
    """Multi-series line chart; ``None`` starts a new segment.

    ``area`` fills the first series to the baseline and is meant for a single
    series such as daily cost.
    """
    if not labels or not series:
        return _empty()
    values = [value for _, points, _ in series for value in points if value is not None]
    if not values:
        return _empty()
    top, ticks = _axis(max(values), integer=integer, fmt=y_fmt)
    plot_h = height - PAD_T - PAD_B
    slot = (WIDTH - PAD_L - PAD_R) / len(labels)
    base = PAD_T + plot_h
    parts = [_grid(top, ticks, plot_h)]
    for name, points, color in series:
        segments: list[list[tuple[float, float, float]]] = []
        current: list[tuple[float, float, float]] = []
        for index, value in enumerate(points):
            if value is None:
                if current:
                    segments.append(current)
                    current = []
                continue
            x = PAD_L + slot * (index + 0.5)
            y = base - (max(value, 0) / top) * plot_h
            current.append((value, x, y))
        if current:
            segments.append(current)
        for segment in segments:
            if len(segment) == 1:
                _, x, y = segment[0]
                parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.4" fill="{color}"/>')
                continue
            path = "M" + " L".join(f"{x:.1f} {y:.1f}" for _, x, y in segment)
            if area:
                first_x = segment[0][1]
                last_x = segment[-1][1]
                parts.append(f'<path d="{path} L{last_x:.1f} {base:.1f} L{first_x:.1f} {base:.1f} Z" fill="{color}" opacity=".10"/>')
            parts.append(f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
            if len(labels) <= 31:
                for value, x, y in segment:
                    parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.2" fill="{color}"><title>{escape(name)} {escape(value_fmt(value))}</title></circle>')
    parts.append(_x_labels(labels, len(labels), height))
    return f'<svg class="chart-svg" viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(aria_label)}">{"".join(parts)}</svg>'


def activity_chart(
    labels: Sequence[str],
    counts: Sequence[tuple[int, int, int, int]],
    users: Sequence[int],
    urls: Sequence[str],
) -> str:
    """Draw stacked run counts and a distinct-user line on the same date grid."""
    if not labels:
        return _empty()
    height, axis_y = 196, 29
    plot_h = height - axis_y - PAD_B
    base = axis_y + plot_h
    slot = (WIDTH - PAD_L - HOME_RIGHT) / len(labels)
    bar_w = min(34, slot * 0.58)
    run_top, run_ticks = _axis(max(map(sum, counts)), integer=True, fmt=_fmt_int)
    user_top, user_ticks = _axis(max(users), integer=True, fmt=_fmt_int)
    parts = [
        f'<g transform="translate(0 {axis_y - PAD_T})">{_grid(run_top, run_ticks, plot_h, HOME_RIGHT)}</g>',
        f'<text x="{PAD_L}" y="13" fill="{TEXT}" font-size="11">运行（次）</text>',
        f'<text x="{WIDTH - HOME_RIGHT}" y="13" text-anchor="end" fill="var(--home-users)" font-size="11">活跃用户（人）</text>',
    ]
    for tick, label in user_ticks:
        y = base - tick * plot_h / user_top
        parts.append(f'<text x="{WIDTH - HOME_RIGHT + 8}" y="{y + 3:.1f}" fill="var(--home-users)" font-size="10">{label}</text>')
    line_points, targets = [], []
    for index, (label, day, people, url) in enumerate(zip(labels, counts, users, urls, strict=True)):
        left = PAD_L + slot * index
        x = left + slot / 2
        stack = 0
        for count, (_, color) in zip(day, ACTIVITY_STATUSES, strict=True):
            if count:
                bar_h = count * plot_h / run_top
                stack += bar_h
                parts.append(f'<rect x="{x - bar_w / 2:.2f}" y="{base - stack:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" fill="{color}"/>')
        line_points.append((x, base - people * plot_h / user_top))
        status_text = " · ".join(f"{name} {count}" for count, (name, _) in zip(day, ACTIVITY_STATUSES, strict=True))
        title = escape(f"{label} · 运行 {sum(day)} 次 · {status_text} · 活跃用户 {people} 人")
        targets.append(
            f'<a class="chart-day-link" href="{escape(url)}" aria-label="{title}，查看运行记录"><title>{title}</title>'
            f'<rect x="{left:.2f}" y="{axis_y - 5}" width="{slot:.2f}" height="{height - axis_y + 5}"/></a>'
        )
    coords = " ".join(f"{x:.2f},{y:.2f}" for x, y in line_points)
    parts.append(f'<polyline points="{coords}" fill="none" stroke="var(--home-users)" stroke-width="2" stroke-linejoin="round"/>')
    if len(labels) <= 31:
        for x, y in line_points:
            parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.6" fill="var(--home-users)" stroke="white" stroke-width=".8"/>')
    parts.append(_x_labels(labels, len(labels), height, pad_right=HOME_RIGHT, include_last=True))
    return f'<svg class="chart-svg" viewBox="0 0 {WIDTH} {height}" role="group" aria-label="每日运行与活跃用户">{"".join(parts + targets)}</svg>'


def consumption_chart(
    labels: Sequence[str],
    tokens_by_model: Sequence[dict[str, int]],
    costs: Sequence[float | None],
    cost_labels: Sequence[str],
    partial: Sequence[bool],
    *,
    cost_tick: Callable[[float], str],
    token_tick: Callable[[float], str],
) -> str:
    """Overlay estimated cost on daily Token bars stacked by model family."""
    maximum = max((value for value in costs if value is not None), default=0)
    return _token_chart(
        labels, tokens_by_model, MODEL_FAMILIES, list(zip(costs, cost_labels, partial, strict=True)),
        line_name="估算成本", axis_title="估算成本（元）", line_color="var(--home-cost)",
        line_axis=_axis(maximum, integer=False, fmt=cost_tick), token_tick=token_tick,
    )


TOKEN_COMPONENTS = (
    ("uncached", "未命中输入", "var(--blue)"),
    ("cached", "命中输入", "var(--home-glm)"),
    ("output", "输出", "var(--warn)"),
)


def cache_chart(
    labels: Sequence[str],
    inputs: Sequence[int],
    outputs: Sequence[int],
    hits: Sequence[int],
    *,
    token_tick: Callable[[float], str],
) -> str:
    """Cache reads are part of input. A day without input has no hit rate."""
    breakdown = []
    points = []
    for total, output, hit in zip(inputs, outputs, hits, strict=True):
        cached = min(total, max(0, hit))
        breakdown.append({"uncached": total - cached, "cached": cached, "output": output})
        rate = 100 * cached / total if total else None
        points.append((rate, f"{rate:.1f}%" if rate is not None else "—", False))
    return _token_chart(
        labels, breakdown, TOKEN_COMPONENTS, points,
        line_name="缓存命中率", axis_title="缓存命中率", line_color="var(--line-color)",
        line_axis=(100, [(tick, f"{tick}%") for tick in range(0, 101, 25)]), token_tick=token_tick,
    )


def _token_chart(
    labels: Sequence[str],
    breakdown: Sequence[dict[str, int]],
    series: Sequence[tuple[str, str, str]],
    points: Sequence[tuple[float | None, str, bool]],
    *,
    line_name: str,
    axis_title: str,
    line_color: str,
    line_axis: tuple[float, list[tuple[float, str]]],
    token_tick: Callable[[float], str],
) -> str:
    if not labels:
        return _empty()
    height, axis_y = 196, 29
    plot_h = height - axis_y - PAD_B
    base = axis_y + plot_h
    slot = (WIDTH - PAD_L - HOME_RIGHT) / len(labels)
    bar_w = min(34, slot * 0.58)
    token_top, token_ticks = _axis(max(sum(day.values()) for day in breakdown), integer=True, fmt=token_tick)
    line_top, line_ticks = line_axis
    parts = [
        f'<text x="{PAD_L}" y="13" fill="{TEXT}" font-size="11">Token 用量</text>',
        f'<g transform="translate(0 {axis_y - PAD_T})">{_grid(token_top, token_ticks, plot_h, HOME_RIGHT)}</g>',
        f'<text x="{WIDTH - HOME_RIGHT}" y="13" text-anchor="end" fill="{line_color}" font-size="11">{escape(axis_title)}</text>',
    ]
    for tick, label in line_ticks:
        y = base - tick * plot_h / line_top
        parts.append(f'<text x="{WIDTH - HOME_RIGHT + 8}" y="{y + 3:.1f}" fill="{line_color}" font-size="10">{escape(label)}</text>')
    segments, dots, targets = [], [], []
    previous_known = False
    for index, (label, day, point) in enumerate(zip(labels, breakdown, points, strict=True)):
        value, value_label, is_partial = point
        left = PAD_L + slot * index
        x = left + slot / 2
        stack = 0.0
        details = []
        for key, name, color in series:
            count = day.get(key, 0)
            if count:
                bar_h = count * plot_h / token_top
                stack += bar_h
                parts.append(f'<rect x="{x - bar_w / 2:.2f}" y="{base - stack:.2f}" width="{bar_w:.2f}" height="{bar_h:.2f}" fill="{color}"/>')
                details.append(f"{name} {count:,}")
        if value is not None:
            y = base - value * plot_h / line_top
            segments.append(f"{'L' if previous_known else 'M'}{x:.2f} {y:.2f}")
            if len(labels) <= 31 or is_partial or not previous_known or index == len(labels) - 1:
                fill = "white" if is_partial else line_color
                dots.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="2.6" fill="{fill}" stroke="{line_color}" stroke-width="1.3"/>')
        previous_known = value is not None
        title = escape(" · ".join((label, f"Token {sum(day.values()):,}", *details, f"{line_name} {value_label}")))
        targets.append(f'<rect class="chart-day-target" x="{left:.2f}" y="{axis_y - 5}" width="{slot:.2f}" height="{height - axis_y + 5}"><title>{title}</title></rect>')
    if segments:
        line = " ".join(segments)
        parts.append(f'<path d="{line}" fill="none" stroke="white" stroke-width="4.5" stroke-linejoin="round"/>')
        parts.append(f'<path d="{line}" fill="none" stroke="{line_color}" stroke-width="2" stroke-linejoin="round"/>')
    parts.extend(dots)
    parts.append(_x_labels(labels, len(labels), height, pad_right=HOME_RIGHT, include_last=True))
    return f'<svg class="chart-svg" viewBox="0 0 {WIDTH} {height}" role="img" aria-label="每日 Token 用量与{escape(line_name)}">{"".join(parts + targets)}</svg>'


def bar_list(
    rows: Sequence[tuple[str, float, str]],
    *,
    color: str = "var(--blue)",
    value_fmt: Callable[[float], str] = _fmt_int,
    empty: str = "没有数据",
) -> str:
    """Horizontal HTML bars for categorical shares.

    ``rows`` holds ``(label, value, note)``; the note is only shown on hover so
    long token counts do not widen the column.
    """
    if not rows:
        return _empty(empty)
    top = max((value for _, value, _ in rows), default=0) or 1
    parts = []
    for label, value, note in rows:
        percent = max(2.0, (max(value, 0) / top) * 100) if value else 0.0
        title = f"{label} · {value_fmt(value)}" + (f" · {note}" if note else "")
        parts.append(
            f'<div class="chart-bar-row" title="{escape(title)}">'
            f'<span class="chart-bar-label">{escape(label)}</span>'
            f'<span class="chart-bar-track"><span class="chart-bar-fill" style="width:{percent:.1f}%;background:{color}"></span></span>'
            f'<span class="chart-bar-value">{escape(value_fmt(value))}</span>'
            "</div>"
        )
    return f'<div class="chart-bars">{"".join(parts)}</div>'
