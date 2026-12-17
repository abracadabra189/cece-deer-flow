#!/usr/bin/env python3
"""Validate marketing indicator provenance, interactive HTML modules and traceability."""

import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED_METRIC = ["metric_id", "name", "value", "unit", "period", "scope", "formula",
                   "inputs", "source_locations", "value_origin"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--report")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    data = json.loads(Path(args.input).expanduser().resolve().read_text(encoding="utf-8"))
    errors, warnings = [], []
    company = data.get("company") or {}
    for field in ["name", "company_id"]:
        if not company.get(field):
            errors.append(f"企业主体缺少 {field}")
    if data.get("scenario") != "marketing_screen":
        errors.append("营销 Skill 只接受 marketing_screen")
    metrics = data.get("metrics")
    if not isinstance(metrics, list):
        errors.append("metrics 必须为数组")
        metrics = []
    seen = set()
    for index, metric in enumerate(metrics):
        for field in REQUIRED_METRIC:
            if field not in metric or metric[field] in (None, "", []):
                errors.append(f"metrics[{index}] 缺少 {field}")
        identity = (metric.get("metric_id"), metric.get("period"), metric.get("scope"))
        if identity in seen:
            errors.append(f"重复指标: {identity}")
        seen.add(identity)
        if metric.get("value_origin") != "derived":
            errors.append(f"metrics[{index}] 脚本计算值必须为 derived")
    if data.get("conflicts"):
        warnings.append("存在口径或原始值冲突，报告和附件须保留")
    if not data.get("source_inventory"):
        warnings.append("source_inventory 为空，须确认资料记录")
    report_path = None
    if args.report:
        report_path = Path(args.report).expanduser().resolve()
        if not report_path.exists():
            errors.append("HTML 报告不存在")
        else:
            text = report_path.read_text(encoding="utf-8")
            if not re.search(r"<html\b", text, re.I) or not re.search(r"</html>", text, re.I):
                errors.append("不是完整 HTML 文档")
            if re.search(r"\{\{[^}]+\}\}|REPORT_TITLE|ACTION_CONTENT|DATA_SCOPE", text):
                errors.append("HTML 仍含未替换占位符")
            if "营销前筛客户" not in text:
                errors.append("缺少营销初筛用途限制")
            required = ["营销建议", "财务分析", "风险扫描", "主要指标", "结论", "财务分析概览", "财务风险概览", "财务科目核查清单", "异常点", "待判断", "八维扫描",
                        "报告说明", "数据与口径", "用途", "边界", "分级", "重要指标", "收支拆解", "偿债能力", "短期偿债", "长期偿债", "盈利能力", "营运能力", "现金流状况", "造假排查",
                        "问题清单", "待核", "营收端", "利润端", "负债端", "替代解释"]
            for item in required:
                if item not in text:
                    errors.append(f"HTML 缺少模块或内容: {item}")
            for module in ["action", "analysis", "risk", "indicators"]:
                if f'data-module="{module}"' not in text:
                    errors.append(f"缺少一级模块标记: {module}")
            classification = re.search(r'<section[^>]*class="rating-card rating-([ABCD])"[^>]*>', text)
            if not classification or not re.search(r"[ABCD]", re.sub(r"<[^>]+>", "", classification.group(1))):
                errors.append("缺少A/B/C/D营销分层")
            if not re.search(r"<footer[^>]*id=\"data-scope\"", text):
                errors.append("数据口径与局限未放在底部独立区域")
            if re.search(r"<(?:button|a)[^>]*>[^<]*数据口径与局限[^<]*</(?:button|a)>", text.split("<main", 1)[0].split("</header>", 1)[-1]):
                errors.append("数据口径与局限不应作为导航Tab")
            ids = re.findall(r"\bid=\"([^\"]+)\"", text)
            duplicates = sorted({item for item in ids if ids.count(item) > 1})
            if duplicates:
                errors.append("HTML 存在重复锚点ID: " + ", ".join(duplicates))
            targets = re.findall(r"data-target=\"([^\"]+)\"", text)
            missing_targets = sorted(set(targets) - set(ids))
            if missing_targets:
                errors.append("HTML 存在无效跳转目标: " + ", ".join(missing_targets))
            for marker in ["data-go-module", "data-risk-filter", "data-copy", "print-report", "id=\"fraud-review\"", "data-fraud-review", "id=\"metric-workbench\"", "data-metric-view", "id=\"flow-workbench\"", "data-flow-type", "flow-prev", "flow-next", "data-period-mode", "metric-report-filter"]:
                if marker not in text:
                    errors.append(f"缺少交互标记: {marker}")
            scripts = [match.group(2) for match in re.finditer(r'<script\b([^>]*)>(.*?)</script>', text, re.I | re.S)
                       if not re.search(r'\bsrc\s*=', match.group(1), re.I)
                       and not re.search(r'\btype\s*=\s*["\']application/json["\']', match.group(1), re.I)]
            # The dictionary declaration precedes the IIFE within the same script body.
            script_text_for_fields = "\n".join(scripts)
            evidence = re.search(r'<p class="evidence-tags">(.*?)</p>', text, re.S)
            if not evidence or evidence.group(1).strip() != "事实 原表实际数据与期间；判断 仅作营销沟通方向；待核 须由客户资料和后续核查确认。":
                errors.append("缺少唯一的证据层次标签")
            for item in ["data-help", "help-trigger", "help-popover"]:
                if item in text:
                    errors.append(f"模板要求删除问号气泡，仍有: {item}")
            if "const TEMPLATE_FIELDS" not in text or "TEMPLATE_FIELDS" not in script_text_for_fields:
                errors.append("缺少模板字段字典")
            for marker in ["data-expand-target=\"fraud-workpaper\"", "data-period-mode", "metric-report-filter"]:
                if marker not in text:
                    errors.append(f"缺少模板交互: {marker}")
            if re.search(r'\bFR-\d+\b|\bEA-\d+\b', text):
                errors.append("报告仍含方法编号")
            for chain, count in [("revenue", 6), ("profit", 5), ("debt", 5)]:
                block = re.search(rf'<section class="fraud-chain-block" id="fraud-chain-{chain}">(.*?)</section>', text, re.S)
                if not block or block.group(1).count('class="fraud-scan-card ') != count:
                    errors.append(f"{chain}扫描卡应为{count}项")
            fields_match = re.search(r"const TEMPLATE_FIELDS = (\{.*?\});\n", script_text_for_fields, re.S)
            if not fields_match:
                errors.append("无法解析模板字段以校验风险数量")
                expected_fields = {}
            else:
                try:
                    expected_fields = json.loads(fields_match.group(1))
                except json.JSONDecodeError:
                    errors.append("模板字段JSON无效")
                    expected_fields = {}
            title_match = re.search(r'<h1>(.*?)</h1>', text, re.S)
            expected_enterprise = re.sub(r'（\d{6}[^）]*）$', '', str(expected_fields.get('enterprise', ''))).strip()
            if not title_match or title_match.group(1) != expected_enterprise + '对公营销财务初筛报告':
                errors.append("报告总标题必须为企业全称＋对公营销财务初筛报告")
            for item in [x for group in expected_fields.get("fraudScans", {}).values() for x in group.get("scans", [])]:
                label, css = {"attention":("需要关注","attention"),"unknown":("无法判断","unknown"),"clear":("未见异常信号","clear")}[item.get("status")]
                card = re.search(rf'<article class="fraud-scan-card [^"]+" id="{re.escape(item.get("id", ""))}"(.*?)</article>', text, re.S)
                if not card or f'<span class="risk-count-tag {css}">{label}</span>' not in card.group(1):
                    errors.append(f"造假排查{item.get('id')}缺少对应结论标签")
            expected_scans = expected_fields.get("fraudScans", {})
            expected_attention = sum(x.get("status") == "attention" for group in expected_scans.values() for x in group.get("scans", []))
            expected_unknown = sum(x.get("status") == "unknown" for group in expected_scans.values() for x in group.get("scans", []))
            expected_clear = sum(x.get("status") == "clear" for group in expected_scans.values() for x in group.get("scans", []))
            attention_panels = re.findall(r'<article class="fraud-scan-card attention".*?<div class="scan-accordion-panel"[^>]*>', text, re.S)
            unknown_panels = re.findall(r'<article class="fraud-scan-card unknown".*?<div class="scan-accordion-panel"[^>]*>', text, re.S)
            clear_panels = re.findall(r'<article class="fraud-scan-card clear".*?<div class="scan-accordion-panel"[^>]*>', text, re.S)
            if len(attention_panels) != expected_attention:
                errors.append("有异常信号手风琴数量与字段包不一致")
            if any(' hidden' in p for p in attention_panels):
                errors.append("有异常信号手风琴不得默认收起")
            if len(unknown_panels) != expected_unknown or any(' hidden' not in p for p in unknown_panels):
                errors.append("无法判断手风琴必须默认收起但保留入口")
            if len(clear_panels) != expected_clear:
                errors.append("未见异常手风琴数量与字段包不一致")
            for marker in ["扫描项", "结论", "无法判断", "data-scan-filter", "data-scan-toggle", "需补材料"]:
                if marker not in text:
                    errors.append(f"造假扫描缺少: {marker}")
            blocks = re.findall(r"<script[^>]*\btype=[\"']application/json[\"'][^>]*>(.*?)</script>", text, re.I | re.S)
            for block in blocks:
                try:
                    payload = json.loads(block)
                    if isinstance(payload, dict) and "metric_catalog" in payload:
                        metric_ids = [item.get("id") for item in payload.get("metric_catalog", [])]
                        if any(not item for item in metric_ids):
                            errors.append("主要指标存在空ID，按钮无法唯一路由")
                        if len(metric_ids) != len(set(metric_ids)):
                            errors.append("主要指标存在重复ID，按钮无法唯一路由")
                except json.JSONDecodeError as exc:
                    errors.append(f"HTML JSON 数据块无效: {exc}")
            for heading in ["用途", "需要补充", "获取对象"]:
                if f"<dt>{heading}</dt>" not in text:
                    errors.append(f"财务科目核查清单缺少字段: {heading}")
            for card in re.findall(r'<details class="material-task-card.*?</details>', text, re.S):
                headings = re.findall(r'<dt>(.*?)</dt>', card)
                if headings != ["用途", "需要补充", "获取对象"]:
                    errors.append("财务科目核查卡片必须且仅显示用途、需要补充、获取对象")
                    break
            analysis_module = re.search(r'<section class="module" id="module-analysis".*?</section>', text, re.S)
            if not analysis_module or '原始三表' in analysis_module.group(0) or 'data-statement-panel' in analysis_module.group(0):
                errors.append("财务分析须删除原始三表模块")
            catalog = expected_fields.get("materialCatalog", [])
            if 'data-material-filter="outstanding" class="active"' not in text or 'data-material-filter="covered"' not in text:
                errors.append("财务科目核查清单必须提供未取得/部分取得及已取得双Tab")
            if text.count('class="material-card-number"') != len(catalog):
                errors.append("财务科目核查清单编号数量与目录不一致")
            if 'id="material-panel-covered"' not in text or 'class="material-task-card low flat"' not in text:
                errors.append("已取得材料须独立平铺且不按优先级分组")
            for item in catalog:
                if item.get("priority") not in ("high", "medium", "low") or not item.get("priorityReason"):
                    errors.append(f"材料{item.get('id')}缺优先级或依据")
                if item.get("priority") in ("high", "medium") and item.get("coverage") != "covered" and f'data-material-id="{item.get("id")}" open' not in text:
                    errors.append(f"高中优先级材料未默认展开: {item.get('id')}")
                if item.get("priority") == "low" and f'data-material-id="{item.get("id")}" open' in text:
                    errors.append(f"低优先级材料不得默认展开: {item.get('id')}")
            for category in ["主体与治理", "经营与订单", "财务与税务", "资金与债务", "资产与担保", "关联方与交易", "项目与扩张", "法律与合规", "现场与互证"]:
                if not any(item.get("category") == category for item in catalog):
                    errors.append(f"尽调目录缺少类别: {category}")
            for coverage in ["covered", "partial", "missing", "not_applicable", "unknown"]:
                if sum(item.get("coverage") == coverage for item in catalog) != text.count(f'data-material-coverage="{coverage}"'):
                    errors.append(f"材料覆盖状态数量不一致: {coverage}")
            for item in catalog:
                for field in ["acquisitionChannel", "sourceLabel", "remainingGap"]:
                    if not item.get(field):
                        errors.append(f"材料{item.get('id')}缺获取渠道／来源／剩余缺口")
                if item.get("coverage") in ("covered", "partial") and not item.get("evidence"):
                    errors.append(f"材料{item.get('id')}已取得但无实际证据")
                if item.get("coverage") == "missing" and item.get("acquisitionChannel") == "industry_insight":
                    errors.append(f"行业洞察材料{item.get('id')}未取得时须记录查询结果")
            if 'id="method-appendix"' in text or '备查：指标明细、书籍、专家与财务造假审查原始输出' in text:
                errors.append("备查模块必须从所有Tab页面删除")
            if text.count('class="layer-icon-wrap"') != 4 or 'class="layer-index"' in text:
                errors.append("营销建议四层须替换为图标，不显示层数标签")
            for selector in ['class="risk-light', 'class="risk-conclusion-label', 'class="material-priority-badge', 'class="coverage-badge', 'class="scan-state', '>黄</span>', '>灰</span>', 'class="badge yellow"', 'class="badge gray"']:
                if selector in text:
                    errors.append("全局黄／灰状态标签尚未移除: " + selector)
            if 'class="subnav financial-subnav"' in text:
                errors.append("财务分析须删除维度锚点行")
            for dimension in ["资料质量", "资产质量", "营运质量", "偿债能力", "盈利质量", "现金流", "客户与模式", "扩张与现场"]:
                if f'<h4>{dimension}</h4>' not in text:
                    errors.append(f"八维扫描缺少维度标题: {dimension}")
            risk_items = expected_fields.get("risks", [])
            risk_module = re.search(r'<section class="module" id="module-risk".*?</section>(?=</main>)', text, re.S)
            risk_html = risk_module.group(0) if risk_module else ""
            if '核查 · 优先级' in risk_html or 'class="global-notice"' in risk_html or 'class="scan-overview"' in text:
                errors.append("风险页仍含应删除的眉题／风险页提示／造假统计条")
            if text.count('data-risk-tab="map"') != 1 or text.count('data-risk-tab="fraud"') != 1:
                errors.append("八维扫描与造假排查必须为两个Tab")
            if not all(label in text for label in ["全部扫描项", "有异常信号", "无法判断"]):
                errors.append("八维与造假须保留统一状态筛选")
            for dimension, title in [("data", "资料质量"), ("assets", "资产质量"), ("operations", "营运质量"), ("debt", "偿债能力"), ("profit", "盈利质量"), ("cashflow", "现金流"), ("customer", "客户与模式"), ("expansion", "扩张与现场")]:
                block = re.search(rf'<details class="risk-dimension" id="dimension-{dimension}"[^>]*>(.*?)</details>', text, re.S)
                if not block:
                    errors.append(f"八维扫描缺维度手风琴: {title}")
                    continue
                entries = [r for r in risk_items if r.get("dimension") == dimension]
                counts = {status: sum(r.get("conclusionStatus") == status for r in entries) for status in ("priority", "attention", "unknown")}
                expected_status = " · ".join(f'{label} {counts[status]}' for status, label in (("priority", "重点关注"), ("attention", "需要关注"), ("unknown", "无法判断")) if counts[status]) or "无异常"
                status_match = re.search(r'<span class="risk-dimension-status">(.*?)</span>', block.group(1), re.S)
                status_match = re.search(r'<span class="risk-dimension-status">(.*?)</span>\s*<span class="risk-dimension-chevron"', block.group(1), re.S)
                actual_tags = [(kind, re.search(rf'class="risk-count-tag {kind}">.*?<b>(\d+)</b>', status_match.group(1), re.S).group(1)) for kind in ["priority", "attention", "unknown"] if f'class="risk-count-tag {kind}"' in status_match.group(1)] if status_match else []
                expected_tags = [(status, str(counts[status])) for status in ["priority", "attention", "unknown"] if counts[status]]
                if actual_tags != expected_tags or (not expected_tags and (not status_match or status_match.group(1) != "无异常")):
                    errors.append(f"维度{title}判断统计不一致")
                should_open = counts["priority"] + counts["attention"] > 0
                if f'data-risk-filter-status="{"attention" if should_open else "unknown"}"' not in block.group(0):
                    errors.append(f"维度{title}缺异常／无法判断状态")
                opening = re.search(rf'<details class="risk-dimension" id="dimension-{dimension}"([^>]*)>', text)
                if not opening or (bool(re.search(r'\bopen(?:\s|=|$)', opening.group(1))) != should_open):
                    errors.append(f"维度{title}默认开合错误")
                if not entries and "本期未发现需展示的风险结论" not in block.group(1):
                    errors.append(f"维度{title}缺空状态")
            known = re.findall(r'<article class="risk-entry risk-accordion identified".*?<div class="risk-accordion-panel"[^>]*>', text, re.S)
            pending = re.findall(r'<article class="risk-entry risk-accordion pending".*?<div class="risk-accordion-panel"[^>]*>', text, re.S)
            if not known or any(' hidden' in p for p in known):
                errors.append("重点关注／需要关注的问题卡必须默认展开")
            if not pending or any(' hidden' not in p for p in pending):
                errors.append("无法判断问题卡必须默认收起且保留入口")
            if text.count('class="dimension-guide"') != 8 or text.count('排查什么：') < 8 or text.count('对展业的指引：') < 8:
                errors.append("八类风险每类必须有排查说明与展业指引")
            if text.count('class="model-conclusion ') != len(expected_fields.get("risks", [])) or '什么证据能改变结论' not in text:
                errors.append("每条风险必须有模型结论、展业影响和改变条件")
            script_text = "\n".join(scripts)
            if "NaN" in script_text or "Infinity" in script_text:
                errors.append("HTML 脚本含 NaN 或 Infinity")
            if "JavaScript 语法校验" not in text:
                warnings.append("仍须外部执行 JavaScript 语法检查")
    result = {"status": "passed" if not errors else "failed", "company": company.get("name"),
              "scenario": data.get("scenario"), "metric_count": len(metrics), "errors": errors,
              "warnings": warnings, "report": str(report_path) if report_path else None}
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main())
