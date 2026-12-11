#!/usr/bin/env python3
"""区域产业洞察报告一键流水线（CeCeMate 交付）。

阶段：口径解析 → 全量采集 → 分章材料 → 确定性编辑稿 → 规范化内容 → 校验 → 制品渲染。
数据唯一来源为本地 CECE MCP 服务；离线演练使用 `--fixture`。

退出码：0 成功（含降级交付）；1 失败（校验或渲染未通过）；2 需要用户澄清口径。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from insight_analysis import build_analysis  # noqa: E402
from insight_collect import collect, resolve_scope, write_json  # noqa: E402
from insight_content import build_content  # noqa: E402
from insight_dispatch import FixtureDispatcher, LocalDispatcher  # noqa: E402
from insight_editorial import build_editorial  # noqa: E402
from insight_materials import load_materials  # noqa: E402
from insight_paths import FORMAT_RENDER, dependency_status  # noqa: E402
from insight_render import DEFAULT_FORMATS, render_artifacts  # noqa: E402
from insight_validate import validate  # noqa: E402

PROGRESS_FILE = "progress.json"


def _force_utf8_stdio() -> None:
    """平台 locale 不可靠（Windows 控制台默认 GBK），统一按 UTF-8 输出。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):  # pragma: no cover - 极少数流不支持
                continue


def _emit(payload: dict[str, Any]) -> None:
    """结果路径写 stdout；编码失败时回退到 ASCII 转义，绝不因打印而崩溃。"""
    try:
        print(json.dumps(payload, ensure_ascii=False))
    except UnicodeEncodeError:  # pragma: no cover - 仅在极端 locale 下触发
        print(json.dumps(payload, ensure_ascii=True))


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--region", default="", help="地区名称，如 上海市")
    parser.add_argument("--industry", default="", help="产业名称，如 集成电路")
    parser.add_argument("--region-code", default="", help="行政区划代码（可选，跳过口径解析）")
    parser.add_argument("--industry-code", default="", help="产业编码（可选，跳过口径解析）")
    parser.add_argument("--industry-type", default="SELECTED", help="产业体系，默认 SELECTED")
    parser.add_argument("--as-of", default="", help="数据截至日 YYYY-MM-DD，默认今天")
    parser.add_argument("--benchmark-regions", default="", help="指定对标地区，逗号分隔")
    parser.add_argument("--mode", default="full", choices=("full", "quick"), help="采集模式")
    parser.add_argument("--out", required=True, type=Path, help="制品输出目录")
    parser.add_argument("--work-dir", type=Path, default=None, help="采集与材料目录，默认 <out>/work")
    parser.add_argument(
        "--content-dir", type=Path, default=None, help="content.json 目录，默认 <work>/content"
    )
    parser.add_argument("--formats", default=",".join(DEFAULT_FORMATS), help="制品格式，逗号分隔")
    parser.add_argument("--title", default="", help="自定义报告标题")
    parser.add_argument("--renderer", type=Path, default=None, help="渲染器路径，默认内部 vendor/cecemate-format/scripts/render.py")
    parser.add_argument("--skip-render", action="store_true", help="只构建与校验，不渲染制品")
    parser.add_argument(
        "--reuse-materials",
        action="store_true",
        help="跳过口径解析与采集，直接用 --work-dir 已有材料构建、校验与渲染",
    )
    parser.add_argument("--skip-brand-checks", action="store_true", help="跳过内部品牌校验器")
    parser.add_argument("--fixture", type=Path, default=None, help="离线夹具 JSON（不访问任何服务）")
    parser.add_argument("--mcp-host", default="", help="本地服务主机，默认自动探测")
    parser.add_argument("--timeout", type=float, default=900.0, help="渲染超时秒数")
    return parser.parse_args(argv)


def _build_dispatcher(args: argparse.Namespace, params: dict[str, Any]) -> Any:
    if args.fixture:
        spec = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        return FixtureDispatcher(spec)
    return LocalDispatcher(
        host=args.mcp_host or None,
        context={"industry_name": params.get("industry") or ""},
    )


def _progress(path: Path, stage: str, status: str, **extra: Any) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # pragma: no cover - 进度文件损坏时重建
            data = {}
    data[stage] = {"status": status, **extra}
    write_json(path, data)
    return data


