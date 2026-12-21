"""Finalize an authored report with a fixed brand shell and offline resources."""

import argparse
import base64
import hashlib
import json
import sys
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

from check_web_required import validate
from content_blocks import DEFAULT_CONFIG, ROOT, _css_vars, _logo_src
from naming import output_stem


def build(source: Path, config_path: Path):
    from report_source import read_draft

    title, styles, body, rows = read_draft(source)
    config = json.loads(config_path.read_text(encoding="utf-8"))
    notice = config["web"]["disclaimer"]["long"].replace("[页/报告]", "页面")
    logo = f'<img src="{_logo_src(config)}" alt="行业洞察">'
    css = (ROOT / "assets/brand-web.css").read_text(encoding="utf-8")
    js = ""
    permission = "'none'"
    if "data-interactive" in body:
        script = (ROOT / "assets/report-interactions.js").read_text(encoding="utf-8")
        digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        permission = f"'sha256-{digest}'"
        js = f"<script>{script}</script>"
    page = f"""<!doctype html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<base href="">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; base-uri 'none'; form-action 'none'; img-src data:; style-src 'unsafe-inline'; script-src {permission}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title>
<style>:root {{
{_css_vars(config)}
}}
{css}
{styles}</style></head>
<body>
<header class="cece-bar">{logo}<span>CeCeMate</span></header>
<main>{body}
<section class="disclaimer">{escape(notice)}</section></main>
<footer class="cece-bar">{logo}<span>CeCeMate 智能体生成</span></footer>
{js}</body></html>
"""
    return output_stem({"title": title}) + ".html", page, rows


def layout_check(path: Path, issues: list[str]) -> str:
    """Optional offline smoke check. Never launch a browser for unverified input."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError:
        return "unavailable"
    try:
        with sync_playwright() as runtime:
            if not Path(runtime.chromium.executable_path).is_file():
                return "unavailable"
            browser = runtime.chromium.launch(chromium_sandbox=True, timeout=5000)
            tab = browser.new_page(offline=True)
            tab.on("pageerror", lambda _: issues.append("页面交互脚本运行失败"))
            tab.goto(path.resolve().as_uri(), timeout=5000)
            for width in (1366, 420):
                tab.set_viewport_size({"width": width, "height": 800})
                problem = tab.evaluate("""() => {
                    const report = document.querySelector('.cece-report');
                    if (!report.innerText.trim() || !report.offsetHeight) return '正文不可见';
                    if ([...document.images].some(img => !img.naturalWidth)) return '图片加载失败';
                    if (document.documentElement.scrollWidth > innerWidth + 1 ||
                        report.scrollWidth > report.clientWidth + 1) return '正文横向溢出';
                    for (const el of report.querySelectorAll('article, section, p, figure')) {
                        if (el.clientHeight && el.scrollHeight > el.clientHeight + 2 &&
                            ['hidden','clip'].includes(getComputedStyle(el).overflowY)) return '内容被裁切';
                    }
                    return '';
                }""")
                if problem:
                    issues.append(f"{width}px：{problem}")
            browser.close()
    except Error:
        return "browser_unavailable"
    return "checked"


def inspect_page(path, expected, rows, config_path):
    issues = validate(path, config_path)
    if path.read_bytes() != expected.encode("utf-8"):
        issues.append("HTML 与草稿、数据或品牌资源不一致")
    layout = "skipped" if issues else layout_check(path, issues)
    return {
        "ok": not issues,
        "formats": ["html"],
        "issues": issues,
        "layout": layout,
        "artifacts": {"html": {"path": str(path), "table_rows": rows}},
    }


def deliver(source, out, receipt=None, *, verify_only=False, config_path=DEFAULT_CONFIG):
    from check_artifact import write_report

    name, page, rows = build(source, config_path)
    target = out / name
    receipt = receipt or out / "artifact_check.json"
    if source.resolve() == target.resolve() or receipt.resolve() in (source.resolve(), target.resolve()):
        raise ValueError("草稿、成品和校验报告不能使用相同路径")
    if verify_only:
        report = inspect_page(target, page, rows, config_path)
    else:
        out.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=out) as tmp:
            staged = Path(tmp) / name
            staged.write_bytes(page.encode("utf-8"))
            report = inspect_page(staged, page, rows, config_path)
            if report["ok"]:
                staged.replace(target)
    report["artifacts"]["html"]["path"] = str(target)
    write_report(report, receipt)
    if report["issues"]:
        raise ValueError("；".join(report["issues"]))
    return target


def run(source, out, receipt=None, *, formats=None, verify_only=False, config_path=DEFAULT_CONFIG):
    try:
        if formats is not None and formats.strip().lower() != "html":
            raise ValueError("HTML 草稿只能生成 HTML，其他格式请单独传入 content.json")
        target = deliver(source, out, receipt, verify_only=verify_only, config_path=config_path)
    except (OSError, ValueError, ImportError, SyntaxError, RecursionError) as exc:
        print(f"HTML 处理失败：{exc}", file=sys.stderr)
        return 1
    print(target)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--check-report", type=Path)
    args = parser.parse_args()
    raise SystemExit(run(args.source, args.out, args.check_report))
