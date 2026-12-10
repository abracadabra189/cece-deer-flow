"""S4 内容归一：run-dir 的 spec/blocks/charts/manifest → cecemate content.json。

产物（全部落在 <run-dir>/artifact/ 下）：
- content.json      规范内容（cecemate-format/scripts/render.py 的唯一输入）
- figures/*.svg     blocks 中 chart 对应的 SVG 副本（src 相对 content.json）
- exemptions.json   L3 数字回溯豁免片段（qual / focus / meta），只给校验器用，
                    不写进任何制品，避免 HTML 注释标记泄漏到交付物

退出码 0=ok / 1=映射失败。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from pathlib import Path

CONTENT_TOTAL_CM = 17.18
MIN_COL_CM = 1.4
MAX_COL_UNITS = 24
SUMMARY_TITLES = {"摘要", "执行摘要", "内容摘要", "报告摘要"}
APPENDIX_PREFIX = "附录"

_CN_PREFIX = re.compile(r"^[一二三四五六七八九十百零]+[、．.]\s*")
_AR_PREFIX = re.compile(r"^\d{1,2}(?:\.\d{1,2})+[\s、．.]*|^\d{1,2}[\s、．.]+")
_MARK = re.compile(r"\[\[[br]:(.+?)\]\]")


# ---------------------------------------------------------------- 文本工具

def strip_prefix(text: str) -> str:
    """去掉文稿里手写的章/节编号（cecemate 渲染器会重新编号）。"""
    out = str(text).strip()
    out = _CN_PREFIX.sub("", out)
    out = _AR_PREFIX.sub("", out)
    return out.strip()


def inline(text: str) -> str:
    """[[b:…]] / [[r:…]] → **…**（content.json 只支持加粗一种行内语法）。"""
    return _MARK.sub(r"**\1**", str(text))


def plain(text: str) -> str:
    """表格单元格：去掉强调标记，保持纯文本（DOCX 单元格不做行内解析）。"""
    return _MARK.sub(r"\1", str(text))


def display_width(value) -> int:
    return sum(2 if ord(ch) > 0x2E80 else 1 for ch in str(value))


def column_widths(headers, rows):
    """按内容宽度分配列宽，和固定为 17.18cm（DOCX 要求每列 width_cm）。"""
    weights = []
    for index, header in enumerate(headers):
        width = display_width(header)
        for row in rows:
            if index < len(row):
                width = max(width, min(display_width(row[index]), MAX_COL_UNITS))
        weights.append(max(width, 2))
    total = sum(weights) or len(weights)
    widths = [max(round(CONTENT_TOTAL_CM * w / total, 2), MIN_COL_CM) for w in weights]
    if sum(widths) > CONTENT_TOTAL_CM:
        scale = CONTENT_TOTAL_CM / sum(widths)
        widths = [round(w * scale, 2) for w in widths]
    widths[-1] = round(widths[-1] + round(CONTENT_TOTAL_CM - sum(widths), 2), 2)
    return widths


def source_note(as_of: str, source: str) -> str:
    return f"截至：{as_of}　数据来源：{source}"


# ---------------------------------------------------------------- 映射

def _chapters_with_h2(blocks):
    """哪些章（一级标题）本身带二级标题；没有的章里 h3 必须按 h2 落版。"""
    chapters, index, has_h2 = set(), -1, False
    for block in blocks:
        kind = block.get("t")
        if kind == "h1":
            if index >= 0 and has_h2:
                chapters.add(index)
            index += 1
            has_h2 = False
        elif kind == "h2":
            has_h2 = True
    if index >= 0 and has_h2:
        chapters.add(index)
    return chapters


def _heading(block, level, state, promote_h3):
    """标题映射：去手写编号；摘要不编号、正文首章标 body、附录不编号。

    章内没有 h2 时，渲染器会把 h3 编成 "6.0.1"；此时按 h2 落版，
    保持与原稿一致的 "6.1 / 6.2" 编号。
    """
    text = strip_prefix(block.get("text", ""))
    if level == 3 and promote_h3:
        level = 2
    item = {"type": "heading", "level": level, "text": text}
    appendix = text.startswith(APPENDIX_PREFIX)
    if level == 1 and text in SUMMARY_TITLES:
        item["region"] = "summary"
        item["numbered"] = False
        state["summary"] = True
        return item
    if level == 1:
        state["summary"] = False
        if not state["body"]:
            item["region"] = "body"
            state["body"] = True
    item["numbered"] = not appendix and not state["summary"]
    return item


def _table(block, spec, manifest):
    headers = [str(h) for h in block.get("headers") or []]
    if not headers:
        raise ValueError(f"table 缺少 headers：{block.get('title', '')}")
    rows = [[plain(cell) for cell in row] for row in block.get("rows") or []]
    for row in rows:
        if len(row) != len(headers):
            raise ValueError(f"table 行宽与表头不一致：{block.get('title', '')}")
    aligns = block.get("aligns") or []
    widths = column_widths(headers, rows)
    columns = [{"label": h,
                "align": "right" if (i < len(aligns) and aligns[i] == "num") else "left",
                "width_cm": widths[i]}
               for i, h in enumerate(headers)]
    caption = str(block.get("title") or "数据表")
    note = block.get("note") or source_note(spec.get("as_of", ""),
                                            manifest.get("sources", {}).get(block.get("dataset", ""), "行业洞察"))
    return {"type": "table", "caption": caption, "source": str(note), "columns": columns, "rows": rows}


def _figure(block, spec, charts, manifest, copied):
    chart_id = block.get("chart_id")
    if not chart_id:
        raise ValueError("chart 缺少 chart_id")
    meta = charts.get(chart_id) or {}
    title = str(block.get("title") or meta.get("title") or chart_id)
    as_of = str(meta.get("as_of") or spec.get("as_of", ""))
    source = str(meta.get("source")
                 or manifest.get("sources", {}).get(block.get("dataset", ""), "行业洞察"))
    copied.append(chart_id)
    return {"type": "figure", "src": f"figures/{chart_id}.svg", "caption": title,
            "source": source_note(as_of, source), "width_cm": CONTENT_TOTAL_CM}


def convert(blocks, spec, charts, manifest):
    """返回 (content_blocks, exemptions, figure_ids)。"""
    out, exemptions, copied = [], [], []
    state = {"body": False, "summary": False}
    chapters_with_h2 = _chapters_with_h2(blocks)
    chapter = -1
    in_focus = False
    for block in blocks:
        kind = block.get("t")
        qual = bool(block.get("qual"))
        if kind in ("h1", "h2", "h3"):
            if kind == "h1":
                chapter += 1
            level = {"h1": 1, "h2": 2, "h3": 3}[kind]
            item = _heading(block, level, state, chapter not in chapters_with_h2)
            if "重点分析方向" in item["text"]:
                in_focus = True
            out.append(item)
            continue
        if kind == "para":
            text = inline(block.get("text", ""))
            out.append({"type": "paragraph", "text": text})
            if qual or in_focus:
                exemptions.append(text)
            if in_focus and str(block.get("text", "")).startswith("重点跟踪风险"):
                in_focus = False
            continue
        if kind == "scope":
            out.append({"type": "data_note",
                        "source": str(block.get("source", "行业洞察")),
                        "period": f"截至 {block.get('as_of', spec.get('as_of', ''))}"})
            continue
        if kind == "note":
            text = inline(block.get("text", ""))
            out.append({"type": "callout", "tone": "info", "text": text})
            if qual:
                exemptions.append(text)
            continue
        if kind == "chart":
            out.append(_figure(block, spec, charts, manifest, copied))
            continue
        if kind == "table":
            item = _table(block, spec, manifest)
            out.append(item)
            if qual:
                exemptions.append("".join(column["label"] for column in item["columns"]))
                exemptions.extend("".join(row) for row in item["rows"])
            continue
        raise ValueError(f"未知 block 类型：{kind!r}")
    return out, exemptions, copied


def build_meta(spec, basename):
    title = spec.get("doc_title") or f"{spec['region_name']}{spec['industry_name']}产业洞察报告"
    as_of = str(spec.get("as_of") or "")
    date = str(spec.get("generated_iso") or as_of)
    if not date:
        raise ValueError("spec 缺少 as_of/generated_iso，无法填充 meta.date")
    return {
        "numbering": "chapter",
        "title": title,
        "filename": basename,
        "subtitle": f"数据截至 {spec.get('as_of_cn') or as_of}",
        "report_id": str(spec.get("report_no") or ""),
        "period": f"截至 {as_of}",
        "scope": "本地 CECE MCP 产业数据",
        "author": "行业洞察 · 产业数据服务平台",
        "date": date,
        "version": "v1.0",
        "header_title": title[:40],
    }


def build(run_dir: Path, out_dir: Path | None = None):
    spec = json.loads((run_dir / "spec.json").read_text(encoding="utf-8"))
    blocks = json.loads((run_dir / "blocks.json").read_text(encoding="utf-8"))
    charts_path = run_dir / "charts" / "charts.json"
    charts = json.loads(charts_path.read_text(encoding="utf-8")) if charts_path.exists() else {}
    manifest_path = run_dir / "data" / "data_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    basename = re.sub(r'[\\/:*?"<>|\s]+', "", spec.get("doc_title")
                      or f"{spec['region_name']}{spec['industry_name']}产业洞察报告")
    content_blocks, fragments, figure_ids = convert(blocks, spec, charts, manifest)
    meta = build_meta(spec, basename)

    out_dir = out_dir or (run_dir / "artifact")
    figures_dir = out_dir / "figures"
    if figures_dir.exists():
        shutil.rmtree(figures_dir)
    figures_dir.mkdir(parents=True, exist_ok=True)
    for chart_id in figure_ids:
        src = run_dir / "charts" / f"{chart_id}.svg"
        if not src.is_file() or src.stat().st_size < 100:
            raise ValueError(f"图表 SVG 缺失或为空：{chart_id}")
        shutil.copyfile(src, figures_dir / f"{chart_id}.svg")

    content = {"schema": "cecemate-content/v1", "meta": meta, "blocks": content_blocks}
    (out_dir / "content.json").write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")

    meta_fragments = [str(meta[key]) for key in
                      ("title", "filename", "subtitle", "report_id", "period", "scope", "author", "date", "version")
                      if meta.get(key)]
    exemption_doc = {"fragments": [*meta_fragments, *fragments],
                     "counts": {"meta": len(meta_fragments), "blocks": len(fragments)}}
    (out_dir / "exemptions.json").write_text(json.dumps(exemption_doc, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    return {"content": str(out_dir / "content.json"),
            "blocks": len(content_blocks),
            "headings": sum(1 for b in content_blocks if b["type"] == "heading"),
            "tables": sum(1 for b in content_blocks if b["type"] == "table"),
            "figures": len(figure_ids),
            "exemptions": len(exemption_doc["fragments"]),
            "filename": basename}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    try:
        summary = build(Path(args.run_dir), Path(args.out) if args.out else None)
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(f"content.json 构建失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
