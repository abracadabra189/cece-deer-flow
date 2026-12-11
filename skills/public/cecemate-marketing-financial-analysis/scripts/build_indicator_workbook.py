#!/usr/bin/env python3
"""Create a marketing workbook from verified analysis and template fields.

Designed for the WorkBuddy sheet-generation workflow. Input is structured JSON
prepared from source documents; no source workbook is edited or read here.
"""

import argparse
import json
from pathlib import Path
from openpyxl.utils import get_column_letter

try:
    from openpyxl import Workbook, load_workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Alignment, Font, PatternFill, Side
    from openpyxl.worksheet.datavalidation import DataValidation
except ImportError as exc:
    raise SystemExit("需要 openpyxl>=3.1.0；请按工作区表格生成流程安装后重试") from exc


def xl_color(css_hex):
    value = css_hex.removeprefix("#").upper()
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB, got: {css_hex}")
    return "FF" + value


XL_PRIMARY = xl_color("#4472C4")
XL_LIGHT = xl_color("#D9E2F3")
XL_WHITE = xl_color("#FFFFFF")
XL_BORDER = xl_color("#BFBFBF")
XL_WARN = XL_LIGHT
XL_RISK = xl_color("#FFC7CE")
XL_TEXT = xl_color("#1A1A1A")


