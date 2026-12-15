"""Shared report cover selection and layout for DOCX and PDF."""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ART_WIDTH = 826
ART_HEIGHT = 1173
PAGE_HEIGHT_PT = 297 / 25.4 * 72
ART_SCALE = PAGE_HEIGHT_PT / ART_HEIGHT
PAGE_INSET_PT = (210 / 25.4 * 72 - ART_WIDTH * ART_SCALE) / 2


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

    def page_box(self) -> tuple[float, float, float, float]:
        return (
            PAGE_INSET_PT + self.x * ART_SCALE,
            self.y * ART_SCALE,
            self.width * ART_SCALE,
            self.height * ART_SCALE,
        )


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
    date_range = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})\s*(?:至|[–—~～])\s*(\d{4})-(\d{2})-(\d{2})", value)
    if date_range:
        start = ".".join(date_range.groups()[:3])
        end = ".".join(date_range.groups()[4:] if date_range[1] == date_range[4] else date_range.groups()[3:])
        return f"{start}–{end}"
    return value


def fit_text(text: str, slot: TextSlot, max_lines: int) -> tuple[list[str], float]:
    """Wrap CJK titles conservatively and keep original characters."""
    for size in range(round(slot.size), 9, -1):
        capacity = slot.width / size
        lines = [""]
        width = 0.0
        for char in text:
            advance = 1 if unicodedata.east_asian_width(char) in {"W", "F", "A"} else 0.62
            if char == "\n" or width + advance > capacity:
                lines.append("")
                width = 0.0
                if char == "\n":
                    continue
            lines[-1] += char
            width += advance
        if len(lines) <= max_lines and len(lines) * size * 1.15 <= slot.height:
            return lines, size * ART_SCALE
    raise ValueError("Cover text does not fit the design area")
