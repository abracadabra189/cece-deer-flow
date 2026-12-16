#!/usr/bin/env python3
"""Single-command deterministic renderer for cecemate-marketing-financial-analysis.

Merges base_fields.json with optional editorial.json (stripping inline Markdown),
renders the exact 4-module interactive HTML via render_marketing_template.py +
build_report.py, generates the companion Excel workbook via
build_indicator_workbook.py, and runs marketing_checks.py compliance verification.

Python 3.10 compatible.
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from marketing_checks import run_checks  # noqa: E402


def _strip_md(value: Any) -> Any:
    """Recursively strip inline Markdown (**bold**, __bold__, `code`, leading #) from strings."""
    if isinstance(value, str):
        text = value
        text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
        text = re.sub(r"__(.+?)__", r"\1", text)
        text = re.sub(r"`([^`]+)`", r"\1", text)
        text = text.replace("**", "")
        text = re.sub(r"(?m)^\s*#{1,6}\s+", "", text)
        return text.strip()
    if isinstance(value, list):
        return [_strip_md(x) for x in value]
    if isinstance(value, dict):
        return {k: _strip_md(v) for k, v in value.items()}
    return value


def _build_fraud_workpaper_source(fraud_scans: dict[str, Any]) -> str:
    """Construct the minimal three-chain workpaper HTML expected by render_marketing_template.fraud_workpaper."""
    blocks = ['<section id="fraud-review">']
    for chain_key in ("revenue", "profit", "debt"):
        group = fraud_scans.get(chain_key) or {}
        title = html.escape(str(group.get("title") or chain_key))
        blocks.append(f"<h3>{title}</h3><ul>")
        for item in group.get("scans") or []:
            t = html.escape(str(item.get("title") or ""))
            ev = html.escape(str(item.get("evidence") or ""))
            con = html.escape(str(item.get("conclusion") or ""))
            blocks.append(f"<li><b>{t}</b>：{con}（数据与计算：{ev}）</li>")
        blocks.append("</ul>")
    blocks.append("</section>")
    return "".join(blocks)


def _merge_editorial(base_fields: dict[str, Any], editorial: dict[str, Any] | None) -> dict[str, Any]:
    """Safely overlay LLM editorial fields onto deterministic base_fields."""
    merged = json.loads(json.dumps(base_fields, ensure_ascii=False))
    if not editorial or not isinstance(editorial, dict):
        return merged

    ed = _strip_md(editorial)
    data_mode = str(merged.get("dataMode") or "")
    has_full_statements = bool(
        merged.get("hasFullStatements")
        if "hasFullStatements" in merged
        else data_mode not in ("public_only", "limited_no_financials")
    )

    # 1. Rating (enforce cap when full 3-statements are missing)
    rating = ed.get("rating")
    if rating in ("A", "B", "C", "D"):
        if data_mode == "limited_no_financials" and rating == "A":
            rating = "D"
        elif not has_full_statements and rating == "A":
            rating = "B"
        merged["rating"] = rating

    # 2. Decision reason
    if isinstance(ed.get("decisionReason"), dict) and ed["decisionReason"]:
        merged["decisionReason"] = ed["decisionReason"]

    # 3. Financial judgments
    fj = ed.get("financial_judgments")
    if isinstance(fj, dict):
        for dim in merged.get("financialAnalysis", []):
            did = dim.get("id")
            if did in fj and fj[did]:
                dim["judgment"] = str(fj[did])
            if did == "solvency":
                for sec in dim.get("sections", []):
                    if sec.get("id") == "short_term" and fj.get("solvency_short"):
                        sec["judgment"] = str(fj["solvency_short"])
                    elif sec.get("id") == "long_term" and fj.get("solvency_long"):
                        sec["judgment"] = str(fj["solvency_long"])

    # 4. Risk overrides by id
    ro = ed.get("risk_overrides")
    if isinstance(ro, dict):
        for r in merged.get("risks", []):
            ov = ro.get(r.get("id"))
            if not isinstance(ov, dict):
                continue
            for key in ("title", "conclusion", "marketingImpact", "changeCondition", "fact", "verify", "missing", "blockedJudgment", "unlock"):
                if ov.get(key):
                    r[key] = str(ov[key])

    # 5. Fraud scan overrides by id
    fo = ed.get("fraud_overrides")
    if isinstance(fo, dict):
        for group in (merged.get("fraudScans") or {}).values():
            for scan in group.get("scans", []):
                ov = fo.get(scan.get("id"))
                if not isinstance(ov, dict):
                    continue
                for key in ("conclusion", "evidence", "alternative", "materials"):
                    if ov.get(key):
                        val = str(ov[key])
                        if key == "conclusion" and scan.get("status") == "unknown" and "无法判断" not in val:
                            val = f"当前无法判断：{val}"
                        scan[key] = val

    # 6. Visit steps
    if isinstance(ed.get("visitSteps"), dict):
        for key in ("talk", "verify", "decide"):
            if ed["visitSteps"].get(key):
                merged.setdefault("visitSteps", {})[key] = str(ed["visitSteps"][key])

    # 7. Directions
    if isinstance(ed.get("directions"), list):
        valid_dirs = [
            d for d in ed["directions"]
            if isinstance(d, dict) and all(d.get(k) for k in ("change", "ask", "afterConfirm", "materials"))
        ]
        if valid_dirs:
            merged["directions"] = valid_dirs[:3]

    # 8. Questions (must preserve exact 3/4/3 counts)
    if isinstance(ed.get("questions"), dict):
        q_ok = True
        for group, req_cnt in (("破冰", 3), ("深入", 4), ("验证", 3)):
            items = ed["questions"].get(group)
            if not isinstance(items, list) or len(items) != req_cnt:
                q_ok = False
                break
            if not all(isinstance(it, dict) and it.get("question") and it.get("listen") for it in items):
                q_ok = False
                break
        if q_ok:
            merged["questions"] = ed["questions"]

    return merged


def _run_step(cmd: list[str], label: str) -> None:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        msg = (proc.stderr or proc.stdout or "").strip()
        raise RuntimeError(f"{label} 执行失败 (exit {proc.returncode}): {msg}")


def render_all(
    data_dir: Path,
    output_html: Path,
    output_xlsx: Path | None = None,
    editorial_path: Path | None = None,
    receipt_dir: Path | None = None,
) -> dict[str, Any]:
    base_fields_path = data_dir / "base_fields.json"
    metrics_path = data_dir / "metrics.json"
    if not base_fields_path.exists():
        raise FileNotFoundError(f"缺少 {base_fields_path}")
    if not metrics_path.exists():
        raise FileNotFoundError(f"缺少 {metrics_path}")

    base_fields = json.loads(base_fields_path.read_text(encoding="utf-8"))
    editorial = None
    if editorial_path and editorial_path.exists():
        editorial = json.loads(editorial_path.read_text(encoding="utf-8-sig"))

    fields = _merge_editorial(base_fields, editorial)
    enterprise = str(fields.get("enterprise") or "企业").strip()
    output_html = output_html.expanduser().resolve()
    if output_xlsx is None:
        output_xlsx = output_html.parent / f"{enterprise}财务分析与首访核查总表.xlsx"
    else:
        output_xlsx = output_xlsx.expanduser().resolve()

    with tempfile.TemporaryDirectory(prefix="marketing-render-") as tmp_str:
        tmp = Path(tmp_str)
        merged_fields_path = tmp / "template_fields.json"
        content_in_path = tmp / "content_in.json"
        content_out_path = tmp / "content_out.json"

        merged_fields_path.write_text(json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8")

        # Initial content scaffold for render_marketing_template.py
        content_in = {
            "ANALYSIS_CONTENT": "",
            "RISK_CONTENT": _build_fraud_workpaper_source(fields.get("fraudScans") or {}),
            "chart_series": fields.get("chart_series") or [],
            "profit_sankey": fields.get("profit_sankey"),
            "cash_sankey": fields.get("cash_sankey"),
            "metric_catalog": fields.get("metric_catalog") or [],
            "flow_by_period": fields.get("flow_by_period") or {},
            "flow_period_order": fields.get("flow_period_order") or [],
        }
        content_in_path.write_text(json.dumps(content_in, ensure_ascii=False, indent=2), encoding="utf-8")

        # 1. render_marketing_template.py
        _run_step(
            [
                sys.executable,
                str(SCRIPTS_DIR / "render_marketing_template.py"),
                "--input",
                str(content_in_path),
                "--fields",
                str(merged_fields_path),
                "--output",
                str(content_out_path),
            ],
            "render_marketing_template.py",
        )

        # Refine DATA_SCOPE wording cleanly when in public_only / limited_no_financials mode
        if fields.get("dataMode") in ("public_only", "limited_no_financials"):
            has_full_statements = bool(fields.get("hasFullStatements"))
            scope_p = (
                "基于行业洞察（含 HYDC 公开合并三表）与工商风险数据整理，按公开披露实际期间与人民币口径；缺失科目不补零。"
                if has_full_statements
                else "基于行业洞察公开财务与工商风险数据整理，按公开披露实际期间与人民币口径；未上传企业三表，缺失科目不补零。"
            )
            rendered_content = json.loads(content_out_path.read_text(encoding="utf-8"))
            rendered_content["DATA_SCOPE"] = (
                '<div class="report-notes">'
                f"<section><h3>数据与口径</h3><p>{scope_p}</p></section>"
                "<section><h3>用途</h3><p>仅用于营销前筛选客户、寻找沟通切口、识别待核问题及安排补件。</p></section>"
                "<section><h3>边界</h3><p>不构成授信或造假结论；交易、融资需求、担保、诉讼及表外义务须另行核实。</p></section>"
                "<section><h3>分级</h3><p>A优先：可首访并推进立项；B观察：可首访，暂不立项；C暂缓：先补资料；D信息不足：补充资料后判断。仅为营销优先级，不是信用评级。</p></section>"
                "</div>"
            )
            content_out_path.write_text(json.dumps(rendered_content, ensure_ascii=False, indent=2), encoding="utf-8")

        # 2. build_report.py -> HTML
        output_html.parent.mkdir(parents=True, exist_ok=True)
        _run_step(
            [
                sys.executable,
                str(SCRIPTS_DIR / "build_report.py"),
                "--input",
                str(content_out_path),
                "--metrics",
                str(metrics_path),
                "--output",
                str(output_html),
            ],
            "build_report.py",
        )

        # 3. build_indicator_workbook.py -> Excel (unlink stale output first)
        output_xlsx.parent.mkdir(parents=True, exist_ok=True)
        if output_xlsx.exists():
            output_xlsx.unlink()
        _run_step(
            [
                sys.executable,
                str(SCRIPTS_DIR / "build_indicator_workbook.py"),
                "--input",
                str(metrics_path),
                "--fields",
                str(merged_fields_path),
                "--output",
                str(output_xlsx),
            ],
            "build_indicator_workbook.py",
        )

    html_text = output_html.read_text(encoding="utf-8")
    check_res = run_checks(fields, html_text, output_xlsx)

    receipt: dict[str, Any] = {
        "status": "ready" if check_res["passed"] else "blocked",
        "enterprise": enterprise,
        "rating": fields.get("rating"),
        "data_mode": fields.get("dataMode"),
        "output_html": str(output_html),
        "output_xlsx": str(output_xlsx),
        "checks": check_res,
        "next_action": (
            f"请立即调用 present_files(filepaths=[{str(output_html)!r}, {str(output_xlsx)!r}]) 交付报告与财务分析与首访核查总表，并用3-5行简要说明营销分级与核心待核事项。"
            if check_res["passed"]
            else "合规或结构校验未通过，请根据 checks.errors 修正 editorial.json 后重新执行 render_marketing.py。"
        ),
    }

    if receipt_dir:
        rdir = receipt_dir.expanduser().resolve()
        rdir.mkdir(parents=True, exist_ok=True)
        (rdir / "render_receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")

    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", help="Published task data directory containing base_fields.json and metrics.json")
    parser.add_argument("output_html", help="Destination HTML report path (must end with 对公营销财务初筛报告.html)")
    parser.add_argument("--excel", default="", help="Optional destination Excel workbook path")
    parser.add_argument("--editorial", default="", help="Optional reviewed editorial.json path")
    parser.add_argument("--receipt-dir", default="", help="Optional directory to write render_receipt.json")
    args = parser.parse_args()

    receipt = render_all(
        data_dir=Path(args.data_dir).expanduser().resolve(),
        output_html=Path(args.output_html),
        output_xlsx=Path(args.excel) if args.excel else None,
        editorial_path=Path(args.editorial).expanduser().resolve() if args.editorial else None,
        receipt_dir=Path(args.receipt_dir) if args.receipt_dir else None,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0 if receipt["status"] == "ready" else 1


if __name__ == "__main__":
    raise SystemExit(main())
