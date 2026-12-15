"""制品渲染与交付校验：统一走内部渲染器 `vendor/cecemate-format/scripts/render.py`。

本技能不实现第二套 DOCX/PDF/HTML/MD 渲染器，只负责：
1. 探测内部渲染器支持的格式（未支持的格式登记为降级问题，不崩溃）；
2. 调用 `render.py <content.json> --out <目录> --formats md,html,docx,pdf`；
   合并调用失败时逐格式重试，尽量保住可用制品；
3. 产出 `artifact_check.json`：文件存在性、结构合法性，以及内部品牌校验器结果。
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Sequence

from insight_paths import FORMAT_RENDER, FORMAT_SCRIPTS

DEFAULT_FORMATS: tuple[str, ...] = ("md", "html", "docx", "pdf")
ARTIFACT_CHECK_FILE = "artifact_check.json"
ARTIFACT_CHECKER = FORMAT_SCRIPTS / "check_artifact.py"
BRAND_CHECKERS = {
    "docx": FORMAT_SCRIPTS / "check_doc_required.py",
    "pdf": FORMAT_SCRIPTS / "check_pdf_required.py",
    "html": FORMAT_SCRIPTS / "check_web_required.py",
}
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}


def output_stem(meta: dict[str, Any]) -> str:
    """与内部渲染器 `vendor/cecemate-format/scripts/naming.py` 保持一致的标题命名。"""
    raw = str(meta.get("filename") or meta.get("title") or "文档")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", raw).strip(" .")
    name = re.sub(r"\s+", " ", name)
    if not name or name.upper() in WINDOWS_RESERVED:
        name = "文档"
    return name[:80]


def probe_supported_formats(render_py: Path) -> tuple[str, ...]:
    """从内部渲染器源码读取支持的格式。

    只做静态解析，不导入执行：渲染器是外部脚本，导入可能产生副作用
    （甚至直接 `SystemExit`），探测阶段不允许影响主流程。
    """
    if not render_py.is_file():
        return ()
    try:
        source = render_py.read_text(encoding="utf-8")
    except OSError:  # pragma: no cover - 读取失败按不支持处理
        return ()
    match = re.search(r"^FORMATS\s*(?::[^=]+)?=\s*\(([^)]*)\)", source, re.MULTILINE)
    if match:
        formats = tuple(item.strip().lower() for item in re.findall(r"[\"']([A-Za-z0-9]+)[\"']", match.group(1)))
        if formats:
            return formats
    match = re.search(r"^SCRIPTS\s*(?::[^=]+)?=\s*\{([^}]*)\}", source, re.MULTILINE | re.DOTALL)
    if match:
        formats = tuple(
            item.strip().lower() for item in re.findall(r"[\"']([A-Za-z0-9]+)[\"']\s*:", match.group(1))
        )
        if formats:
            return formats
    return ()


def _run(command: list[str], *, timeout: float) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )


def _structural_check(fmt: str, path: Path) -> list[dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    if not path.is_file():
        return [{"artifact": fmt, "rule": "exists", "ok": False, "detail": f"缺少 {path.name}"}]
    checks.append({"artifact": fmt, "rule": "exists", "ok": True, "detail": str(path)})
    size = path.stat().st_size
    checks.append(
        {"artifact": fmt, "rule": "non_empty", "ok": size > 0, "detail": f"{size} 字节"}
    )
    if size == 0:
        return checks
    if fmt == "docx":
        valid = zipfile.is_zipfile(path)
        detail = "有效 zip"
        if valid:
            with zipfile.ZipFile(path) as archive:
                valid = "word/document.xml" in archive.namelist()
                detail = "包含 word/document.xml" if valid else "缺少 word/document.xml"
        checks.append({"artifact": fmt, "rule": "docx_zip", "ok": valid, "detail": detail})
    elif fmt == "pdf":
        with path.open("rb") as handle:
            head = handle.read(5)
        checks.append(
            {"artifact": fmt, "rule": "pdf_header", "ok": head == b"%PDF-", "detail": head.decode("latin1")}
        )
    elif fmt == "html":
        text = path.read_text(encoding="utf-8", errors="replace").lower()
        checks.append(
            {
                "artifact": fmt,
                "rule": "html_document",
                "ok": "<html" in text and "</html>" in text,
                "detail": "包含 html 根节点",
            }
        )
    elif fmt == "md":
        text = path.read_text(encoding="utf-8", errors="replace")
        checks.append(
            {"artifact": fmt, "rule": "markdown_text", "ok": bool(text.strip()), "detail": f"{len(text)} 字符"}
        )
    return checks


def check_artifacts(
    out_dir: Path,
    stem: str,
    formats: Sequence[str],
    *,
    brand_checks: bool = True,
    python: str | None = None,
    timeout: float = 300.0,
) -> dict[str, Any]:
    """内置结构校验（内部 `check_artifact.py` 不可用或已跳过品牌校验时使用）。"""
    checks: list[dict[str, Any]] = []
    artifacts: dict[str, Any] = {}
    missing: list[str] = []
    interpreter = python or sys.executable
    for fmt in formats:
        path = out_dir / f"{stem}.{fmt}"
        results = _structural_check(fmt, path)
        checks.extend(results)
        if not all(item["ok"] for item in results):
            missing.append(fmt)
        artifacts[fmt] = {
            "path": str(path),
            "exists": path.is_file(),
            "bytes": path.stat().st_size if path.is_file() else 0,
        }
        if not brand_checks or fmt not in BRAND_CHECKERS or not path.is_file():
            continue
        checker = BRAND_CHECKERS[fmt]
        if not checker.is_file():
            checks.append(
                {"artifact": fmt, "rule": "brand_checker", "ok": True, "detail": f"未找到 {checker.name}，跳过"}
            )
            continue
        result = _run([interpreter, str(checker), str(path)], timeout=timeout)
        tail = (result.stderr or result.stdout or "").strip().splitlines()[-3:]
        checks.append(
            {
                "artifact": fmt,
                "rule": "brand_check",
                "ok": result.returncode == 0,
                "detail": "；".join(tail) if tail else f"退出码 {result.returncode}",
            }
        )
    passed = all(item["ok"] for item in checks)
    return {
        "passed": passed,
        "title_stem": stem,
        "formats": list(formats),
        "artifacts": artifacts,
        "missing": missing,
        "checks": checks,
    }


def _internal_artifact_check(
    content_path: Path,
    out_dir: Path,
    formats: Sequence[str],
    *,
    python: str | None = None,
    timeout: float = 600.0,
) -> dict[str, Any] | None:
    """优先调用内部 `check_artifact.py` 做跨格式一致性与品牌校验。"""
    if not ARTIFACT_CHECKER.is_file() or not formats:
        return None
    report_path = out_dir / ARTIFACT_CHECK_FILE
    result = _run(
        [
            python or sys.executable,
            str(ARTIFACT_CHECKER),
            str(content_path),
            "--out",
            str(out_dir),
            "--formats",
            ",".join(formats),
            "--report",
            str(report_path),
        ],
        timeout=timeout,
    )
    if not report_path.is_file():
        return {
            "ok": False,
            "issues": [f"产物校验未产出报告：{(result.stderr or result.stdout or '').strip()[-400:]}"],
            "checker": ARTIFACT_CHECKER.name,
        }
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # pragma: no cover - 报告损坏
        return {"ok": False, "issues": ["产物校验报告不可读"], "checker": ARTIFACT_CHECKER.name}
    report["checker"] = ARTIFACT_CHECKER.name
    report["checker_returncode"] = result.returncode
    if result.returncode != 0 and not report.get("issues"):
        report["ok"] = False
        report.setdefault("issues", []).append(
            f"产物校验器退出码 {result.returncode}：{(result.stderr or '').strip()[-400:]}"
        )
    return report


def render_artifacts(
    content_path: Path,
    out_dir: Path,
    *,
    formats: Sequence[str] = DEFAULT_FORMATS,
    render_py: Path = FORMAT_RENDER,
    python: str | None = None,
    brand_checks: bool = True,
    timeout: float = 900.0,
) -> dict[str, Any]:
    """调用内部渲染器生成制品，并写出 artifact_check.json。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    interpreter = python or sys.executable
    requested = [fmt.strip().lower() for fmt in formats if fmt.strip()]
    supported = probe_supported_formats(render_py)
    usable = [fmt for fmt in requested if fmt in supported]
    issues: list[dict[str, Any]] = []
    for fmt in requested:
        if fmt not in supported:
            reason = (
                f"无法从渲染器识别支持的格式（{render_py.name}）"
                if render_py.is_file() and not supported
                else f"内部渲染器不支持该格式（支持：{', '.join(supported) or '无'}）"
            )
            issues.append({"stage": "render", "format": fmt, "reason": reason})
    if not render_py.is_file():
        issues.append({"stage": "render", "format": None, "reason": f"缺少渲染器：{render_py}"})

    attempts: list[dict[str, Any]] = []
    produced: list[str] = []
    if usable and render_py.is_file():
        base = [interpreter, str(render_py), str(content_path), "--out", str(out_dir)]
        combined = base + ["--formats", ",".join(usable)]
        result = _run(combined, timeout=timeout)
        attempts.append(
            {
                "formats": list(usable),
                "returncode": result.returncode,
                "stderr": (result.stderr or "").strip()[-800:],
            }
        )
        if result.returncode == 0:
            produced = list(usable)
        else:
            for fmt in usable:
                single = _run(base + ["--formats", fmt], timeout=timeout)
                attempts.append(
                    {
                        "formats": [fmt],
                        "returncode": single.returncode,
                        "stderr": (single.stderr or "").strip()[-800:],
                    }
                )
                if single.returncode == 0:
                    produced.append(fmt)
                else:
                    issues.append(
                        {
                            "stage": "render",
                            "format": fmt,
                            "reason": (single.stderr or single.stdout or "渲染失败").strip()[-400:],
                        }
                    )

    content = json.loads(content_path.read_text(encoding="utf-8"))
    stem = output_stem(content.get("meta") or {})
    internal = (
        _internal_artifact_check(content_path, out_dir, produced, python=interpreter, timeout=timeout)
        if brand_checks
        else None
    )
    if internal is not None:
        check = internal
        check["passed"] = bool(internal.get("ok"))
        check["formats"] = list(produced)
        check["artifacts"] = {
            fmt: info for fmt, info in (internal.get("artifacts") or {}).items()
        } or {
            fmt: {"path": str(out_dir / f"{stem}.{fmt}"), "exists": (out_dir / f"{stem}.{fmt}").is_file()}
            for fmt in produced
        }
    else:
        check = check_artifacts(
            out_dir, stem, produced, brand_checks=brand_checks, python=interpreter, timeout=timeout
        )
    check["requested"] = requested
    check["supported"] = list(supported)
    check["attempts"] = attempts
    check["render_issues"] = issues
    check["render_py"] = str(render_py)
    if not produced:
        status = "failed"
    elif not check.get("passed"):
        status = "failed"
    elif len(produced) < len(requested):
        status = "degraded"
    else:
        status = "ok"
    check["status"] = status
    check["unavailable_formats"] = [fmt for fmt in requested if fmt not in produced]
    (out_dir / ARTIFACT_CHECK_FILE).write_text(
        json.dumps(check, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return check
