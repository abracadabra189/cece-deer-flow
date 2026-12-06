#!/usr/bin/env python3
"""Validate explicitly mapped events and freeze offline weekly statistics.

No service response extraction, network calls or third-party imports belong here.
"""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, localcontext
import hashlib
import json
from pathlib import Path
import re
import sys


DEFAULT_ROUNDS = ("天使", "Pre-A", "A", "A+")
CORE = (
    "company_name",
    "event_date",
    "finance_round",
    "amount_wan",
    "investors",
    "industry_node",
)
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
    "智能硬件": "消费级智能硬件 摄像头/传感器模组 智能终端",
    "先进制造": "精密零部件 轴承 仪器仪表 增材制造",
}


def iso_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("date must be YYYY-MM-DD")
    return date.fromisoformat(value)


def canonical_round(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("finance_round must be a nonempty string")
    key = re.sub(r"\s+", "", value).removesuffix("轮").replace("天使融资", "天使")
    return {"pre-a": "Pre-A", "a": "A", "a+": "A+"}.get(key.lower(), key)


def classify(node):
    # Specific compound nodes precede overlapping chip/software keywords.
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


def amount(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool) or not isinstance(value, (int, Decimal)):
        raise ValueError(
            "amount_wan must be a JSON number in 万元, null or empty string"
        )
    number = Decimal(value)
    if not number.is_finite() or number < 0:
        raise ValueError("amount_wan must be finite and nonnegative")
    # Bound hostile exponents and ensure exact sums within the local context.
    if len(number.as_tuple().digits) > 100 or abs(number.as_tuple().exponent) > 100:
        raise ValueError("amount_wan precision/exponent exceeds 100 digits")
    return number if number else None


def decimal_text(value):
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def display_amount(value):
    if value is None:
        return "未披露"
    if value >= 10000:
        return f"{value / Decimal(10000):.2f} 亿元"
    return f"{decimal_text(value)} 万元"


def industry_candidates(row):
    labels = row.get("raw_industry_labels")
    if not isinstance(labels, list):
        labels = (row.get("industry_node") or "").split(" / ")
    return list(dict.fromkeys(label.strip() for label in labels if label.strip()))


def select_industry_node(row):
    candidates = industry_candidates(row)
    primary = row.get("primary_industry_node")
    if primary and primary in candidates:
        return primary
    if len(candidates) == 1:
        return candidates[0]
    profile = row.get("company_profile") or ""
    matches = [label for label in candidates if label in profile and label not in {
        "技术层", "应用层", "基础层", "终端层", "技术推广服务", "其他技术推广服务", "其他科技推广服务业"
    }]
    specific = [label for label in matches if not any(label != other and label in other for other in matches)]
    return specific[0] if len(specific) == 1 else None


def normalize(row, index, angel_threshold):
    if not isinstance(row, dict):
        raise ValueError("event must be an object")
    missing = [key for key in CORE if key not in row]
    if missing:
        raise ValueError("missing fields: " + ", ".join(missing))
    if not isinstance(row["company_name"], str):
        raise ValueError("company_name must be a string")
    if row["industry_node"] is not None and not isinstance(row["industry_node"], str):
        raise ValueError("industry_node must be a string or null")
    if not row["company_name"].strip():
        raise ValueError("company_name must be nonempty")
    iso_date(row["event_date"])
    round_key = canonical_round(row["finance_round"])
    money = amount(row["amount_wan"])
    if "amount_unit" in row and row["amount_unit"] != "万元":
        raise ValueError("amount_unit must be 万元")
    investors = row["investors"] if row["investors"] is not None else []
    if not isinstance(investors, list) or any(
        not isinstance(x, str) for x in investors
    ):
        raise ValueError("investors must be a list of strings")
    level = row.get("evidence_level")
    if level not in ("db", "media", "pr", "inferred"):
        raise ValueError("evidence_level must be db/media/pr/inferred")
    for key in (
        "industry_chain",
        "city",
        "province",
        "prefecture",
        "district",
        "company_profile",
        "source_note",
        "event_id",
    ):
        if row.get(key) is not None and not isinstance(row[key], str):
            raise ValueError(f"{key} must be a string or null")
    cleaned = sorted(
        {v.strip() for v in investors if v.strip().casefold() not in PLACEHOLDERS}
    )
    removed = sum(v.strip().casefold() in PLACEHOLDERS for v in investors)
    result = {
        key: row.get(key)
        for key in (
            *CORE,
            "city",
            "province",
            "prefecture",
            "district",
            "reported_controller",
            "source_note",
            "event_id",
            "evidence_level",
        )
    }
    node = select_industry_node(row)
    result.update(
        industry_node=node,
        company_name=row["company_name"].strip(),
        investors=cleaned,
        city=row.get("city") or "未公开",
        source_note=row.get("source_note") or "",
        industry_chain=(
            row.get("industry_chain") or classify(node or row["industry_node"] or "")
        ),
        amount_wan=money,
        amount_display=display_amount(money),
        round_key=round_key,
        amount_review_required=money is not None and money < 5,
        angel_size=(
            "undisclosed"
            if money is None
            else "large"
            if money >= angel_threshold
            else "small"
        )
        if round_key == "天使"
        else None,
        input_index=index,
    )
    return result, removed


def compute(rows, start, end, rounds, angel_threshold):
    events, excluded, invalid = [], [], []
    seen_ids, seen_fallback = set(), set()
    placeholder_count = 0
    for index, raw in enumerate(rows):
        try:
            row, removed = normalize(raw, index, angel_threshold)
        except (ValueError, InvalidOperation) as exc:
            excluded.append(
                dict(
                    input_index=index,
                    reason="invalid_record",
                    detail=str(exc),
                    raw_record=raw,
                )
            )
            invalid.append(f"event[{index}]: {exc}")
            continue
        reason = None
        if not start <= iso_date(row["event_date"]) <= end:
            reason = "outside_period"
        elif row["round_key"] not in rounds:
            reason = "round_not_selected"
        else:
            fallback = (
                row["company_name"],
                row["event_date"],
                row["round_key"],
                row["amount_wan"],
                tuple(row["investors"]),
            )
            event_id = (row.get("event_id") or "").strip()
            if (event_id and event_id in seen_ids) or (
                not event_id and fallback in seen_fallback
            ):
                reason = "duplicate"
            else:
                if event_id:
                    seen_ids.add(event_id)
                seen_fallback.add(fallback)
                if row["amount_review_required"]:
                    reason = "amount_below_minimum"
        if reason:
            excluded.append(dict(input_index=index, reason=reason, raw_record=raw))
        else:
            events.append(row)
            placeholder_count += removed
    return events, excluded, invalid, placeholder_count


def aggregates(events, field, ranked=False):
    groups = {}
    for event in events:
        name = event[field] or "未公开"
        group = groups.setdefault(
            name,
            dict(name=name, event_count=0, disclosed_count=0, amount_wan=Decimal(0)),
        )
        group["event_count"] += 1
        money = event["amount_wan"]
        if money is not None and (not ranked or not event["amount_review_required"]):
            group["disclosed_count"] += 1
            group["amount_wan"] += money
    values = list(groups.values())
    if ranked:
        values = [g for g in values if g["disclosed_count"]]
    values.sort(key=lambda g: (-g["amount_wan"], g["name"]))
    for group in values:
        if not group["disclosed_count"]:
            group["amount_wan"] = None
    return values


def featured_projects(events, eligible):
    selected = {}
    ordered = sorted(
        events,
        key=lambda row: (
            row["amount_wan"] is None,
            -(row["amount_wan"] or 0),
            row["company_name"],
            row["input_index"],
        ),
    )
    for row in eligible:
        selected.setdefault(row["company_name"], row)
        if len(selected) == 3:
            break
    for row in (r for r in eligible if r["angel_size"] == "large"):
        selected.setdefault(row["company_name"], row)
        if len(selected) == 5:
            return list(selected.values())
    chains = {row["industry_chain"] for row in selected.values()}
    for row in ordered:
        chain = row["industry_chain"]
        if (
            chain != "其他"
            and chain not in chains
            and row["company_name"] not in selected
        ):
            selected[row["company_name"]] = row
            chains.add(chain)
            if len(selected) == 5:
                return list(selected.values())
    for row in ordered:
        selected.setdefault(row["company_name"], row)
        if len(selected) == 5:
            break
    return list(selected.values())


def amount_alerts(events, angel_threshold):
    alerts = []
    for row in events:
        money = row["amount_wan"]
        if money is None:
            continue
        if row["angel_size"] and money >= 5 * angel_threshold:
            reason = f"达到天使轮分界的 5 倍（{display_amount(5 * angel_threshold)}）"
        elif row["round_key"] == "A" and money >= 200000:
            reason = "达到 A 轮 20 亿元门槛"
        else:
            continue
        alerts.append(f"{row['company_name']}本轮{row['amount_display']}，{reason}。")
    return alerts


def sector_signals(events):
    nodes = [
        {
            **group,
            "kind": "industry_node",
            "amount_display": display_amount(group["amount_wan"]),
        }
        for group in aggregates(
            [r for r in events if r["industry_node"]], "industry_node"
        )
        if group["event_count"] >= 3
    ]
    large_angels = [row for row in events if row["angel_size"] == "large"]
    if not large_angels:
        return nodes[:3]
    amount_wan = sum((row["amount_wan"] for row in large_angels), Decimal(0))
    return [
        *nodes[:2],
        {
            "kind": "large_angel",
            "name": "大天使轮",
            "event_count": len(large_angels),
            "disclosed_count": len(large_angels),
            "amount_wan": amount_wan,
            "amount_display": display_amount(amount_wan),
        },
    ]


def summarize(events, excluded, removed, start, end, rounds, overridden):
    disclosed = [r for r in events if r["amount_wan"] is not None]
    eligible = sorted(
        (r for r in disclosed if not r["amount_review_required"]),
        key=lambda r: (-r["amount_wan"], r["company_name"], r["input_index"]),
    )
    notes = []
    if events and not disclosed:
        notes.append("全部融资金额未披露；金额合计与金额排行无可用披露数据。")
    if (
        events
        and sum(r["industry_chain"] == "其他" for r in events) / len(events) > 0.3
    ):
        notes.append("其他产业链占比高于30%，原始标签覆盖存在局限。")
    if any(r["reason"] == "amount_below_minimum" for r in excluded):
        notes.append("低于5万元的披露金额待核，保留原始凭据，不计入主表和主口径统计。")
    if overridden:
        notes.append("本期轮次按显式指定范围统计。")
    summary = dict(
        start_date=start.isoformat(),
        end_date=end.isoformat(),
        iso_week=f"{end.isocalendar().year}-W{end.isocalendar().week:02d}",
        selected_rounds=list(rounds),
        rounds_overridden=overridden,
        event_count=len(events),
        company_count=len({row["company_name"] for row in events}),
        industry_node_count=len(
            {row["industry_node"] for row in events if row["industry_node"]}
        ),
        industry_chain_count=len({row["industry_chain"] for row in events}),
        input_count=len(events) + len(excluded),
        excluded_count=len(excluded),
        disclosed_count=len(disclosed),
        undisclosed_count=len(events) - len(disclosed),
        disclosed_amount_wan=sum((r["amount_wan"] for r in disclosed), Decimal(0))
        if disclosed
        else None,
        amount_unit="万元",
        placeholder_investors_removed=removed,
        exclusion_counts=dict(Counter(r["reason"] for r in excluded)),
        round_counts=dict(Counter(r["round_key"] for r in events)),
        angel_counts=dict(Counter(r["angel_size"] for r in events if r["angel_size"])),
        industry_chains=aggregates(events, "industry_chain"),
        regional_distribution=aggregates(events, "province"),
        investor_counts=dict(
            sorted(Counter(v for r in events for v in r["investors"]).items())
        ),
        field_coverage={field: sum(bool(r[field]) for r in events) for field in CORE},
        data_notes=notes,
    )
    rankings = dict(
        top_projects=eligible[:3],
        industry_nodes=aggregates([r for r in events if r["industry_node"]], "industry_node", ranked=True)[:10],
    )
    rankings["featured_projects"] = featured_projects(events, eligible)
    summary["sector_signals"] = sector_signals(events)
    disclosed_amount = summary["disclosed_amount_wan"]
    top_three_amount = sum((row["amount_wan"] for row in eligible[:3]), Decimal(0))
    summary["insight_metrics"] = {
        "top_three_disclosed_amount_wan": top_three_amount if eligible else None,
        "top_three_disclosed_share_pct": (
            f"{top_three_amount * 100 / disclosed_amount:.1f}"
            if disclosed_amount
            else None
        ),
    }
    return summary, rankings


def write_json(path, value):
    def encode(obj):
        if isinstance(obj, Decimal):
            return decimal_text(obj)
        raise TypeError(f"Cannot serialize {type(obj).__name__}")

    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, default=encode, allow_nan=False)
        + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


