#!/usr/bin/env python3
"""把 CeCeMate content.json 渲染为打印版 PDF（WeasyPrint）。

PDF 与 DOCX 使用同一份结构化内容，但不要求 DOCX→PDF 同源；两者各自按
CeCeMate 文档规范落版并各自校验。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from covers import DATE_FONT_FAMILY, DATE_FONT_FILE, PAGE_HEIGHT_PT, PAGE_WIDTH_PT, cover_date, fit_text, select_pair

import content_blocks
from naming import output_stem
from numbering import numbered_blocks
from utf8_env import child_env

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG = ROOT / "brand-config.json"
DEFAULT_TEMPLATE = ROOT / "templates" / "print.html"
DISCLAIMER = "内容由 AI 生成，请核实重要信息"


def _css_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("<", "\\3C ").replace(">", "\\3E ").replace("\n", " ")


def _print_vars(config: dict) -> str:
    web = config["web"]
    colors = web["colors"]
    lines: list[str] = []
    for name in ("600", "700", "800"):
        lines.append(f"    --blue-{name}: {colors['blue'][name]};")
    for name in ("300", "400", "500", "900", "1000", "1100", "1200"):
        lines.append(f"    --gray-{name}: {colors['gray'][name]};")
    lines.append(f"    --font-body: {web['page']['body_font_stack']};")
    return "\n".join(lines)


def _meta_html(meta: dict) -> str:
    lines = [
        f"报告主体：{meta.get('title') or '—'}",
        f"报告期：{meta.get('period') or '—'}",
        f"数据口径：{meta.get('scope') or '—'}",
        f"编制单位：{meta.get('author') or '—'}",
    ]
    return "<br>".join(content_blocks._esc(line) for line in lines[:4])


def _artwork(catalog, meta: dict, assets: Path, side: str) -> str:
    url = f"{catalog.name}-{side}.png"
    shutil.copyfile(catalog.asset(side, "png"), assets / url)
    image = (
        f'<img src="assets/{url}" alt="" style="left:0;top:0;'
        f'width:{PAGE_WIDTH_PT}pt;height:{PAGE_HEIGHT_PT}pt">'
    )
    labels = []
    if side == "front":
        for text, slot, limit in ((meta["title"], catalog.title, 3), (cover_date(meta), catalog.date, 1)):
            x, y, width, _ = slot.page_box()
            lines, size = fit_text(str(text), slot, limit)
            font = content_blocks._esc(_css_string(slot.font))
            style = (
                f"top:{y}pt;left:{x}pt;width:{width}pt;font-size:{size}pt;color:#{slot.color};"
                f'font-family:&quot;{font}&quot;,&quot;Noto Sans CJK SC&quot;,sans-serif;'
                f"font-weight:{slot.weight};line-height:{slot.leading}"
            )
            value = "<br>".join(content_blocks._esc(line) for line in lines)
            labels.append(f'<p class="artwork-text" style="{style}">{value}</p>')
    return f'<section class="artwork artwork-{side}">{image}{"".join(labels)}</section>'


def render(content_path: Path, out_dir: Path, config_path: Path, template_path: Path, cover_pair: str = "auto") -> Path:
    content = json.loads(content_path.read_text(encoding="utf-8"))
    config = json.loads(config_path.read_text(encoding="utf-8"))
    meta = content.get("meta") or {}
    if not meta.get("title"):
        raise ValueError("meta.title 必填")
    if not meta.get("date"):
        raise ValueError("meta.date 必填")

    out_dir.mkdir(parents=True, exist_ok=True)
    assets = out_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / "assets" / "logo.png", assets / "logo.png")

    blocks = numbered_blocks(content.get("blocks") or [], str(meta.get("numbering") or "chapter"))
    blocks, toc_entries = content_blocks.prepare_toc(blocks)
    body = content_blocks._blocks(blocks, content_path.parent, out_dir, config, toc_entries)

    template = template_path.read_text(encoding="utf-8")
    pair = select_pair(content, config, cover_pair)
    back_cover = ""
    if pair:
        front_cover = _artwork(pair, meta, assets, "front")
        back_cover = _artwork(pair, meta, assets, "back")
        if pair.date.font == DATE_FONT_FAMILY:
            shutil.copyfile(DATE_FONT_FILE, assets / DATE_FONT_FILE.name)
            font_style = (
                f'<style>@font-face {{font-family: "{DATE_FONT_FAMILY}"; '
                f'src: url("assets/{DATE_FONT_FILE.name}"); font-weight: 500;}}</style>'
            )
            template = template.replace("</head>", f"{font_style}</head>", 1)
        template, count = re.subn(r"<!-- cover:start -->.*?<!-- cover:end -->", lambda _: front_cover, template, count=1, flags=re.S)
        if not count or "{{BACK_COVER}}" not in template:
            raise ValueError("Print template does not support a cover pair")
        template = template.replace("</head>", f'<meta name="keywords" content="cecemate-cover:{pair.name}"></head>', 1)
    doc_name = _css_string(str(meta.get("header_title") or meta["title"])[:40])
    values = {
        "{{PRINT_VARS}}": _print_vars(config),
        "{{TITLE}}": content_blocks._esc(meta["title"]),
        "{{SUBTITLE}}": content_blocks._esc(meta.get("subtitle") or ""),
        "{{META}}": _meta_html(meta),
        "{{DATE}}": content_blocks._esc(meta["date"]),
        "{{VERSION}}": content_blocks._esc(meta.get("version") or "v1.0"),
        "{{DOC_NAME}}": doc_name,
        "{{CONTENT}}": body,
        "{{DISCLAIMER}}": content_blocks._esc(config["doc"]["disclaimer"]["text"]),
        "{{LOGO_SRC}}": "assets/logo.png",
        "{{BACK_COVER}}": back_cover,
    }
    for key, value in values.items():
        template = template.replace(key, value)

    stem = output_stem(meta)
    html_path = out_dir / f"{stem}.print.html"
    html_path.write_text(template, encoding="utf-8")

    from weasyprint import HTML

    pdf_path = out_dir / f"{stem}.pdf"
    HTML(filename=str(html_path), base_url=str(out_dir)).write_pdf(str(pdf_path))
    return pdf_path


def main() -> int:
    parser = argparse.ArgumentParser(description="渲染 CeCeMate PDF（WeasyPrint）")
    parser.add_argument("content", type=Path, help="content.json")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    parser.add_argument("--cover-pair", default="auto")
    parser.add_argument("--skip-check", action="store_true")
    args = parser.parse_args()

    try:
        pdf = render(args.content, args.out, args.config, args.template, args.cover_pair)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"PDF 渲染失败：{exc}", file=sys.stderr)
        return 1
    except ImportError as exc:
        print(f"PDF 渲染失败：缺少 WeasyPrint：{exc}", file=sys.stderr)
        return 1

    if not args.skip_check:
        result = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "check_pdf_required.py"), str(pdf), "--config", str(args.config)],
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=child_env(),
            check=False,
        )
        if result.returncode != 0:
            print(result.stderr or result.stdout, file=sys.stderr)
            return result.returncode
    print(pdf)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
