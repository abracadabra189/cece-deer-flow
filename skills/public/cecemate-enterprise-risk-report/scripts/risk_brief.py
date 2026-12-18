"""Deterministic cleaning, deduplication, risk scoring, and <=16KB editorial input."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
import json
import re
from statistics import median
from typing import Any

EDITORIAL_INPUT_MAX_BYTES = 16 * 1024

JUDICIAL_HIGH = {
    "失信被执行人": 25.0,
    "破产重整": 30.0,
    "限制高消费": 15.0,
    "被执行人": 12.0,
    "股权冻结": 12.0,
    "终本案件": 10.0,
    "司法拍卖": 10.0,
}
JUDICIAL_GENERAL = {
    "裁判文书": 3.0,
    "开庭公告": 3.0,
    "立案信息": 2.0,
    "法院公告": 2.0,
}
OPERATION_RISK = {
    "经营异常": 12.0,
    "欠税公告": 12.0,
    "行政处罚": 10.0,
    "环保处罚": 10.0,
    "股权出质": 6.0,
}
ALL_JUDICIAL_KEYS = set(JUDICIAL_HIGH) | set(JUDICIAL_GENERAL)
ALL_OPERATION_KEYS = set(OPERATION_RISK)

ANONYMIZED_RE = re.compile(r"某[甲乙丙丁戊己庚辛壬癸]|某公司|某某")
PROCESS_TAG_RE = re.compile(
    r"[（(]\s*(?:\d+\s*条合并|来源[:：][^）)]*|共\d+条)\s*[）)]"
)
EMPTY_PARENS_RE = re.compile(r"[（(]\s*[）)]")
TRAILING_PUNCT_RE = re.compile(r"[。，,.;；、\s]+$")
FIELD_LABEL_RE = re.compile(
    r"(?:案由|开庭日期|发布日期|原告|被告|执行法院|案号|案件金额|金额)\s*[:：]\s*(?=[，,。;；\s]|$)"
)

INDUSTRY_MACRO_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("人工智能与算力", ("人工智能", "大模型", "算力", "AI", "算法", "机器学习", "智能体", "类脑", "智能交互")),
    ("集成电路与半导体", ("半导体", "芯片", "集成电路", "晶圆", "封测", "光电子", "传感")),
    ("生物医药与医疗健康", ("生物", "医药", "制药", "医疗", "基因", "细胞", "疫苗", "临床", "康养")),
    ("软件与数字经济", ("软件", "云计算", "大数据", "数据服务", "物联网", "工业互联网", "网络安全", "信息服务", "互联网", "数字")),
    ("智能制造与机器人", ("机器人", "具身智能", "智能装备", "自动化", "精密制造", "先进制造", "航空航天", "无人机", "低空")),
    ("新能源与新材料", ("新能源", "光伏", "储能", "锂电", "动力电池", "氢能", "风电", "新材料", "复合材料", "化工")),
    ("汽车与智能网联", ("汽车", "自动驾驶", "智能网联", "车联网", "新能源车")),
    ("金融与现代服务", ("金融", "证券", "基金", "银行", "保险", "咨询", "商贸", "物流", "供应链", "文旅", "传媒", "体育")),
    ("地产与建筑工程", ("地产", "房地产", "建筑", "工程", "置业", "物业", "基建")),
)


def clean_company_name(name: Any) -> str:
    if isinstance(name, (list, tuple)):
        for item in name:
            cleaned = clean_company_name(item)
            if cleaned:
                return cleaned
        return ""
    text = str(name or "").strip()
    if text.startswith("[") and text.endswith("]"):
        try:
            parsed = json.loads(text.replace("'", '"'))
            if isinstance(parsed, list):
                return clean_company_name(parsed)
        except Exception:
            pass
    return TRAILING_PUNCT_RE.sub("", text).strip()


def clean_text(value: Any) -> str:
    text = str(value or "")
    text = re.sub(r"[\r\n\t]+", " ", text)
    text = PROCESS_TAG_RE.sub("", text)
    text = FIELD_LABEL_RE.sub("", text)
    text = EMPTY_PARENS_RE.sub("", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def parse_decimal(value: Any) -> Decimal | None:
    if value in (None, "", "-", "--", "null", "None"):
        return None
    text = str(value).replace(",", "").strip()
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        num = Decimal(match.group(0))
    except InvalidOperation:
        return None
    if not num.is_finite():
        return None
    if "亿" in text:
        return num * Decimal("10000")
    if "元" in text and "万" not in text:
        return num / Decimal("10000")
    return num


def format_amount_wan(amount_wan: Decimal | float | int | str | None) -> str:
    dec = amount_wan if isinstance(amount_wan, Decimal) else parse_decimal(amount_wan)
    if dec is None or dec <= 0:
        return ""
    if dec >= Decimal("10000"):
        yi = (dec / Decimal("10000")).quantize(Decimal("0.01"))
        return f"{yi:,.2f}亿元".rstrip("0").rstrip(".") + ("亿元" if not f"{yi:,.2f}".endswith("亿元") else "")
    wan = dec.quantize(Decimal("0.01"))
    formatted = f"{wan:,.2f}".rstrip("0").rstrip(".")
    return f"{formatted}万元"


def _fmt_wan(dec: Decimal | None) -> str:
    if dec is None or dec <= 0:
        return ""
    if dec >= Decimal("10000"):
        val = f"{(dec / Decimal('10000')):.2f}".rstrip("0").rstrip(".")
        return f"{val}亿元"
    val = f"{dec:.2f}".rstrip("0").rstrip(".")
    return f"{val}万元"


def _parse_iso_date(value: Any) -> str:
    text = str(value or "").strip()
    match = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", text)
    if not match:
        return ""
    y, m, d = int(match.group(1)), int(match.group(2)), int(match.group(3))
    try:
        return date(y, m, d).isoformat()
    except ValueError:
        return ""


def _in_period(day: str, start_date: str, end_date: str) -> bool:
    if not day:
        return True
    return start_date <= day <= end_date


def _fmt_cn_date(day: str) -> str:
    if len(day) == 10 and day[4] == "-" and day[7] == "-":
        return f"{int(day[:4])}年{int(day[5:7])}月{int(day[8:10])}日"
    return day


def _is_anonymized(text: str) -> bool:
    return bool(text and ANONYMIZED_RE.search(text))


def _build_risk_sentence(company_name: str, category: str, item: dict[str, Any]) -> str:
    """Build a continuous Chinese fact sentence without field-label clutter."""
    ev_date = _parse_iso_date(
        item.get("日期")
        or item.get("发布日期")
        or item.get("立案日期")
        or item.get("开庭日期")
        or item.get("处罚日期")
        or item.get("登记日期")
        or item.get("公示日期")
        or item.get("公告日期")
    )
    date_prefix = f"{_fmt_cn_date(ev_date)}" if ev_date else "本期"
    case_no = clean_text(
        item.get("案号") or item.get("决定文书号") or item.get("执行通知书文号") or item.get("登记编号")
    )
    reason = clean_text(
        item.get("案由") or item.get("违法行为分类") or item.get("处罚事由") or item.get("欠税税种")
    )
    role = clean_text(item.get("案件身份") or item.get("状态"))
    court = clean_text(
        item.get("执行法院") or item.get("公告法院") or item.get("法院") or item.get("处罚决定机关") or item.get("处罚机关") or item.get("税务机关")
    )
    raw_amt = (
        item.get("执行标的（万元）")
        or item.get("案件金额（万元）")
        or item.get("处罚金额（万元）")
        or item.get("出质股权数额（万元）")
        or item.get("金额（万元）")
        or item.get("股权数额")
    )
    amt_dec = parse_decimal(raw_amt)
    if amt_dec is None and item.get("欠税余额（元）"):
        raw_yuan = parse_decimal(item.get("欠税余额（元）"))
        if raw_yuan is not None:
            amt_dec = raw_yuan / Decimal("10000")
    amt_str = _fmt_wan(amt_dec)

    plaintiff = clean_text(item.get("原告（上诉人）") or item.get("原告"))
    defendant = clean_text(item.get("被告（被上诉人）") or item.get("被告"))
    title = clean_text(item.get("标题") or item.get("文书名称") or item.get("拍卖公告标题"))

    details: list[str] = []
    if case_no and case_no != "-":
        details.append(f"案号{case_no}")
    if amt_str:
        if category in ("被执行人", "终本案件"):
            details.append(f"执行标的{amt_str}")
        elif category in ("行政处罚", "环保处罚"):
            details.append(f"处罚金额{amt_str}")
        elif category == "欠税公告":
            details.append(f"欠税余额{amt_str}")
        elif category in ("股权冻结", "股权出质"):
            details.append(f"涉及股权数额{amt_str}")
        else:
            details.append(f"涉案金额{amt_str}")
    if court and court != "-":
        details.append(court)

    # Restore subject clearly when court judgments anonymize party names.
    if category in ("裁判文书", "开庭公告", "立案信息", "法院公告"):
        role_phrase = f"作为{role}" if role in ("原告", "被告", "上诉人", "被上诉人", "第三人") else ""
        counterparty = ""
        if role in ("原告", "上诉人") and defendant and not _is_anonymized(defendant):
            counterparty = f"诉{defendant}"
        elif role in ("被告", "被上诉人") and plaintiff and not _is_anonymized(plaintiff):
            counterparty = f"被{plaintiff}起诉"
        action_verb = {
            "裁判文书": "发布裁判文书",
            "开庭公告": "排期开庭",
            "立案信息": "新增立案",
            "法院公告": "发布法院公告",
        }[category]
        core = f"{date_prefix}{role_phrase}{counterparty}涉{reason}{action_verb}" if reason else f"{date_prefix}{role_phrase}{action_verb}"
        if not reason and title and not _is_anonymized(title):
            core = f"{date_prefix}{role_phrase}{action_verb}（{title}）"
    elif category == "被执行人":
        core = f"{date_prefix}被列为被执行人"
    elif category == "失信被执行人":
        core = f"{date_prefix}被列为失信被执行人"
    elif category == "限制高消费":
        person = clean_text(item.get("限制人员"))
        core = f"{date_prefix}被采取限制高消费措施" + (f"（关联人员{person}）" if person else "")
    elif category == "股权冻结":
        target = clean_text(item.get("冻结股权标的企业"))
        core = f"{date_prefix}发生股权冻结" + (f"（标的{target}）" if target else "")
    elif category == "股权出质":
        pledgee = clean_text(item.get("质权人"))
        core = f"{date_prefix}发生股权出质登记" + (f"（质权人{pledgee}）" if pledgee else "")
    elif category in ("行政处罚", "环保处罚"):
        core = f"{date_prefix}受到{category}" + (f"（事由：{reason}）" if reason else "")
    elif category == "欠税公告":
        core = f"{date_prefix}发生欠税公告" + (f"（税种{reason}）" if reason else "")
    elif category == "破产重整":
        core = f"{date_prefix}涉及破产重整案件"
    elif category == "终本案件":
        core = f"{date_prefix}新增终本案件"
    elif category == "司法拍卖":
        lot = clean_text(item.get("拍品名称"))
        core = f"{date_prefix}涉及司法拍卖" + (f"（拍品{lot}）" if lot else "")
    else:
        core = f"{date_prefix}发生{category}" + (f"（{reason or title}）" if (reason or title) else "")

    if details:
        sentence = f"{core}（{'，'.join(details)}）"
    else:
        sentence = core
    return clean_text(sentence)


def extract_risk_events(
    envelope: dict[str, Any] | None,
    company_name: str,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Parse, filter, deduplicate, and classify risk events from get_enterprise_risk."""
    if not isinstance(envelope, dict) or envelope.get("状态码") != "查询成功":
        return {
            "events": [],
            "category_counts": {},
            "judicial_count": 0,
            "operation_count": 0,
            "total_amount_wan": 0.0,
            "raw_counts": {},
        }
    data = envelope.get("数据") or {}
    raw_counts = data.get("分类计数") or {}
    detail_map = data.get("明细") or {}

    seen_keys: set[tuple[str, str, str]] = set()
    same_day_bucket: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    for category, rows in detail_map.items():
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            ev_date = _parse_iso_date(
                row.get("日期")
                or row.get("发布日期")
                or row.get("立案日期")
                or row.get("开庭日期")
                or row.get("处罚日期")
                or row.get("登记日期")
                or row.get("公示日期")
            )
            if ev_date and not _in_period(ev_date, start_date, end_date):
                continue
            case_no = clean_text(
                row.get("案号") or row.get("决定文书号") or row.get("执行通知书文号") or row.get("登记编号")
            )
            title = clean_text(row.get("标题") or row.get("文书名称") or row.get("案由"))
            dedup_key = (category, ev_date, case_no or title[:40])
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            raw_amt = (
                row.get("执行标的（万元）")
                or row.get("案件金额（万元）")
                or row.get("处罚金额（万元）")
                or row.get("出质股权数额（万元）")
                or row.get("金额（万元）")
                or row.get("股权数额")
            )
            amt_dec = parse_decimal(raw_amt)
            if amt_dec is None and row.get("欠税余额（元）"):
                yuan = parse_decimal(row.get("欠税余额（元）"))
                if yuan is not None:
                    amt_dec = yuan / Decimal("10000")

            group = "operation" if category in ALL_OPERATION_KEYS else "judicial"
            role = clean_text(row.get("案件身份") or row.get("状态"))
            sentence = _build_risk_sentence(company_name, category, row)
            same_day_bucket[(category, ev_date)].append(
                {
                    "date": ev_date,
                    "category": category,
                    "group": group,
                    "case_no": case_no,
                    "role": role,
                    "amount_wan": float(amt_dec) if amt_dec is not None else 0.0,
                    "sentence": sentence,
                }
            )

    # Merge same-day same-category multi-records cleanly without process tags.
    merged_events: list[dict[str, Any]] = []
    category_counts: Counter[str] = Counter()
    total_amt = Decimal("0")

    for (category, ev_date), items in same_day_bucket.items():
        category_counts[category] += len(items)
        for it in items:
            if it["amount_wan"] > 0:
                total_amt += Decimal(str(it["amount_wan"]))
        if len(items) == 1:
            merged_events.append(items[0])
        else:
            sum_amt = sum(Decimal(str(it["amount_wan"])) for it in items)
            amt_str = _fmt_wan(sum_amt)
            case_nos = [it["case_no"] for it in items if it["case_no"] and it["case_no"] != "-"]
            date_prefix = _fmt_cn_date(ev_date) if ev_date else "本期"
            parts = [f"{date_prefix}发生{len(items)}起{category}"]
            if amt_str:
                parts.append(f"合计涉及金额{amt_str}")
            if case_nos:
                parts.append(f"含案号{case_nos[0]}等")
            merged_events.append(
                {
                    "date": ev_date,
                    "category": category,
                    "group": items[0]["group"],
                    "case_no": case_nos[0] if case_nos else "",
                    "role": items[0]["role"],
                    "amount_wan": float(sum_amt),
                    "count": len(items),
                    "sentence": "，".join(parts),
                }
            )

    merged_events.sort(key=lambda x: (x["date"] or "", x["amount_wan"]), reverse=True)
    judicial_count = sum(v for k, v in category_counts.items() if k not in ALL_OPERATION_KEYS)
    operation_count = sum(v for k, v in category_counts.items() if k in ALL_OPERATION_KEYS)

    return {
        "events": merged_events,
        "category_counts": dict(category_counts),
        "judicial_count": judicial_count,
        "operation_count": operation_count,
        "total_amount_wan": float(total_amt),
        "raw_counts": raw_counts,
    }