HELP = """Input is an explicitly mapped standard-event JSON object, NOT an MCP response:
  {"pagination_complete": true, "amount_unit": "万元", "events": [
    {"company_name": "示例公司", "event_date": "2026-11-25",
     "finance_round": "天使轮", "amount_wan": 100.25,
     "investors": ["机构甲"], "industry_node": "芯片",
     "evidence_level": "db", "event_id": "source-event-1",
     "city": null, "source_note": ""}]}
Required event keys: company_name, event_date, finance_round, amount_wan,
investors, industry_node, evidence_level. Optional: event_id, industry_chain,
city, source_note. Missing amount_wan is invalid; explicit null/empty/0 means
undisclosed (even for the whole column). investors and industry_node may be null;
coverage is recorded, without treating undisclosed values as field drift.
An explicit industry_chain is preserved; when omitted, contract keywords provide
a deterministic fallback, with first matching chain winning ambiguous labels.
All amounts are in 万元; never convert
registration capital or estimates. JSON numbers only, no numeric strings.
Optional envelope start_date/end_date and rounds may set the scope; CLI wins.
Without dates use the previous complete Monday-Sunday week in --timezone.
Retain original service pages separately in raw/; this CLI archives only its input.
Outputs: events.json, summary.json, rankings.json, excluded.json, progress.json,
raw/input.json (byte copy). Money in output JSON is an exact decimal STRING or
null. Amounts below 5 are retained in the audit as amount_below_minimum and omitted
from the main event set and its totals. Invalid records block summaries and are retained in the audit.
Use a fresh --output-dir: existing result artifacts are never overwritten.
"""


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("input", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--start-date")
    parser.add_argument("--end-date")
    parser.add_argument("--rounds", nargs="+")
    parser.add_argument("--as-of", help="YYYY-MM-DD, deterministic default-week anchor")
    parser.add_argument(
        "--timezone", default="+08:00", help="fixed UTC offset, default +08:00"
    )
    args = parser.parse_args(argv)
    output = args.output_dir
    # Never overwrite prior statistics, source pages or another batch's progress.
    targets = [
        output / name
        for name in (
            "events.json",
            "summary.json",
            "rankings.json",
            "excluded.json",
            "progress.json",
            "raw/input.json",
        )
    ]
    if any(path.exists() for path in targets):
        print(
            "error: output artifacts already exist; choose a fresh --output-dir",
            file=sys.stderr,
        )
        return 1
    progress = dict(
        status="running",
        stage="validation",
        input=str(args.input),
        started_at=datetime.now(timezone.utc).isoformat(),
        completed_dimensions=[],
        gaps=[],
        next_step="validate mapped events",
    )
    try:
        output.mkdir(parents=True, exist_ok=True)
        write_json(output / "progress.json", progress)
        original = args.input.read_bytes()
        (output / "raw").mkdir(exist_ok=True)
        (output / "raw/input.json").write_bytes(original)
        progress["input_sha256"] = hashlib.sha256(original).hexdigest()

        def reject_constant(value):
            raise ValueError(f"non-finite JSON constant: {value}")

        payload = json.loads(
            original.decode("utf-8-sig"),
            parse_float=Decimal,
            parse_constant=reject_constant,
        )
        if not isinstance(payload, dict):
            raise ValueError("input must be a standard-event object")
        if payload.get("pagination_complete") is not True:
            raise ValueError("pagination_complete must be explicitly true")
        if payload.get("amount_unit") != "万元":
            raise ValueError("amount_unit must be explicitly 万元")
        scope = payload.get("scope", {})
        if not isinstance(scope, dict):
            raise ValueError("scope must be an object")
        angel_threshold = amount(scope.get("angel_threshold_wan", 10000))
        if angel_threshold is None:
            raise ValueError("angel_threshold_wan must be positive")
        rows = payload.get("events")
        if not isinstance(rows, list):
            raise ValueError("events must be a list")
        if not re.fullmatch(r"[+-](?:0\d|1[0-3]):[0-5]\d|[+-]14:00", args.timezone):
            raise ValueError("timezone must be an offset between -14:00 and +14:00")
        sign = -1 if args.timezone[0] == "-" else 1
        tz = timezone(
            sign
            * timedelta(hours=int(args.timezone[1:3]), minutes=int(args.timezone[4:]))
        )
        anchor = iso_date(args.as_of) if args.as_of else datetime.now(tz).date()
        start_value, end_value = (
            args.start_date or payload.get("start_date"),
            args.end_date or payload.get("end_date"),
        )
        if (start_value is None) != (end_value is None):
            raise ValueError("start_date and end_date must be provided together")
        end = (
            iso_date(end_value)
            if end_value is not None
            else anchor - timedelta(days=anchor.weekday() + 1)
        )
        start = (
            iso_date(start_value)
            if start_value is not None
            else end - timedelta(days=6)
        )
        if start > end:
            raise ValueError("start_date must not exceed end_date")
        selected = (
            args.rounds
            if args.rounds is not None
            else payload.get("rounds", list(DEFAULT_ROUNDS))
        )
        if not isinstance(selected, list) or not selected:
            raise ValueError("rounds must be a nonempty list of strings")
        rounds = tuple(dict.fromkeys(canonical_round(r) for r in selected))
        progress.update(
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            timezone=args.timezone,
            as_of=anchor.isoformat(),
            rounds=list(rounds),
            input_count=len(rows),
        )
        with localcontext() as context:
            context.prec = 320 + len(str(len(rows)))
            events, excluded, invalid, removed = compute(
                rows, start, end, rounds, angel_threshold
            )
            write_json(output / "excluded.json", excluded)
            if invalid:
                raise ValueError("; ".join(invalid))
            summary, rankings = summarize(
                events,
                excluded,
                removed,
                start,
                end,
                rounds,
                set(rounds) != set(DEFAULT_ROUNDS),
            )
            summary["angel_threshold_wan"] = angel_threshold
            summary["amount_alerts"] = amount_alerts(events, angel_threshold)
            for key in ("top_projects", "featured_projects"):
                for index, project in enumerate(rankings[key]):
                    profile = rows[project["input_index"]].get("company_profile")
                    if profile:
                        rankings[key][index] = {
                            **project,
                            "company_profile": profile[:300],
                        }
            write_json(output / "events.json", events)
            write_json(output / "rankings.json", rankings)
            write_json(output / "summary.json", summary)
        progress.update(
            status="complete",
            stage="statistics",
            event_count=len(events),
            excluded_count=len(excluded),
            completed_dimensions=["validation", "deduplication", "statistics"],
            next_step="verify project evidence before report generation",
        )
        write_json(output / "progress.json", progress)
        print(str(output / "summary.json"))
        return 0
    except (OSError, ValueError, TypeError, InvalidOperation) as exc:
        progress.update(
            status="failed",
            gaps=[str(exc)],
            next_step="correct input and rerun into a fresh output directory",
        )
        try:
            write_json(output / "progress.json", progress)
        except OSError:
            pass
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
