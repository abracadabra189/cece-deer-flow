#!/usr/bin/env python3
"""校验 CeCeMate content.json 与它渲染出来的多格式产物。

检查范围（只做能机械判定的部分）：
- content.json 的结构必需项；
- 请求的格式文件是否存在；
- 产物里没有未替换的模板占位符；
- 产物没有引用远程资源；
- HTML 自包含（无外链脚本/样式/iframe，本地引用可解析）；
- DOCX / PDF / HTML 的既有 checker 通过；
- 跨格式一致性：标题、表格、图形数量与关键标题。

版式、分页、配色、图表数据正确性等仍需人工复核，本脚本不覆盖。
"""

from __future__ import annotations

import argparse
import hashlib
import html as html_module
import json
import posixpath
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from naming import output_stem
from numbering import numbered_blocks
from utf8_env import child_env

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DEFAULT_CONFIG = ROOT / "brand-config.json"

FORMATS = ("md", "html", "docx", "pdf")
EXTENSIONS = {"md": ".md", "html": ".html", "docx": ".docx", "pdf": ".pdf"}
CHECKERS = {
    "html": "check_web_required.py",
    "docx": "check_doc_required.py",
    "pdf": "check_pdf_required.py",
}
KNOWN_BLOCKS = {
    "heading",
    "paragraph",
    "list",
    "table",
    "figure",
    "toc",
    "page_break",
    "callout",
    "data_note",
    "hero",
    "tags",
    "metrics",
    "chart_row",
    "conclusion",
    "matrix",
    "timeline",
    "actions",
}
SUPPORTED_FIGURES = {".svg", ".png", ".jpg", ".jpeg", ".webp"}
PLACEHOLDER_RE = re.compile(r"\{\{[A-Za-z0-9_]+\}\}")
REMOTE_PREFIXES = ("http://", "https://", "//")
MD_HEADING_RE = re.compile(r"^#{2,6}\s")
MD_TABLE_RE = re.compile(r"^\|(?:\s*:?-{3,}:?\s*\|)+$")
MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)")
HTML_HEADING_RE = re.compile(r"<h[1-3][^>]*\bid=\"sec-")
HTML_RESOURCE_RE = re.compile(
    r"<(script|link|img|iframe|object|embed|source|video|audio|input)\b[^>]*?\b(src|href|data)\s*=\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
HTML_CSS_URL_RE = re.compile(r"url\(\s*[\"']?([^\"')]+)", re.IGNORECASE)
HTML_IMPORT_RE = re.compile(r"@import\s+[^;]+;", re.IGNORECASE)
PDF_REMOTE_ACTIONS = (b"/Launch", b"/GoToR", b"/GoToE")

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
DOCX_HEADING_STYLES = {"Heading1", "Heading2", "Heading3", "TOCHeading", "ContentsHeading"}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _plain(value: object) -> str:
    return _normalize(str(value).replace("**", ""))


def parse_formats(raw: str) -> list[str]:
    requested = [item.strip().lower() for item in raw.split(",") if item.strip()]
    if not requested:
        raise ValueError(f"--formats 至少选择一个：{', '.join(FORMATS)}")
    unknown = sorted(set(requested) - set(FORMATS))
    if unknown:
        raise ValueError(f"未知格式：{', '.join(unknown)}；可选：{', '.join(FORMATS)}")
    return [fmt for fmt in FORMATS if fmt in requested]


def _resolve_figure(src: str, base: Path) -> str | None:
    path = (base / src).resolve()
    if base.resolve() not in path.parents and path != base.resolve():
        return f"图形路径越界：{src}"
    if not path.is_file():
        return f"图形不存在：{src}"
    if path.suffix.lower() not in SUPPORTED_FIGURES:
        return f"不支持的图形格式：{path.suffix}"
    return None


def schema_issues(content: object, base: Path) -> list[str]:
    issues: list[str] = []
    if not isinstance(content, dict):
        return ["A-SCHEMA：content.json 顶层必须是对象"]
    meta = content.get("meta")
    if not isinstance(meta, dict):
        issues.append("A-SCHEMA-META：缺少 meta 对象")
        meta = {}
    else:
        if not str(meta.get("title") or "").strip():
            issues.append("A-SCHEMA-TITLE：meta.title 必填")
        if not str(meta.get("date") or "").strip():
            issues.append("A-SCHEMA-DATE：meta.date 必填")
        numbering = str(meta.get("numbering") or "chapter")
        if numbering not in {"chapter", "article", "none"}:
            issues.append(f"A-SCHEMA-NUMBERING：meta.numbering 只能是 chapter / article / none：{numbering}")
    blocks = content.get("blocks")
    if not isinstance(blocks, list):
        issues.append("A-SCHEMA-BLOCKS：blocks 必须是数组")
        return issues
    if not blocks:
        issues.append("A-SCHEMA-BLOCKS：blocks 不能为空")
    for index, block in enumerate(blocks, start=1):
        if not isinstance(block, dict):
            issues.append(f"A-SCHEMA-BLOCK：第 {index} 个 block 必须是对象")
            continue
        kind = block.get("type")
        if kind not in KNOWN_BLOCKS:
            issues.append(f"A-SCHEMA-TYPE：第 {index} 个 block 类型未知：{kind!r}")
        elif kind == "table":
            columns = block.get("columns") or []
            rows = block.get("rows") or []
            if not columns:
                issues.append(f"A-SCHEMA-TABLE：第 {index} 个 block 缺少 columns")
            if not str(block.get("caption") or "").strip():
                issues.append(f"A-SCHEMA-TABLE：第 {index} 个 block 缺少 caption")
            if not str(block.get("source") or "").strip():
                issues.append(f"A-SCHEMA-TABLE：第 {index} 个 block 缺少 source")
            for row in rows:
                if not isinstance(row, list) or len(row) != len(columns):
                    issues.append(f"A-SCHEMA-TABLE：第 {index} 个 block 每行单元格数必须与 columns 一致")
                    break
        elif kind in {"figure", "chart_row"}:
            panels = (
                [block]
                if kind == "figure"
                else [block.get(key) for key in ("primary", "secondary")]
            )
            for panel in panels:
                if not isinstance(panel, dict):
                    continue
                label = f"第 {index} 个 block"
                src = panel.get("src")
                if not src:
                    issues.append(f"A-SCHEMA-FIGURE：{label} 缺少 src")
                    continue
                if not str(panel.get("caption") or "").strip():
                    issues.append(f"A-SCHEMA-FIGURE：{label} 缺少 caption")
                if not str(panel.get("source") or "").strip():
                    issues.append(f"A-SCHEMA-FIGURE：{label} 缺少 source")
                problem = _resolve_figure(str(src), base)
                if problem:
                    issues.append(f"A-SCHEMA-FIGURE：{label} {problem}")
    if isinstance(content.get("blocks"), list):
        try:
            numbered_blocks(blocks, str((meta or {}).get("numbering") or "chapter"))
        except ValueError as exc:
            issues.append(f"A-SCHEMA-HEADING：{exc}")
    return issues


def expected_elements(content: dict) -> dict:
    meta = content.get("meta") or {}
    blocks = numbered_blocks(content.get("blocks") or [], str(meta.get("numbering") or "chapter"))
    headings = [str(block.get("text", "")) for block in blocks if block.get("type") == "heading"]
    tables = [str(block.get("caption", "")) for block in blocks if block.get("type") == "table"]
    figures: list[str] = []
    for block in blocks:
        if block.get("type") == "figure":
            figures.append(str(block.get("caption", "")))
        elif block.get("type") == "chart_row":
            for key in ("primary", "secondary"):
                panel = block.get(key)
                if isinstance(panel, dict):
                    figures.append(str(panel.get("caption", "")))
    return {
        "title": str(meta.get("title") or ""),
        "headings": headings,
        "tables": tables,
        "figures": figures,
        "counts": {"headings": len(headings), "tables": len(tables), "figures": len(figures)},
        "has_toc": any(block.get("type") == "toc" for block in blocks),
    }


def _md_report(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    return {
        "text": text,
        "structural": True,
        "headings": sum(1 for line in lines if MD_HEADING_RE.match(line)),
        "tables": sum(1 for line in lines if MD_TABLE_RE.match(line)),
        "figures": sum(1 for line in lines if line.startswith("![")),
    }


def _html_report(path: Path) -> dict:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    return {
        "text": text,
        "structural": True,
        "headings": len(HTML_HEADING_RE.findall(text)),
        "tables": text.count('<table class="data-table">'),
        "figures": text.count('<figure class="figure">'),
    }


def _part_path(parent: str, target: str) -> str | None:
    if not target or target.startswith("/") or "://" in target:
        return None
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(parent), target))
    if resolved.startswith("../"):
        return None
    return resolved


