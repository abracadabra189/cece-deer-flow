"""Deterministic cleaning, statistics, 6-row relation extraction, and <=16KB editorial input."""

from __future__ import annotations

from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation, localcontext
import json
import re
from statistics import median
from typing import Any

DEFAULT_ROUNDS = ("天使", "Pre-A", "A", "A+")
DEFAULT_QUERY_ROUNDS = ["天使轮", "Pre-A轮", "A轮", "A+轮"]
RELATIONS = ("股东线", "实控人穿透", "员工持股平台", "投资方线", "任职线", "关联企业")
EDITORIAL_INPUT_MAX_BYTES = 16 * 1024

PLACEHOLDERS = {
    "",
    "不公开的投资者",
    "未公开投资者",
    "未披露投资者",
    "未公开",
    "未披露",
    "不公开",
    "未知",
    "暂无",
    "无",
    "-",
    "--",
    "n/a",
    "null",
    "none",
}

CHAINS = {
    "半导体": "芯片 半导体 集成电路 光芯片 光电子器件 电子专用材料 MEMS",
    "人工智能": "人工智能 大模型 AIGC 算力 agent 智能体 智能交互 机器学习 算法 多模态 NLP ai",
    "生物医药": "生物技术 制药 医药 基因 细胞 疫苗 蛋白 抗体 免疫 原料药 保健食品",
    "医疗器械": "医疗仪器 医疗器械 诊断设备 治疗及护理设备 医疗级脑机接口",
    "数字经济": "数据服务 物联网平台 工业互联网 网络安全 数字运营",
    "商业航天": "卫星 遥感 火箭 商业航天研制平台 低空飞行器",
    "前沿科技": "量子计算 量子芯片 量子编程 vr ar 元宇宙 可控核聚变",
    "企业软件": "软件 saas 系统集成 行业解决方案 信息服务",
    "新能源": "光伏 风电 储能 氢能 充电桩 动力电池",
    "新材料": "高温合金 特种树脂 电子材料 正极材料 超导 复合材料",
    "机器人": "机器人本体 具身智能 智能机器人 无人车 自动驾驶",
    "智能装备": "无人机 工业自动化装备 机床 精密机械",
    "智能硬件": "消费级智能硬件 摄像头 传感器模组 智能终端",
    "先进制造": "精密零部件 轴承 仪器仪表 增材制造",
}

REQUIRED_CHINESE_FIELDS = (
    "融资方",
    "投资方",
    "融资轮次",
    "融资金额（万元）",
    "融资日期",
    "新华产业",
)


# ---------------- Basic value helpers ----------------