def extract_change_events(
    envelope: dict[str, Any] | None,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]]:
    """Extract period-filtered business registration changes and classify capital direction."""
    if not isinstance(envelope, dict) or envelope.get("状态码") != "查询成功":
        return []
    rows = (envelope.get("数据") or {}).get("变更记录") or []
    events: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        ev_date = _parse_iso_date(row.get("变更日期"))
        if not ev_date or not _in_period(ev_date, start_date, end_date):
            continue
        ctype = clean_text(row.get("变更类型"))
        before = clean_text(row.get("变更前"))
        after = clean_text(row.get("变更后"))
        key = (ev_date, ctype[:20])
        if key in seen:
            continue
        seen.add(key)

        direction = "neutral"
        tag = ctype.split("(")[0].strip() or "工商变更"
        if "注册资本" in ctype or "注册资金" in ctype:
            b_amt = parse_decimal(before)
            a_amt = parse_decimal(after)
            if b_amt is not None and a_amt is not None:
                if a_amt < b_amt:
                    direction = "negative"
                    tag = "注册资本减少"
                    sentence = f"{_fmt_cn_date(ev_date)}发生注册资本减少，由{_fmt_wan(b_amt)}变更为{_fmt_wan(a_amt)}"
                elif a_amt > b_amt:
                    direction = "positive"
                    tag = "注册资本增加"
                    sentence = f"{_fmt_cn_date(ev_date)}完成增资，注册资本由{_fmt_wan(b_amt)}增至{_fmt_wan(a_amt)}"
                else:
                    sentence = f"{_fmt_cn_date(ev_date)}发生注册资本变更"
            else:
                sentence = f"{_fmt_cn_date(ev_date)}发生{tag}"
        elif "法定代表人" in ctype or "负责人" in ctype:
            direction = "watch"
            tag = "法定代表人变更"
            if before and after and before != after:
                sentence = f"{_fmt_cn_date(ev_date)}法定代表人由{before}变更为{after}"
            else:
                sentence = f"{_fmt_cn_date(ev_date)}发生法定代表人备案变更"
        elif "股东" in ctype or "投资人" in ctype:
            direction = "watch"
            tag = "股东变更"
            sentence = f"{_fmt_cn_date(ev_date)}发生股东结构变更"
        elif "高管" in ctype or "高级管理人员" in ctype:
            tag = "高管变更"
            sentence = f"{_fmt_cn_date(ev_date)}发生董监高备案变更"
        else:
            sentence = f"{_fmt_cn_date(ev_date)}发生{tag}"

        events.append(
            {
                "date": ev_date,
                "tag": tag,
                "direction": direction,
                "before": before[:120],
                "after": after[:120],
                "sentence": clean_text(sentence),
            }
        )
    events.sort(key=lambda x: x["date"], reverse=True)
    return events


