#!/usr/bin/env python3
"""Validate verified cnfic-industry data and build an auditable prospect workbook.

This script never fetches enterprise data. All enterprise facts and evidence links must
already exist in the input JSON. It intentionally fails closed on invalid provenance.
"""

import argparse
import json
import math
import re
import sys
import zipfile
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree as ET

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Side, Border
except ImportError:
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "openpyxl>=3.1.0"])
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill, Side, Border

SOURCE = "行业洞察MCP（cnfic-industry）"
DISCLAIMER = "本名单仅供营销线索参考，不构成授信审批依据，使用前需人工尽调。"
HEADERS_RECOMMENDED = ["企业名称", "营销优先级", "推荐理由", "统信码", "注册资本", "成立日期", "法定代表人", "组织类型", "企业性质"]
HEADERS_EXCLUDED = ["企业名称", "不建议理由", "统信码", "注册资本", "成立日期", "法定代表人", "组织类型", "企业性质"]
PRIORITIES = {"A": 0, "B": 1, "C": 2, "不建议营销": 3}
PROMISE_WORDS = ["保证贷款", "可授信", "包过", "必过"]
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
CODE_RE = re.compile(r"^[0-9A-HJ-NPQRTUWXY]{18}$")
MCP_TOOLS = {
    "search_financing_companies", "search_enterprise_by_name",
    "get_enterprise_basic", "get_enterprise_business_risk", "get_enterprise_judicial_risk",
    "get_enterprise_tags", "get_enterprise_qualifications",
}
MCP_SUCCESS_STATUSES = {"查询成功", "成功", "success", "SUCCESS"}


class InputError(ValueError):
    pass


def text(value):
    if value is None:
        return "-"
    result = str(value).strip()
    return result if result and result.lower() not in {"none", "null", "nan"} else "-"


def integer(data, key):
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InputError(f"{key}必须是非负整数")
    return value


def iso_time(value, field):
    raw = text(value)
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise InputError(f"{field}必须是ISO 8601时间并含时区") from exc
    if parsed.tzinfo is None:
        raise InputError(f"{field}必须含时区")
    return raw


def parse_capital(company):
    if company.get("registered_capital_wan") is not None:
        value = company["registered_capital_wan"]
        if isinstance(value, bool):
            raise InputError("注册资本必须是数值")
        try:
            amount = Decimal(str(value))
        except InvalidOperation as exc:
            raise InputError("注册资本必须是数值") from exc
        if not amount.is_finite() or amount < 0:
            raise InputError("注册资本必须是非负有限数值")
        return float(amount)
    raw = text(company.get("registered_capital_raw"))
    if raw == "-":
        return None
    compact = re.sub(r"[\s,，]", "", raw)
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)(亿元|万元|亿|万)(?:人民币元|人民币|元)?", compact)
    if not match:
        raise InputError(f"注册资本无法明确换算为人民币万元：{raw}；请保留为空并人工复核")
    amount = Decimal(match.group(1)) * (Decimal("10000") if match.group(2).startswith("亿") else Decimal("1"))
    return float(amount)


def parse_date(value):
    raw = text(value)
    if raw == "-":
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise InputError(f"成立日期必须为YYYY-MM-DD：{raw}") from exc


def company_ref_matches(call, company):
    params = call.get("parameters", {})
    if not isinstance(params, dict):
        return False
    values = [text(v).upper() for key in ("company_name", "credit_code", "query") if (v := params.get(key))]
    return text(company["name"]).upper() in values or company["credit_code"] in values


