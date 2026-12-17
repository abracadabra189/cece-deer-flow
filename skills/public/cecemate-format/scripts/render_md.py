#!/usr/bin/env python3
"""把 CeCeMate content.json 渲染为确定性 Markdown。

Markdown 与 DOCX / PDF / HTML 使用同一份 content.json 和同一套标题编号规则：
摘要标题不编号，正文标题按 `meta.numbering` 编号，`numbered: false` 不消耗
章节号。脚本只做结构转换，不改写任何事实、数字或措辞。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

from document_notice import NOTICE_PREFIX
from naming import output_stem
from numbering import numbered_blocks

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG = ROOT / "brand-config.json"
SUPPORTED_FIGURES = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
PAGE_BREAK = "<!-- pagebreak -->"
TONE_LABELS = {
    "info": "说明",
    "success": "结论",
    "warning": "提示",
    "danger": "风险",
    "todo": "待办",
    "neutral": "备注",
}


def _cell(value: object) -> str:
    """Escape one Markdown table cell without rewriting its content."""
    text = str(value)
    text = text.replace("\\", "\\\\").replace("|", "\\|")
    text = re.sub(r"\r\n|\r|\n", "<br>", text)
    return text.strip()


def _inline(text: object) -> str:
    """Content already uses the only supported inline syntax: ``**bold**``."""
    return str(text)


def _tone(value: object) -> str:
    tone = str(value or "neutral")
    return tone if tone in TONE_LABELS else "neutral"


def _resolve_figure(src: str, base: Path) -> Path:
    path = (base / src).resolve()
    if base.resolve() not in path.parents and path != base.resolve():
        raise ValueError(f"图形路径越界：{src}")
    if not path.is_file():
        raise ValueError(f"图形不存在：{src}")
    if path.suffix.lower() not in SUPPORTED_FIGURES:
        raise ValueError(f"不支持的图形格式：{path.suffix}")
    return path


class MarkdownRenderer:
    def __init__(self, content_path: Path, out_dir: Path, config: dict):
        self.base = content_path.parent
        self.out_dir = out_dir
        self.config = config
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.figures_dir = out_dir / "figures"
        self._figure_index = 0
        self.chunks: list[str] = []

    def emit(self, text: str) -> None:
        if text:
            self.chunks.append(text)

    def _figure(self, block: dict) -> str:
        src = block.get("src")
        if not src:
            raise ValueError("figure 缺少 src")
        path = _resolve_figure(str(src), self.base)
        self._figure_index += 1
        target = self.figures_dir / f"figure-{self._figure_index:02d}{path.suffix.lower()}"
        self.figures_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        caption = str(block.get("caption") or "图")
        parts = [f"![{_inline(caption)}](figures/{target.name})"]
        source = block.get("source")
        if source:
            parts.append(str(source))
        return "\n\n".join(parts)

    def _table(self, block: dict) -> str:
        caption = block.get("caption")
        source = block.get("source")
        columns = block.get("columns") or []
        rows = block.get("rows") or []
        if not columns:
            raise ValueError("table 缺少 columns")
        for row in rows:
            if len(row) != len(columns):
                raise ValueError("table 每行单元格数必须与 columns 一致")
        header = "| " + " | ".join(_cell(column.get("label", "")) for column in columns) + " |"
        divider = "| " + " | ".join(
            "---:" if column.get("align") == "right" else "---" for column in columns
        ) + " |"
        lines = [header, divider]
        for row in rows:
            lines.append("| " + " | ".join(_cell(value) for value in row) + " |")
        parts = []
        if caption:
            parts.append(str(caption))
        parts.append("\n".join(lines))
        if source:
            parts.append(str(source))
        return "\n\n".join(parts)

    def _toc(self, block: dict, entries: list[dict]) -> str:
        title = str(block.get("title") or "目录")
        lines = [f"**{title}**", ""]
        for entry in entries:
            level = min(max(int(entry.get("level", 1)), 1), 3)
            lines.append("  " * (level - 1) + f"- {_inline(entry.get('text', ''))}")
        return "\n".join(lines)

    def _list(self, items: list, ordered: bool) -> str:
        lines = []
        for index, item in enumerate(items, start=1):
            marker = f"{index}." if ordered else "-"
            lines.append(f"{marker} {_inline(item)}")
        return "\n".join(lines)

    def _data_note(self, block: dict) -> str:
        lines = []
        for key, label in (("source", "来源"), ("scope", "口径"), ("period", "时间范围")):
            if block.get(key):
                lines.append(f"> {label}：{_inline(block[key])}")
        limitations = block.get("limitations") or []
        if limitations:
            lines.append("> 已知局限：" + "；".join(_inline(item) for item in limitations))
        return "\n".join(lines)

    def _callout(self, block: dict) -> str:
        label = TONE_LABELS[_tone(block.get("tone"))]
        text = str(block.get("text", ""))
        return f"> **{label}**：{_inline(text)}" if text else f"> **{label}**"

    def _hero(self, block: dict) -> str:
        parts = []
        if block.get("title"):
            parts.append(f"**{_inline(block['title'])}**")
        if block.get("lead"):
            parts.append(str(block["lead"]))
        chips = block.get("chips") or []
        if chips:
            parts.append("\n".join(f"- {_inline(chip)}" for chip in chips))
        if block.get("tags"):
            parts.append(self._tags(block["tags"]))
        return "\n\n".join(parts)

    @staticmethod
    def _tags(items: list[dict]) -> str:
        texts = [_inline(item.get("text", "")) for item in items if item.get("text")]
        return "标签：" + "、".join(texts) if texts else ""

    def _metrics(self, block: dict) -> str:
        lines = []
        for item in block.get("items") or []:
            value = str(item.get("value", ""))
            unit = f" {item['unit']}" if item.get("unit") else ""
            change = f"（{item['change']}）" if item.get("change") else ""
            lines.append(f"- {_inline(item.get('label', ''))}：{value}{unit}{change}")
        return "\n".join(lines)

    def _conclusion(self, block: dict) -> str:
        parts = [f"**{_inline(block.get('title') or '综合研判')}**"]
        for text in block.get("paragraphs") or []:
            parts.append(str(text))
        findings = block.get("findings") or []
        if findings:
            parts.append(f"**{_inline(block.get('findings_title') or '关键发现')}**")
            parts.append("\n".join(f"- {_inline(item)}" for item in findings))
        return "\n\n".join(parts)

    def _matrix(self, block: dict) -> str:
        lines = []
        for item in block.get("items") or []:
            status = str(item.get("status") or "中性")
            text = str(item.get("text", ""))
            head = f"- **{_inline(item.get('title', ''))}**（{status}）"
            lines.append(f"{head}：{text}" if text else head)
        return "\n".join(lines)

    def _timeline(self, block: dict) -> str:
        lines = []
        for item in block.get("items") or []:
            date = str(item.get("date", ""))
            title = f"**{_inline(item.get('title', ''))}**"
            text = str(item.get("text", ""))
            head = f"- {date}　{title}" if date else f"- {title}"
            lines.append(f"{head}：{text}" if text else head)
        return "\n".join(lines)

    @staticmethod
    def _actions(block: dict) -> str:
        lines = []
        for item in block.get("items") or []:
            label = _inline(item.get("label", ""))
            href = str(item.get("href") or "#")
            lines.append(f"- [{label}]({href})")
        return "\n".join(lines)

    def _heading(self, block: dict) -> str:
        level = int(block.get("level", 1))
        return f"{'#' * (level + 1)} {_inline(block.get('text', ''))}"

    def _paragraph(self, block: dict) -> str:
        text = str(block.get("text", ""))
        return "\n\n".join(chunk for chunk in re.split(r"\n\s*\n", text) if chunk.strip())

    def _chart_row(self, block: dict) -> str:
        parts = []
        for key in ("primary", "secondary"):
            figure = block.get(key)
            if isinstance(figure, dict):
                parts.append(self._figure(figure))
        return "\n\n".join(parts)

    def render(self, content: dict) -> Path:
        meta = content.get("meta") or {}
        if not meta.get("title"):
            raise ValueError("meta.title 必填")
        if not meta.get("date"):
            raise ValueError("meta.date 必填")
        blocks = numbered_blocks(content.get("blocks") or [], str(meta.get("numbering") or "chapter"))
        toc_entries = [
            {
                "text": str(block.get("text", "")),
                "level": int(block.get("level", 1)),
            }
            for block in blocks
            if block.get("type") == "heading" and block.get("numbered", True)
        ]

        self.emit(f"# {meta['title']}")
        if meta.get("subtitle"):
            self.emit(str(meta["subtitle"]))
        cover = [
            f"- 报告主体：{meta.get('title') or '—'}",
            f"- 报告期：{meta.get('period') or '—'}",
            f"- 数据口径：{meta.get('scope') or '—'}",
            f"- 编制单位：{meta.get('author') or '—'}",
            f"- 日期：{meta['date']}",
            f"- 版本：{meta.get('version') or 'v1.0'}",
        ]
        self.emit("\n".join(cover))
        self.emit("---")

        for block in blocks:
            kind = block.get("type")
            if kind == "heading":
                self.emit(self._heading(block))
            elif kind == "paragraph":
                self.emit(self._paragraph(block))
            elif kind == "list":
                self.emit(self._list(block.get("items") or [], bool(block.get("ordered"))))
            elif kind == "table":
                self.emit(self._table(block))
            elif kind == "figure":
                self.emit(self._figure(block))
            elif kind == "toc":
                self.emit(self._toc(block, toc_entries))
            elif kind == "page_break":
                self.emit(PAGE_BREAK)
            elif kind == "callout":
                self.emit(self._callout(block))
            elif kind == "data_note":
                self.emit(self._data_note(block))
            elif kind == "hero":
                self.emit(self._hero(block))
            elif kind == "tags":
                self.emit(self._tags(block.get("items") or []))
            elif kind == "metrics":
                self.emit(self._metrics(block))
            elif kind == "chart_row":
                self.emit(self._chart_row(block))
            elif kind == "conclusion":
                self.emit(self._conclusion(block))
            elif kind == "matrix":
                self.emit(self._matrix(block))
            elif kind == "timeline":
                self.emit(self._timeline(block))
            elif kind == "actions":
                self.emit(self._actions(block))
            else:
                raise ValueError(f"未知 block type：{kind!r}")

        self.emit("---")
        self.emit(NOTICE_PREFIX)

        target = self.out_dir / f"{output_stem(meta)}.md"
        target.write_text("\n\n".join(self.chunks) + "\n", encoding="utf-8")
        return target


def render(content_path: Path, out_dir: Path, config_path: Path) -> Path:
    content = json.loads(content_path.read_text(encoding="utf-8"))
    config = json.loads(config_path.read_text(encoding="utf-8"))
    return MarkdownRenderer(content_path, out_dir, config).render(content)


def main() -> int:
    parser = argparse.ArgumentParser(description="渲染 CeCeMate Markdown")
    parser.add_argument("content", type=Path, help="content.json")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument(
        "--skip-check",
        action="store_true",
        help="Markdown 没有独立 checker；保留该开关以便与其它渲染器统一调用",
    )
    args = parser.parse_args()

    try:
        document = render(args.content, args.out, args.config)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"Markdown 渲染失败：{exc}", file=sys.stderr)
        return 1
    print(document)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