def _docx_report(path: Path, logo_hash: str) -> dict:
    with zipfile.ZipFile(path) as archive:
        document = ET.fromstring(archive.read("word/document.xml"))
        body = document.find(f"{W}body")
        if body is None:
            raise ValueError("DOCX 缺少 body")
        rels_root = ET.fromstring(archive.read("word/_rels/document.xml.rels"))
        relationships = {
            relation.attrib.get("Id", ""): (
                relation.attrib.get("Type", ""),
                relation.attrib.get("Target", ""),
            )
            for relation in rels_root.findall(f"{REL}Relationship")
        }
        texts = ["".join(document.itertext())]
        for name in archive.namelist():
            if re.match(r"word/(header|footer)\d*\.xml$", name):
                try:
                    texts.append("".join(ET.fromstring(archive.read(name)).itertext()))
                except ET.ParseError:
                    continue
        headings = 0
        for paragraph in body.findall(f"{W}p"):
            style = paragraph.find(f"{W}pPr/{W}pStyle")
            if style is not None and style.attrib.get(f"{W}val") in DOCX_HEADING_STYLES:
                headings += 1
        figures = 0
        cover_pair = None
        for drawing in body.findall(f".//{W}drawing"):
            marker = drawing.find(f".//{WP}docPr")
            description = marker.get("descr", "") if marker is not None else ""
            if description.startswith("cecemate-cover:"):
                if description.endswith((":front", ":back")):
                    cover_pair = description.removeprefix("cecemate-cover:").rsplit(":", 1)[0]
                continue
            if description.startswith("cecemate-date:") or description == "cecemate-notice:background":
                continue
            is_logo = False
            for blip in drawing.findall(f".//{A}blip"):
                relation = relationships.get(blip.attrib.get(f"{R}embed", ""))
                if relation is None or not relation[0].endswith("/image"):
                    continue
                media = _part_path("word/document.xml", relation[1])
                if media is None:
                    continue
                try:
                    if hashlib.sha256(archive.read(media)).hexdigest() == logo_hash:
                        is_logo = True
                except KeyError:
                    continue
            if not is_logo:
                figures += 1
        external = []
        for name in archive.namelist():
            if not name.endswith(".rels"):
                continue
            try:
                rels = ET.fromstring(archive.read(name))
            except ET.ParseError:
                continue
            for relation in rels.findall(f"{REL}Relationship"):
                kind = relation.attrib.get("Type", "")
                if relation.attrib.get("TargetMode") == "External" and kind.endswith(
                    ("/image", "/oleObject", "/package")
                ):
                    external.append(relation.attrib.get("Target", ""))
        return {
            "text": "".join(texts),
            "structural": True,
            "headings": headings,
            "tables": len(body.findall(f"{W}tbl")),
            "figures": figures,
            "external": external,
            "cover_pair": cover_pair,
        }