def validate(data, check_only=False):
    if not isinstance(data, dict):
        raise InputError("输入JSON顶层必须是对象")
    request_id = text(data.get("request_id"))
    if not ID_RE.fullmatch(request_id):
        raise InputError("request_id必须为1–32位ASCII字母、数字、下划线或连字符")
    if text(data.get("original_input")) == "-":
        raise InputError("缺少用户原始输入")
    retrieved_at = iso_time(data.get("retrieved_at"), "retrieved_at")
    confirmation = data.get("confirmation", {})
    status = confirmation.get("status")
    if status not in {"confirmed", "skipped", "auto_confirmed"} or text(confirmation.get("evidence")) == "-":
        raise InputError("必须记录用户确认、默认自动执行依据，或明确跳过确认的授权原话")

    conditions = data.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        raise InputError("conditions至少包含一条已确认条件")
    for item in conditions:
        if not isinstance(item, dict) or any(text(item.get(key)) == "-" for key in ("field", "operator", "value")):
            raise InputError("每条condition必须包含field/operator/value")
        item.setdefault("type", "-")
        item.setdefault("source", "-")
        item.setdefault("confidence", "-")
        item.setdefault("default_reason", "-")

    test_only = data.get("test_only") is True
    logs = data.get("call_log")
    if not isinstance(logs, list) or not logs:
        raise InputError("call_log不能为空：未调用行业洞察MCP不得生成名单")
    for index, call in enumerate(logs):
        if not isinstance(call, dict) or not str(call.get("tool", "")).strip():
            raise InputError(f"call_log[{index}]缺少工具名")
        tool = str(call["tool"]).removeprefix("mcp__cnfic-industry__")
        if not test_only and tool not in MCP_TOOLS:
            raise InputError(f"call_log[{index}]不是已核实的行业洞察MCP工具：{tool}")
        if not test_only and text(call.get("status")) not in MCP_SUCCESS_STATUSES:
            raise InputError(f"call_log[{index}]没有成功取得MCP数据，不得作为企业证据")
        if not test_only and text(call.get("evidence_file")) == "-":
            raise InputError(f"call_log[{index}]缺少原始MCP证据文件")
        if not isinstance(call.get("parameters"), dict):
            raise InputError(f"call_log[{index}]缺少调用参数")
        iso_time(call.get("retrieved_at"), f"call_log[{index}].retrieved_at")
        call.setdefault("status", "-")
        call.setdefault("request_id", "-")
        evidence = text(call.get("evidence_file"))
        if not check_only and evidence != "-" and not Path(evidence).expanduser().is_file():
            raise InputError(f"MCP证据文件不存在：{evidence}")

    companies = data.get("companies")
    if not isinstance(companies, list) or not companies:
        raise InputError("没有可输出的MCP企业数据；不得生成空名单冒充结果")
    if len(companies) > 200:
        raise InputError("请先按优先级、匹配度和资本选取不超过200家候选，再生成Excel")

    seen = {}
    normalized = []
    for index, original in enumerate(companies):
        if not isinstance(original, dict):
            raise InputError(f"companies[{index}]必须是对象")
        company = dict(original)
        company["name"] = text(company.get("name"))
        code = text(company.get("credit_code")).upper().replace(" ", "")
        if company["name"] == "-":
            raise InputError(f"companies[{index}]缺少MCP企业名称")
        if not CODE_RE.fullmatch(code):
            raise InputError(f"{company['name']}缺少有效的18位统信码格式，不得输出")
        if code in seen:
            raise InputError(f"统信码重复：{code}；请先按统信码去重")
        seen[code] = True
        company["credit_code"] = code
        company["capital"] = parse_capital(company)
        company["date"] = parse_date(company.get("established_date"))
        company["priority"] = text(company.get("priority"))
        if company["priority"] not in PRIORITIES:
            raise InputError(f"{company['name']}的priority无效")
        company["reason"] = text(company.get("reason"))
        if company["reason"] == "-" or len(company["reason"]) > 50:
            raise InputError(f"{company['name']}理由必须为1–50个字符，当前{len(company['reason'])}个")
        found_promises = [word for word in PROMISE_WORDS if word in company["reason"]]
        if found_promises:
            raise InputError(f"{company['name']}理由含承诺性措辞：{'、'.join(found_promises)}")
        refs = company.get("source_refs")
        if not isinstance(refs, list) or not refs:
            raise InputError(f"{company['name']}缺少source_refs，无法追溯MCP调用")
        for ref in refs:
            if isinstance(ref, bool) or not isinstance(ref, int) or ref < 0 or ref >= len(logs):
                raise InputError(f"{company['name']}的source_refs包含无效索引")
            if not company_ref_matches(logs[ref], company):
                raise InputError(f"{company['name']}的source_refs未关联到该企业MCP调用")
        score = company.get("match_score", 0)
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 100:
            raise InputError(f"{company['name']}的match_score必须为0–100")
        company["match_score"] = float(score)
        normalized.append(company)

    counts = Counter(c["priority"] for c in normalized)
    if len(normalized) >= 3 and counts["A"] == len(normalized):
        raise InputError("3家及以上不得无差别全部判A，请逐户基于事实拉开优先级")
    reasons = [c["reason"] for c in normalized]
    if len(normalized) == 2 and len(set(reasons)) == 1:
        raise InputError("不同企业理由不得完全重复")
    if len(normalized) >= 3:
        most_common = Counter(reasons).most_common(1)[0][1]
        if len(set(reasons)) < 2 or most_common > len(normalized) / 2:
            raise InputError("理由重复度过高，请按企业实际资本、资质、风险等事实差异化生成")

    candidate_count = integer(data, "candidate_count")
    deduplicated_count = integer(data, "deduplicated_count")
    if candidate_count < deduplicated_count or deduplicated_count < len(normalized):
        raise InputError("必须满足候选数>=去重数>=输出数")

    normalized.sort(key=lambda c: (PRIORITIES[c["priority"]], -c["match_score"], -c["capital"] if c["capital"] is not None else math.inf, c["name"]))
    return {
        "request_id": request_id,
        "retrieved_at": retrieved_at,
        "companies": normalized,
        "counts": counts,
        "candidate_count": candidate_count,
        "deduplicated_count": deduplicated_count,
        "conditions": conditions,
    }