def _title_dedup_key(title: str) -> str:
    cleaned = re.sub(r"[\s\W_]+", "", title.lower())
    return cleaned[:18]


def _calibrate_opinion_sentiment(title: str, event_type: str, sentiment: str) -> tuple[str, bool]:
    """Fix known MCP sentiment mislabeling (e.g., capital increase marked as 负面)."""
    is_cap_increase = (
        ("增资" in title or "注册资本增至" in title or "注册资本增加" in title)
        and "减资" not in title
        and "减少注册资本" not in title
    )
    if sentiment == "负面" and is_cap_increase:
        return "正面", True
    if sentiment == "负面" and "增减资" in event_type and ("工商信息发生变更" in title):
        return "中性", True
    return sentiment or "中性", False


def extract_opinion_events(
    envelope: dict[str, Any] | None,
    start_date: str,
    end_date: str,
) -> dict[str, Any]:
    """Parse, deduplicate, and calibrate company opinion events."""
    if not isinstance(envelope, dict) or envelope.get("状态码") != "查询成功":
        return {"events": [], "positive": 0, "neutral": 0, "negative": 0, "calibrated_count": 0}
    rows = envelope.get("舆情列表") or (envelope.get("数据") or {}).get("舆情事件") or []
    events: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    calibrated_count = 0

    for row in rows:
        if not isinstance(row, dict):
            continue
        pub_date = _parse_iso_date(row.get("发布时间"))
        if pub_date and not _in_period(pub_date, start_date, end_date):
            continue
        title = clean_text(row.get("标题") or row.get("舆情标题"))
        if not title:
            continue
        key = (pub_date, _title_dedup_key(title))
        if key in seen_keys:
            continue
        seen_keys.add(key)

        ev_type = clean_text(row.get("事件类型"))
        raw_sent = clean_text(row.get("情感倾向") or row.get("情绪类型")).replace("舆情", "")
        sentiment, calibrated = _calibrate_opinion_sentiment(title, ev_type, raw_sent)
        if calibrated:
            calibrated_count += 1
        importance = clean_text(row.get("情感重要度") or "一星")
        sentence = f"{_fmt_cn_date(pub_date)}{title}" if pub_date else title
        events.append(
            {
                "date": pub_date,
                "title": title,
                "event_type": ev_type,
                "sentiment": sentiment,
                "importance": importance,
                "sentence": clean_text(sentence),
            }
        )

    events.sort(key=lambda x: (x["date"] or "", x["sentiment"] == "负面"), reverse=True)
    return {
        "events": events,
        "positive": sum(1 for e in events if e["sentiment"] == "正面"),
        "neutral": sum(1 for e in events if e["sentiment"] == "中性"),
        "negative": sum(1 for e in events if e["sentiment"] == "负面"),
        "calibrated_count": calibrated_count,
    }


