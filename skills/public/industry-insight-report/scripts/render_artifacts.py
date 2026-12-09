"""S5 制品渲染与门禁：调用 cecemate-format 的 render.py 产出标题命名的四件套。

    python ../cecemate-format/scripts/render.py content.json --out DIR --formats md,html,docx,pdf

本脚本只做编排与门禁，不自己生成任何制品：
- 逐格式确认 `<标题>.md/.html/.docx/.pdf` 真实产出且可用（HTML 闭合、DOCX 是 zip、PDF 有 %PDF 头）；
- 读取 cecemate 写出的 `artifact_check.json`，按"存在失败条目即不通过"判定；
- PDF 等可选引擎缺失时降级交付（退出码 3），其余缺失一律判失败（退出码 1）。

退出码：0=通过 / 1=门禁失败 / 2=渲染器或输入缺失 / 3=降级（缺可选引擎）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_RENDERER = HERE.parent.parent / "cecemate-format" / "scripts" / "render.py"
ALL_FORMATS = ("md", "html", "docx", "pdf")
ENGINE_MARKERS = ("weasyprint", "no module named", "modulenotfounderror", "importerror",
                  "缺少", "未安装", "not installed", "cannot import")
UNSUPPORTED_MARKERS = ("未知格式", "unknown format", "至少选择一个")
FAIL_KEYS = ("failures", "errors", "issues", "problems", "blocking")
PASS_KEYS = ("passed", "ok", "success", "valid")


def output_stem(meta: dict) -> str:
    """与 cecemate-format/scripts/naming.py 一致的文件名规则。"""
    raw = str(meta.get("filename") or meta.get("title") or "文档")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", raw).strip(" .")
    name = re.sub(r"\s+", " ", name)
    return (name[:80] or "文档")


def _run(renderer: Path, content: Path, out: Path, formats):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    cmd = [sys.executable, str(renderer), str(content), "--out", str(out),
           "--formats", ",".join(formats)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env)
    return {"formats": list(formats), "returncode": proc.returncode,
            "output": ((proc.stdout or "") + (proc.stderr or ""))[-4000:]}


def _looks(output: str, markers) -> bool:
    lowered = output.lower()
    return any(marker.lower() in lowered for marker in markers)


def _artifact_valid(fmt: str, path: Path):
    if not path.is_file() or path.stat().st_size == 0:
        return False, "缺失或为空"
    try:
        if fmt == "md":
            path.read_text(encoding="utf-8")
        elif fmt == "html":
            if "</html>" not in path.read_text(encoding="utf-8"):
                return False, "HTML 未闭合"
        elif fmt == "docx":
            if not zipfile.is_zipfile(path):
                return False, "DOCX 不是有效 zip"
        elif fmt == "pdf":
            with path.open("rb") as handle:
                if not handle.read(5).startswith(b"%PDF"):
                    return False, "PDF 缺少 %PDF 头"
    except (OSError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
        return False, f"读取失败：{exc}"
    return True, ""


def collect_issues(node, issues):
    """容错解析 artifact_check.json：任何失败条目/失败标记都算不通过。"""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in FAIL_KEYS:
                if isinstance(value, list):
                    issues.extend(str(item) for item in value if str(item).strip())
                elif value:
                    issues.append(str(value))
            elif key in PASS_KEYS and isinstance(value, bool):
                if not value:
                    issues.append(f"{key}=false")
            elif key in ("status", "result") and isinstance(value, str) and \
                    value.strip().lower() in {"fail", "failed", "error"}:
                issues.append(f"{key}={value}")
            else:
                collect_issues(value, issues)
    elif isinstance(node, list):
        for item in node:
            collect_issues(item, issues)
    return issues


def read_check(path: Path):
    if not path.is_file():
        return {"present": False, "passed": False, "issues": ["artifact_check.json 缺失"]}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"present": True, "passed": False, "issues": [f"artifact_check.json 解析失败：{exc}"]}
    issues = collect_issues(doc, [])
    return {"present": True, "passed": not issues, "issues": issues}


def ensure_check(renderer: Path, content: Path, out: Path, formats, check_path: Path):
    """artifact_check.json 由 cecemate-format 的 check_artifact.py 产出；渲染器没写就补跑一次。"""
    doc = None
    if check_path.is_file():
        try:
            doc = json.loads(check_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            doc = None
    if isinstance(doc, dict) and set(doc.get("formats") or []) >= set(formats):
        return read_check(check_path)
    checker = renderer.parent / "check_artifact.py"
    if not checker.is_file():
        return read_check(check_path)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    subprocess.run([sys.executable, str(checker), str(content), "--out", str(out),
                    "--formats", ",".join(formats), "--report", str(check_path)],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    return read_check(check_path)


def render(renderer: Path, content: Path, out: Path, requested,
           report_path: Path | None = None, skip_check: bool = False):
    out.mkdir(parents=True, exist_ok=True)
    meta = json.loads(content.read_text(encoding="utf-8")).get("meta") or {}
    stem = output_stem(meta)
    paths = {fmt: out / f"{stem}.{fmt}" for fmt in requested}
    check_path = out / "artifact_check.json"
    if check_path.exists() and not skip_check:
        check_path.unlink()  # 上一轮的结论不能为这一轮的制品背书
    attempts = [_run(renderer, content, out, requested)]

    state = {fmt: _artifact_valid(fmt, path)[0] for fmt, path in paths.items()}
    missing = [fmt for fmt in requested if not state[fmt]]
    if missing:
        # 逐格式重试：区分"渲染器不支持该格式"与"缺可选引擎"，并补齐被中断的格式
        for fmt in missing:
            attempts.append(_run(renderer, content, out, [fmt]))
            state[fmt] = _artifact_valid(fmt, paths[fmt])[0]
    missing = [fmt for fmt in requested if not state[fmt]]
    if missing:
        for fmt in missing:
            tail = next((a["output"] for a in reversed(attempts) if fmt in a["formats"]), "")
            if _looks(tail, UNSUPPORTED_MARKERS):
                reason = "渲染器不支持该格式"
            elif _looks(tail, ENGINE_MARKERS):
                reason = "缺少渲染引擎"
            else:
                reason = "渲染失败"
            attempts.append({"formats": [fmt], "returncode": None, "output": "", "reason": reason})

    delivered = [fmt for fmt in requested if state[fmt]]
    if missing and delivered:
        # 只交付子集时重跑一次，让 artifact_check.json 覆盖真正交付的那几件
        attempts.append(_run(renderer, content, out, delivered))
        for fmt in delivered:
            state[fmt] = _artifact_valid(fmt, paths[fmt])[0]
        delivered = [fmt for fmt in requested if state[fmt]]

    if skip_check:
        check = {"present": False, "passed": True, "issues": [], "skipped": True}
    elif delivered:
        check = ensure_check(renderer, content, out, delivered, check_path)
    else:
        check = read_check(check_path)

    reasons = {a["formats"][0]: a.get("reason", "") for a in attempts
               if len(a["formats"]) == 1 and a.get("reason")}
    formats_report = {}
    for fmt in requested:
        valid, detail = _artifact_valid(fmt, paths[fmt])
        formats_report[fmt] = {"path": str(paths[fmt]), "produced": bool(state[fmt] and valid),
                               "reason": "" if valid else (reasons.get(fmt) or detail)}
    hard_missing = [fmt for fmt in requested if not formats_report[fmt]["produced"]
                    and reasons.get(fmt) != "缺少渲染引擎"]
    degraded = [fmt for fmt in requested if not formats_report[fmt]["produced"]
                and reasons.get(fmt) == "缺少渲染引擎"]
    limitations = [f"{fmt} 未交付：{reasons.get(fmt, '渲染失败')}" for fmt in degraded]

    if hard_missing or not check["passed"]:
        status = "failed"
    elif degraded:
        status = "degraded"
    else:
        status = "passed"
    report = {
        "passed": status == "passed",
        "status": status,
        "renderer": str(renderer),
        "content": str(content),
        "stem": stem,
        "formats": formats_report,
        "check": check,
        "attempts": attempts,
        "limitations": limitations,
    }
    (report_path or (out / "artifact_gate.json")).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--content", default="")
    ap.add_argument("--run-dir", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--formats", default=",".join(ALL_FORMATS))
    ap.add_argument("--cecemate-render", default="")
    ap.add_argument("--report", default="")
    ap.add_argument("--skip-check", action="store_true",
                    help="只确认产物落盘，不要求 artifact_check.json（用于 S3.5 的规范 MD 预渲染）")
    args = ap.parse_args()

    run_dir = Path(args.run_dir) if args.run_dir else None
    content = Path(args.content) if args.content else (run_dir / "artifact" / "content.json" if run_dir else None)
    out = Path(args.out) if args.out else run_dir
    if content is None or out is None:
        print("需要 --run-dir 或同时给出 --content/--out", file=sys.stderr)
        return 2
    if not content.is_file():
        print(f"content.json 不存在：{content}", file=sys.stderr)
        return 2
    renderer = Path(args.cecemate_render or os.environ.get("CECEMATE_FORMAT_RENDER") or DEFAULT_RENDERER)
    if not renderer.is_file():
        print(f"cecemate-format 渲染器不存在：{renderer}"
              "（需要 cecemate-format 支持 --formats md,html,docx,pdf）", file=sys.stderr)
        return 2
    requested = [item.strip().lower() for item in args.formats.split(",") if item.strip()]
    unknown = sorted(set(requested) - set(ALL_FORMATS))
    if not requested or unknown:
        print(f"--formats 仅支持 {','.join(ALL_FORMATS)}", file=sys.stderr)
        return 2

    report = render(renderer, content, out, requested, Path(args.report) if args.report else None,
                    args.skip_check)
    print(json.dumps({"status": report["status"], "stem": report["stem"],
                      "artifacts": [Path(f["path"]).name for f in report["formats"].values() if f["produced"]],
                      "limitations": report["limitations"]}, ensure_ascii=False))
    return {"passed": 0, "degraded": 3}.get(report["status"], 1)


if __name__ == "__main__":
    sys.exit(main())