def xl_color(css_hex):
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError("Expected #RRGGBB")
    return "FF" + value


XL_NAVY = xl_color("#17365D")
XL_BLUE = xl_color("#4472C4")
XL_WHITE = xl_color("#FFFFFF")
XL_GRID = xl_color("#D9E1F2")
XL_TEXT = xl_color("#1F2937")
XL_A = xl_color("#E2F0D9")
XL_B = xl_color("#DDEBF7")
XL_C = xl_color("#FFF2CC")
XL_EXCLUDED = xl_color("#FCE4D6")
XL_MUTED = xl_color("#F2F2F2")
THIN = Side(style="thin", color=XL_GRID)
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
PRIORITY_FILL = {"A": XL_A, "B": XL_B, "C": XL_C}


def write_company_sheet(wb, title, headers, companies, excluded=False):
    ws = wb.create_sheet(title)
    ws.sheet_properties.tabColor = XL_EXCLUDED if excluded else XL_BLUE
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(name="微软雅黑", size=10, bold=True, color=XL_WHITE)
        cell.fill = PatternFill("solid", fgColor=XL_NAVY)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[1].height = 30
    for company in companies:
        values = [company["name"]]
        if not excluded:
            values.append(company["priority"])
        values += [company["reason"], company["credit_code"], company["capital"], company["date"],
                   text(company.get("legal_representative")), text(company.get("organization_type")), text(company.get("enterprise_nature"))]
        ws.append(values)
        row = ws.max_row
        for col in range(1, len(headers) + 1):
            cell = ws.cell(row, col)
            cell.font = Font(name="微软雅黑", size=10, color=XL_TEXT)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center", wrap_text=col in {1, 3} if not excluded else col in {1, 2})
        credit_col = 4 if not excluded else 3
        capital_col = 5 if not excluded else 4
        date_col = 6 if not excluded else 5
        ws.cell(row, credit_col).number_format = "@"
        if company["capital"] is not None:
            ws.cell(row, capital_col).number_format = "#,##0.00"
        else:
            ws.cell(row, capital_col).value = "-"
        if company["date"] is not None:
            ws.cell(row, date_col).number_format = "yyyy-mm-dd"
        else:
            ws.cell(row, date_col).value = "-"
        if not excluded:
            priority_cell = ws.cell(row, 2)
            priority_cell.fill = PatternFill("solid", fgColor=PRIORITY_FILL[company["priority"]])
            priority_cell.font = Font(name="微软雅黑", size=10, bold=True, color=XL_TEXT)
            priority_cell.alignment = Alignment(horizontal="center", vertical="center")
        if excluded:
            ws.cell(row, 1).fill = PatternFill("solid", fgColor=XL_EXCLUDED)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{chr(64 + len(headers))}{max(1, len(companies) + 1)}"
    widths = [34, 14, 50, 23, 17, 15, 16, 30, 18] if not excluded else [34, 50, 23, 17, 15, 16, 30, 18]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[chr(64 + idx)].width = width
    ws.sheet_view.showGridLines = False
    return ws