def _collect_stage(
    args: argparse.Namespace,
    params: dict[str, Any],
    work_dir: Path,
    progress_path: Path,
) -> tuple[int, Any]:
    """口径解析 + 全量采集；返回 (退出码, materials)。"""
    try:
        dispatcher = _build_dispatcher(args, params)
    except (OSError, ValueError) as exc:
        print(f"调度器初始化失败：{exc}", file=sys.stderr)
        return 1, None

    _progress(progress_path, "S1_scope", "running", dependencies=dependency_status())
    inspection = resolve_scope(dispatcher, params)
    if inspection["status"] not in ("resolved", "unique"):
        _progress(progress_path, "S1_scope", "needs_clarification", inspection=inspection)
        _emit({"status": "needs_clarification", "inspection": inspection})
        print("口径未唯一命中，请向用户澄清地区或产业后重试。", file=sys.stderr)
        return 2, None
    submit = dict(inspection.get("submit_args") or {})
    params.update({key: value for key, value in submit.items() if value})
    region_selected = (inspection.get("region") or {}).get("selected") or {}
    if region_selected.get("level"):
        params["region_level"] = region_selected["level"]
    _progress(progress_path, "S1_scope", "passed", submit_args=submit)

    receipt = collect(work_dir, params, dispatcher)
    if receipt["status"] != "ok":
        _progress(progress_path, "S2_collect", receipt["status"], error=receipt.get("error"))
        if receipt["status"] == "needs_clarification":
            _emit({"status": "needs_clarification", "payload": receipt["inspection"]})
            print("采集前口径仍需澄清。", file=sys.stderr)
            return 2, None
        print(f"采集失败：{receipt.get('error')}", file=sys.stderr)
        return 1, None
    _progress(
        progress_path,
        "S2_collect",
        "passed",
        summary=receipt.get("summary"),
        issues=len(receipt.get("issues") or []),
    )
    return 0, load_materials(work_dir)


def main(argv: list[str] | None = None) -> int:
    _force_utf8_stdio()
    args = _parse_args(argv)
    out_dir = Path(args.out)
    work_dir = Path(args.work_dir) if args.work_dir else out_dir / "work"
    content_dir = Path(args.content_dir) if args.content_dir else work_dir / "content"
    progress_path = work_dir / PROGRESS_FILE
    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    params: dict[str, Any] = {
        "region": args.region,
        "industry": args.industry,
        "region_code": args.region_code,
        "industry_code": args.industry_code,
        "industry_type": args.industry_type,
        "as_of": args.as_of or date.today().isoformat(),
        "mode": args.mode,
    }
    if args.benchmark_regions:
        params["benchmark_regions"] = [
            item.strip() for item in args.benchmark_regions.split(",") if item.strip()
        ]

    if args.reuse_materials:
        if not (work_dir / "分章材料" / "meta.json").is_file():
            print(f"材料目录不可用（缺少 分章材料/meta.json）：{work_dir}", file=sys.stderr)
            return 1
        materials = load_materials(work_dir)
        _progress(progress_path, "S1_scope", "reused", work_dir=str(work_dir))
        _progress(progress_path, "S2_collect", "reused", work_dir=str(work_dir))
    else:
        code, materials = _collect_stage(args, params, work_dir, progress_path)
        if code:
            return code

    analysis = build_analysis(materials)
    editorial_result = build_editorial(work_dir, materials=materials, analysis=analysis)
    _progress(progress_path, "S3_editorial", "passed", notes=editorial_result["notes"])

    content_result = build_content(
        materials,
        editorial_result["editorial"],
        content_dir=content_dir,
        title=args.title or None,
        derived_values=editorial_result["derived"],
        analysis=analysis,
    )
    _progress(
        progress_path,
        "S4_content",
        "passed",
        chapters=content_result["plan"]["chapters"],
        tables=content_result["plan"]["tables"],
        figures=content_result["plan"]["figures"],
        dropped=content_result["plan"]["dropped"],
    )

    report = validate(
        work_dir, content_dir, report_path=work_dir / "validation_report.json", materials=materials
    )
    _progress(
        progress_path,
        "S5_validation",
        "passed" if report["passed"] else "failed",
        failures=len(report["failures"]),
    )
    if not report["passed"]:
        _emit({"status": "validation_failed", "failures": report["failures"]})
        print("内容校验未通过，未生成制品。", file=sys.stderr)
        return 1

    if args.skip_render:
        _emit(
            {
                "status": "ok",
                "rendered": False,
                "content": str(content_result["content_path"]),
                "validation": str(work_dir / "validation_report.json"),
            }
        )
        return 0

    render_py = Path(args.renderer) if args.renderer else FORMAT_RENDER
    check = render_artifacts(
        content_result["content_path"],
        out_dir,
        formats=[item for item in args.formats.split(",") if item.strip()],
        render_py=render_py,
        brand_checks=not args.skip_brand_checks,
        timeout=args.timeout,
    )
    render_issues = check.get("render_issues") or []
    check_issues = check.get("issues") or []
    _progress(
        progress_path,
        "S6_render",
        check["status"],
        produced=check["formats"],
        unavailable=check.get("unavailable_formats"),
        issues=render_issues + check_issues,
    )
    result = {
        "status": check["status"],
        "title": content_result["content"]["meta"]["title"],
        "artifacts": {
            fmt: info.get("path") for fmt, info in (check.get("artifacts") or {}).items()
        },
        "content": str(content_result["content_path"]),
        "validation": str(work_dir / "validation_report.json"),
        "artifact_check": str(out_dir / "artifact_check.json"),
        "unavailable_formats": check.get("unavailable_formats") or [],
        "issues": render_issues + check_issues,
    }
    _emit(result)
    if check["status"] == "failed":
        print("制品渲染或品牌校验未通过，详见 artifact_check.json。", file=sys.stderr)
        return 1
    if check["status"] == "degraded":
        print(
            "部分格式未能生成（"
            + "、".join(check.get("unavailable_formats") or [])
            + "），已按降级交付，详见 artifact_check.json。",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
