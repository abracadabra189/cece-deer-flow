#!/usr/bin/env python3
"""Build a signed, reconciled profit flow from canonical source values.

Amounts must use one consistent unit. Missing optional lines remain in the
explicit reconciliation residual; they are never asserted to be zero.
"""
from decimal import Decimal as D


def profit_graph(value, sum_fields, period):
    """Return a directed SVG-ready graph, or None when core lines are absent.

    value(period, field) returns Decimal/None. sum_fields(period, fields) returns
    a Decimal total of the available fields. Impairment inputs follow the source
    convention used by calculate_indicators: loss positive, reversal negative.
    """
    required = [
        "revenue", "operating_cost", "taxes_surcharges", "selling_expense",
        "admin_expense", "rd_expense", "finance_expense",
        "other_income_government_grant_mainly", "investment_income",
        "fair_value_change", "operating_profit", "profit_before_tax",
        "net_profit", "income_tax",
    ]
    if any(value(period, field) is None for field in required):
        return None

    gross = value(period, "revenue") - value(period, "operating_cost")
    expenses = sum_fields(period, ["taxes_surcharges", "selling_expense", "admin_expense", "rd_expense", "finance_expense"])
    impairment = sum_fields(period, ["credit_impairment_loss", "asset_impairment_loss"])
    gains = sum_fields(period, ["other_income_government_grant_mainly", "investment_income", "fair_value_change", "asset_disposal_income", "financial_asset_derecognition_income"])
    operating_profit = value(period, "operating_profit")
    residual = operating_profit - (gross - expenses - impairment + gains)
    non_operating = sum_fields(period, ["non_operating_income"]) - sum_fields(period, ["non_operating_expense"])
    profit_before_tax = value(period, "profit_before_tax")
    net_profit = value(period, "net_profit")
    income_tax = value(period, "income_tax")
    # Rounded source values may leave small residuals. Keep them visible.
    if abs(profit_before_tax - operating_profit - non_operating) > D("0.011"):
        return None
    tax_residual = profit_before_tax - net_profit - income_tax

    labels = [
        ("营业收入", value(period, "revenue"), "原表值"),
        ("营业成本", value(period, "operating_cost"), "原表值"),
        ("毛利", gross, "营业收入－营业成本"),
        ("税金及期间费用", expenses, "税金、销售、管理、研发及财务费用按原值合计；负值为净收益影响"),
        ("减值损失／转回净额", impairment, "损失为正、转回为负；未单列的减值不补零，留在勾稽差额"),
        ("其他经营净收益", gains, "其他收益、投资收益、公允价值变动及已披露处置等收益合计"),
        ("其他营业损益／勾稽差额", residual, "已列项目与披露营业利润的差额，不推断业务性质"),
        ("营业利润", operating_profit, "原表值"),
        ("营业外净收支", non_operating, "原表营业外收入－营业外支出；负值为净支出"),
        ("利润总额", profit_before_tax, "原表值"),
        ("所得税费用", income_tax, "原表值；负值表示所得税收益影响"),
        ("税后勾稽差额", tax_residual, "利润总额－净利润－所得税费用；保留原表尾差"),
        ("净利润", net_profit, "原表值；负值表示亏损"),
    ]
    nodes = {}
    for name, amount, note in labels:
        if amount == 0:
            continue
        nodes[name] = {"name": name, "value": float(abs(amount)), "raw_value": float(amount), "note": f"{note}；原值{float(amount):.4f}亿元"}

    links = []

    def edge(left, right, amount):
        if amount == 0:
            return
        source, target = (left, right) if amount > 0 else (right, left)
        links.append({"source": source, "target": target, "value": float(abs(amount)), "raw_value": float(amount), "note": f"{left}至{right}的原值{float(amount):.4f}亿元；负值用反向流表示"})

    edge("营业收入", "营业成本", value(period, "operating_cost"))
    edge("营业收入", "毛利", gross)
    edge("毛利", "税金及期间费用", expenses)
    edge("毛利", "减值损失／转回净额", impairment)
    edge("毛利", "其他经营净收益", gains)
    edge("毛利", "其他营业损益／勾稽差额", residual)
    edge("毛利", "营业利润", operating_profit)
    edge("营业利润", "营业外净收支", non_operating)
    edge("营业利润", "利润总额", profit_before_tax)
    edge("利润总额", "所得税费用", income_tax)
    edge("利润总额", "税后勾稽差额", tax_residual)
    edge("利润总额", "净利润", net_profit)
    return {"nodes": list(nodes.values()), "links": links}