def add_section(ws, row, title):
    ws.cell(row, 1, title)
    ws.cell(row, 1).font = Font(name="微软雅黑", size=11, bold=True, color=XL_WHITE)
    for col in range(1, 9):
        ws.cell(row, col).fill = PatternFill("solid", fgColor=XL_BLUE)
    return row + 1


def add_rows(ws, row, rows, widths=8):
    for values in rows:
        for col, value in enumerate(values, start=1):
            cell = ws.cell(row, col, text(value))
            cell.font = Font(name="微软雅黑", size=10, color=XL_TEXT)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = BORDER
        row += 1
    return row


def write_audit_sheet(wb, data, result, generated_at):
    ws = wb.create_sheet("筛选口径与优先级说明")
    ws.sheet_properties.tabColor = XL_NAVY
    row = add_section(ws, 1, "一、检索与审计")
    excluded_count = result["counts"].get("不建议营销", 0)
    sheet2_status = "已生成" if excluded_count or data.get("require_not_recommended_sheet") else "未生成Sheet2：无不符合企业/用户未要求"
    confirmation = data["confirmation"]
    confirmation_labels = {"skipped": "用户授权跳过确认", "confirmed": "用户已确认", "auto_confirmed": "条件卡片已展示，按默认规则自动执行"}
    confirmation_text = confirmation_labels[confirmation["status"]] + "：" + text(confirmation.get("evidence"))
    rows = [
        ["用户", text(data.get("user"))],
        ["用户原始输入", text(data.get("original_input"))],
        ["数据来源", SOURCE],
        ["MCP检索时间", result["retrieved_at"]],
        ["Excel生成时间", generated_at.isoformat()],
        ["请求ID/追溯标识", result["request_id"]],
        ["追溯标识类型", text(data.get("request_id_type"))],
        ["候选数", result["candidate_count"]],
        ["去重数", result["deduplicated_count"]],
        ["输出数", len(result["companies"])],
        ["Sheet2状态", sheet2_status],
        ["是否跳过确认", confirmation_text],
    ]
    if data.get("test_only"):
        rows.append(["测试警示", "合成测试数据，不是企业名单，禁止用于营销"])
    row = add_rows(ws, row, rows)
    row += 1

    row = add_section(ws, row, "二、AI解析条件与系统筛选口径")
    row = add_rows(ws, row, [["字段", "运算符", "值", "硬/软/排除/排序/输出", "来源", "置信度", "默认值及默认理由"]])
    row = add_rows(ws, row, [[c["field"], c["operator"], c["value"], c["type"], c["source"], c["confidence"], c["default_reason"]] for c in result["conditions"]])
    row += 1

    row = add_section(ws, row, "三、MCP字段映射")
    row = add_rows(ws, row, [["输出字段", "MCP返回字段", "MCP工具"]])
    row = add_rows(ws, row, [[m.get("output_field"), m.get("mcp_field"), m.get("tool")] for m in data.get("field_mappings", [])] or [["-", "-", "-"]])
    row += 1

    row = add_section(ws, row, "四、MCP调用日志")
    row = add_rows(ws, row, [["工具", "参数", "检索时间", "状态", "返回条数", "上游请求ID", "证据文件"]])
    log_rows = []
    for call in data["call_log"]:
        log_rows.append([call["tool"], json.dumps(call["parameters"], ensure_ascii=False), call["retrieved_at"], call.get("status"), call.get("result_count", "-"), call.get("request_id"), call.get("evidence_file")])
    row = add_rows(ws, row, log_rows)
    row += 1

    row = add_section(ws, row, "五、营销优先级说明")
    priority_rows = [
        ["A＝优先接触", "高度匹配目标条件，经营状态正常，无明显重大风险，具备较好营销价值。"],
        ["B＝可接触", "基本匹配，但存在部分信息缺失、一般风险或信号中等。"],
        ["C＝待观察", "有一定匹配，但风险、信息不足或匹配度偏弱，需进一步尽调。"],
        ["不建议营销", "触发明显不匹配、重大风险、无效经营状态或用户明确排除。"],
        ["判断维度", "行业/区域/资本/年限/组织类型/企业性质匹配度、经营状态、风险标签、资质标签、信息完整度与信贷营销适配度。由AI基于MCP事实综合判断，不是授信评分。"],
    ]
    row = add_rows(ws, row, priority_rows)
    row += 1

    row = add_section(ws, row, "六、需人工复核项")
    row = add_rows(ws, row, [[item] for item in data.get("manual_review", [])] or [["无额外汇总复核项；仍须逐户人工尽调"]])
    row += 1
    row = add_section(ws, row, "七、免责声明")
    row = add_rows(ws, row, [[DISCLAIMER]])
    ws.column_dimensions["A"].width = 32
    ws.column_dimensions["B"].width = 52
    for col in "CDEFGH":
        ws.column_dimensions[col].width = 24
    ws.freeze_panes = "A2"
    ws.sheet_view.showGridLines = False


