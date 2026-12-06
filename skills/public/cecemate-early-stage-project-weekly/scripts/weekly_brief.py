"""Deterministic inputs for the standard weekly report. No model or network calls."""

from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from statistics import median

from prepare_data import aggregates, industry_candidates, select_industry_node


def project_candidates(events, rankings, raw_events, threshold, limit):
    if not 1 <= limit <= 10:
        raise ValueError("重点项目数量须在 1–10 之间，默认 5 家")
    ranked = sorted(events, key=lambda r: (
        r["amount_wan"] is None, -Decimal(r["amount_wan"] or 0), r["company_name"], r["input_index"]
    ))
    candidates = {}

    def add(row, reason):
        name = row["company_name"]
        if len(candidates) < limit and name not in candidates:
            candidates[name] = {"company_name": name, "input_index": row["input_index"], "reason": reason}

    for row in ranked:
        money = Decimal(row["amount_wan"] or 0)
        if row["round_key"] == "天使" and money >= 5 * threshold:
            add(row, "天使轮披露金额达到分界的五倍")
        elif row["round_key"] == "A" and money >= 200000:
            add(row, "A 轮披露金额达到 20 亿元")
    for row in ranked:
        raw = raw_events[row["input_index"]]
        # Both units occur in the financing feed. Bare numbers have no reliable unit.
        capital = raw.get("registered_capital")
        if not isinstance(capital, str) or not capital.strip().endswith(("万元", "亿元")):
            continue
        capital = capital.strip()
        try:
            value = Decimal(capital[:-2].replace(",", ""))
            if capital.endswith("亿元"):
                value *= 10000
            founded = date.fromisoformat(raw.get("established_date") or "")
            financed = date.fromisoformat(row["event_date"])
            years = financed.year - founded.year
            within_year = years == 0 or (years == 1 and (financed.month, financed.day) <= (founded.month, founded.day))
            if founded <= financed and within_year and value.is_finite() and value >= 5000:
                add(row, "融资时成立不超过一年且注册资本达到 5000 万元")
        except (ValueError, InvalidOperation):
            continue
    top = {r["input_index"] for r in rankings["top_projects"]}
    for row in rankings["featured_projects"] + ranked:
        add(row, "本期披露金额前三" if row["input_index"] in top else "按本期金额、轮次与产业覆盖选取的观察样本")
    return list(candidates.values())


def node_review(events, raw_events, projects):
    names = {p["company_name"] for p in projects}
    assigned, unresolved = [], []
    frequency = Counter()
    possible_money = Counter()
    for event in events:
        raw = raw_events[event["input_index"]]
        node = select_industry_node(raw)
        money = Decimal(event["amount_wan"] or 0)
        if node:
            assigned.append({**event, "industry_node": node, "amount_wan": money if money else None})
            frequency[node] += 1
            possible_money[node] += money
        else:
            labels = industry_candidates(raw)
            if labels:
                frequency.update(labels)
                for label in labels:
                    possible_money[label] += money
                unresolved.append((event, labels, money))
    ranking = aggregates(assigned, "industry_node", ranked=True)
    cutoff = ranking[9]["amount_wan"] if len(ranking) >= 10 else 0
    candidates = []
    for event, labels, money in unresolved:
        selected = event["company_name"] in names
        affects_rank = money > 0 and any(possible_money[label] >= cutoff for label in labels)
        affects_signal = any(frequency[label] >= 3 for label in labels)
        if selected or affects_rank or affects_signal:
            idx = event["input_index"]
            candidates.append(((not selected, not affects_rank, -money, idx), {
                "input_index": idx, "company_name": event["company_name"], "candidates": labels,
                "profile": (raw_events[idx].get("company_profile") or "")[:180],
            }))
    candidates.sort(key=lambda item: item[0])
    return [item for _, item in candidates[:len(projects) + 10]]


def metric_facts(events, summary):
    amounts = sorted((Decimal(r["amount_wan"]) for r in events if r["amount_wan"] is not None), reverse=True)
    weekdays = "一二三四五六日"
    def day(key):
        value = summary[key]
        return f"{value}（周{weekdays[date.fromisoformat(value).weekday()]}）"
    pending = [r for r in events if not r["industry_node"]]
    pending_money = sum((Decimal(r["amount_wan"] or 0) for r in pending), Decimal(0))
    facts = {"period": f'{day("start_date")}至{day("end_date")}',
             "coverage": f"共 {len(events)} 起，金额已披露 {len(amounts)} 起，未披露 {len(events)-len(amounts)} 起",
             "nodes": f"已归属节点 {len(events)-len(pending)} 起，待核 {len(pending)} 起，待核部分披露合计 {pending_money:f} 万元"}
    for key, excluded in (("disclosed", 0), ("after_top1", 1), ("after_top3", 3)):
        values = amounts[excluded:]
        label = "本期" if excluded == 0 else f"剔除披露金额前 {min(excluded, len(amounts))} 笔后，剩余"
        if not values:
            facts[key] = f"{label}无已披露金额样本，均值与中位数无可用数据"
            continue
        total = sum(values, Decimal(0))
        def yi(number):
            return format(number / 10000, ".5f").rstrip("0").rstrip(".")
        facts[key] = (f"{label}{len(values)} 起披露，合计 {yi(total)} 亿元，"
                      f"单笔均值 {yi(total / len(values))} 亿元，中位数 {yi(median(values))} 亿元")
    return facts


RELATIONS = ("股东线", "实控人穿透", "员工持股平台", "投资方线", "任职线", "关联企业")


def editorial_skeleton(projects):
    return {
        "projects": [{
            "company_name": p["company_name"], "financing": "", "team": "",
            "relations": dict.fromkeys(RELATIONS, ""), "facts": "", "observation": "",
            "peers": [], "peer_gap": "",
        } for p in projects],
        "node_choices": {}, "signals": [], "insights": [],
        "checks": ["统计期间为 {{metric:period}}。{{metric:coverage}}。"],
    }
