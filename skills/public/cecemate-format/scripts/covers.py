"""Shared report cover selection and layout for DOCX and PDF."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART_WIDTH = 826
ART_HEIGHT = 1173
PAGE_HEIGHT_PT = 297 / 25.4 * 72
PAGE_WIDTH_PT = 210 / 25.4 * 72
ART_SCALE = PAGE_HEIGHT_PT / ART_HEIGHT
PAGE_INSET_PT = (PAGE_WIDTH_PT - ART_WIDTH * ART_SCALE) / 2
TITLE_TOKENS = re.compile(
    r"[A-Za-z0-9]+(?:[.·-][A-Za-z0-9]+)*|类脑智能|人工智能|产业链|产业|企业|上市公司|"
    r"风险监测|监测|月度|季度|年度|报告|简报|白皮书|分析|研究|评估|市场|投资|融资|数据|发展|行业|有限公司|.",
    re.S,
)


@dataclass(frozen=True)
class TextSlot:
    x: float
    y: float
    width: float
    height: float
    size: float
    color: str
    font: str
    bold: bool = False
    leading: float = 1.15

    def page_box(self) -> tuple[float, float, float, float]:
        return (
            PAGE_INSET_PT + self.x * ART_SCALE,
            self.y * ART_SCALE,
            self.width * ART_SCALE,
            self.height * ART_SCALE,
        )

    @property
    def weight(self) -> int:
        if self.font == "Roboto Medium":
            return 500
        return 700 if self.bold else 400


@dataclass(frozen=True)
class CoverPair:
    name: str
    title: TextSlot
    date: TextSlot

    def asset(self, side: str, suffix: str) -> Path:
        return ROOT / "assets" / "covers" / self.name / f"{side}.{suffix}"


def select_pair(content: dict, config: dict, requested: str = "auto") -> CoverPair | None:
    if requested == "classic":
        return None
    pairs = config.get("cover_pairs", {})
    if not pairs and requested == "auto":
        return None
    if requested == "auto":
        meta = content.get("meta") or {}
        key = meta.get("report_id") or json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        index = int.from_bytes(hashlib.sha256(str(key).encode()).digest()[:8], "big") % len(pairs)
        requested = sorted(pairs)[index]
    if requested not in pairs:
        raise ValueError(f"Unknown cover pair: {requested}")
    layout = pairs[requested]
    return CoverPair(requested, TextSlot(**layout["title"]), TextSlot(**layout["date"]))


def cover_date(meta: dict) -> str:
    value = str(meta.get("period") or "").strip()
    if not value:
        value = str(meta["date"]).strip()
        day = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
        return f"{day[1]}年{int(day[2])}月{int(day[3])}日" if day else value
    month = re.fullmatch(r"(\d{4})[-/.](\d{1,2})", value)
    if month:
        return f"{month[1]}年{int(month[2])}月"
    date_range = re.fullmatch(r"(\d{4}-\d{2}-\d{2})\s*(?:至|[-–—~～])\s*(\d{4}-\d{2}-\d{2})", value)
    if date_range:
        try:
            start, end = map(date.fromisoformat, date_range.groups())
        except ValueError:
            return value
        if (start.year, start.month, start.day) == (end.year, end.month, 1) and end.day == monthrange(start.year, start.month)[1]:
            return f"{start.year}年{start.month}月"
        return f"{start:%Y.%m.%d}–{end.strftime('%m.%d' if start.year == end.year else '%Y.%m.%d')}"
    return value


def _advance(text: str) -> float:
    return sum(
        0.56 if char.isascii() and char.isdigit()
        else 0.28 if char in ". ,"
        else 1 if unicodedata.east_asian_width(char) in {"W", "F", "A"}
        else 0.62
        for char in text
    )


def _wrap_title(text: str, capacity: float) -> list[str]:
    lines = [""]
    width = 0.0
    for token in TITLE_TOKENS.findall(text):
        if token == "\n":
            lines.append("")
            width = 0.0
            continue
        parts = (token,) if _advance(token) <= capacity else tuple(token)
        for part in parts:
            advance = _advance(part)
            if width + advance > capacity:
                lines.append("")
                width = 0.0
            lines[-1] += part
            width += advance
    return lines


def fit_text(text: str, slot: TextSlot, max_lines: int) -> tuple[list[str], float]:
    """Use Figma's size when it fits and preserve complete terms when wrapping."""
    for size in range(round(slot.size), 9, -1):
        capacity = slot.width / size
        lines = _wrap_title(text, capacity) if max_lines > 1 else [text] if _advance(text) <= capacity else None
        if lines and len(lines) <= max_lines and len(lines) * size * slot.leading <= slot.height:
            return lines, size * ART_SCALE
    raise ValueError("Cover text does not fit the design area")