def read_aigc_label(path):
    ns = "http://schemas.openxmlformats.org/officeDocument/2006/custom-properties"
    vt = "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"
    with zipfile.ZipFile(path) as archive:
        if "docProps/custom.xml" not in archive.namelist():
            raise InputError("AIGC隐式标识缺失")
        root = ET.fromstring(archive.read("docProps/custom.xml"))
    for prop in root.findall(f"{{{ns}}}property"):
        if prop.get("name") == "AIGC":
            node = prop.find(f"{{{vt}}}lpwstr")
            if node is not None and node.text:
                payload = json.loads(node.text)
                if all(payload.get(key) for key in ("Label", "ContentProducer", "ProduceID")):
                    return
    raise InputError("AIGC隐式标识不完整")


def verify_workbook(path, expected_sheets, expected_total):
    wb = load_workbook(path)
    if wb.sheetnames != expected_sheets:
        raise InputError(f"工作簿Sheet结构校验失败：{wb.sheetnames}")
    first = wb[expected_sheets[0]]
    second_count = wb[expected_sheets[1]].max_row - 1 if len(expected_sheets) == 3 and expected_sheets[1] == "不建议营销企业名单" else 0
    actual_total = first.max_row - 1 + second_count
    if actual_total != expected_total:
        raise InputError("工作簿企业数与摘要不一致")
    for sheet_name in expected_sheets[:2] if second_count or len(expected_sheets) == 3 and expected_sheets[1] == "不建议营销企业名单" else expected_sheets[:1]:
        ws = wb[sheet_name]
        if ws.freeze_panes != "A2" or not ws.auto_filter.ref:
            raise InputError(f"{sheet_name}缺少冻结首行或自动筛选")
        if not ws.cell(1, 1).font.bold:
            raise InputError(f"{sheet_name}表头未加粗")
    read_aigc_label(path)


