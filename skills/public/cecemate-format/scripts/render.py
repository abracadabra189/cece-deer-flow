#!/usr/bin/env python3
"""按需渲染 CeCeMate 文档产物。

用法：
    python scripts/render.py content.json --out OUT                      # 默认只出 DOCX
    python scripts/render.py content.json --out OUT --formats md
    python scripts/render.py content.json --out OUT --formats md,html,docx,pdf

    python scripts/render.py report.html --out OUT --formats html

HTML 草稿经 finalize_html.py 封装校验。保留 content.json 多格式渲染。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from check_artifact import DEFAULT_CONFIG, FORMATS, check, parse_formats, write_report
from utf8_env import child_env

SCRIPT_DIR = Path(__file__).resolve().parent
SCRIPTS = {
    "md": "render_md.py",
    "html": "content_blocks.py",
    "docx": "render_docx.py",
    "pdf": "render_pdf.py",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="按需渲染 CeCeMate Markdown / HTML / DOCX / PDF")
    parser.add_argument("content", type=Path, help="content.json 或 report.html")
    parser.add_argument("--out", type=Path, required=True, help="输出目录")
    parser.add_argument(
        "--formats",
        help=f"逗号分隔：{', '.join(FORMATS)}；省略时只生成 docx，显式选择 docx 时同时生成 pdf",
    )
    parser.add_argument("--skip-check", action="store_true")
    parser.add_argument("--check-report", type=Path, help="校验报告路径，默认写到产物目录")
    parser.add_argument("--cover-pair", default="auto", help="auto, classic, or a configured cover pair ID")
    args = parser.parse_args()

    if args.content.suffix.lower() in {".html", ".htm"}:
        from finalize_html import run

        return run(args.content, args.out, args.check_report, formats=args.formats)

    try:
        formats = ["docx"]
        if args.formats is not None:
            formats = parse_formats(args.formats)
            if "docx" in formats and "pdf" not in formats:
                formats.append("pdf")
    except ValueError as exc:
        print(f"渲染失败：{exc}", file=sys.stderr)
        return 1

    env = child_env()
    rendered = {}
    failure = None
    for fmt in formats:
        command = [sys.executable, str(SCRIPT_DIR / SCRIPTS[fmt]), str(args.content), "--out", str(args.out), "--skip-check"]
        if fmt in {"docx", "pdf"}:
            command += ["--cover-pair", args.cover_pair]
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
            failure = result.returncode
            break
        rendered[fmt] = result.stdout.strip()

    if not args.skip_check and rendered:
        report = check(args.content, args.out, list(rendered), DEFAULT_CONFIG)
        destination = args.check_report or args.out / "artifact_check.json"
        try:
            write_report(report, destination)
        except OSError as exc:
            print(f"校验失败：无法写入 {destination}：{exc}", file=sys.stderr)
            return 1
        if not report["ok"]:
            print("产物校验未通过：", file=sys.stderr)
            print("\n".join(f"- {issue}" for issue in report["issues"]), file=sys.stderr)
            return 1
    for output in rendered.values():
        print(output)
    return failure or 0


if __name__ == "__main__":
    raise SystemExit(main())
