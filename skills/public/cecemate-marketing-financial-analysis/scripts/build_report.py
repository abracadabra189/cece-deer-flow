#!/usr/bin/env python3
"""Assemble a single-file four-module marketing HTML from reviewed content JSON."""

import argparse
import html
import json
import re
from pathlib import Path

PLACEHOLDERS = [
    "REPORT_TITLE", "REPORT_META", "CLASSIFICATION_BADGE", "ACTION_CONTENT",
    "ANALYSIS_CONTENT", "TREND_CONTENT", "RISK_CONTENT",
    "DATA_SCOPE", "CLASSIFICATION_ACTION", "GLOBAL_NOTICE",
]


def as_html(value):
    if isinstance(value, str):
        return "<p>" + html.escape(value).replace("\n", "<br>") + "</p>"
    return str(value or "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--metrics", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    content = json.loads(Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    metrics = json.loads(Path(args.metrics).expanduser().resolve().read_text(encoding="utf-8"))
    missing = [key for key in PLACEHOLDERS if key not in content]
    if missing:
        raise ValueError("报告内容缺少字段: " + ", ".join(missing))
    if metrics.get("scenario") != "marketing_screen":
        raise ValueError("指标结果不是 marketing_screen")
    company = metrics.get("company", {})
    name = str(company.get("name") or "")
    code = str(company.get("company_id") or "")
    title = str(content["REPORT_TITLE"])
    short_name = re.split(r"[（(]", name)[0]
    if name and name not in title and short_name not in title:
        raise ValueError("报告标题与指标主体不一致")
    if not title.endswith("对公营销财务初筛报告"):
        raise ValueError("报告总标题必须以对公营销财务初筛报告结尾")
    template = (root / "assets" / "marketing-report-template.html").read_text(encoding="utf-8")
    # Content blocks are reviewed template fragments produced by the analysis workflow.
    # Raw user text must be escaped before it is placed into these fragments.
    replacements = {key: str(content[key]) for key in PLACEHOLDERS}
    for inline_key in ["REPORT_TITLE", "REPORT_META", "CLASSIFICATION_ACTION", "GLOBAL_NOTICE"]:
        replacements[inline_key] = html.escape(str(content[inline_key]))
    replacements["REPORT_CSS"] = (root / "assets" / "report-style.css").read_text(encoding="utf-8")
    replacements["REPORT_JS"] = (root / "assets" / "report-interactions.js").read_text(encoding="utf-8")
    if content.get("template_fields"):
        fields = json.dumps(content["template_fields"], ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
        replacements["REPORT_JS"] = "const TEMPLATE_FIELDS = " + fields + ";\n" + replacements["REPORT_JS"]
    payload = {
        "chart_series": content.get("chart_series", []),
        "profit_sankey": content.get("profit_sankey"),
        "cash_sankey": content.get("cash_sankey"),
        "metric_catalog": content.get("metric_catalog", []),
        "flow_by_period": content.get("flow_by_period", {}),
        "flow_period_order": content.get("flow_period_order", []),
        "records": [
            {key: r.get(key) for key in ["period", "original_label", "field", "value", "unit", "scope", "source_location"]}
            | {"company": name}
            for r in metrics.get("normalized_records", [])
        ],
    }
    replacements["ANALYSIS_JSON"] = json.dumps(payload, ensure_ascii=False, allow_nan=False).replace("</", "<\\/")
    for key, value in replacements.items():
        template = template.replace(key, value)
    if re.search(r"\{\{[^}]+\}\}", template):
        raise ValueError("存在未替换占位符")
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(template, encoding="utf-8")
    print(json.dumps({"status": "generated", "output": str(output),
                      "records": len(payload["records"]),
                      "chart_periods": len(payload["chart_series"])}, ensure_ascii=False))


if __name__ == "__main__":
    main()