def main():
    parser = argparse.ArgumentParser(description="基于已核验的行业洞察MCP数据生成信贷拓客Excel")
    parser.add_argument("--input", required=True, help="结构化JSON绝对路径")
    parser.add_argument("--output-dir", help="输出目录绝对路径")
    parser.add_argument("--check-only", action="store_true", help="只校验，不生成Excel")
    args = parser.parse_args()
    try:
        input_path = Path(args.input).expanduser().resolve()
        with input_path.open(encoding="utf-8-sig") as handle:
            data = json.load(handle)
        result = validate(data, check_only=args.check_only)
        if args.check_only:
            summary = {"status": "valid", "request_id": result["request_id"], "total": len(result["companies"]), "counts": dict(result["counts"])}
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        if not args.output_dir:
            raise InputError("正式生成时必须提供--output-dir")
        output_dir = Path(args.output_dir).expanduser().resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        generated_at = datetime.now().astimezone()
        filename = f"信贷拓客名单_{generated_at:%Y%m%d_%H%M}_{result['request_id']}.xlsx"
        output_path = output_dir / filename
        if output_path.exists():
            raise InputError(f"文件已存在，拒绝覆盖：{output_path}")

        wb = Workbook()
        wb.remove(wb.active)
        wb.properties.title = "银行信贷拓客名单"
        wb.properties.subject = "行业洞察MCP企业营销线索"
        wb.properties.creator = "WorkBuddy"
        recommended = [c for c in result["companies"] if c["priority"] != "不建议营销"]
        excluded = [c for c in result["companies"] if c["priority"] == "不建议营销"]
        write_company_sheet(wb, "推荐营销企业名单", HEADERS_RECOMMENDED, recommended)
        create_excluded = bool(excluded) or bool(data.get("require_not_recommended_sheet"))
        if create_excluded:
            write_company_sheet(wb, "不建议营销企业名单", HEADERS_EXCLUDED, excluded, excluded=True)
        write_audit_sheet(wb, data, result, generated_at)
        wb.save(output_path)

        # Apply the mandatory AIGC metadata label using the installed workbook toolchain.
        label_script = Path("/Users/weiweilan/.workbuddy/plugins/cache/workbuddy-builtin/workbuddy-sheetagent/5.12.1-wb.45011393.gcb16190f.he89a17f265ef/skills/workbuddy-sheet-generation/scripts/aigc_label.py")
        if not label_script.is_file():
            candidates = sorted(Path.home().glob(".workbuddy/plugins/cache/workbuddy-builtin/workbuddy-sheetagent/*/skills/workbuddy-sheet-generation/scripts/aigc_label.py"))
            if candidates:
                label_script = candidates[-1]
        if not label_script.is_file():
            output_path.unlink(missing_ok=True)
            raise InputError("本机AIGC标识工具缺失，未交付Excel")
        import subprocess
        labeled = subprocess.run([sys.executable, str(label_script), str(output_path), "--platform", "WORKBUDDY"], capture_output=True, text=True, timeout=60)
        if labeled.returncode != 0:
            output_path.unlink(missing_ok=True)
            raise InputError(f"AIGC标识写入失败：{labeled.stdout.strip()} {labeled.stderr.strip()}")

        expected_sheets = ["推荐营销企业名单"] + (["不建议营销企业名单"] if create_excluded else []) + ["筛选口径与优先级说明"]
        verify_workbook(output_path, expected_sheets, len(result["companies"]))
        counts = {key: result["counts"].get(key, 0) for key in PRIORITIES}
        summary = {
            "status": "success",
            "file": str(output_path),
            "filename": filename,
            "total": len(result["companies"]),
            "counts": counts,
            "mcp_retrieved_at": result["retrieved_at"],
            "candidate_count": result["candidate_count"],
            "deduplicated_count": result["deduplicated_count"],
            "output_count": len(result["companies"]),
            "sheet2_generated": create_excluded,
            "manual_review": data.get("manual_review", []),
            "request_id": result["request_id"],
            "test_only": bool(data.get("test_only")),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0
    except (InputError, json.JSONDecodeError, OSError, ET.ParseError, zipfile.BadZipFile) as exc:
        print(json.dumps({"status": "error", "error_type": type(exc).__name__, "message": str(exc), "file_generated": False}, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