WEB_SOURCE_MAP: tuple[tuple[str, str], ...] = (
    ("gov.cn", "政府官网"),
    ("eastmoney.com", "东方财富"),
    ("cls.cn", "财联社"),
    ("stcn.com", "证券时报"),
    ("cs.com.cn", "中证网"),
    ("cnstock.com", "上海证券报"),
    ("xinhuanet.com", "新华网"),
    ("news.cn", "新华网"),
    ("people.com.cn", "人民网"),
    ("caixin.com", "财新"),
    ("36kr.com", "36氪"),
    ("yicai.com", "第一财经"),
    ("21jingji.com", "21世纪经济报道"),
    ("nbd.com.cn", "每日经济新闻"),
    ("10jqka.com.cn", "同花顺"),
    ("sina.com.cn", "新浪财经"),
    ("qq.com", "腾讯新闻"),
    ("thepaper.cn", "澎湃新闻"),
)
URL_RE = re.compile(r"https?://\S+|www\.[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\S*")
WEB_NOISE_RE = re.compile(r"查看PDF原文|点击查看原文|阅读原文|免责声明.*$|分享到[:：].*$")


def _map_web_source(hostname: str) -> str:
    host = (hostname or "").lower().strip()
    for suffix, label in WEB_SOURCE_MAP:
        if suffix in host:
            return label
    return host or "公开资讯"


def _clean_web_snippet(text: str, max_chars: int = 160) -> str:
    cleaned = re.sub(r"[#▎▌▍▍\*`>]+", " ", str(text or ""))
    cleaned = URL_RE.sub("", cleaned)
    cleaned = WEB_NOISE_RE.sub("", cleaned)
    cleaned = clean_text(cleaned)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip("，,、；; ") + "…"
    return cleaned


def extract_web_news(
    raw_result: Any,
    *,
    max_items: int = 3,
    max_summary_chars: int = 160,
) -> list[dict[str, str]]:
    """Parse and clean search_pro MCP results into compact, URL-free news highlights."""
    payload: dict[str, Any] | None = None
    if isinstance(raw_result, dict):
        if isinstance(raw_result.get("pages"), list):
            payload = raw_result
        elif isinstance(raw_result.get("content"), list):
            for block in raw_result["content"]:
                if isinstance(block, dict) and isinstance(block.get("text"), str):
                    try:
                        parsed = json.loads(block["text"])
                        if isinstance(parsed, dict) and isinstance(parsed.get("pages"), list):
                            payload = parsed
                            break
                    except ValueError:
                        continue
    if not payload:
        return []

    items: list[dict[str, str]] = []
    seen_titles: set[str] = set()
    for page in payload.get("pages") or []:
        if not isinstance(page, dict):
            continue
        title = clean_text(URL_RE.sub("", str(page.get("title") or "")))
        if not title or len(title) < 6:
            continue
        tkey = _title_dedup_key(title)
        if tkey in seen_titles:
            continue
        seen_titles.add(tkey)

        snippet = _clean_web_snippet(page.get("snippet") or "", max_chars=max_summary_chars)
        if not snippet:
            continue
        source = _map_web_source(str(page.get("hostname") or ""))
        items.append({"title": title[:80], "source": source, "summary": snippet})
        if len(items) >= max_items:
            break
    return items


def map_industry_group(sub_industry: str, tags: list[str] | None = None) -> str:
    """Map real sub-industry/tags to a clean macro industry section name."""
    probe = " ".join([sub_industry or "", *(tags or [])])
    for macro, keywords in INDUSTRY_MACRO_RULES:
        if any(k.lower() in probe.lower() for k in keywords):
            return macro
    return sub_industry or "其他行业"


