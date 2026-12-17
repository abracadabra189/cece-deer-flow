#!/usr/bin/env python3
"""Lightweight upload pre-checker for cecemate-marketing-financial-analysis.

Classifies user-uploaded files into:
- direct_parse: spreadsheets / text PDFs / docx / doc / csv / json / txt / zip (pass straight to marketing_submit_collection)
- needs_vision: jpg/jpeg/png/webp images or scanned PDFs (avg < 30 chars/page) requiring multimodal read_file extraction
- unsupported: missing or unrecognized formats

Python 3.10 compatible.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

DIRECT_SUFFIXES = {".xlsx", ".xlsm", ".xls", ".docx", ".doc", ".csv", ".tsv", ".json", ".txt", ".md", ".zip"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}


def inspect_files(
    paths: list[str],
    *,
    render_dir: Path | None = None,
    max_scanned_pages: int = 6,
) -> dict[str, Any]:
    direct_parse: list[dict[str, Any]] = []
    needs_vision: list[dict[str, Any]] = []
    unsupported: list[dict[str, Any]] = []

    for raw in paths:
        p = Path(raw).expanduser()
        if not p.is_file():
            unsupported.append({"path": raw, "reason": "file_not_found"})
            continue
        suffix = p.suffix.lower()
        if suffix in DIRECT_SUFFIXES:
            direct_parse.append({"path": str(p), "format": suffix.lstrip(".")})
        elif suffix in IMAGE_SUFFIXES:
            needs_vision.append(
                {
                    "path": str(p),
                    "kind": "image",
                    "format": suffix.lstrip("."),
                    "pages": [str(p)],
                }
            )
        elif suffix == ".pdf":
            try:
                import fitz  # PyMuPDF

                doc = fitz.open(str(p))
                try:
                    total = len(doc)
                    if total == 0:
                        unsupported.append({"path": str(p), "reason": "empty_pdf"})
                        continue
                    step = max(1, total // 10)
                    samples = list(range(0, total, step))[:10]
                    avg_chars = sum(len(doc[i].get_text("text").strip()) for i in samples) / max(1, len(samples))
                    if avg_chars >= 30:
                        direct_parse.append(
                            {
                                "path": str(p),
                                "format": "pdf_text",
                                "page_count": total,
                            }
                        )
                    else:
                        rendered_pages: list[str] = []
                        if render_dir is not None:
                            render_dir.mkdir(parents=True, exist_ok=True)
                            for idx in range(min(total, max_scanned_pages)):
                                pix = doc[idx].get_pixmap(dpi=150)
                                out_png = render_dir / f"{p.stem}_p{idx + 1}.png"
                                pix.save(str(out_png))
                                rendered_pages.append(str(out_png))
                        needs_vision.append(
                            {
                                "path": str(p),
                                "kind": "scanned_pdf",
                                "format": "pdf_scanned",
                                "page_count": total,
                                "pages": rendered_pages,
                            }
                        )
                finally:
                    doc.close()
            except ImportError:
                needs_vision.append(
                    {
                        "path": str(p),
                        "kind": "pdf_no_pymupdf",
                        "format": "pdf",
                        "pages": [],
                    }
                )
        else:
            unsupported.append({"path": str(p), "format": suffix.lstrip("."), "reason": "unsupported_format"})

    return {
        "direct_parse": direct_parse,
        "needs_vision": needs_vision,
        "unsupported": unsupported,
        "all_direct": not needs_vision and not unsupported,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-check uploaded financial files for marketing analysis.")
    parser.add_argument("files", nargs="+", help="Paths to uploaded files")
    parser.add_argument("--render-dir", default=None, help="Optional directory to render scanned PDF preview PNGs")
    parser.add_argument("--max-scanned-pages", type=int, default=6, help="Max scanned PDF pages to render")
    args = parser.parse_args(argv)
    render_dir = Path(args.render_dir).expanduser().resolve() if args.render_dir else None
    result = inspect_files(args.files, render_dir=render_dir, max_scanned_pages=args.max_scanned_pages)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