def _pdf_report(path: Path) -> dict:
    import fitz

    document = fitz.open(str(path))
    try:
        text = "".join(page.get_text("text") for page in document)
        pages = document.page_count
        keywords = (document.metadata or {}).get("keywords") or ""
    finally:
        document.close()
    return {
        "text": text,
        "structural": False,
        "headings": None,
        "tables": None,
        "figures": None,
        "pages": pages,
        "raw": path.read_bytes(),
        "cover_pair": keywords.removeprefix("cecemate-cover:") if keywords.startswith("cecemate-cover:") else None,
    }


def _remote_issues(fmt: str, report: dict, path: Path) -> list[str]:
    issues: list[str] = []
    if fmt == "md":
        for target in MD_IMAGE_RE.findall(report["text"]):
            if target.startswith(REMOTE_PREFIXES):
                issues.append(f"A-REMOTE-MD：图形不得引用远程地址：{target}")
    elif fmt == "html":
        for tag, _attr, value in HTML_RESOURCE_RE.findall(report["text"]):
            if tag.lower() == "iframe":
                issues.append("A-HTML-SELF：HTML 不得嵌入 iframe")
                continue
            if value.startswith(REMOTE_PREFIXES):
                issues.append(f"A-REMOTE-HTML：<{tag}> 不得引用远程地址：{value}")
            elif tag.lower() in {"script", "link"} and not value.startswith(("data:", "#")):
                issues.append(f"A-HTML-SELF：HTML 不得引用外部 {tag}：{value}")
            elif not value.startswith(("data:", "#", "mailto:")) and not (path.parent / value).is_file():
                issues.append(f"A-HTML-SELF：本地引用不存在：{value}")
        for value in HTML_CSS_URL_RE.findall(report["text"]):
            if value.startswith(REMOTE_PREFIXES):
                issues.append(f"A-REMOTE-HTML：CSS 不得引用远程地址：{value}")
            elif not value.startswith(("data:", "#")) and not (path.parent / value).is_file():
                issues.append(f"A-HTML-SELF：CSS 本地引用不存在：{value}")
        if HTML_IMPORT_RE.search(report["text"]):
            issues.append("A-HTML-SELF：HTML 不得使用 @import")
    elif fmt == "docx":
        for target in report.get("external", []):
            issues.append(f"A-REMOTE-DOCX：DOCX 不得引用外部图片/对象：{target}")
    elif fmt == "pdf":
        for marker in PDF_REMOTE_ACTIONS:
            if marker in report["raw"]:
                issues.append(f"A-REMOTE-PDF：PDF 不得包含外部动作：{marker.decode('ascii')}")
    return issues


