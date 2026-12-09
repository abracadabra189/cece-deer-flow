"""Shared heading numbering for every CeCeMate renderer.

DOCX, PDF, HTML and Markdown must agree on which headings carry a number, so
the region rules live here instead of inside one renderer. Summary headings
stay unnumbered, body headings are numbered by ``meta.numbering`` and
``numbered: false`` never consumes a chapter number.
"""

from __future__ import annotations

from copy import deepcopy

SUMMARY_TITLES = frozenset({"摘要", "执行摘要", "内容摘要", "报告摘要"})
HEADING_LEVELS = (1, 2, 3)


def cn_number(value: int) -> str:
    digits = "零一二三四五六七八九"
    if value <= 0:
        return str(value)
    if value < 10:
        return digits[value]
    if value < 20:
        return "十" + (digits[value % 10] if value % 10 else "")
    if value < 100:
        return digits[value // 10] + "十" + (digits[value % 10] if value % 10 else "")
    return str(value)


class Numbering:
    def __init__(self, mode: str = "chapter"):
        self.mode = mode if mode in {"chapter", "article", "none"} else "chapter"
        self.h1 = 0
        self.h2 = 0
        self.h3 = 0

    def prefix(self, level: int) -> str:
        if self.mode == "none":
            return ""
        if self.mode == "article":
            if level == 1:
                self.h1 += 1
                self.h2 = 0
                self.h3 = 0
                return f"第{cn_number(self.h1)}条　"
            if level == 2:
                self.h2 += 1
                self.h3 = 0
                return f"{self.h1}.{self.h2} "
            self.h3 += 1
            return f"{self.h1}.{self.h2}.{self.h3} "
        if level == 1:
            self.h1 += 1
            self.h2 = 0
            self.h3 = 0
            return f"{cn_number(self.h1)}、"
        if level == 2:
            self.h2 += 1
            self.h3 = 0
            return f"{self.h1}.{self.h2} "
        self.h3 += 1
        return f"{self.h1}.{self.h2}.{self.h3} "


def _heading_level(block: dict) -> int:
    try:
        level = int(block.get("level", 1))
    except (TypeError, ValueError):
        raise ValueError("heading.level 只能是 1/2/3") from None
    if level not in HEADING_LEVELS:
        raise ValueError("heading.level 只能是 1/2/3")
    return level


def plan_numbering(blocks: list[dict], mode: str = "chapter") -> list[dict]:
    """Return one entry per block describing its heading numbering state.

    Each entry carries ``in_summary`` (the region state when the block is
    rendered), ``numbered`` (whether the heading consumes a number) and
    ``prefix`` (the rendered number prefix, empty when unnumbered). ``toc``
    blocks never advance the summary/body state.
    """
    numbering = Numbering(mode)
    plan: list[dict] = []
    in_summary = False
    body_started = False
    for block in blocks:
        if not isinstance(block, dict):
            raise ValueError("blocks 的每一项必须是对象")
        kind = block.get("type")
        entry: dict = {"in_summary": in_summary, "numbered": False, "prefix": "", "level": None}
        if kind == "toc":
            plan.append(entry)
            continue
        if kind == "heading":
            level = _heading_level(block)
            region = block.get("region")
            if region not in (None, "summary", "body"):
                raise ValueError("heading.region 只能是 summary 或 body")
            summary_title = str(block.get("text", "")).strip() in SUMMARY_TITLES
            if not body_started and (region == "summary" or (region is None and summary_title)):
                in_summary = True
            elif region == "body" or (in_summary and level == 1):
                in_summary = False
            entry["in_summary"] = in_summary
            entry["level"] = level
            entry["numbered"] = bool(block.get("numbered", True)) and not in_summary
            entry["prefix"] = numbering.prefix(level) if entry["numbered"] else ""
        if not in_summary and not body_started:
            body_started = True
        plan.append(entry)
    return plan


def numbered_blocks(blocks: list[dict], mode: str = "chapter") -> list[dict]:
    """Return deep copies of ``blocks`` with heading text and flags resolved.

    Heading ``text`` gains its number prefix and ``numbered`` is normalised to
    the resolved value, so downstream TOC collection and parity checks see the
    same decisions in every format.
    """
    plan = plan_numbering(blocks, mode)
    result: list[dict] = []
    for block, entry in zip(blocks, plan, strict=True):
        item = deepcopy(block)
        if item.get("type") == "heading":
            item["numbered"] = entry["numbered"]
            if entry["prefix"]:
                item["text"] = entry["prefix"] + str(item.get("text", ""))
        result.append(item)
    return result
