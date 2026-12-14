#!/usr/bin/env python3
"""按需渲染 CeCeMate 文档产物。

用法：
    python scripts/render.py content.json --out OUT                      # 默认只出 DOCX
    python scripts/render.py content.json --out OUT --formats md
    python scripts/render.py content.json --out OUT --formats md,html,docx,pdf

所有格式都从同一份 content.json 确定性渲染：Markdown 用 render_md.py，HTML 用
content_blocks.py + templates/web.html，DOCX 用 render_docx.py，PDF 用
render_pdf.py。HTML 不再由模型直接生成。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from utf8_env import child_env

SCRIPT_DIR = Path(__file__).resolve().parent
FORMATS = ("md", "html", "docx", "pdf")
SCRIPTS = {
    "md": "render_md.py",
    "html": "content_blocks.py",
    "docx": "render_docx.py",
    "pdf": "render_pdf.py",
}


def parse_formats(raw: str) -> list[str]:
    requested = [item.strip().lower() for item in raw.split(",") if item.strip()]
    if not requested:
        raise ValueError(f"--formats 至少选择一个：{', '.join(FORMATS)}")
    unknown = sorted(set(requested) - set(FORMATS))
    if unknown:
        raise ValueError(f"未知格式：{', '.join(unknown)}；可选：{', '.join(FORMATS)}")
    return [fmt for fmt in FORMATS if fmt in requested]


def main() -> int:
    parser = argparse.ArgumentParser(description="按需渲染 CeCeMate Markdown / HTML / DOCX / PDF")
    parser.add_argument("content", type=Path, help="content.json")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument(
        "--formats",
        default="docx",
        help=f"逗号分隔：{', '.join(FORMATS)}；默认只生成 docx",
    )
    parser.add_argument("--skip-check", action="store_true")
    parser.add_argument("--cover-pair", default="auto", help="auto, classic, or a configured cover pair ID")
    args = parser.parse_args()

    try:
        formats = parse_formats(args.formats)
    except ValueError as exc:
        print(f"渲染失败：{exc}", file=sys.stderr)
        return 1

    env = child_env()
    for fmt in formats:
        command = [sys.executable, str(SCRIPT_DIR / SCRIPTS[fmt]), str(args.content), "--out", str(args.out)]
        if fmt in {"docx", "pdf"}:
            command += ["--cover-pair", args.cover_pair]
        if args.skip_check:
            command.append("--skip-check")
        result = subprocess.run(
            command,
            text=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            check=False,
        )
        if result.returncode != 0:
            print(result.stderr or result.stdout, file=sys.stderr)
            return result.returncode
        print(result.stdout.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