def _run_checker(script: Path, target: Path, config_path: Path) -> tuple[bool, str]:
    result = subprocess.run(
        [sys.executable, str(script), str(target), "--config", str(config_path)],
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=child_env(),
        check=False,
    )
    return result.returncode == 0, (result.stderr or result.stdout).strip()


def _match_count(items: list[str], haystack: str) -> int:
    return sum(1 for item in items if item and _plain(item) in haystack)


def check(
    content_path: Path,
    out_dir: Path,
    formats: list[str],
    config_path: Path,
) -> dict:
    issues: list[str] = []
    report: dict = {
        "schema": "cecemate-artifact-check/v1",
        "content": str(content_path),
        "out": str(out_dir),
        "formats": formats,
        "ok": False,
        "expected": {},
        "artifacts": {},
        "issues": issues,
    }

    try:
        content = json.loads(content_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        issues.append(f"A-SCHEMA：无法读取 content.json：{exc}")
        return report

    issues.extend(schema_issues(content, content_path.parent))
    try:
        expected = expected_elements(content)
    except ValueError as exc:
        issues.append(f"A-SCHEMA-HEADING：{exc}")
        return report
    report["expected"] = {
        "title": expected["title"],
        **expected["counts"],
    }

    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
        logo_hash = config["assets"]["logo"]["sha256"]
    except (OSError, KeyError, ValueError) as exc:
        issues.append(f"A-CONFIG：无法读取 brand-config.json：{exc}")
        logo_hash = ""

    stem = output_stem(content.get("meta") or {})
    for fmt in formats:
        target = out_dir / f"{stem}{EXTENSIONS[fmt]}"
        entry: dict = {"path": str(target), "exists": target.is_file()}
        report["artifacts"][fmt] = entry
        if not target.is_file():
            issues.append(f"A-FILE：缺少请求的产物：{target.name}")
            continue
        if target.stat().st_size == 0:
            issues.append(f"A-FILE：产物为空：{target.name}")
            continue
        try:
            if fmt == "md":
                data = _md_report(target)
            elif fmt == "html":
                data = _html_report(target)
            elif fmt == "docx":
                data = _docx_report(target, logo_hash)
            else:
                data = _pdf_report(target)
        except (
            OSError,
            ValueError,
            KeyError,
            ImportError,
            zipfile.BadZipFile,
            ET.ParseError,
        ) as exc:
            issues.append(f"A-FILE：无法读取 {target.name}：{exc}")
            continue

        if fmt in {"docx", "pdf"}:
            entry["cover_pair"] = data["cover_pair"]
        text = html_module.unescape(data["text"]) if fmt == "html" else data["text"]
        normalized = _normalize(text)
        entry["title_found"] = bool(_plain(expected["title"]) and _plain(expected["title"]) in normalized)
        if not entry["title_found"]:
            issues.append(f"A-PARITY-TITLE：{fmt} 中找不到 meta.title")

        matched = {
            "headings": _match_count(expected["headings"], normalized),
            "tables": _match_count(expected["tables"], normalized),
            "figures": _match_count(expected["figures"], normalized),
        }
        entry["matched"] = matched
        for kind, items in (
            ("headings", expected["headings"]),
            ("tables", expected["tables"]),
            ("figures", expected["figures"]),
        ):
            missing = [item for item in items if item and _plain(item) not in normalized]
            if missing:
                issues.append(f"A-PARITY-{kind.upper()}：{fmt} 缺少内容：{'；'.join(missing[:3])}")

        if data["structural"]:
            extracted = {
                "headings": data["headings"],
                "tables": data["tables"],
                "figures": data["figures"],
            }
            if fmt == "docx" and expected["has_toc"]:
                extracted["headings"] = max(extracted["headings"] - 1, 0)
            entry["counts"] = extracted
            for kind, value in extracted.items():
                if value != expected["counts"][kind]:
                    issues.append(
                        f"A-PARITY-{kind.upper()}：{fmt} 数量 {value} 与 content.json 的 "
                        f"{expected['counts'][kind]} 不一致"
                    )
        else:
            entry["counts"] = None

        remaining = sorted(set(PLACEHOLDER_RE.findall(text)))
        if remaining:
            issues.append(f"A-PLACEHOLDER：{fmt} 仍有未替换的占位符：{', '.join(remaining)}")

        issues.extend(_remote_issues(fmt, data, target))

        checker = CHECKERS.get(fmt)
        if checker:
            passed, output = _run_checker(SCRIPT_DIR / checker, target, config_path)
            entry["checker"] = checker
            entry["checker_passed"] = passed
            if not passed:
                issues.append(f"A-CHECK-{fmt.upper()}：{checker} 未通过：{output}")

    docx = report["artifacts"].get("docx", {})
    pdf = report["artifacts"].get("pdf", {})
    if "cover_pair" in docx and "cover_pair" in pdf and docx["cover_pair"] != pdf["cover_pair"]:
        issues.append("A-COVER-PAIR：Word 和 PDF 的封面封底配对不一致。")
    report["ok"] = not issues
    return report


def write_report(report: dict, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="校验 CeCeMate content.json 与多格式产物")
    parser.add_argument("content", type=Path, help="content.json 或 report.html")
    parser.add_argument("--out", type=Path, required=True, help="产物目录")
    parser.add_argument(
        "--formats",
        default=None,
        help=f"逗号分隔：{', '.join(FORMATS)}；应与 render.py 渲染时使用的 --formats 一致",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--report", type=Path, help="artifact_check.json 输出路径，默认写到 --out")
    args = parser.parse_args()

    if args.content.suffix.lower() in {".html", ".htm"}:
        from finalize_html import run

        return run(args.content, args.out, args.report, formats=args.formats, verify_only=True, config_path=args.config)

    try:
        formats = parse_formats("docx" if args.formats is None else args.formats)
    except ValueError as exc:
        print(f"校验失败：{exc}", file=sys.stderr)
        return 1

    report = check(args.content, args.out, formats, args.config)
    destination = args.report or (args.out / "artifact_check.json")
    try:
        write_report(report, destination)
    except OSError as exc:
        print(f"校验失败：无法写入 {destination}：{exc}", file=sys.stderr)
        return 1

    if report["issues"]:
        print("产物校验未通过：", file=sys.stderr)
        print("\n".join(f"- {issue}" for issue in report["issues"]), file=sys.stderr)
        return 1
    print(f"产物校验通过：{destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
