#!/usr/bin/env python3
"""按需渲染 CeCeMate 文档产物（并行渲染 + 暂存合并）。

用法：
    python scripts/render.py content.json --out OUT                      # 默认只出 DOCX
    python scripts/render.py content.json --out OUT --formats md
    python scripts/render.py content.json --out OUT --formats md,html,docx,pdf

所有格式都从同一份 content.json 确定性渲染：Markdown 用 render_md.py，HTML 用
content_blocks.py + templates/web.html，DOCX 用 render_docx.py，PDF 用
render_pdf.py。HTML 不再由模型直接生成。

各格式会写同名派生文件（`assets/logo.png`、`figures/figure-XX.*`），直接并行写同一
输出目录会互相读到半截文件，因此每种格式先渲染到 `OUT/.render/<格式>/` 私有暂存目录，
全部成功后再合并回 `OUT`：制品直接落位，`assets/` 与 `figures/` 只补缺失文件。
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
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
STAGING_DIR = ".render"


def parse_formats(raw: str) -> list[str]:
    requested = [item.strip().lower() for item in raw.split(",") if item.strip()]
    if not requested:
        raise ValueError(f"--formats 至少选择一个：{', '.join(FORMATS)}")
    unknown = sorted(set(requested) - set(FORMATS))
    if unknown:
        raise ValueError(f"未知格式：{', '.join(unknown)}；可选：{', '.join(FORMATS)}")
    return [fmt for fmt in FORMATS if fmt in requested]


def _render_one(
    fmt: str, content: Path, out_dir: Path, skip_check: bool, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    command = [sys.executable, str(SCRIPT_DIR / SCRIPTS[fmt]), str(content), "--out", str(out_dir)]
    if skip_check:
        command.append("--skip-check")
    return subprocess.run(
        command,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def _merge(staging_dir: Path, out_dir: Path) -> None:
    """把单个格式的暂存目录合并回输出目录：制品直接落位，派生目录只补缺失文件。"""
    for path in sorted(staging_dir.iterdir()):
        target = out_dir / path.name
        if path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            for child in sorted(path.iterdir()):
                if child.is_file() and not (target / child.name).exists():
                    shutil.copy2(child, target / child.name)
        else:
            shutil.copy2(path, target)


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
    args = parser.parse_args()

    try:
        formats = parse_formats(args.formats)
    except ValueError as exc:
        print(f"渲染失败：{exc}", file=sys.stderr)
        return 1

    env = child_env()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    staging = out_dir / STAGING_DIR
    if staging.exists():
        shutil.rmtree(staging)

    results: dict[str, subprocess.CompletedProcess[str]] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(formats))) as pool:
        futures = {
            fmt: pool.submit(_render_one, fmt, args.content, staging / fmt, args.skip_check, env)
            for fmt in formats
        }
        for fmt in formats:
            results[fmt] = futures[fmt].result()

    failed = [fmt for fmt in formats if results[fmt].returncode != 0]
    if failed:
        for fmt in failed:
            print(results[fmt].stderr or results[fmt].stdout, file=sys.stderr)
        shutil.rmtree(staging, ignore_errors=True)
        return results[failed[0]].returncode

    produced = {
        fmt: sorted(path.name for path in (staging / fmt).iterdir() if path.is_file())
        for fmt in formats
    }
    for fmt in formats:
        _merge(staging / fmt, out_dir)
    shutil.rmtree(staging, ignore_errors=True)

    for fmt in formats:
        for name in produced[fmt]:
            print(out_dir / name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
