#!/usr/bin/env python3
"""Normalize user-prepared financial records without inventing missing values."""

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

AMOUNT_UNITS = {"元": Decimal("0.0001"), "万元": Decimal("1"), "亿元": Decimal("10000")}
INSTANT_FIELDS = {
    "total_assets", "total_liabilities", "total_equity", "current_assets",
    "current_liabilities", "cash", "restricted_cash", "cash_equivalents",
    "inventory", "accounts_receivable", "other_receivables", "other_payables",
    "advances_from_customers", "short_term_borrowings",
    "current_portion_long_term_debt", "long_term_borrowings", "bonds_payable",
    "accounts_receivable_combined", "receivables_financing", "prepayments",
    "construction_in_progress", "goodwill", "lease_liabilities", "capital_reserve",
    "equity_instruments", "notes_payable", "accounts_payable", "contract_liabilities", "fixed_assets",
}
DURATION_FIELDS = {
    "revenue", "operating_cost", "operating_profit", "net_profit",
    "finance_expense", "selling_expense", "admin_expense", "capitalized_rd",
    "total_rd_investment", "government_grants", "non_recurring_net_gains",
    "asset_impairment_loss", "credit_impairment_loss", "operating_cash_flow",
    "investing_cash_flow", "financing_cash_flow", "cash_received_from_sales",
    "cash_paid_for_goods", "borrowings_received", "debt_repaid", "interest_paid",
    "rd_expense", "taxes_surcharges", "other_income_government_grant_mainly",
    "investment_income", "fair_value_change", "asset_disposal_income",
    "financial_asset_derecognition_income", "non_operating_income", "non_operating_expense",
    "profit_before_tax", "income_tax", "parent_net_profit", "minority_interest_profit",
    "interest_expense", "interest_income", "operating_cash_inflow", "operating_cash_outflow",
    "tax_refunds_received", "other_operating_cash_received", "employee_cash_paid",
    "taxes_cash_paid", "other_operating_cash_paid", "investment_recovered",
    "investment_income_received", "asset_disposal_cash_received", "subsidiary_disposal_cash_received",
    "other_investing_cash_received", "investing_cash_inflow", "investment_cash_paid",
    "subsidiary_acquisition_cash_paid", "other_investing_cash_paid", "investing_cash_outflow",
    "equity_investment_received", "bonds_issued", "other_financing_cash_received",
    "financing_cash_inflow", "dividends_interest_paid", "other_financing_cash_paid",
    "financing_cash_outflow", "exchange_rate_effect", "net_cash_increase",
    "beginning_cash_equivalents", "ending_cash_equivalents", "capital_expenditure",
}
SUPPORTED_FIELDS = INSTANT_FIELDS | DURATION_FIELDS
SCENARIOS = {"marketing_screen", "pre_loan_due_diligence"}
PERIOD_RE = re.compile(r"^(\d{4})(?:(?:-(\d{2})-(\d{2}))|Q([1-4])(?:-(?:Q[1-4]))?)?$")
CUMULATIVE_RE = re.compile(r"^(\d{4})Q1-Q([1-4])$")


def parse_decimal(value):
    if value is None or isinstance(value, bool):
        raise ValueError("数值为空或类型错误")
    if isinstance(value, (int, float, Decimal)):
        text = str(value)
    else:
        text = str(value).strip().replace(",", "").replace("，", "")
        negative = text.startswith("(") and text.endswith(")")
        if negative:
            text = text[1:-1]
        if text.endswith("%"):
            text = text[:-1]
        if negative:
            text = "-" + text
    try:
        result = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"无法解析数值: {value}") from exc
    if not result.is_finite():
        raise ValueError("数值必须为有限数")
    return result


def exact(value):
    return format(value.normalize(), "f")


def numeric(value):
    return float(value)


