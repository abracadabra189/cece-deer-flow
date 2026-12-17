#!/usr/bin/env python3
"""CeCeMate PDF 代码校验。

校验品牌与交付完整性：
- 封面 1.10cm Logo、每页 0.55cm 页眉 Logo，比例 5.27:1；
- 完整免责声明只在最后一页出现一次；
- 模板占位符未残留；
- PDF 非空且可打开。

A4、页边距、页码、分页、表格跨页、字体嵌入等要求写在 SKILL.md 中，由渲染器
和人工复核负责，脚本不拦截。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import fitz
from PIL import Image

from document_notice import DOCUMENT_NOTICE, NOTICE_PREFIX
from covers import ROOT

PLACEHOLDERS = {
    "{{TITLE}}",
    "{{SUBTITLE}}",
    "{{META}}",
    "{{DATE}}",
    "{{VERSION}}",
    "{{PRINT_VARS}}",
    "{{DOC_NAME}}",
    "{{CONTENT}}",
    "{{DISCLAIMER}}",
    "{{LOGO_SRC}}",
    "{{BACK_COVER}}",
}
COVER_LOGO_HEIGHT = 31.18
HEADER_LOGO_HEIGHT = 15.59
TOLERANCE = 2.0
EXPECTED_RATIO = 2529 / 480
RATIO_TOLERANCE = 0.02


def _image_sizes(page: fitz.Page) -> list[tuple[float, float]]:
    sizes: list[tuple[float, float]] = []
    for image in page.get_images(full=True):
        for rect in page.get_image_rects(image[0]):
            sizes.append((float(rect.height), float(rect.width)))
    return sizes


def _has_cover_art(page: fitz.Page, asset: Path) -> bool:
    if not asset.is_file():
        return False
    with Image.open(asset) as image:
        pixels = image.convert("RGB").tobytes()
        for xref, _, width, height, *_ in page.get_images(full=True):
            if (width, height) != image.size:
                continue
            rects = page.get_image_rects(xref)
            if any(rect.width >= page.rect.width * 0.98 and rect.height >= page.rect.height * 0.98 for rect in rects):
                if fitz.Pixmap(page.parent, xref).samples == pixels:
                    return True
    return False


def validate(pdf: Path, config_path: Path) -> list[str]:
    if pdf.suffix.lower() != ".pdf" or not pdf.is_file():
        return ["P-PACKAGE：请提供存在的 PDF 文件。"]
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, KeyError, ValueError) as exc:
        return [f"P-CONFIG：无法读取 brand-config.json：{exc}"]

    try:
        document = fitz.open(str(pdf))
    except Exception as exc:
        return [f"P-PACKAGE：无法读取 PDF：{exc}"]
    if document.page_count < 1:
        return ["P-PACKAGE：PDF 为空。"]

    issues: list[str] = []
    all_text = "".join(page.get_text("text") for page in document)
    remaining = sorted(marker for marker in PLACEHOLDERS if marker in all_text)
    if remaining:
        issues.append(f"P-PLACEHOLDER：模板占位符未替换：{', '.join(remaining)}")

    keywords = (document.metadata or {}).get("keywords") or ""
    has_back = keywords.startswith("cecemate-cover:")
    if has_back:
        pair = keywords.removeprefix("cecemate-cover:")
        assets = ROOT / "assets" / "covers" / pair
        if (
            pair not in config.get("cover_pairs", {}) or document.page_count < 3
            or not _has_cover_art(document[0], assets / "front.png")
            or not _has_cover_art(document[-1], assets / "back.png")
            or document[-1].get_text("text").strip()
        ):
            issues.append("P-COVER-PAIR：封面和封底应使用配对登记的全页素材，封底不得带正文或页码。")
    cover_sizes = _image_sizes(document[0])
    cover_ok = False
    for height, width in cover_sizes:
        if abs(height - COVER_LOGO_HEIGHT) <= TOLERANCE:
            cover_ok = True
            if abs(width / height - EXPECTED_RATIO) / EXPECTED_RATIO > RATIO_TOLERANCE:
                issues.append("P-LOGO-ASPECT：封面 Logo 不得拉伸，必须保持 5.27:1。")
    if not has_back and not cover_ok:
        issues.append("P-LOGO-COVER：封面必须包含约 1.10cm 的 Logo。")

    body_end = document.page_count - int(has_back)
    for index in range(1, body_end):
        sizes = _image_sizes(document[index])
        header_ok = False
        for height, width in sizes:
            if abs(height - HEADER_LOGO_HEIGHT) <= TOLERANCE:
                header_ok = True
                if abs(width / height - EXPECTED_RATIO) / EXPECTED_RATIO > RATIO_TOLERANCE:
                    issues.append(f"P-LOGO-ASPECT：第 {index + 1} 页页眉 Logo 不得拉伸。")
        if not header_ok:
            issues.append(f"P-LOGO-HEADER：第 {index + 1} 页缺少约 0.55cm 的页眉 Logo。")

    last_body = max(0, body_end - 1)
    # Line wrapping and font changes can introduce whitespace in extracted PDF text.
    notice = "".join(DOCUMENT_NOTICE.split())
    last_text = "".join(document[last_body].get_text("text").split())
    compact = "".join(all_text.split())
    if notice not in last_text or compact.count(notice) != 1 or compact.count("".join(NOTICE_PREFIX.split())) != 1:
        issues.append("P-DISCLAIMER：完整免责声明必须且只能出现在最后一页正文。")

    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description="检查 CeCeMate PDF 的 Logo 与免责声明。")
    parser.add_argument("pdf", type=Path, help="待检查的 PDF 文件")
    parser.add_argument(
        "--config",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "brand-config.json",
        help="brand-config.json 路径（默认使用技能根目录）",
    )
    args = parser.parse_args()

    issues = validate(args.pdf, args.config)
    if issues:
        print("PDF 检查未通过：", file=sys.stderr)
        print("\n".join(f"- {issue}" for issue in issues), file=sys.stderr)
        return 1
    print("PDF Logo 与免责声明检查通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