def write_sheet(workbook, title, headers, rows, widths):
    ws = workbook.create_sheet(title)
    ws.append(headers)
    for row in rows:
        ws.append(row)
    for cell in ws[1]:
        cell.fill = PatternFill("solid", fgColor=XL_PRIMARY)
        cell.font = Font(color=XL_WHITE, bold=True)
        cell.alignment = Alignment(horizontal="center", vertical="center", wrapText=True)
    for index, width in enumerate(widths, 1):
        ws.column_dimensions[ws.cell(1, index).column_letter].width = width
    if rows:
        for row in ws.iter_rows(min_row=2, max_row=len(rows) + 1, max_col=len(headers)):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrapText=True)
                cell.border = Side(style=None)
    if len(rows) >= 1:
        ws.auto_filter.ref = f"A1:{ws.cell(1, len(headers)).column_letter}{len(rows) + 1}"
    ws.freeze_panes = "A2"
    return ws


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Validated indicator JSON")
    parser.add_argument("--fields", help="Same TEMPLATE_FIELDS JSON as the HTML; keeps materials and visit questions consistent")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = Path(args.input).expanduser().resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    if data.get("scenario") != "marketing_screen":
        raise ValueError("仅支持 marketing_screen 指标附件")
    output = Path(args.output).expanduser().resolve()
    if output.exists():
        raise FileExistsError(f"不覆盖已有文件: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    company = data.get("company", {})
    title = f"{company.get('name', '企业')}营销前财务分析指标附件"
    wb.properties.title = title

    raw_rows = []
    for r in data.get("normalized_records", []):
        raw_rows.append([
            r.get("period", ""), r.get("original_label") or r.get("field", ""),
            r.get("field", ""), r.get("value", ""), r.get("unit", ""),
            r.get("original_value", ""), r.get("original_unit", ""),
            r.get("scope", ""), r.get("period_type", ""),
            r.get("adjustment_status", ""), r.get("source_type", ""),
            r.get("source_location", ""), r.get("value_origin", ""),
        ])
    raw_ws = write_sheet(wb, "原始三表", ["期间", "原始字段", "标准字段", "标准化值", "标准单位",
        "原始值", "原始单位", "报表范围", "时点/期间", "调整状态", "来源类型", "来源位置", "值类型"],
        raw_rows, [14, 30, 30, 17, 12, 17, 12, 14, 14, 14, 18, 48, 14])
    for row in range(2, len(raw_rows) + 2):
        raw_ws.cell(row, 4).number_format = "#,##0.00"
        raw_ws.cell(row, 7).number_format = "#,##0.00"

    metric_rows = []
    for m in data.get("metrics", []):
        metric_rows.append([
            m.get("name", ""), m.get("value", ""), m.get("unit", ""), m.get("period", ""),
            m.get("scope", ""), m.get("formula", ""), m.get("value_origin", ""),
            json.dumps(m.get("inputs", {}), ensure_ascii=False),
            "；".join(m.get("source_locations", [])), "；".join(m.get("notes", [])),
        ])
    metric_ws = write_sheet(wb, "指标结果", ["指标", "结果", "单位", "期间", "报表范围", "计算公式",
        "值类型", "输入值", "来源位置", "解释边界"], metric_rows, [26, 18, 12, 14, 14, 44, 14, 50, 48, 48])
    for index, m in enumerate(data.get("metrics", []), 2):
        if m.get("unit") == "ratio":
            metric_ws.cell(index, 2).number_format = "0.00%"
        else:
            metric_ws.cell(index, 2).number_format = "#,##0.00"

    missing_rows = [[x.get("metric_id", ""), x.get("period", ""), x.get("scope", ""),
        x.get("reason", ""), "；".join(x.get("missing_fields", []))] for x in data.get("not_calculable", [])]
    write_sheet(wb, "不可计算项", ["指标ID", "期间", "范围", "不可计算原因", "缺失字段"], missing_rows,
                [34, 14, 14, 40, 40])

    conflict_rows = [[x.get("type", ""), json.dumps(x.get("item") or x.get("key", ""), ensure_ascii=False), json.dumps(x, ensure_ascii=False)]
                     for x in data.get("conflicts", [])]
    write_sheet(wb, "数据冲突", ["冲突类型", "事项", "完整记录及处理"], conflict_rows, [36, 32, 100])

    if not args.fields:
        raise ValueError("请通过 --fields 提供与HTML相同的TEMPLATE_FIELDS JSON，避免网页与附件内容分叉")
    fields = json.loads(Path(args.fields).expanduser().resolve().read_text(encoding="utf-8"))
    tables = fields.get("statementTables", {})
    multi_ws = wb.create_sheet("多期报表", 0)
    multi_ws.delete_rows(1, 1)
    row_cursor = 1
    import re

    for key, default_label in [("bs", "资产负债表（期末时点）"), ("is", "利润表（年度／累计）"), ("cf", "现金流量表（累计）")]:
        table = tables.get(key, {})
        periods = table.get("periods", [])
        if not periods:
            continue
        if key == "is":
            is_single_quarter = all(re.fullmatch(r"\d{4}Q[1-4]", str(p)) for p in periods)
            label = "利润表（单季）" if is_single_quarter else "利润表（年度／累计）"
        else:
            label = default_label
        multi_ws.cell(row_cursor, 1, label)
        multi_ws.cell(row_cursor, 2, "单位：" + str(table.get("unit", "亿元")))
        for cell in multi_ws[row_cursor]:
            cell.fill = PatternFill("solid", fgColor=XL_PRIMARY)
            cell.font = Font(color=XL_WHITE, bold=True)
        multi_ws.merge_cells(start_row=row_cursor, start_column=2, end_row=row_cursor, end_column=len(periods)+1)
        row_cursor += 1
        multi_ws.append(["科目"] + periods)
        for cell in multi_ws[row_cursor]:
            cell.fill = PatternFill("solid", fgColor=XL_LIGHT)
            cell.font = Font(bold=True)
        multi_ws.row_dimensions[row_cursor].height = 26
        row_cursor += 1
        for item in table.get("rows", []):
            values = item.get("values", [])
            multi_ws.append([item.get("label", "")] + [None if v in (None, "", "—") else float(v) for v in values])
            for c in range(2, len(values)+2):
                multi_ws.cell(row_cursor, c).number_format = "#,##0.00"
                multi_ws.cell(row_cursor, c).alignment = Alignment(horizontal="right", vertical="center")
            if item.get("key"):
                for c in range(1, len(values)+2):
                    multi_ws.cell(row_cursor, c).fill = PatternFill("solid", fgColor=XL_WARN)
            row_cursor += 1
        row_cursor += 1
    multi_ws.column_dimensions["A"].width = 36
    for i in range(2, max((len(t.get("periods", [])) for t in tables.values()), default=0) + 2):
        multi_ws.column_dimensions[get_column_letter(i)].width = 18
    multi_ws.freeze_panes = "B3"
    dimension_rows = []
    def append_dimension_rows(title, judgment, verify, source, rows):
        dimension_rows.append([title, "", "", "", judgment, verify, source])
        for item in rows:
            value_type = item.get("valueType")
            values = item.get("values", {})
            if value_type == "text":
                result = item.get("text", "")
            else:
                parts = []
                for period, value in values.items():
                    if value is None:
                        formatted = "不可计算"
                    elif value_type == "ratio" and item.get("display", "percent") == "percent":
                        formatted = f"{float(value) * 100:.2f}%"
                    elif value_type == "amount":
                        formatted = f"{float(value):,.2f}亿元"
                    elif value_type == "days":
                        formatted = f"{float(value):,.2f}天"
                    else:
                        formatted = f"{float(value):,.2f}倍"
                    parts.append(f"{period}：{formatted}")
                result = "；".join(parts) if parts else "不可计算"
            dimension_rows.append([title, item.get("name", ""), item.get("periodLabel", ""), result, item.get("note", ""), "", ""])
    for dimension in fields.get("financialAnalysis", []):
        if dimension.get("id") == "solvency":
            for section in dimension.get("sections", []):
                append_dimension_rows(dimension.get("title", "") + "｜" + section.get("title", ""), section.get("judgment", ""), dimension.get("verify", ""), dimension.get("source", ""), section.get("rows", []))
            dimension_rows.append([dimension.get("title", ""), "维度判断", "", "", dimension.get("judgment", ""), dimension.get("verify", ""), dimension.get("source", "")])
        else:
            append_dimension_rows(dimension.get("title", ""), dimension.get("judgment", ""), dimension.get("verify", ""), dimension.get("source", ""), dimension.get("rows", []))
    if dimension_rows:
        write_sheet(wb, "四维分析", ["维度", "指标／科目", "期间", "结果", "判断／解读与边界", "还需核实", "来源"], dimension_rows, [24, 32, 28, 65, 75, 65, 65])
    questions = fields.get("questions", {})
    question_rows = []
    for group in ["破冰", "深入", "验证"]:
        for item in questions.get(group, []):
            question_rows.append([group, item.get("question", ""), item.get("listen", ""), "", "未开始"])
    question_ws = write_sheet(wb, "首访照着问", ["层次", "问句", "听什么", "备注", "状态"],
        question_rows, [12, 65, 60, 50, 14])
    validation = DataValidation(type="list", formula1='"未开始,已问,待补充"', allow_blank=False)
    question_ws.add_data_validation(validation)
    if question_rows:
        validation.add(f"E2:E{len(question_rows) + 1}")
        question_ws.conditional_formatting.add(f"E2:E{len(question_rows) + 1}", FormulaRule(formula=['E2="已问"'], fill=PatternFill("solid", fgColor=XL_LIGHT)))

    catalog = fields.get("materialCatalog", [])
    material_items = sorted(catalog, key=lambda item: (item.get("coverage") == "covered", ("high", "medium", "low").index(item.get("priority", "low")), catalog.index(item)))
    material_rows = [[f"{index:02d}", item.get("material", ""), item.get("purpose", ""), item.get("remainingGap", ""), item.get("owner", "")] for index, item in enumerate(material_items, 1)]
    material_ws = write_sheet(wb, "财务科目核查清单", ["序号", "具体材料", "用途", "需要补充", "获取对象"],
        material_rows, [10, 65, 65, 70, 30])
    material_ws.auto_filter.ref = f"A1:E{len(material_rows) + 1}"
    material_ws.freeze_panes = "B2"

    expected = ["多期报表", "原始三表", "指标结果", "不可计算项", "数据冲突", "首访照着问", "财务科目核查清单"]
    if dimension_rows:
        expected.insert(1, "四维分析")
    wb._sheets = [wb[name] for name in expected]
    wb.save(output)
    # Read back the static workbook to verify structure and cell serialization.
    checked = load_workbook(output, data_only=False, read_only=True)
    if checked.sheetnames != expected:
        raise ValueError(f"工作表结构校验失败: {checked.sheetnames}")
    if checked["原始三表"].max_row != len(raw_rows) + 1:
        raise ValueError("原始三表行数校验失败")
    if checked["指标结果"].max_row != len(metric_rows) + 1:
        raise ValueError("指标结果行数校验失败")
    print(json.dumps({"status": "generated", "output": str(output), "sheets": checked.sheetnames,
                      "raw_records": len(raw_rows), "metrics": len(metric_rows),
                      "not_calculable": len(missing_rows), "questions": len(question_rows), "materials": len(material_rows)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