def context_key(record):
    return (
        record.get("field"), record.get("period"), record.get("period_type"),
        record.get("scope"), record.get("currency"), record.get("unit"),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = Path(args.input).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    errors, warnings, conflicts = [], [], list(data.get("conflicts", []))
    company = data.get("company") or {}
    if not company.get("name"):
        errors.append("company.name 不能为空")
    scenario = data.get("scenario")
    if scenario not in SCENARIOS:
        errors.append("scenario 必须为 marketing_screen 或 pre_loan_due_diligence")
    records = data.get("records")
    if not isinstance(records, list):
        errors.append("records 必须为数组")
        records = []
    normalized = []
    groups = {}
    for index, raw in enumerate(records):
        location = f"records[{index}]"
        try:
            if not isinstance(raw, dict):
                raise ValueError("记录必须为对象")
            field = raw.get("field")
            if field not in SUPPORTED_FIELDS:
                warnings.append(f"{location}: 未支持字段 {field!r} 已保留，不参与指标计算")
            period = str(raw.get("period") or "")
            period_type = raw.get("period_type")
            match = PERIOD_RE.fullmatch(period)
            if not match:
                raise ValueError("period 仅支持 YYYY、YYYY-MM-DD、YYYYQn 或 YYYYQn-Qm")
            year, month, day, quarter = match.groups()
            if month:
                import datetime
                try:
                    datetime.date(int(year), int(month), int(day))
                except ValueError as exc:
                    raise ValueError("period 日期无效") from exc
            cumulative_match = CUMULATIVE_RE.fullmatch(period)
            if cumulative_match:
                if period_type != "duration":
                    raise ValueError("累计期间仅用于利润、现金流数据")
                if raw.get("period_start") and raw.get("period_end"):
                    import datetime
                    start = datetime.date.fromisoformat(raw["period_start"])
                    end = datetime.date.fromisoformat(raw["period_end"])
                    if start > end or start.year != int(year) or end.year != int(year):
                        raise ValueError("累计起止日期无效")
            elif quarter:
                if period_type != "duration":
                    raise ValueError("季度及累计期间仅用于利润、现金流数据，资产负债表使用具体日期")
                if "Q" in period[4:]:
                    import re as period_re
                    range_match = period_re.fullmatch(r"\d{4}Q([1-4])-Q([1-4])", period)
                    if range_match and int(range_match.group(1)) >= int(range_match.group(2)):
                        raise ValueError("累计季度范围无效")
                if raw.get("period_start") and raw.get("period_end"):
                    import datetime
                    start = datetime.date.fromisoformat(raw["period_start"])
                    end = datetime.date.fromisoformat(raw["period_end"])
                    if start > end or start.year != int(year) or end.year != int(year):
                        raise ValueError("季度起止日期无效")
            expected = "instant" if field in INSTANT_FIELDS else "duration"
            if field in SUPPORTED_FIELDS and period_type != expected:
                raise ValueError(f"{field} 的 period_type 应为 {expected}")
            scope = raw.get("scope") or "unknown"
            if scope not in {"consolidated", "parent", "unknown"}:
                raise ValueError("scope 必须为 consolidated、parent 或 unknown")
            if scope == "unknown":
                warnings.append(f"{location}: 合并口径未知，不应与已知口径混用")
            currency = raw.get("currency") or "CNY"
            if currency != "CNY":
                raise ValueError("当前不自动换算非 CNY 数据")
            unit = raw.get("unit") or "万元"
            value = parse_decimal(raw.get("value"))
            if unit in AMOUNT_UNITS:
                value_wan = value * AMOUNT_UNITS[unit]
            elif unit == "%":
                value_wan = value / Decimal("100")
            elif unit == "ratio":
                value_wan = value
            else:
                raise ValueError(f"不支持的单位: {unit}")
            source_type = raw.get("source_type")
            source_location = raw.get("source_location")
            if not source_type or not source_location:
                raise ValueError("source_type 和 source_location 均为必填")
            item = dict(raw)
            item.update({
                "value": numeric(value_wan), "exact_value": exact(value_wan),
                "unit": "万元" if unit in AMOUNT_UNITS else "ratio",
                "value_origin": raw.get("value_origin") or "original",
                "normalization_status": "normalized",
            })
            normalized.append(item)
            groups.setdefault(context_key(item), []).append(item)
        except (ValueError, TypeError) as exc:
            errors.append(f"{location}: {exc}")
    for key, items in groups.items():
        original_items = [item for item in items if item.get("value_origin") == "original"]
        if original_items:
            items = original_items
        if len(items) < 2:
            continue
        distinct = {item["exact_value"] for item in items}
        entry = {
            "type": "duplicate" if len(distinct) == 1 else "value_conflict",
            "key": list(key), "values": [item["exact_value"] for item in items],
            "sources": [item.get("source_location") for item in items],
        }
        if len(distinct) == 1:
            warnings.append(f"同口径重复值已保留: {key}")
        else:
            conflicts.append(entry)
    result = {
        "schema_version": "1.0", "company": company, "scenario": scenario,
        "records": normalized, "source_inventory": data.get("source_inventory", []),
        "conflicts": conflicts, "data_gaps": data.get("data_gaps", []),
        "normalization": {
            "status": "passed" if not errors else "failed",
            "input_count": len(records), "normalized_count": len(normalized),
            "errors": errors, "warnings": warnings,
        },
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": result["normalization"]["status"], "output": str(output),
                      "records": len(normalized), "errors": len(errors),
                      "conflicts": len(conflicts)}, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
