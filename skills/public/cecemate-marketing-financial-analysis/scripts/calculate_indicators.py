#!/usr/bin/env python3
"""Calculate traceable credit-analysis indicators from normalized records."""

import argparse
import json
import re
import sys
from decimal import Decimal, getcontext
from pathlib import Path

getcontext().prec = 32


def dec(value):
    return Decimal(str(value))


def out_num(value):
    return float(value)


def year_period(period):
    return re.fullmatch(r"\d{4}", str(period)) is not None


def build_contexts(records):
    contexts = {}
    for item in records:
        key = (item["period"], item["period_type"], item["scope"], item["currency"], item["unit"])
        contexts.setdefault(key, []).append(item)
    return contexts


def previous_period(period, period_type):
    text = str(period)
    cumulative = re.fullmatch(r"(\d{4})Q1-Q([1-4])", text)
    if cumulative:
        return f"{int(cumulative.group(1)) - 1}Q1-Q{cumulative.group(2)}"
    single_q = re.fullmatch(r"(\d{4})Q([1-4])", text)
    if single_q:
        return f"{int(single_q.group(1)) - 1}Q{single_q.group(2)}"
    if year_period(text):
        return str(int(text) - 1)
    iso_dt = re.fullmatch(r"(\d{4})-(\d{2}-\d{2})", text)
    if iso_dt:
        return f"{int(iso_dt.group(1)) - 1}-{iso_dt.group(2)}"
    return None