def canonical_round(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("finance_round must be a nonempty string")
    key = re.sub(r"\s+", "", value).removesuffix("轮").replace("天使融资", "天使")
    return {"pre-a": "Pre-A", "a": "A", "a+": "A+"}.get(key.lower(), key)


def classify(node: str) -> str:
    if not node:
        return "其他"
    if "量子" in node and any(k in node for k in ("量子计算", "量子芯片", "量子编程")):
        return "前沿科技"
    for chain, words in CHAINS.items():
        for word in words.split():
            if word in {"ai", "vr", "ar", "saas"}:
                if re.search(r"(?<![a-z0-9_])" + word + r"(?![a-z0-9_])", node, re.I):
                    return chain
            elif word.casefold() in node.casefold():
                return chain
    return "其他"


def parse_amount_wan(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("boolean financing amount")
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", stripped):
            return None
        number = Decimal(stripped)
    elif isinstance(value, (int, Decimal)):
        number = Decimal(value)
    elif isinstance(value, float):
        number = Decimal(str(value))
    else:
        raise ValueError("unknown financing amount type")
    if not number.is_finite() or number < 0:
        raise ValueError("invalid financing amount")
    return number if number else None


def decimal_text(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def display_amount(value: Decimal | str | None) -> str:
    if value is None or value == "":
        return "未披露"
    num = value if isinstance(value, Decimal) else Decimal(str(value))
    if not num:
        return "未披露"
    if num >= 10000:
        return f"{num / Decimal(10000):.2f} 亿元"
    return f"{decimal_text(num)} 万元"


TAG_CODE_SUFFIX_RE = re.compile(
    r"\s*[（(](?:xh\d*_|XHICC|shsjj\d*_|gb\d*_|csf\d*_|nsei\d*_|de\d*_)[^）)]*[）)]\s*",
    re.I,
)


def clean_industry_label(label: str) -> str:
    return TAG_CODE_SUFFIX_RE.sub("", label).strip()


def industry_labels(raw: dict[str, Any]) -> list[str]:
    values = raw.get("raw_industry_labels")
    if values is None:
        values = raw.get("industry_node")
    if isinstance(values, str):
        items = [clean_industry_label(part) for part in values.split("/") if clean_industry_label(part)]
    elif isinstance(values, list):
        items = [clean_industry_label(v) for v in values if isinstance(v, str) and clean_industry_label(v)]
    else:
        items = []
    return list(dict.fromkeys(items))


def select_industry_node(raw: dict[str, Any]) -> str | None:
    primary = raw.get("primary_industry_node")
    if isinstance(primary, str) and clean_industry_label(primary):
        return clean_industry_label(primary)
    labels = industry_labels(raw)
    if not labels:
        return None
    if len(labels) == 1:
        return labels[0]
    for label in labels:
        if classify(label) != "其他":
            return label
    return labels[0]


def is_tech_event(row: dict[str, Any], raw: dict[str, Any]) -> bool:
    if row["industry_chain"] != "其他":
        return True
    return any(classify(label) != "其他" for label in industry_labels(raw))


# ---------------- Raw page validation & normalization ----------------

def validate_raw_financing_page(rows: list[dict[str, Any]]) -> None:
    """Detect upstream Chinese field drift before processing."""
    if not rows:
        return
    if not any("新华产业" in row for row in rows):
        raise ValueError("融资页缺失全部「新华产业」字段，疑似上游字段漂移")
    for idx, row in enumerate(rows):
        for field in REQUIRED_CHINESE_FIELDS:
            if field == "新华产业":
                continue
            if field not in row:
                raise ValueError(f"融资第 {idx + 1} 条缺少核心字段「{field}」，疑似上游字段漂移")


def map_raw_financing_row(row: dict[str, Any]) -> dict[str, Any]:
    names = row.get("融资方")
    if not isinstance(names, list) or len(names) != 1 or not isinstance(names[0], str) or not names[0].strip():
        raise ValueError("融资方须为包含唯一工商全称的列表")
    investors = row.get("投资方")
    if investors is not None and (not isinstance(investors, list) or any(not isinstance(v, str) for v in investors)):
        raise ValueError("投资方须为字符串列表或 null")
    raw_ind = row.get("新华产业")
    ind_str = " / ".join(raw_ind) if isinstance(raw_ind, list) and all(isinstance(v, str) for v in raw_ind) else raw_ind
    if ind_str is not None and not isinstance(ind_str, str):
        raise ValueError("新华产业须为字符串、列表或 null")
    date.fromisoformat(row["融资日期"])
    if not isinstance(row["融资轮次"], str) or not row["融资轮次"].strip():
        raise ValueError("融资轮次无效")
    municipality = row.get("所属市") in {"北京市", "上海市", "天津市", "重庆市"}
    return {
        "company_name": names[0].strip(),
        "investors": investors,
        "finance_round": row["融资轮次"].strip(),
        "amount_wan": str(amt) if (amt := parse_amount_wan(row["融资金额（万元）"])) is not None else None,
        "event_date": row["融资日期"],
        "industry_node": ind_str,
        "city": (row.get("所属区") or row.get("所属市")) if municipality else row.get("所属市"),
        "province": row.get("所属省"),
        "prefecture": row.get("所属市"),
        "district": row.get("所属区"),
        "event_id": row.get("事件ID") or row.get("事件编号") or row.get("event_id"),
        "company_profile": row.get("企业简介"),
        "registered_capital": row.get("注册资本"),
        "established_date": row.get("成立日期"),
        "reported_controller": row.get("实控人"),
        "raw_industry_labels": raw_ind,
        "primary_industry_node": row.get("主产业节点"),
        "equity_transfer_pct": row.get("出让股权比例") or row.get("出让比例"),
        "evidence_level": "db",
    }


def aggregates(events: list[dict[str, Any]], field: str, *, ranked: bool = False) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}
    for ev in events:
        name = ev[field] or "未公开"
        group = groups.setdefault(
            name,
            {"name": name, "event_count": 0, "disclosed_count": 0, "amount_wan": Decimal(0)},
        )
        group["event_count"] += 1
        money = Decimal(str(ev["amount_wan"])) if ev.get("amount_wan") is not None else None
        if money is not None:
            group["disclosed_count"] += 1
            group["amount_wan"] += money
    values = list(groups.values())
    if ranked:
        values = [g for g in values if g["disclosed_count"]]
    values.sort(key=lambda g: (-g["amount_wan"], g["name"]))
    for group in values:
        group["amount_wan"] = str(group["amount_wan"]) if group["disclosed_count"] else None
        group["amount_display"] = display_amount(group["amount_wan"])
    return values


def amount_alerts(events: list[dict[str, Any]], angel_threshold: Decimal) -> list[str]:
    alerts = []
    for row in events:
        if row.get("amount_wan") is None:
            continue
        money = Decimal(str(row["amount_wan"]))
        if row.get("angel_size") and money >= 5 * angel_threshold:
            reason = f"达到天使轮分界的 5 倍（{display_amount(5 * angel_threshold)}）"
        elif row.get("round_key") == "A" and money >= 200000:
            reason = "达到 A 轮 20 亿元门槛"
        else:
            continue
        alerts.append(f"{row['company_name']}本轮{row['amount_display']}，{reason}。")
    return alerts


def process_financing(raw_rows: list[dict[str, Any]], scope: dict[str, Any]) -> dict[str, Any]:
    """Map, clean, deduplicate, filter, and compute all weekly summary statistics once."""
    start = date.fromisoformat(scope["start_date"])
    end = date.fromisoformat(scope["end_date"])
    rounds = tuple(dict.fromkeys(canonical_round(r) for r in scope.get("rounds") or DEFAULT_ROUNDS))
    angel_threshold = Decimal(str(scope.get("angel_threshold_wan", 10000)))
    tech_only = bool(scope.get("tech_only", False))

    raw_events = [map_raw_financing_row(row) if "融资方" in row else dict(row) for row in raw_rows]
    events: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    seen_company_date: set[tuple[str, str]] = set()
    placeholder_removed = 0

    with localcontext() as ctx:
        ctx.prec = 100
        for idx, raw in enumerate(raw_events):
            company = str(raw["company_name"]).strip()
            ev_date = raw["event_date"]
            rkey = canonical_round(raw["finance_round"])
            amt = parse_amount_wan(raw.get("amount_wan"))
            raw_investors = raw.get("investors") or []
            clean_investors: list[str] = []
            removed = 0
            for inv in raw_investors:
                cleaned = inv.strip()
                if cleaned.lower() in PLACEHOLDERS:
                    removed += 1
                elif cleaned not in clean_investors:
                    clean_investors.append(cleaned)
            node = select_industry_node(raw)
            chain = raw.get("industry_chain") or classify(node or "")
            below_min = amt is not None and amt < Decimal(5)
            angel_size = (
                ("undisclosed" if amt is None else "large" if amt >= angel_threshold else "small")
                if rkey == "天使"
                else None
            )
            row = {
                "input_index": idx,
                "company_name": company,
                "event_date": ev_date,
                "finance_round": raw["finance_round"],
                "round_key": rkey,
                "amount_wan": str(amt) if amt is not None else None,
                "amount_display": display_amount(amt),
                "investors": clean_investors,
                "industry_node": node,
                "industry_chain": chain,
                "city": raw.get("city") or "未公开",
                "reported_controller": raw.get("reported_controller"),
                "angel_size": angel_size,
                "equity_transfer_pct": raw.get("equity_transfer_pct"),
            }
            reason = None
            if not start <= date.fromisoformat(ev_date) <= end:
                reason = "outside_period"
            elif rkey not in rounds:
                reason = "round_not_selected"
            elif tech_only and not is_tech_event(row, raw):
                reason = "non_tech_excluded"
            else:
                eid = str(raw.get("event_id") or "").strip()
                cd_key = (company, ev_date)
                if (eid and eid in seen_ids) or cd_key in seen_company_date:
                    reason = "duplicate"
                else:
                    if eid:
                        seen_ids.add(eid)
                    seen_company_date.add(cd_key)
                    if below_min:
                        reason = "amount_below_minimum"
            if reason:
                excluded.append({"input_index": idx, "company_name": company, "reason": reason})
            else:
                events.append(row)
                placeholder_removed += removed

        disclosed = [r for r in events if r["amount_wan"] is not None]
        eligible = sorted(
            disclosed,
            key=lambda r: (-Decimal(r["amount_wan"]), r["company_name"], r["input_index"]),
        )
        total_wan = sum((Decimal(r["amount_wan"]) for r in disclosed), Decimal(0)) if disclosed else None
        top3 = eligible[:3]
        top3_wan = sum((Decimal(r["amount_wan"]) for r in top3), Decimal(0)) if top3 else Decimal(0)
        top3_share = (
            float((top3_wan * 100 / total_wan).quantize(Decimal("0.1")))
            if total_wan and top3
            else None
        )

        nodes_ranked = aggregates([r for r in events if r["industry_node"]], "industry_node", ranked=True)
        chains_agg = aggregates(events, "industry_chain")
        signals = [
            {**g, "kind": "industry_node"}
            for g in aggregates([r for r in events if r["industry_node"]], "industry_node")
            if g["event_count"] >= 3
        ][:3]

        exclusion_counts = dict(Counter(r["reason"] for r in excluded))
        notes = []
        if events and not disclosed:
            notes.append("全部融资金额未披露；金额合计与金额排行无可用披露数据。")
        if events and sum(r["industry_chain"] == "其他" for r in events) / len(events) > 0.3:
            notes.append("其他产业链占比高于 30%，原始标签覆盖存在局限。")
        if exclusion_counts.get("amount_below_minimum"):
            notes.append("低于 5 万元的披露金额待核，不计入主表和主口径统计。")
        if exclusion_counts.get("non_tech_excluded"):
            notes.append(f"已按 14 类科技产业链口径剔除非科技或未归类项目 {exclusion_counts['non_tech_excluded']} 条。")
        if set(rounds) != set(DEFAULT_ROUNDS):
            notes.append("本期轮次按显式指定范围统计。")

        round_counts = dict(Counter(r["round_key"] for r in events))
        angel_counts = dict(Counter(r["angel_size"] for r in events if r["angel_size"]))
        summary = {
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "iso_week": f"{end.isocalendar().year}-W{end.isocalendar().week:02d}",
            "selected_rounds": list(rounds),
            "tech_only": tech_only,
            "angel_threshold_wan": str(angel_threshold),
            "event_count": len(events),
            "company_count": len({r["company_name"] for r in events}),
            "disclosed_count": len(disclosed),
            "undisclosed_count": len(events) - len(disclosed),
            "disclosed_amount_wan": str(total_wan) if total_wan is not None else None,
            "disclosed_amount_display": display_amount(total_wan),
            "industry_chain_count": len({r["industry_chain"] for r in events}),
            "industry_node_count": len({r["industry_node"] for r in events if r["industry_node"]}),
            "round_counts": round_counts,
            "angel_counts": angel_counts,
            "exclusion_counts": exclusion_counts,
            "placeholder_investors_removed": placeholder_removed,
            "sector_signals": signals,
            "amount_alerts": amount_alerts(events, angel_threshold),
            "insight_metrics": {"top_three_disclosed_share_pct": top3_share},
            "data_notes": notes,
        }
        rankings = {
            "top_projects": top3,
            "industry_nodes": nodes_ranked,
            "industry_chains": chains_agg,
        }
    return {
        "scope": scope,
        "raw_events": raw_events,
        "events": events,
        "excluded": excluded,
        "summary": summary,
        "rankings": rankings,
    }


def rank_candidate_pool(
    events: list[dict[str, Any]],
    rankings: dict[str, Any],
    raw_events: list[dict[str, Any]],
    threshold: Decimal,
) -> list[dict[str, Any]]:
    """Return full ordered candidate pool so worker can substitute on graphy/basic failure."""
    ranked = sorted(
        events,
        key=lambda r: (
            r["amount_wan"] is None,
            -Decimal(r["amount_wan"] or 0),
            r["company_name"],
            r["input_index"],
        ),
    )
    pool: dict[str, dict[str, Any]] = {}

    def add(row: dict[str, Any], reason: str) -> None:
        name = row["company_name"]
        if name not in pool:
            pool[name] = {"company_name": name, "input_index": row["input_index"], "reason": reason}

    for row in ranked:
        money = Decimal(row["amount_wan"] or 0)
        if row["round_key"] == "天使" and money >= 5 * threshold:
            add(row, "天使轮披露金额达到分界的五倍")
        elif row["round_key"] == "A" and money >= 200000:
            add(row, "A 轮披露金额达到 20 亿元")

    for row in ranked:
        raw = raw_events[row["input_index"]]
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

    top_idx = {r["input_index"] for r in rankings["top_projects"]}
    for row in rankings["top_projects"]:
        add(row, "本期披露金额前三")
    for row in ranked:
        if row.get("angel_size") == "large":
            add(row, "本期大天使轮样本")
    seen_chains = {events_row["industry_chain"] for events_row in ranked if events_row["company_name"] in pool}
    for row in ranked:
        if row["industry_chain"] != "其他" and row["industry_chain"] not in seen_chains:
            add(row, "按产业覆盖与披露金额选取的观察样本")
            seen_chains.add(row["industry_chain"])
    for row in ranked:
        add(row, "本期披露金额前三" if row["input_index"] in top_idx else "按本期金额、轮次与产业覆盖选取的观察样本")
    return list(pool.values())


# ---------------- Deterministic 6-row relation & fact extraction ----------------

def _pct_float(val: Any) -> float:
    if val is None:
        return -1.0
    m = re.search(r"(\d+(?:\.\d+)?)", str(val))
    return float(m.group(1)) if m else -1.0


def _pct_text(val: Any) -> str:
    if val is None or val == "":
        return "未公开"
    s = str(val).strip()
    return s if "%" in s else f"{s}%"


def _extract_list(obj: Any, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if isinstance(obj, list):
        return [x for x in obj if isinstance(x, dict)]
    if isinstance(obj, dict):
        for k in keys:
            v = obj.get(k)
            if isinstance(v, list):
                return [x for x in v if isinstance(x, dict)]
    return []


def _graphy_relation_nodes(graphy: Any, rel_name: str) -> list[dict[str, Any]]:
    if not isinstance(graphy, dict):
        return []
    out = []
    for rel in graphy.get("关系列表") or []:
        if isinstance(rel, dict) and rel.get("关系名称") == rel_name:
            for node in rel.get("关联对象") or []:
                if isinstance(node, dict):
                    out.append(node)
    return out


def extract_company_facts(
    event: dict[str, Any],
    raw: dict[str, Any],
    bundle: dict[str, Any] | None,
    reason: str,
) -> dict[str, Any]:
    """Deterministically build all objective project card facts + 6-row relation table."""
    company = event["company_name"]
    bundle = bundle or {}
    basic = bundle.get("basic") if isinstance(bundle.get("basic"), dict) else {}
    graphy = bundle.get("graphy") if isinstance(bundle.get("graphy"), dict) else {}
    ctrl_detail = bundle.get("controller_detail") if isinstance(bundle.get("controller_detail"), dict) else {}
    degraded = bundle.get("degraded_reason")

    established = basic.get("成立日期") or raw.get("established_date") or ""
    reg_capital = basic.get("注册资本") or raw.get("registered_capital") or ""
    profile = basic.get("企业简介") or raw.get("company_profile") or ""

    # 1. 股东线 (Top 3 by ratio descending)
    sh_rows = _extract_list(bundle.get("shareholders"), ("列表", "股东", "股东列表", "shareholders"))
    if not sh_rows:
        sh_rows = _graphy_relation_nodes(graphy, "股东")
    parsed_sh: list[tuple[float, str, str]] = []
    for row in sh_rows:
        sname = str(row.get("股东名称") or row.get("名称") or row.get("姓名") or "").strip()
        if not sname:
            continue
        ratio = row.get("持股比例") or row.get("比例") or row.get("认缴出资比例")
        parsed_sh.append((_pct_float(ratio), sname, _pct_text(ratio)))
    parsed_sh.sort(key=lambda x: (-x[0], x[1]))
    top3_sh = parsed_sh[:3]
    shareholder_line = (
        "、".join(f"{name}（{ratio}）" for _, name, ratio in top3_sh)
        if top3_sh
        else "未公开"
    )

    # 2. 实控人穿透 (controller_source = graphy ONLY)
    ctrl_nodes = _graphy_relation_nodes(graphy, "实际控制人")
    person_rels = bundle.get("person_relations") or {}
    person_partners = bundle.get("person_partners") or {}
    corp_chains = bundle.get("corporate_chains") or []
    controller_name = None
    controller_source = "graphy" if ctrl_nodes else ("failed" if degraded else "none")
    if degraded and "图谱" in degraded:
        penetration_line = "图谱取数失败，实控人待核"
    elif not ctrl_nodes:
        penetration_line = "股权结构未公开"
    else:
        primary_node = ctrl_nodes[0]
        controller_name = str(primary_node.get("名称") or "").strip()
        pno = str(primary_node.get("编号") or primary_node.get("id") or "").strip()
        # Look up direct holding, control ratio, and path from person_relations / person_partners / ctrl_detail
        direct_pct = None
        control_pct = None
        path_text = None

        # Check controller_detail entries matching controller_name
        for entry in _extract_list(ctrl_detail, ("实际控制人", "列表")):
            ename = str(entry.get("姓名") or entry.get("名称") or entry.get("控制人名称") or "").strip()
            if ename == controller_name or not controller_name:
                direct_pct = direct_pct or entry.get("直接持股比例") or entry.get("直接持股")
                control_pct = control_pct or entry.get("控制比例") or entry.get("最终受益股份") or entry.get("持股比例")
                path_text = path_text or entry.get("持股路径") or entry.get("控制路径")

        # Check person_relations (HOLDER / CONTROLLER)
        pr_entry = person_rels.get(pno, {}).get("data") if pno else None
        for row in _extract_list(pr_entry, ("列表", "企业列表", "持股企业", "实控企业")):
            rcomp = str(row.get("企业名称") or row.get("公司名称") or "").strip()
            if rcomp == company:
                direct_pct = direct_pct or row.get("直接持股比例") or row.get("持股比例")
                control_pct = control_pct or row.get("控制比例") or row.get("最终控制比例")
                path_text = path_text or row.get("持股路径") or row.get("路径")

        # Check person_partners (控制比例)
        pp_entry = person_partners.get(pno, {}).get("data") if pno else None
        for row in _extract_list(pp_entry, ("列表", "合伙企业", "关联企业")):
            rcomp = str(row.get("企业名称") or row.get("公司名称") or "").strip()
            if rcomp == company:
                control_pct = control_pct or row.get("控制比例") or row.get("表决权比例")

        # Check if direct holding appears in shareholder list for controller_name
        if not direct_pct and controller_name:
            for _, sname, sratio in parsed_sh:
                if sname == controller_name and sratio != "未公开":
                    direct_pct = sratio
                    break

        if corp_chains and not person_rels:
            penetration_line = f"实控人为法人主体 {controller_name}，未能穿透至自然人；直接持股与控制比例未公开。"
        else:
            d_str = _pct_text(direct_pct) if direct_pct else "未公开"
            c_str = _pct_text(control_pct) if control_pct else "未公开"
            p_str = str(path_text).strip() if path_text else "未公开"
            penetration_line = (
                f"{controller_name}：直接持股 {d_str}，合计控制比例 {c_str}，持股路径：{p_str}。"
            )

    # 3. 员工持股平台
    vc_keywords = ("创业投资", "股权投资", "投资基金", "私募", "风险投资", "产业投资")
    esop_items = [
        (pct, name, ratio)
        for pct, name, ratio in parsed_sh
        if ("管理中心" in name or "合伙企业" in name) and not any(vk in name for vk in vc_keywords)
    ]
    if esop_items:
        total_esop = sum(pct for pct, _, _ in esop_items if pct > 0)
        esop_names = "、".join(f"{name}（{ratio}）" for _, name, ratio in esop_items[:3])
        esop_line = f"{esop_names}" + (f"，合计约 {total_esop:.2f}%" if total_esop > 0 else "")
    else:
        esop_line = "未公开或未识别到员工持股平台"

    # 4. 投资方线（交叉比对老股东加注 + 30天连融 + 出让>30%检测）
    current_inv = list(event.get("investors") or [])
    hist_inv: set[str] = set()
    rapid_repeat_alert = None
    equity_alert = None
    cur_date = date.fromisoformat(event["event_date"])

    for node in _graphy_relation_nodes(graphy, "融资来源方"):
        n = str(node.get("名称") or "").strip()
        if n and n.lower() not in PLACEHOLDERS:
            hist_inv.add(n)

    for page_data in bundle.get("financing_pages") or []:
        for frow in _extract_list(page_data, ("列表", "融资列表", "创投融资")):
            fdate_str = str(frow.get("融资日期") or frow.get("披露日期") or "").strip()[:10]
            finvs = frow.get("投资方") or frow.get("投资机构") or []
            if isinstance(finvs, str):
                finvs = [x.strip() for x in re.split(r"[、,，;；]", finvs) if x.strip()]
            if fdate_str and fdate_str != event["event_date"]:
                for fi in finvs:
                    if isinstance(fi, str) and fi.strip().lower() not in PLACEHOLDERS:
                        hist_inv.add(fi.strip())
                try:
                    delta = abs((cur_date - date.fromisoformat(fdate_str)).days)
                    if 0 < delta <= 30:
                        rapid_repeat_alert = (
                            f"{company}在 {fdate_str} 与 {event['event_date']}（间隔 {delta} 天）连续完成两轮融资。"
                        )
                except ValueError:
                    pass
            pct_val = frow.get("出让股权比例") or frow.get("出让比例")
            if pct_val and _pct_float(pct_val) > 30:
                equity_alert = f"{company}单轮出让股权比例达 {_pct_text(pct_val)}（超过 30%）。"

    if event.get("equity_transfer_pct") and _pct_float(event["equity_transfer_pct"]) > 30 and not equity_alert:
        equity_alert = f"{company}本轮出让股权比例达 {_pct_text(event['equity_transfer_pct'])}（超过 30%）。"

    if not current_inv:
        investor_line = "本轮投资方未公开"
    else:
        returning = [inv for inv in current_inv if inv in hist_inv]
        fresh = [inv for inv in current_inv if inv not in hist_inv]
        parts = []
        if returning:
            parts.append(f"老股东加注：{'、'.join(returning[:3])}")
        if fresh:
            parts.append(f"新进机构：{'、'.join(fresh[:3])}" + (f" 等 {len(fresh)} 家" if len(fresh) > 3 else ""))
        investor_line = "；".join(parts)

    # 5. 任职线
    mgmt_rows = _extract_list(bundle.get("management"), ("列表", "高管", "主要人员", "董监高"))
    if not mgmt_rows:
        mgmt_rows = _graphy_relation_nodes(graphy, "高管")
    mgmt_items = []
    seen_m: set[str] = set()
    for row in mgmt_rows:
        mname = str(row.get("姓名") or row.get("名称") or "").strip()
        mrole = str(row.get("职务") or row.get("职位") or row.get("角色") or "").strip()
        if mname and mname not in seen_m:
            seen_m.add(mname)
            mgmt_items.append(f"{mname}（{mrole}）" if mrole else mname)
    mgmt_line = "、".join(mgmt_items[:6]) if mgmt_items else "未公开"

    # 6. 关联企业（对外投资）
    sub_nodes = _graphy_relation_nodes(graphy, "对外投资")
    sub_names = list(dict.fromkeys(str(n.get("名称") or "").strip() for n in sub_nodes if str(n.get("名称") or "").strip()))
    if sub_names:
        assoc_line = f"对外投资 {len(sub_names)} 家企业，包括 {'、'.join(sub_names[:3])}" + (" 等" if len(sub_names) > 3 else "")
    else:
        assoc_line = "无公开对外投资子公司记录"

    # Core team baseline
    team_parts = []
    if controller_name:
        team_parts.append(f"实控人：{controller_name}（图谱核验）")
    elif degraded:
        team_parts.append(degraded)
    else:
        team_parts.append("实控人未公开")
    if mgmt_items:
        team_parts.append(f"核心董监高：{'、'.join(mgmt_items[:4])}")
    team_default = "；".join(team_parts) + "。"

    # Locked peers from competitive_Finance
    comp_rows = _extract_list(
        bundle.get("competitive"),
        ("竞品对比列表", "列表", "竞品列表", "可比企业", "竞争企业", "竞品企业", "竞品"),
    )
    peers_locked = []
    seen_peers = {company}
    for row in comp_rows:
        pname = str(row.get("企业名称") or row.get("公司名称") or row.get("企业全称") or "").strip()
        if not pname or pname in seen_peers:
            continue
        seen_peers.add(pname)
        pround = str(row.get("最新轮次") or row.get("融资轮次") or row.get("轮次") or "未公开").strip()
        pamt_raw = row.get("最新融资金额") or row.get("融资金额（万元）") or row.get("融资金额")
        pamt_num = parse_amount_wan(pamt_raw)
        pamt = display_amount(pamt_num) if pamt_num is not None else (str(pamt_raw).strip() if pamt_raw else "未披露")
        peers_locked.append({"name": pname, "round": pround, "amount": pamt})
        if len(peers_locked) >= 4:
            break

    return {
        "company_name": company,
        "input_index": event["input_index"],
        "reason": reason,
        "controller_source": controller_source,
        "controller_name": controller_name,
        "established_date": established,
        "registered_capital": reg_capital,
        "company_profile": profile,
        "equity_transfer_pct": event.get("equity_transfer_pct"),
        "degraded_reason": degraded,
        "team_default": team_default,
        "relations": {
            "股东线": shareholder_line,
            "实控人穿透": penetration_line,
            "员工持股平台": esop_line,
            "投资方线": investor_line,
            "任职线": mgmt_line,
            "关联企业": assoc_line,
        },
        "peers_locked": peers_locked,
        "anomalies": [a for a in (rapid_repeat_alert, equity_alert) if a],
    }


# ---------------- Node review, metric facts & <=16KB editorial input ----------------

def node_review(events: list[dict[str, Any]], raw_events: list[dict[str, Any]], projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    names = {p["company_name"] for p in projects}
    assigned, unresolved = [], []
    frequency: Counter = Counter()
    possible_money: Counter = Counter()
    for ev in events:
        raw = raw_events[ev["input_index"]]
        node = select_industry_node(raw)
        money = Decimal(ev["amount_wan"] or 0)
        if node:
            assigned.append({**ev, "industry_node": node})
            frequency[node] += 1
            possible_money[node] += money
        else:
            labels = industry_labels(raw)
            if labels:
                frequency.update(labels)
                for label in labels:
                    possible_money[label] += money
                unresolved.append((ev, labels, money))
    ranking = aggregates(assigned, "industry_node", ranked=True)
    cutoff = Decimal(ranking[9]["amount_wan"]) if len(ranking) >= 10 and ranking[9]["amount_wan"] else Decimal(0)
    candidates = []
    for ev, labels, money in unresolved:
        selected = ev["company_name"] in names
        affects_rank = money > 0 and any(possible_money[label] >= cutoff for label in labels)
        affects_signal = any(frequency[label] >= 3 for label in labels)
        if selected or affects_rank or affects_signal:
            idx = ev["input_index"]
            candidates.append(
                (
                    (not selected, not affects_rank, -money, idx),
                    {
                        "input_index": idx,
                        "company_name": ev["company_name"],
                        "candidates": labels,
                        "profile": (raw_events[idx].get("company_profile") or "")[:120],
                    },
                )
            )
    candidates.sort(key=lambda item: item[0])
    return [item for _, item in candidates[: len(projects) + 10]]


def metric_facts(events: list[dict[str, Any]], summary: dict[str, Any]) -> dict[str, str]:
    amounts = sorted((Decimal(r["amount_wan"]) for r in events if r["amount_wan"] is not None), reverse=True)
    weekdays = "一二三四五六日"

    def day(key: str) -> str:
        val = summary[key]
        return f"{val}（周{weekdays[date.fromisoformat(val).weekday()]}）"

    pending = [r for r in events if not r["industry_node"]]
    pending_money = sum((Decimal(r["amount_wan"] or 0) for r in pending), Decimal(0))
    pending_clause = (
        f"待核部分披露合计 {display_amount(pending_money)}" if pending_money else "待核部分均未披露金额"
    )
    facts = {
        "period": f"{day('start_date')}至{day('end_date')}",
        "coverage": f"共 {len(events)} 起，金额已披露 {len(amounts)} 起，未披露 {len(events) - len(amounts)} 起",
        "nodes": f"已归属节点 {len(events) - len(pending)} 起，待核 {len(pending)} 起，{pending_clause}",
    }
    for key, excluded in (("disclosed", 0), ("after_top1", 1), ("after_top3", 3)):
        values = amounts[excluded:]
        label = "本期" if excluded == 0 else f"剔除披露金额前 {min(excluded, len(amounts))} 笔后，剩余"
        if not values:
            facts[key] = f"{label}无已披露金额样本，均值与中位数无可用数据"
            continue
        total = sum(values, Decimal(0))

        def yi(number: Decimal) -> str:
            return format(number / 10000, ".5f").rstrip("0").rstrip(".")

        facts[key] = (
            f"{label}{len(values)} 起披露，合计 {yi(total)} 亿元，"
            f"单笔均值 {yi(total / len(values))} 亿元，中位数 {yi(median(values))} 亿元"
        )
    return facts


def _serialized_size(payload: Any) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"))


def _trim_str(text: Any, limit: int) -> str:
    if not text:
        return ""
    s = " ".join(str(text).split())
    return s if len(s) <= limit else s[: max(1, limit - 1)] + "…"


def build_editorial_input(
    report_data: dict[str, Any],
    *,
    max_bytes: int = EDITORIAL_INPUT_MAX_BYTES,
) -> dict[str, Any]:
    """Build a strictly <= max_bytes compact input file for Turn 2 LLM drafting."""
    summary = report_data["summary"]
    rankings = report_data["rankings"]
    projects = report_data["projects"]
    selected_names = {p["company_name"] for p in projects}

    def assemble(*, profile_cap: int, rel_cap: int, review_mode: str, top_nodes_cap: int, trimmed: bool) -> dict[str, Any]:
        proj_list = []
        for p in projects:
            ev = report_data["event_by_index"][str(p["input_index"])]
            entry: dict[str, Any] = {
                "company_name": p["company_name"],
                "reason": p["reason"],
                "round": ev["finance_round"],
                "amount": ev["amount_display"],
                "date": ev["event_date"],
                "city": ev["city"],
                "chain": ev["industry_chain"],
                "node": ev["industry_node"] or "待核",
                "investors": ev["investors"][:4],
                "team_default": _trim_str(p["team_default"], rel_cap),
                "relations": {k: _trim_str(v, rel_cap) for k, v in p["relations"].items()},
                "peers_locked": p["peers_locked"][:4],
            }
            if profile_cap > 0 and p.get("company_profile"):
                entry["profile"] = _trim_str(p["company_profile"], profile_cap)
            if p.get("anomalies"):
                entry["anomalies"] = p["anomalies"]
            if p.get("degraded_reason"):
                entry["degraded_reason"] = p["degraded_reason"]
            proj_list.append(entry)

        reviews = report_data["node_review"]
        if review_mode == "selected_only":
            reviews = [r for r in reviews if r["company_name"] in selected_names]
        elif review_mode == "none":
            reviews = []
        compact_reviews = [
            {
                "input_index": r["input_index"],
                "company_name": r["company_name"],
                "candidates": r["candidates"][:4],
                **({"profile": _trim_str(r.get("profile"), profile_cap)} if profile_cap > 0 and r.get("profile") else {}),
            }
            for r in reviews
        ]

        payload: dict[str, Any] = {
            "scope": report_data["scope"],
            "mode": report_data["mode"],
            "metrics": report_data["metrics"],
            "kpis": {
                "event_count": summary["event_count"],
                "company_count": summary["company_count"],
                "disclosed_count": summary["disclosed_count"],
                "undisclosed_count": summary["undisclosed_count"],
                "disclosed_amount": summary["disclosed_amount_display"],
                "industry_chain_count": summary["industry_chain_count"],
                "round_counts": summary["round_counts"],
                "exclusion_counts": summary["exclusion_counts"],
                "placeholder_investors_removed": summary["placeholder_investors_removed"],
            },
            "top3": [
                {
                    "company_name": r["company_name"],
                    "round": r["finance_round"],
                    "amount": r["amount_display"],
                    "node": r["industry_node"] or "待核",
                    "city": r["city"],
                }
                for r in rankings["top_projects"][:3]
            ],
            "top_nodes": [
                {"name": g["name"], "events": g["event_count"], "amount": g["amount_display"]}
                for g in rankings["industry_nodes"][:top_nodes_cap]
            ],
            "auto_signals": {
                "sector_concentration": summary["sector_signals"],
                "amount_alerts": summary["amount_alerts"][:6],
                "company_anomalies": report_data["company_anomalies"][:6],
            },
            "data_notes": summary["data_notes"],
            "projects": proj_list,
            "node_review": compact_reviews,
            "substituted": report_data["substituted"][:5],
            "failed_count": len(report_data["failed"]),
            "format_guide": {
                "insights": "纯字符串数组（不得写对象/字典），每条格式：简短标题 现象：… 解读：… 线索：…",
                "metrics": "提及本期汇总均值/中位数须引用 {{metric:disclosed}}、{{metric:after_top1}} 或 {{metric:after_top3}}",
                "terminology": "用「产业」或「赛道」，禁用「行业」（专有名词「行业解决方案」除外）；禁止 Markdown **",
            },
        }
        if trimmed:
            payload["budget_trimmed"] = True
        return payload

    tiers = (
        dict(profile_cap=100, rel_cap=120, review_mode="all", top_nodes_cap=10, trimmed=False),
        dict(profile_cap=60, rel_cap=80, review_mode="all", top_nodes_cap=10, trimmed=True),
        dict(profile_cap=36, rel_cap=56, review_mode="selected_only", top_nodes_cap=5, trimmed=True),
        dict(profile_cap=0, rel_cap=40, review_mode="selected_only", top_nodes_cap=5, trimmed=True),
        dict(profile_cap=0, rel_cap=24, review_mode="none", top_nodes_cap=3, trimmed=True),
    )
    result = None
    for cfg in tiers:
        result = assemble(**cfg)
        if _serialized_size(result) <= max_bytes:
            return result
    for proj in result["projects"]:
        proj["relations"] = {k: _trim_str(v, 14) for k, v in proj["relations"].items()}
        proj["peers_locked"] = proj["peers_locked"][:2]
    return result


def build_editorial_template(projects: list[dict[str, Any]]) -> dict[str, Any]:
    """Minimal incremental judgment template: Python already renders all objective facts."""
    return {
        "node_choices": {},
        "projects": [
            {
                "company_name": p["company_name"],
                "team_note": "",
                "facts": "",
                "observation": "",
                "peer_comparisons": {peer["name"]: "" for peer in p.get("peers_locked", [])},
                "peer_gap": "" if len(p.get("peers_locked", [])) >= 2 else "可比同业披露不足，已核验本期融资与竞品库。",
            }
            for p in projects
        ],
        "signals": [
            {
                "title": "",
                "industries": [],
                "summary": "",
            }
        ],
        "insights": [],
        "checks": ["统计期间为 {{metric:period}}。{{metric:coverage}}。"],
        "project_gap": "",
    }


def build_report_artifacts(
    *,
    normalized: dict[str, Any],
    selected_projects: list[dict[str, Any]],
    project_limit: int,
    company_bundles: dict[str, dict[str, Any]],
    fund_bundles: list[dict[str, Any]],
    failed_calls: list[dict[str, Any]],
    substituted_notes: list[str],
    mode: str,
) -> dict[str, Any]:
    events = normalized["events"]
    raw_events = normalized["raw_events"]
    summary = normalized["summary"]
    event_by_index = {str(r["input_index"]): r for r in events}

    project_facts = []
    company_anomalies: list[str] = []
    for cand in selected_projects:
        ev = event_by_index[str(cand["input_index"])]
        raw = raw_events[cand["input_index"]]
        facts = extract_company_facts(ev, raw, company_bundles.get(cand["company_name"]), cand["reason"])
        project_facts.append(facts)
        company_anomalies.extend(facts["anomalies"])

    reviews = node_review(events, raw_events, selected_projects)
    metrics = metric_facts(events, summary)

    report_data = {
        "version": 2,
        "mode": mode,
        "scope": normalized["scope"],
        "project_limit": project_limit,
        "summary": summary,
        "rankings": normalized["rankings"],
        "events": events,
        "event_by_index": event_by_index,
        "raw_industry_map": {
            str(r["input_index"]): industry_labels(raw_events[r["input_index"]]) for r in events
        },
        "projects": project_facts,
        "company_anomalies": company_anomalies,
        "node_review": reviews,
        "metrics": metrics,
        "funds": fund_bundles,
        "failed": failed_calls,
        "substituted": substituted_notes,
    }
    return {
        "report_data": report_data,
        "editorial_input": build_editorial_input(report_data),
        "editorial_template": build_editorial_template(project_facts),
    }
