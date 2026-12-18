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


def _grid(top: float, ticks: Sequence[tuple[float, str]], plot_h: float, height: int) -> str:
    parts = []
    for value, label in ticks:
        y = PAD_T + plot_h - (value / top) * plot_h
        parts.append(f'<line x1="{PAD_L}" y1="{y:.1f}" x2="{WIDTH - PAD_R}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{PAD_L - 8}" y="{y + 3:.1f}" text-anchor="end" fill="{TEXT}" font-size="10">{escape(label)}</text>')
    return "".join(parts)


def _x_labels(labels: Sequence[str], n: int, height: int) -> str:
    if n == 0:
        return ""
    slot = (WIDTH - PAD_L - PAD_R) / n
    every = max(1, math.ceil(n / 7))
    parts = []
    for index, label in enumerate(labels):
        if index % every:
            continue
        x = PAD_L + slot * (index + 0.5)
        parts.append(f'<text x="{x:.1f}" y="{height - 8}" text-anchor="middle" fill="{TEXT}" font-size="10">{escape(label)}</text>')
    return "".join(parts)


def _empty(message: str = "窗口内没有数据") -> str:
    return f'<div class="chart-empty">{escape(message)}</div>'


def stacked_bars(
    points: Sequence[tuple[str, float, float]],
    *,
    height: int = 196,
    ok_color: str = "var(--blue)",
    bad_color: str = "var(--bad)",
    ok_label: str = "成功",
    bad_label: str = "失败 / 中断",
    aria_label: str = "每日运行量",
    interrupted: Sequence[float] | None = None,
) -> str:
    """One stacked column per day: success on the bottom, failure on top."""
    if not points:
        return _empty()
    middle = interrupted if interrupted is not None else [0] * len(points)
    top, ticks = _axis(max(ok + bad + stop for (_, ok, bad), stop in zip(points, middle, strict=True)), integer=True, fmt=_fmt_int)
    plot_h = height - PAD_T - PAD_B
    slot = (WIDTH - PAD_L - PAD_R) / len(points)
    bar_w = max(3.0, min(28.0, slot * 0.62))
    parts = [_grid(top, ticks, plot_h, height)]
    for index, ((label, ok, bad), stop) in enumerate(zip(points, middle, strict=True)):
        x = PAD_L + slot * index + (slot - bar_w) / 2
        ok_h = (max(ok, 0) / top) * plot_h
        bad_h = (max(bad, 0) / top) * plot_h
        stop_h = (max(stop, 0) / top) * plot_h
        base = PAD_T + plot_h
        title = f"{label} · {ok_label} {_fmt_int(ok)} · {bad_label} {_fmt_int(bad)}"
        if interrupted is not None:
            title += f" · 中断 {_fmt_int(stop)}"
        parts.append(f"<g><title>{escape(title)}</title>")
        if ok_h > 0:
            parts.append(f'<rect x="{x:.1f}" y="{base - ok_h:.1f}" width="{bar_w:.1f}" height="{ok_h:.1f}" rx="2" fill="{ok_color}"/>')
        if bad_h > 0:
            parts.append(f'<rect x="{x:.1f}" y="{base - ok_h - bad_h:.1f}" width="{bar_w:.1f}" height="{bad_h:.1f}" rx="2" fill="{bad_color}"/>')
        if stop_h > 0:
            parts.append(f'<rect x="{x:.1f}" y="{base - ok_h - bad_h - stop_h:.1f}" width="{bar_w:.1f}" height="{stop_h:.1f}" rx="2" fill="var(--warn)"/>')
        parts.append("</g>")
    parts.append(_x_labels([label for label, _, _ in points], len(points), height))
    return f'<svg class="chart-svg" viewBox="0 0 {WIDTH} {height}" role="img" aria-label="{escape(aria_label)}">{"".join(parts)}</svg>'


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
    parts = [_grid(top, ticks, plot_h, height)]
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