def instant_period_for(period):
    """Map a duration period label to its matching quarter-end / year-end instant period."""
    text = str(period)
    if year_period(text):
        return f"{text}-12-31"
    m_cum = re.fullmatch(r"(\d{4})Q1-Q([2-4])", text)
    if m_cum:
        end_md = {"2": "06-30", "3": "09-30", "4": "12-31"}[m_cum.group(2)]
        return f"{m_cum.group(1)}-{end_md}"
    m_q1 = re.fullmatch(r"(\d{4})Q1", text)
    if m_q1:
        return f"{m_q1.group(1)}-03-31"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    source = Path(args.input).expanduser().resolve()
    output = Path(args.output).expanduser().resolve()
    data = json.loads(source.read_text(encoding="utf-8"))
    result = {key: data.get(key, [] if key in {"conflicts", "data_gaps", "source_inventory"} else data.get(key))
              for key in ["schema_version", "company", "scenario", "source_inventory", "conflicts", "data_gaps"]}
    result["normalized_records"] = data.get("records", [])
    result["metrics"], result["not_calculable"], result["warnings"] = [], [], []
    normalization = data.get("normalization", {})
    if normalization.get("status") != "passed":
        result["warnings"].append("标准化未通过；仅输出不可计算状态，不生成指标")
        result["not_calculable"].append({"metric_id": "all", "reason": "normalization_failed", "missing_fields": []})
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return 1

    contexts = build_contexts(data.get("records", []))

    def select(period, period_type, scope, currency, unit, fields=None):
        key = (str(period), period_type, scope, currency, unit)
        items = contexts.get(key, [])
        if fields:
            items = [item for item in items if item["field"] in fields]
        return items

    def unique(period, period_type, field, scope="consolidated"):
        items = select(period, period_type, scope, "CNY", "万元", [field])
        if not items:
            return None
        original_items = [item for item in items if item.get("value_origin") == "original"]
        if original_items:
            items = original_items
        values = {item.get("exact_value") for item in items}
        if len(values) != 1:
            result["warnings"].append(f"{period} {scope} {field} 存在冲突，相关指标停止计算")
            return None
        return items[0]

    def calculate(metric_id, name, period, period_type, scope, required, formula, compute,
                  unit="ratio", notes=None):
        missing = [field for field in required if unique(period, period_type, field, scope) is None]
        if missing:
            result["not_calculable"].append({"metric_id": metric_id, "period": period,
                "scope": scope, "reason": "missing_or_conflicting_required_fields", "missing_fields": missing})
            return
        inputs = {field: unique(period, period_type, field, scope) for field in required}
        try:
            value = compute({field: dec(item["exact_value"]) for field, item in inputs.items()})
        except ZeroDivisionError:
            result["not_calculable"].append({"metric_id": metric_id, "period": period,
                "scope": scope, "reason": "zero_denominator", "missing_fields": []})
            return
        except ValueError as exc:
            result["not_calculable"].append({"metric_id": metric_id, "period": period,
                "scope": scope, "reason": str(exc), "missing_fields": []})
            return
        result["metrics"].append({
            "metric_id": metric_id, "name": name, "value": out_num(value),
            "exact_value": format(value.normalize(), "f"), "unit": unit,
            "period": str(period), "period_type": period_type, "scope": scope,
            "formula": formula, "value_origin": "derived",
            "inputs": {field: {"value": item["exact_value"], "unit": item["unit"],
                "source_type": item.get("source_type"), "source_location": item.get("source_location")}
                for field, item in inputs.items()},
            "source_locations": sorted({item.get("source_location") for item in inputs.values()}),
            "notes": notes or [],
        })

    contexts_to_process = []
    for (period, period_type, scope, currency, unit), items in contexts.items():
        if currency == "CNY" and unit == "万元":
            contexts_to_process.append((period, period_type, scope, items))

    for period, period_type, scope, items in contexts_to_process:
        field_names = {item["field"] for item in items}
        is_summary_only = len(field_names) <= 3 and all(
            item.get("document_id") == "mcp-finance-report" for item in items
        )
        if period_type == "instant":
            calculate("debt_to_assets", "资产负债率", period, period_type, scope,
                ["total_liabilities", "total_assets"], "总负债 / 总资产",
                lambda v: v["total_liabilities"] / v["total_assets"])
            if not is_summary_only or field_names & {"current_assets", "current_liabilities"}:
                calculate("current_ratio", "流动比率", period, period_type, scope,
                    ["current_assets", "current_liabilities"], "流动资产 / 流动负债",
                    lambda v: v["current_assets"] / v["current_liabilities"])
            if not is_summary_only or field_names & {"cash", "short_term_borrowings"}:
                calculate("cash_to_short_borrowings", "货币资金/短期借款", period, period_type, scope,
                    ["cash", "short_term_borrowings"], "货币资金 / 短期借款",
                    lambda v: v["cash"] / v["short_term_borrowings"],
                    notes=["不代表货币资金可自由支配，也不覆盖其他到期债务"])
            if select(period, period_type, scope, "CNY", "万元", ["cash", "restricted_cash"]):
                calculate("unrestricted_cash_to_short_borrowings", "非受限货币资金/短期借款", period,
                    period_type, scope, ["cash", "restricted_cash", "short_term_borrowings"],
                    "(货币资金 - 受限资金) / 短期借款",
                    lambda v: (v["cash"] - v["restricted_cash"]) / v["short_term_borrowings"],
                    notes=["受限金额须有原始明细，未提供时不得默认0"])

        if period_type == "duration":
            calculate("net_margin", "净利率", period, period_type, scope,
                ["net_profit", "revenue"], "净利润 / 营业收入",
                lambda v: v["net_profit"] / v["revenue"])
            if not is_summary_only:
                calculate("gross_margin", "毛利率", period, period_type, scope,
                    ["revenue", "operating_cost"], "(营业收入 - 营业成本) / 营业收入",
                    lambda v: (v["revenue"] - v["operating_cost"]) / v["revenue"])
                calculate("expense_ratio", "期间费用率", period, period_type, scope,
                    ["selling_expense", "admin_expense", "finance_expense", "revenue"],
                    "(销售费用 + 管理费用 + 财务费用) / 营业收入",
                    lambda v: (v["selling_expense"] + v["admin_expense"] + v["finance_expense"]) / v["revenue"])
                if year_period(period) or field_names & {"capitalized_rd", "total_rd_investment"}:
                    calculate("rd_capitalization_rate", "研发资本化率", period, period_type, scope,
                        ["capitalized_rd", "total_rd_investment"], "资本化研发金额 / 研发投入总额",
                        lambda v: v["capitalized_rd"] / v["total_rd_investment"],
                        notes=["仅为核查线索，不据此直接认定利润调节"])
                if year_period(period) or "non_recurring_net_gains" in field_names:
                    calculate("non_recurring_share_of_net_profit", "非经常性净收益/净利润", period,
                        period_type, scope, ["non_recurring_net_gains", "net_profit"],
                        "非经常性净收益 / 净利润", lambda v: v["non_recurring_net_gains"] / v["net_profit"],
                        notes=["仅使用已明确税后净额的数据，不等同扣非净利润"])
                if year_period(period) or "government_grants" in field_names:
                    calculate("government_grant_to_profit", "政府补助/净利润", period, period_type, scope,
                        ["government_grants", "net_profit"], "政府补助 / 净利润",
                        lambda v: v["government_grants"] / v["net_profit"],
                        notes=["补助总额不等于净利润贡献，不替代扣非口径"])
                if select(period, period_type, scope, "CNY", "万元", ["operating_profit"]):
                    op = dec(select(period, period_type, scope, "CNY", "万元", ["operating_profit"])[0]["exact_value"])
                    if op <= 0:
                        result["not_calculable"].append({"metric_id": "cash_conversion_operating_profit",
                            "period": period, "scope": scope, "reason": "operating_profit_not_positive", "missing_fields": []})
                    else:
                        calculate("cash_conversion_operating_profit", "经营现金流/营业利润", period,
                            period_type, scope, ["operating_cash_flow", "operating_profit"],
                            "经营活动现金流净额 / 营业利润",
                            lambda v: v["operating_cash_flow"] / v["operating_profit"],
                            notes=["需多期及科目变动解释，不设单期通用阈值"])
                calculate("cash_received_to_revenue", "销售收现/营业收入", period, period_type, scope,
                    ["cash_received_from_sales", "revenue"], "销售商品提供劳务收到的现金 / 营业收入",
                    lambda v: v["cash_received_from_sales"] / v["revenue"],
                    notes=["现金流可能含税而营业收入不含税，须结合结算及应收变化"])
                calculate("cash_paid_to_operating_cost", "购货付现/营业成本", period, period_type, scope,
                    ["cash_paid_for_goods", "operating_cost"], "购买商品接受劳务支付的现金 / 营业成本",
                    lambda v: v["cash_paid_for_goods"] / v["operating_cost"],
                    notes=["含税、存货及应付变动均可能影响，不作独立质量评级"])
                calculate("net_borrowing_cash_flow", "净借款现金流", period, period_type, scope,
                    ["borrowings_received", "debt_repaid"], "取得借款收到的现金 - 偿还债务支付的现金",
                    lambda v: v["borrowings_received"] - v["debt_repaid"], unit="万元",
                    notes=["仅代表现金流量净额，不代表金融机构持续支持或续贷能力"])

            previous = previous_period(period, period_type)
            if not previous or not (year_period(period) or re.fullmatch(r"\d{4}Q1(?:-Q[2-4])?", period)):
                continue
            curr_inst_p = instant_period_for(period)
            prev_inst_p = instant_period_for(previous)

            def unique_inst(p_dur, p_inst, field_name):
                return unique(p_inst, "instant", field_name, scope) or unique(p_dur, "instant", field_name, scope)

            for metric_id, name, field, formula in [
                ("revenue_growth", "营收增长率", "revenue", "本期营业收入 / 上年同期营业收入 - 1"),
                ("receivables_growth", "应收增长率", "accounts_receivable", "本期应收账款 / 上年同期应收账款 - 1"),
            ]:
                if field == "accounts_receivable":
                    current_item = unique_inst(period, curr_inst_p, field)
                    prior_item = unique_inst(previous, prev_inst_p, field)
                else:
                    current_item = unique(period, "duration", field, scope)
                    prior_item = unique(previous, "duration", field, scope)
                current = [current_item] if current_item else []
                prior = [prior_item] if prior_item else []
                if not current or not prior:
                    if not is_summary_only:
                        result["not_calculable"].append({"metric_id": metric_id, "period": period,
                            "scope": scope, "reason": "missing_comparable_period", "missing_fields": [field]})
                    continue
                try:
                    value = dec(current[0]["exact_value"]) / dec(prior[0]["exact_value"]) - 1
                except ZeroDivisionError:
                    result["not_calculable"].append({"metric_id": metric_id, "period": period,
                        "scope": scope, "reason": "zero_prior_value", "missing_fields": []})
                    continue
                result["metrics"].append({"metric_id": metric_id, "name": name, "value": out_num(value),
                    "exact_value": format(value.normalize(), "f"), "unit": "ratio", "period": period,
                    "period_type": "duration", "scope": scope, "formula": formula,
                    "value_origin": "derived", "inputs": {"current": current[0], "previous": prior[0]},
                    "source_locations": sorted({current[0]["source_location"], prior[0]["source_location"]}),
                    "notes": []})
            current_rev_item = unique(period, "duration", "revenue", scope)
            prior_rev_item = unique(previous, "duration", "revenue", scope)
            current_ar_item = unique_inst(period, curr_inst_p, "accounts_receivable")
            prior_ar_item = unique_inst(previous, prev_inst_p, "accounts_receivable")
            current_rev = [current_rev_item] if current_rev_item else []
            prior_rev = [prior_rev_item] if prior_rev_item else []
            current_ar = [current_ar_item] if current_ar_item else []
            prior_ar = [prior_ar_item] if prior_ar_item else []
            if all([current_rev, prior_rev, current_ar, prior_ar]):
                delta_rev = dec(current_rev[0]["exact_value"]) - dec(prior_rev[0]["exact_value"])
                delta_ar = dec(current_ar[0]["exact_value"]) - dec(prior_ar[0]["exact_value"])
                if delta_rev != 0:
                    value = delta_ar / delta_rev
                    inputs = {"current_revenue": current_rev[0], "previous_revenue": prior_rev[0],
                              "current_receivables": current_ar[0], "previous_receivables": prior_ar[0]}
                    result["metrics"].append({"metric_id": "receivable_increment_to_revenue_increment",
                        "name": "应收增量/收入增量", "value": out_num(value),
                        "exact_value": format(value.normalize(), "f"), "unit": "ratio", "period": period,
                        "period_type": "duration", "scope": scope,
                        "formula": "(本期应收 - 上年应收) / (本期营收 - 上年营收)",
                        "value_origin": "derived", "inputs": inputs,
                        "source_locations": sorted({v["source_location"] for v in inputs.values()}),
                        "notes": ["描述增长占用，不单独证明虚增收入或行业天花板"]})
                else:
                    result["not_calculable"].append({"metric_id": "receivable_increment_to_revenue_increment",
                        "period": period, "scope": scope, "reason": "zero_revenue_increment", "missing_fields": []})
                growth_rev = next((m for m in result["metrics"] if m["metric_id"] == "revenue_growth" and m["period"] == period and m["scope"] == scope), None)
                growth_ar = next((m for m in result["metrics"] if m["metric_id"] == "receivables_growth" and m["period"] == period and m["scope"] == scope), None)
                if growth_rev and growth_ar:
                    value = dec(growth_ar["exact_value"]) - dec(growth_rev["exact_value"])
                    result["metrics"].append({"metric_id": "revenue_receivables_growth_gap",
                        "name": "应收增速－营收增速", "value": out_num(value),
                        "exact_value": format(value.normalize(), "f"), "unit": "ratio", "period": period,
                        "period_type": "duration", "scope": scope, "formula": "应收增速 - 营收增速",
                        "value_origin": "derived", "inputs": {"revenue_growth": growth_rev,
                        "receivables_growth": growth_ar}, "source_locations": sorted(set(
                        growth_rev["source_locations"] + growth_ar["source_locations"])),
                        "notes": ["需核对余额与期间口径及季节性"]})
                if year_period(period):
                    for metric_id, name, balance_field, flow_field, formula in [
                        ("receivable_turnover_days", "应收周转天数", "accounts_receivable", "revenue",
                         "365 × (期初应收 + 期末应收) / 2 / 年度营业收入"),
                        ("inventory_turnover_days", "存货周转天数", "inventory", "operating_cost",
                         "365 × (期初存货 + 期末存货) / 2 / 年度营业成本"),
                    ]:
                        current_bal_item = unique_inst(period, curr_inst_p, balance_field)
                        prior_bal_item = unique_inst(previous, prev_inst_p, balance_field)
                        flow_item = unique(period, "duration", flow_field, scope)
                        current_bal = [current_bal_item] if current_bal_item else []
                        prior_bal = [prior_bal_item] if prior_bal_item else []
                        flow = [flow_item] if flow_item else []
                        if not current_bal or not prior_bal or not flow:
                            result["not_calculable"].append({"metric_id": metric_id, "period": period,
                                "scope": scope, "reason": "missing_average_balance_or_flow",
                                "missing_fields": [balance_field, flow_field]})
                            continue
                        try:
                            average = (dec(current_bal[0]["exact_value"]) + dec(prior_bal[0]["exact_value"])) / 2
                            value = Decimal(365) * average / dec(flow[0]["exact_value"])
                        except ZeroDivisionError:
                            result["not_calculable"].append({"metric_id": metric_id, "period": period,
                                "scope": scope, "reason": "zero_denominator", "missing_fields": []})
                            continue
                        inputs = {"current_balance": current_bal[0], "previous_balance": prior_bal[0],
                                  "flow": flow[0]}
                        result["metrics"].append({"metric_id": metric_id, "name": name, "value": out_num(value),
                            "exact_value": format(value.normalize(), "f"), "unit": "天", "period": period,
                            "period_type": "duration", "scope": scope, "formula": formula,
                            "value_origin": "derived", "inputs": inputs,
                            "source_locations": sorted({v["source_location"] for v in inputs.values()}),
                            "notes": ["仅年度同口径计算，须与实际结算及业务周期交叉验证"]})
                current_eq_item = unique_inst(period, curr_inst_p, "total_equity")
                prior_eq_item = unique_inst(previous, prev_inst_p, "total_equity")
                current_eq = [current_eq_item] if current_eq_item else []
                prior_eq = [prior_eq_item] if prior_eq_item else []
                if year_period(period) and current_eq and prior_eq and current_rev:
                    profit_item = unique(period, "duration", "net_profit", scope)
                    profit = [profit_item] if profit_item else []
                    if profit:
                        value = dec(current_eq[0]["exact_value"]) - dec(prior_eq[0]["exact_value"]) - dec(profit[0]["exact_value"])
                        inputs = {"current_equity": current_eq[0], "previous_equity": prior_eq[0], "net_profit": profit[0]}
                        result["metrics"].append({"metric_id": "equity_rollforward_difference",
                            "name": "权益变动简化校验差额", "value": out_num(value),
                            "exact_value": format(value.normalize(), "f"), "unit": "万元", "period": period,
                            "period_type": "duration", "scope": scope,
                            "formula": "期末权益 - 期初权益 - 本期净利润", "value_origin": "derived",
                            "inputs": inputs, "source_locations": sorted({v["source_location"] for v in inputs.values()}),
                            "notes": ["差额可能来自注资、分红、其他综合收益等，不作异常定论"]})

    result["metrics"].sort(key=lambda item: (item["period"], item["metric_id"], item["scope"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"status": "passed", "output": str(output), "metrics": len(result["metrics"]),
                      "not_calculable": len(result["not_calculable"]),
                      "conflicts": len(result["conflicts"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