def build_company_record(
    *,
    company_name: str,
    credit_code: str,
    basic_env: dict[str, Any] | None,
    tags_env: dict[str, Any] | None,
    risk_env: dict[str, Any] | None,
    change_env: dict[str, Any] | None,
    opinion_env: dict[str, Any] | None,
    start_date: str,
    end_date: str,
    deep_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble one normalized company record from raw MCP envelopes."""
    name = clean_company_name(company_name)
    basic = (basic_env or {}).get("数据") if isinstance(basic_env, dict) and basic_env.get("状态码") == "查询成功" else {}
    tags = (tags_env or {}).get("数据") if isinstance(tags_env, dict) and tags_env.get("状态码") == "查询成功" else {}
    if not isinstance(basic, dict):
        basic = {}
    if not isinstance(tags, dict):
        tags = {}

    std_name = clean_company_name(basic.get("企业名称") or name)
    std_code = clean_text(basic.get("统一社会信用代码") or credit_code)
    province = clean_text(basic.get("所属省"))
    city = clean_text(basic.get("所属市"))
    district = clean_text(basic.get("所属区县"))

    xinhua_tags = [clean_text(x) for x in (tags.get("所属新华产业") or []) if clean_text(x)]
    gb_tags = [clean_text(x) for x in (tags.get("所属国标产业") or []) if clean_text(x)]
    gb_basic = clean_text(basic.get("行业代码中文"))
    sub_industry = xinhua_tags[0] if xinhua_tags else (gb_basic or (gb_tags[0] if gb_tags else "未分类"))
    industry_group = map_industry_group(sub_industry, xinhua_tags[:3] + gb_tags[:2])

    risk_info = extract_risk_events(risk_env, std_name, start_date, end_date)
    change_events = extract_change_events(change_env, start_date, end_date)
    opinion_info = extract_opinion_events(opinion_env, start_date, end_date)

    # Risk score computation
    score = 0.0
    for cat, cnt in risk_info["category_counts"].items():
        if cat in JUDICIAL_HIGH:
            score += JUDICIAL_HIGH[cat] * min(cnt, 5)
        elif cat in OPERATION_RISK:
            score += OPERATION_RISK[cat] * min(cnt, 5)
        elif cat in JUDICIAL_GENERAL:
            score += JUDICIAL_GENERAL[cat] * min(cnt, 8)
        else:
            score += 2.0 * min(cnt, 5)
    if risk_info["total_amount_wan"] >= 1000:
        score += 8.0
    elif risk_info["total_amount_wan"] >= 100:
        score += 4.0
    for ch in change_events:
        if ch["direction"] == "negative":
            score += 15.0
        elif ch["direction"] == "watch":
            score += 4.0
    for op in opinion_info["events"]:
        if op["sentiment"] == "负面":
            if "三" in op["importance"]:
                score += 8.0
            elif "二" in op["importance"]:
                score += 5.0
            else:
                score += 2.0

    has_high_risk = any(k in JUDICIAL_HIGH or k in ("经营异常", "欠税公告", "行政处罚", "环保处罚") for k in risk_info["category_counts"])
    has_cap_reduction = any(ch["tag"] == "注册资本减少" for ch in change_events)

    if score >= 25 or has_high_risk or has_cap_reduction:
        risk_level = "高"
    elif score >= 8 or risk_info["judicial_count"] + risk_info["operation_count"] >= 2 or opinion_info["negative"] >= 1:
        risk_level = "中"
    else:
        risk_level = "低"

    if score >= 12 or has_high_risk or has_cap_reduction or opinion_info["negative"] >= 2:
        signal = "重点关注"
    elif (
        opinion_info["positive"] >= 1
        or any(ch["direction"] == "positive" for ch in change_events)
    ):
        signal = "积极信号"
    else:
        signal = "平稳"

    # Build period dynamic sentences (facts only, no labels/tags).
    dynamic_sentences: list[str] = []
    for ev in risk_info["events"][:4]:
        dynamic_sentences.append(ev["sentence"])
    for ch in change_events[:3]:
        dynamic_sentences.append(ch["sentence"])
    for op in opinion_info["events"][:3]:
        if op["sentence"] not in dynamic_sentences:
            dynamic_sentences.append(op["sentence"])
    has_dynamics = bool(dynamic_sentences)

    # Separate classification counts summary (never mixing patents into litigation).
    count_parts: list[str] = []
    for cat, cnt in sorted(risk_info["category_counts"].items(), key=lambda x: -x[1]):
        count_parts.append(f"{cat}{cnt}条")
    if change_events:
        count_parts.append(f"工商变更{len(change_events)}条")
    if opinion_info["events"]:
        count_parts.append(
            f"舆情{len(opinion_info['events'])}条（负面{opinion_info['negative']}条、正面{opinion_info['positive']}条）"
        )

    record: dict[str, Any] = {
        "name": std_name,
        "credit_code": std_code,
        "province": province,
        "city": city,
        "district": district,
        "region_label": "".join(x for x in (province, city if city != province else "", district) if x) or "未披露",
        "sub_industry": sub_industry,
        "industry_group": industry_group,
        "registered_capital": clean_text(basic.get("注册资本")) or "未披露",
        "established_date": _parse_iso_date(basic.get("成立日期")) or "未披露",
        "status": clean_text(basic.get("经营状态")) or "未披露",
        "legal_rep": clean_text(basic.get("法人")) or "未披露",
        "scale": clean_text(basic.get("企业规模")) or "未披露",
        "business_scope": clean_text(basic.get("经营范围"))[:240],
        "tech_tags": [clean_text(x) for x in (tags.get("科技标签") or []) if clean_text(x)][:5],
        "risk_tags": [clean_text(x) for x in (tags.get("风险标签") or []) if clean_text(x)][:5],
        "risk_score": round(score, 1),
        "risk_level": risk_level,
        "signal": signal,
        "risk": risk_info,
        "changes": change_events,
        "opinion": opinion_info,
        "has_dynamics": has_dynamics,
        "dynamic_summary": "；".join(dynamic_sentences[:5]) if dynamic_sentences else "",
        "count_summary": "，".join(count_parts) if count_parts else "本期无新增风险及重大变更记录",
    }
    if deep_bundle:
        record["deep"] = parse_deep_bundle(deep_bundle)
    return record


def parse_deep_bundle(deep_bundle: dict[str, Any]) -> dict[str, Any]:
    """Parse deep-dive MCP envelopes for a focus company."""
    out: dict[str, Any] = {
        "shareholders": [],
        "controller": "",
        "outbound_count": 0,
        "outbound_top": [],
        "financing_recent": [],
        "ip_counts": {},
        "opinion_hotwords": [],
    }
    sh_env = deep_bundle.get("shareholders")
    if isinstance(sh_env, dict) and sh_env.get("状态码") == "查询成功":
        sdata = sh_env.get("数据") or {}
        rows = sdata.get("工商登记股东") or sdata.get("上市公告股东") or []
        for row in rows[:10]:
            if not isinstance(row, dict):
                continue
            cap = clean_text(row.get("认缴出资额"))
            unit = clean_text(row.get("认缴出资额单位"))
            cap_str = _fmt_wan(parse_decimal(f"{cap}{unit}")) if cap else "未披露"
            out["shareholders"].append(
                {
                    "name": clean_text(row.get("股东名称")) or "未披露",
                    "type": clean_text(row.get("股东类型")) or "未披露",
                    "ratio": clean_text(row.get("持股比例")) or "未披露",
                    "subscribed": cap_str or "未披露",
                    "date": _parse_iso_date(row.get("认缴出资日期")) or "未披露",
                }
            )

    ctrl_env = deep_bundle.get("controller")
    if isinstance(ctrl_env, dict) and ctrl_env.get("状态码") == "查询成功":
        cdata = ctrl_env.get("数据") or {}
        ctrls = cdata.get("实际控制人") or cdata.get("实控人") or []
        if isinstance(ctrls, list) and ctrls:
            names = [clean_text(x.get("名称") if isinstance(x, dict) else x) for x in ctrls]
            out["controller"] = "、".join(n for n in names if n)
        elif isinstance(ctrls, str):
            out["controller"] = clean_text(ctrls)

    if not out["controller"]:
        gr_env = deep_bundle.get("graphy")
        if isinstance(gr_env, dict) and gr_env.get("状态码") == "查询成功":
            for rel in (gr_env.get("数据") or {}).get("关系列表") or []:
                if rel.get("关系名称") == "实际控制人":
                    objs = rel.get("关联对象") or []
                    out["controller"] = "、".join(clean_text(o.get("名称")) for o in objs if clean_text(o.get("名称")))
                    break

    ob_env = deep_bundle.get("outbound")
    if isinstance(ob_env, dict) and ob_env.get("状态码") == "查询成功":
        odata = ob_env.get("数据") or {}
        out["outbound_count"] = int(odata.get("总数") or 0)
        for row in (odata.get("被投企业列表") or [])[:5]:
            if not isinstance(row, dict):
                continue
            ratio = row.get("持股比例")
            ratio_str = f"{float(ratio) * 100:.1f}%" if isinstance(ratio, (int, float)) and ratio <= 1 else (str(ratio) if ratio else "未披露")
            cap = _fmt_wan(parse_decimal(row.get("被投企业注册资本（万元）"))) or "未披露"
            out["outbound_top"].append(
                {
                    "name": clean_company_name(row.get("被投企业名称")),
                    "ratio": ratio_str,
                    "capital": cap,
                    "established": _parse_iso_date(row.get("成立日期")) or "未披露",
                    "status": clean_text(row.get("企业状态")) or "存续",
                }
            )

    fin_env = deep_bundle.get("financing")
    if isinstance(fin_env, dict) and fin_env.get("状态码") == "查询成功":
        fdata = fin_env.get("数据") or {}
        frows = fdata.get("列表") or fdata.get("融资明细") or []
        if isinstance(frows, list):
            for row in frows[:3]:
                if isinstance(row, dict):
                    out["financing_recent"].append(
                        {
                            "date": _parse_iso_date(row.get("融资日期") or row.get("公告日期")),
                            "round": clean_text(row.get("融资轮次") or row.get("融资类型")),
                            "amount": _fmt_wan(parse_decimal(row.get("融资金额（万元）") or row.get("金额"))) or "未披露",
                        }
                    )

    ip_env = deep_bundle.get("ip")
    if isinstance(ip_env, dict) and ip_env.get("状态码") == "查询成功":
        counts = (ip_env.get("数据") or {}).get("分类计数") or {}
        if isinstance(counts, dict):
            out["ip_counts"] = {clean_text(k): int(v) for k, v in counts.items() if isinstance(v, (int, float))}

    oa_env = deep_bundle.get("opinion_analysis")
    if isinstance(oa_env, dict) and oa_env.get("状态码") == "查询成功":
        hot = oa_env.get("事件热词") or []
        out["opinion_hotwords"] = [
            f"{clean_text(x.get('热词'))}({x.get('数量')})"
            for x in hot[:6]
            if isinstance(x, dict) and clean_text(x.get("热词"))
        ]
    return out


def infer_dominant_region(companies: list[dict[str, Any]], explicit_regions: list[str] | None = None) -> str:
    if explicit_regions:
        return "、".join(explicit_regions)
    dist_counter: Counter[str] = Counter()
    city_counter: Counter[str] = Counter()
    for c in companies:
        if c.get("district"):
            label = f"{c.get('city') or c.get('province')}{c['district']}" if c.get("city") != c["district"] else c["district"]
            dist_counter[label] += 1
        elif c.get("city") or c.get("province"):
            city_counter[c.get("city") or c.get("province")] += 1
    if dist_counter:
        top, cnt = dist_counter.most_common(1)[0]
        if cnt >= max(1, len(companies) * 0.4):
            return top
    if city_counter:
        return city_counter.most_common(1)[0][0]
    if dist_counter:
        return dist_counter.most_common(1)[0][0]
    return "重点监测区域"


def tier_new_registered(total_count: int, sample_rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Classify new-registered companies into <100 / 100-1000 / >1000 tiers.

    In-Word appendix tables are capped at 30 rows so the rendered DOCX stays safely
    within the browser office-preview XML complexity budget (20,000 elements);
    larger lists are exported to a companion Excel file.
    """
    if total_count < 100:
        tier = "small"
        tier_label = "少量（<100家）"
    elif total_count <= 1000:
        tier = "medium"
        tier_label = "中量（100-1000家，分类统计+精选特写）"
    else:
        tier = "large"
        tier_label = "大量（>1000家，总体画像+精选名录+独立数据文件）"
    appendix_limit = min(total_count, 30)

    cleaned: list[dict[str, Any]] = []
    cap_buckets: Counter[str] = Counter()
    disclosed_capitals: list[Decimal] = []
    for row in sample_rows:
        if not isinstance(row, dict):
            continue
        name = clean_company_name(row.get("企业名称"))
        if not name:
            continue
        cap_raw = clean_text(row.get("注册资本"))
        cap_dec = parse_decimal(cap_raw)
        if cap_dec is not None:
            disclosed_capitals.append(cap_dec)
        if cap_dec is None:
            cap_buckets["未披露"] += 1
        elif cap_dec >= 5000:
            cap_buckets["5000万元及以上"] += 1
        elif cap_dec >= 1000:
            cap_buckets["1000万-5000万元"] += 1
        else:
            cap_buckets["1000万元以下"] += 1
        cleaned.append(
            {
                "name": name,
                "credit_code": clean_text(row.get("统一社会信用代码")),
                "established_date": _parse_iso_date(row.get("成立日期")) or "未披露",
                "registered_capital": _fmt_wan(cap_dec) or cap_raw or "未披露",
                "capital_wan": float(cap_dec) if cap_dec is not None else 0.0,
                "address": clean_text(row.get("注册地址")) or "未披露",
                "legal_rep": clean_text(row.get("法定代表人")) or "未披露",
                "nature": clean_text(row.get("企业性质")) or "未披露",
                "score": clean_text(row.get("价值评分")) or "",
            }
        )

    cleaned.sort(key=lambda x: (x["capital_wan"], float(x["score"] or 0)), reverse=True)
    capital_stats = None
    if disclosed_capitals:
        total = sum(disclosed_capitals)
        capital_stats = {
            "disclosed_count": len(disclosed_capitals),
            "total_wan": float(total),
            "mean_wan": float((total / len(disclosed_capitals)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "median_wan": float(median(disclosed_capitals)),
        }
    return {
        "total_count": total_count,
        "tier": tier,
        "tier_label": tier_label,
        "capital_distribution": dict(cap_buckets),
        "capital_stats": capital_stats,
        "spotlight": cleaned[:8],
        "appendix_rows": cleaned[:appendix_limit],
        "excel_rows": cleaned,
        "needs_excel_export": total_count > 30,
    }


def _compact_json_bytes(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def build_report_bundle(
    *,
    params: dict[str, Any],
    companies: list[dict[str, Any]],
    total_matched_count: int,
    effective_mode: str,
    focus_names: list[str],
    industry_backgrounds: dict[str, dict[str, Any]],
    new_registered: dict[str, Any] | None,
    unresolved_companies: list[str],
    failed_steps: list[dict[str, str]],
    web_search_used: bool = False,
    focus_web_highlights: dict[str, list[dict[str, str]]] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Build report-data.json, <=16KB editorial-input.json, and editorial.template.json."""
    dominant_region = infer_dominant_region(companies, params.get("regions"))
    start_date = params["start_date"]
    end_date = params["end_date"]
    report_title = params.get("report_title") or (
        f"{dominant_region}{params.get('industry') or '重点行业'}企业风险监测报告"
    )

    # Group by actual industry
    by_industry: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in companies:
        by_industry[c["industry_group"]].append(c)

    industry_sections: list[dict[str, Any]] = []
    for ind_name, members in sorted(by_industry.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        active_members = sorted(
            [m for m in members if m["has_dynamics"]],
            key=lambda x: (x["risk_score"], len(x["risk"]["events"]) + len(x["opinion"]["events"])),
            reverse=True,
        )
        bg = industry_backgrounds.get(ind_name) or {}
        industry_sections.append(
            {
                "industry": ind_name,
                "company_count": len(members),
                "active_count": len(active_members),
                "watch_count": sum(1 for m in members if m["signal"] == "重点关注"),
                "risk_event_total": sum(m["risk"]["judicial_count"] + m["risk"]["operation_count"] for m in members),
                "opinion_total": sum(len(m["opinion"]["events"]) for m in members),
                "active_table": [
                    {
                        "name": m["name"],
                        "sub_industry": m["sub_industry"],
                        "dynamics": m["dynamic_summary"],
                        "count_summary": m["count_summary"],
                        "risk_level": m["risk_level"],
                        "signal": m["signal"],
                    }
                    for m in active_members[:8]
                ],
                "policies": bg.get("policies") or [],
                "reports": bg.get("reports") or [],
                "web_news": bg.get("web_news") or [],
            }
        )

    focus_set = set(focus_names)
    focus_records = [c for c in companies if c["name"] in focus_set]
    focus_records.sort(key=lambda x: (focus_names.index(x["name"]) if x["name"] in focus_names else 999))

    signals_grouped = {
        "重点关注": [c for c in companies if c["signal"] == "重点关注"],
        "积极信号": [c for c in companies if c["signal"] == "积极信号"],
        "平稳": [c for c in companies if c["signal"] == "平稳"],
    }
    for k in signals_grouped:
        signals_grouped[k].sort(key=lambda x: x["risk_score"], reverse=True)

    overview = {
        "total_matched_count": total_matched_count,
        "scanned_count": len(companies),
        "effective_mode": effective_mode,
        "dominant_region": dominant_region,
        "industry_count": len(industry_sections),
        "active_company_count": sum(1 for c in companies if c["has_dynamics"]),
        "watch_count": len(signals_grouped["重点关注"]),
        "positive_count": len(signals_grouped["积极信号"]),
        "stable_count": len(signals_grouped["平稳"]),
        "judicial_risk_total": sum(c["risk"]["judicial_count"] for c in companies),
        "operation_risk_total": sum(c["risk"]["operation_count"] for c in companies),
        "change_total": sum(len(c["changes"]) for c in companies),
        "opinion_total": sum(len(c["opinion"]["events"]) for c in companies),
        "opinion_negative_total": sum(c["opinion"]["negative"] for c in companies),
        "opinion_positive_total": sum(c["opinion"]["positive"] for c in companies),
        "calibrated_opinion_count": sum(c["opinion"]["calibrated_count"] for c in companies),
        "region_distribution": dict(Counter(c["region_label"] for c in companies).most_common(10)),
        "industry_distribution": {s["industry"]: s["company_count"] for s in industry_sections},
    }

    report_data = {
        "meta": {
            "title": report_title,
            "period": f"{start_date} 至 {end_date}",
            "start_date": start_date,
            "end_date": end_date,
            "source_type": params["source_type"],
            "dominant_region": dominant_region,
            "effective_mode": effective_mode,
            "output_format": params.get("output_format", "docx_pdf"),
            "web_search_used": web_search_used,
        },
        "overview": overview,
        "industries": industry_sections,
        "focus_enterprises": focus_records,
        "signals": {
            label: [
                {
                    "name": c["name"],
                    "industry": c["industry_group"],
                    "sub_industry": c["sub_industry"],
                    "risk_level": c["risk_level"],
                    "count_summary": c["count_summary"],
                    "dynamic_summary": c["dynamic_summary"],
                }
                for c in rows[:20]
            ]
            for label, rows in signals_grouped.items()
        },
        "new_registered": new_registered,
        "all_companies": [
            {
                "name": c["name"],
                "credit_code": c["credit_code"],
                "region": c["region_label"],
                "industry": c["industry_group"],
                "sub_industry": c["sub_industry"],
                "registered_capital": c["registered_capital"],
                "risk_level": c["risk_level"],
                "signal": c["signal"],
            }
            for c in companies
        ],
        "gaps": {
            "unresolved_companies": unresolved_companies,
            "failed_steps": failed_steps,
        },
    }

    # Build compact <=16KB editorial-input.json
    editorial_input: dict[str, Any] = {
        "meta": report_data["meta"],
        "overview": overview,
        "scale_guidance": (
            f"当前匹配范围共 {total_matched_count} 家（超过 200 家），已采用整体画像与头部 {len(companies)} 家轻量扫描策略，可在文末引导用户按行业/区域收敛或点名重点深化。"
            if effective_mode == "overview"
            else ""
        ),
        "industries": [
            {
                "industry": s["industry"],
                "company_count": s["company_count"],
                "active_count": s["active_count"],
                "watch_count": s["watch_count"],
                "risk_event_total": s["risk_event_total"],
                "opinion_total": s["opinion_total"],
                "policies": [
                    f"{p.get('date', '')} {p.get('title', '')}（{p.get('org', '')}）"
                    for p in s["policies"][:3]
                ],
                "reports": [
                    f"{r.get('date', '')} {r.get('title', '')}（{r.get('org', '')}）"
                    for r in s["reports"][:2]
                ],
                "web_news": [
                    f"{w.get('source', '')}：{w.get('title', '')}——{w.get('summary', '')[:120]}"
                    for w in s["web_news"][:3]
                ],
                "active_companies": [
                    {
                        "name": row["name"],
                        "sub_industry": row["sub_industry"],
                        "count_summary": row["count_summary"],
                        "dynamics": row["dynamics"][:140],
                    }
                    for row in s["active_table"][:5]
                ],
            }
            for s in industry_sections[:8]
        ],
        "focus_enterprises": [
            {
                "name": c["name"],
                "industry": c["industry_group"],
                "sub_industry": c["sub_industry"],
                "region": c["region_label"],
                "registered_capital": c["registered_capital"],
                "risk_level": c["risk_level"],
                "count_summary": c["count_summary"],
                "dynamics": c["dynamic_summary"][:260],
                "controller": (c.get("deep") or {}).get("controller") or "未披露",
                "shareholders_top3": [
                    f"{s['name']}({s['ratio']})"
                    for s in ((c.get("deep") or {}).get("shareholders") or [])[:3]
                ],
                "outbound_count": (c.get("deep") or {}).get("outbound_count", 0),
                "outbound_top3": [
                    f"{o['name']}({o['ratio']})"
                    for o in ((c.get("deep") or {}).get("outbound_top") or [])[:3]
                ],
                "ip_counts": (c.get("deep") or {}).get("ip_counts") or {},
                "web_highlights": [
                    f"{w.get('source', '')}：{w.get('title', '')}——{w.get('summary', '')[:100]}"
                    for w in ((focus_web_highlights or {}).get(c["name"]) or [])[:2]
                ],
            }
            for c in focus_records
        ],
        "signals_preview": {
            "重点关注": [
                {"name": c["name"], "count_summary": c["count_summary"], "dynamics": c["dynamic_summary"][:100]}
                for c in signals_grouped["重点关注"][:8]
            ],
            "积极信号": [
                {"name": c["name"], "count_summary": c["count_summary"], "dynamics": c["dynamic_summary"][:80]}
                for c in signals_grouped["积极信号"][:6]
            ],
            "平稳_count": len(signals_grouped["平稳"]),
        },
        "new_registered": (
            {
                "total_count": new_registered["total_count"],
                "tier": new_registered["tier"],
                "tier_label": new_registered["tier_label"],
                "capital_distribution": new_registered["capital_distribution"],
                "capital_stats": new_registered.get("capital_stats"),
                "spotlight": [
                    f"{r['name']}（{r['established_date']}，{r['registered_capital']}）"
                    for r in new_registered["spotlight"][:6]
                ],
            }
            if new_registered
            else None
        ),
        "gaps": {
            "unresolved_count": len(unresolved_companies),
            "unresolved_sample": unresolved_companies[:5],
            "failed_step_count": len(failed_steps),
        },
    }

    # Progressive size guard to guarantee <= 16KB
    for max_dyn in (180, 120, 80, 50):
        if _compact_json_bytes(editorial_input) <= EDITORIAL_INPUT_MAX_BYTES:
            break
        for ind in editorial_input["industries"]:
            ind["policies"] = ind["policies"][:2]
            ind["reports"] = ind["reports"][:2]
            ind["web_news"] = [w[: max_dyn + 20] for w in (ind.get("web_news") or [])[:2]]
            for ac in ind["active_companies"]:
                ac["dynamics"] = ac["dynamics"][:max_dyn]
        for fc in editorial_input["focus_enterprises"]:
            fc["dynamics"] = fc["dynamics"][: max_dyn + 40]
            fc["web_highlights"] = [w[:max_dyn] for w in (fc.get("web_highlights") or [])[:1]]
        for key in ("重点关注", "积极信号"):
            editorial_input["signals_preview"][key] = editorial_input["signals_preview"][key][:5]
            for item in editorial_input["signals_preview"][key]:
                item["dynamics"] = item["dynamics"][:max_dyn]

    # Build editorial.template.json
    editorial_template: dict[str, Any] = {
        "overview_summary": "填写2-3句总体监测判断（概括风险特征、舆情特征与核心预警方向，附关键数据）",
        "industries": [
            {
                "industry": s["industry"],
                "industry_trend": "【行业动态】融合当期政策、研报与联网行业新闻写1段趋势背景（须含驱动因素及至少1个当期具体数据或具名事件，禁用来源括号与裸链接）",
                "local_dynamics": "【区内动态】落到本集合该行业企业本期实际动态、风险研判与对区域的影响（与其他行业结论互不雷同）",
                "table_judgments": {
                    row["name"]: "分类计数+经营含义判断（专利不计入涉诉，互不雷同）"
                    for row in s["active_table"][:8]
                },
            }
            for s in industry_sections
        ],
        "focus_enterprises": [
            {
                "name": c["name"],
                "business_layout": "基于对外投资、实控人与主营方向写1段业务布局点评",
                "risk_analysis": {
                    "event_restore": "①事件还原：写清具体时间、事件、金额/案号（禁止'上述事件'指代）",
                    "impact": "②影响判断：明确影响企业营收/现金流/授信/合规等哪项能力",
                    "transmission": "③传导路径：写清对产业链、订单、营收或区域就业的传导链与窗口期",
                    "action": "④处置建议：给出可执行监测或应对动作",
                },
            }
            for c in focus_records
        ],
        "signal_judgments": {
            "重点关注": {
                c["name"]: "影响方向 + 具体建议动作"
                for c in signals_grouped["重点关注"][:10]
            },
            "积极信号": {
                c["name"]: "正向影响方向 + 跟进建议"
                for c in signals_grouped["积极信号"][:6]
            },
        },
        "new_registered_summary": (
            "填写1段新注册企业增量特征与重点主体点评"
            if new_registered
            else ""
        ),
        "overall_judgment": "填写总体研判与后续分优先级监测建议（含重点预警与放量/承压窗口判断）",
    }

    return report_data, editorial_input, editorial_template
