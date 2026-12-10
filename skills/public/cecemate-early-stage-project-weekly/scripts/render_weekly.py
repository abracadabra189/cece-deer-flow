"""Render a validated, self-contained weekly report from report-data.json and optional editorial.json."""

from __future__ import annotations

import argparse
import base64
from collections import Counter
from datetime import date
from decimal import Decimal
from hashlib import sha256
from html import escape
from itertools import groupby
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from weekly_brief import (
    DEFAULT_ROUNDS,
    RELATIONS,
    aggregates,
    amount_alerts,
    classify,
    clean_industry_label,
    display_amount,
    metric_facts,
)
from weekly_checks import check_editorial_compliance, format_violations

SKILL = Path(__file__).resolve().parents[1]
VISUALS = SKILL / "assets/visuals"
BRAND = SKILL.parent / "cecemate-format"
EMPTY = "本期无符合口径的记录。"


def read(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)


def h(value) -> str:
    return escape(str(value if value is not None else "未公开"))


def amount(value) -> str:
    return display_amount(Decimal(str(value)) if value not in (None, "") else None)


def paragraphs(items) -> str:
    return "".join(f"<p>{h(item)}</p>" for item in items if str(item).strip())


def key_values(rows, classes: str = "") -> str:
    body = "".join(f'<tr><td class="lb">{h(label)}</td><td>{h(value)}</td></tr>' for label, value in rows)
    return f'<table class="kv {classes}"><tbody>{body}</tbody></table>'


def table(style: str, columns, rows) -> str:
    head = "".join(f"<th>{h(x)}</th>" for x in columns)
    body = "".join("<tr>" + "".join(f"<td>{h(x)}</td>" for x in row) + "</tr>" for row in rows)
    if not body:
        body = f'<tr><td colspan="{len(columns)}">{EMPTY}</td></tr>'
    return f'<div class="tbl-wrap"><table class="tbl {style}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def section(style: str, title: str, body: str) -> str:
    return f'<section class="sec {style}"><h2 class="sec-title">{title}</h2>{body or EMPTY}</section>'


def badge(number: int) -> str:
    return f'<span class="bn"><span class="bn-e" aria-hidden="true"></span><span class="bn-num">{number:02}</span></span>'


def investors_text(row: dict) -> str:
    names = row.get("investors") or []
    return "、".join(names[:3]) + (f" 等 {len(names)} 家" if len(names) > 3 else "") if names else "未公开"


def node_ranking(groups: list[dict]) -> str:
    headers = ("序号", "产业节点", "融资金额", "金额对比", "事件数")
    rows = []
    top_amt = Decimal(str(groups[0]["amount_wan"])) if groups and groups[0].get("amount_wan") else Decimal(0)
    for rank, group in enumerate(groups[:10], 1):
        amt_wan = Decimal(str(group["amount_wan"]))
        width = (amt_wan * 100 / top_amt) if top_amt else Decimal(0)
        cls = f"rank medal m{rank}" if rank <= 3 else "rank"
        rows.append(
            f'<tr><td><span class="{cls}">{rank}</span></td><td>{h(group["name"])}</td>'
            f'<td>{h(amount(amt_wan))}</td><td><div class="bar" aria-label="榜首的 {width:.2f}%">'
            f'<i style="width:{width:.2f}%"></i></div></td><td class="count">{group["event_count"]} 起</td></tr>'
        )
    body = "".join(rows) or '<tr><td colspan="5">暂无已归属且披露金额的节点。</td></tr>'
    return (
        '<div class="tbl-wrap"><table class="tbl top10"><thead><tr>'
        + "".join(f"<th>{name}</th>" for name in headers)
        + f"</tr></thead><tbody>{body}</tbody></table></div>"
    )


def event_tables(events: list[dict], verified_controllers: dict[str, str]) -> str:
    def order(row):
        money = row.get("amount_wan")
        return row["industry_chain"], money is None, -Decimal(str(money or "0"))

    groups = []
    index = 0
    for chain, members in groupby(sorted(events, key=order), key=lambda r: r["industry_chain"]):
        rows = []
        for r in members:
            index += 1
            verified = verified_controllers.get(r["company_name"])
            reported = r.get("reported_controller")
            controller_cell = verified or (f"{reported}（待核）" if reported else "未公开")
            rows.append(
                (
                    index,
                    r["company_name"],
                    r["finance_round"],
                    r["amount_display"],
                    r["industry_node"] or "待核",
                    controller_cell,
                    investors_text(r),
                    r["city"],
                )
            )
        groups.append(
            '<div class="industry-group">'
            f'<h3 class="group"><span class="g-ic" aria-hidden="true"></span>{h(chain)}</h3>'
            + table(
                "wk",
                ["序号", "项目", "轮次", "金额", "产业节点", "实控人", "投资机构", "地区"],
                rows,
            )
            + "</div>"
        )
    return "".join(groups)


def _strip_md(text: str) -> str:
    """Strip inline Markdown markers (**, __, `, leading # headings) so raw syntax never leaks into HTML."""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"^\s*#{1,6}\s+", "", s)
    return s.replace("**", "").strip(" \u3000")


def _resolve_editorial_text(text, facts: dict[str, str], structured: bool, field_name: str) -> str:
    def resolve(match):
        if match[1] not in facts:
            raise ValueError(f"{field_name} 文案统计引用不存在：{match[1]}")
        return facts[match[1]]

    if not isinstance(text, str):
        raise ValueError(f"{field_name} 的条目须为文本")
    text = _strip_md(text)
    if structured and re.search(r"(?:均值|中位数|平均(?:金额)?)[为约是\s]*(?:人民币)?\d+(?:\.\d+)?\s*(?:亿|万)元", text):
        raise ValueError(f"{field_name} 本期汇总均值和中位数请引用 {{{{metric:disclosed}}}}、{{{{metric:after_top1}}}} 或 {{{{metric:after_top3}}}}")
    if structured:
        for match in re.finditer(r"(\d{4}-\d{2}-\d{2})\s*[（(]?\s*(?:星期|周)([一二三四五六日天])", text):
            weekday = "一二三四五六日"[date.fromisoformat(match[1]).weekday()]
            if weekday != match[2].replace("天", "日"):
                raise ValueError(f"{field_name} 日期与星期不一致，请核对或引用 {{{{metric:period}}}}")
        week = re.search(r"(?:周|星期)([一二三四五六日天])\s*(?:至|到|[–—-])\s*(?:周|星期)([一二三四五六日天])", text)
        if week and re.search(r"本期|本周|统计区间|统计期间|自然周", text):
            expected = re.findall(r"（周(.)）", facts["period"])
            if [d.replace("天", "日") for d in week.groups()] != expected:
                raise ValueError(f"{field_name} 报告周期与星期不一致，请引用 {{{{metric:period}}}}")
    return re.sub(r"\{\{metric:([^{}]+)\}\}", resolve, text)


def _split_long_insight_title(title: str, max_len: int = 28) -> tuple[str, str]:
    """If an insight title exceeds max_len, split cleanly at punctuation so overflow moves into 现象."""
    if len(title) <= max_len:
        return title, ""
    for sep_re in (r"[。；;]", r"[，,：:、]"):
        for m in re.finditer(sep_re, title):
            if 6 <= m.start() <= max_len:
                head = title[: m.start()].strip(" \u3000：:；;，,")
                tail = title[m.end() :].strip(" \u3000")
                if head:
                    return head, tail
    return title, ""


def insight_cards(lines: list[str]) -> str:
    cards = []
    for i, line in enumerate(lines, 1):
        cleaned = _strip_md(line)
        parts = re.split(r"(现象|解读|线索)[：:]", cleaned)
        title = _strip_md(parts[0]).strip(" \u3000\n：:；;*")
        rows = [(label, _strip_md(value).strip(" \u3000\n；;")) for label, value in zip(parts[1::2], parts[2::2])]
        if not rows:
            title, rows = "", [("现象", cleaned)]
        elif len(title) > 28:
            short_title, overflow = _split_long_insight_title(title, max_len=28)
            title = short_title
            if overflow:
                for idx, (lbl, val) in enumerate(rows):
                    if lbl == "现象":
                        rows[idx] = (lbl, f"{overflow}；{val}" if val else overflow)
                        break
                else:
                    rows.insert(0, ("现象", overflow))
        heading = f"<h3>{h(title)}</h3>" if title else ""
        cards.append(f'<div class="insight"><div class="insight-h">{badge(i)}{heading}</div>{key_values(rows, "insight-kv")}</div>')
    return "".join(cards)


def _collect_editorial_errors(
    notes: dict,
    facts: dict[str, str],
    events: list[dict],
    proj_by_name: dict[str, dict],
) -> list[str]:
    """Collect all structural, metric-placeholder, and compliance errors in one pass to prevent multi-turn retry loops."""
    errors: list[str] = []

    ed_projects = notes.get("projects") or []
    names = [p.get("company_name") for p in ed_projects if isinstance(p, dict)]
    if len(set(names)) != len(names):
        errors.append("重点项目主体须唯一")
    if set(names) - proj_by_name.keys():
        errors.append("重点项目须来自本次核验名单")
    if set(names) != proj_by_name.keys() and not str(notes.get("project_gap") or "").strip():
        errors.append("重点项目证据不足时请在 project_gap 说明未收录原因")
    for p in ed_projects:
        if not isinstance(p, dict):
            errors.append("projects 的条目须为对象")
            continue
        pname = p.get("company_name")
        if pname in proj_by_name and (not str(p.get("facts") or "").strip() or not str(p.get("observation") or "").strip()):
            errors.append(f"{pname} 的投资理由（facts/observation）未完成")

    def _check_text(val, field_name: str) -> None:
        try:
            _resolve_editorial_text(val, facts, True, field_name)
        except ValueError as exc:
            errors.append(str(exc))

    for idx, item in enumerate(notes.get("signals") or []):
        if isinstance(item, dict):
            _check_text(item.get("title", ""), f"signals[{idx}].title")
            _check_text(item.get("summary", ""), f"signals[{idx}].summary")
        else:
            _check_text(item, f"signals[{idx}]")

    for idx, item in enumerate(notes.get("insights") or []):
        if not isinstance(item, str) or item.strip():
            _check_text(item, f"insights[{idx}]")

    for idx, item in enumerate(notes.get("checks") or []):
        if not isinstance(item, str) or item.strip():
            _check_text(item, f"checks[{idx}]")

    # Run compliance checks on string-safe copy so type errors in one field don't hide compliance errors in others
    safe_notes = dict(notes)
    safe_notes["insights"] = [x for x in (notes.get("insights") or []) if isinstance(x, str)]
    safe_notes["checks"] = [x for x in (notes.get("checks") or []) if isinstance(x, str)]
    violations = check_editorial_compliance(safe_notes, events, "")
    for v in violations:
        errors.append(f"[{v['rule']}] 字段 `{v['field']}` 命中「{v['snippet']}」→ {v['fix']}")

    return errors


def editorial_lines(items, facts: dict[str, str], structured: bool, *, as_insights: bool = False, field_name: str = "文案") -> str:
    lines = [
        _resolve_editorial_text(item, facts, structured, f"{field_name}[{idx}]")
        for idx, item in enumerate(items)
        if not isinstance(item, str) or item.strip()
    ]
    return insight_cards(lines) if as_insights else paragraphs(lines)


def editorial_signals(items, facts: dict[str, str], structured: bool) -> str:
    blocks = []
    for idx, item in enumerate(items):
        if isinstance(item, dict):
            title = _resolve_editorial_text(item.get("title", ""), facts, structured, f"signals[{idx}].title").strip()
            summary = _resolve_editorial_text(item.get("summary", ""), facts, structured, f"signals[{idx}].summary").strip()
            industries = [str(tag).strip() for tag in (item.get("industries") or []) if str(tag).strip()]
            if not title and not summary:
                continue
            tags_html = (
                '<div class="sig-tags">' + "".join(f'<span class="tag">{h(tag)}</span>' for tag in industries) + "</div>"
                if industries
                else ""
            )
            heading = f'<h3 class="sig-title">{h(title)}</h3>' if title else ""
            body = f"<p>{h(summary)}</p>" if summary else ""
            blocks.append(f'<div class="sig-card">{heading}{tags_html}{body}</div>')
        else:
            resolved = _resolve_editorial_text(item, facts, structured, f"signals[{idx}]").strip()
            if resolved:
                blocks.append(f"<p>{h(resolved)}</p>")
    return "".join(blocks)


def quick_project_card(row: dict, reason: str) -> str:
    return (
        f'<article class="company"><div class="co-head"><h3>{h(row["company_name"])}</h3>'
        f'<span class="co-amount">{h(row["amount_display"])}</span></div>'
        f"<p>{h(row['finance_round'])} · {h(row['event_date'])} · {h(row['city'])}</p>"
        f"<p>产业节点：{h(row['industry_node'] or '待核')}。入选依据：{h(reason)}。</p>"
        f'<p class="co-intro">{h(row["industry_chain"])} · 本轮投资方 {h(investors_text(row))}</p></article>'
    )


def project_card(proj_facts: dict, event: dict, editorial_proj: dict | None) -> str:
    def heading(number: int, title: str) -> str:
        style = "block-h block-h-first" if number == 1 else "block-h"
        return f'<div class="{style}">{badge(number)}<h3>{title}</h3></div>'

    def cell(label: str, value) -> str:
        return f'<span class="cell"><span class="k">{label}：</span><span class="v">{h(value)}</span></span>'

    ed = editorial_proj or {}
    fields = [
        ("融资轮次", event["finance_round"]),
        ("融资金额", event["amount_display"]),
        ("融资时间", event["event_date"]),
    ]
    if proj_facts.get("equity_transfer_pct"):
        fields.append(("本轮出让比例", proj_facts["equity_transfer_pct"]))
    cells = "".join(cell(label, value) for label, value in fields)

    meta = [("成立日期", proj_facts.get("established_date")), ("注册资本", proj_facts.get("registered_capital"))]
    metadata = "".join(f"<span>{label}：{h(value)}</span>" for label, value in meta if value)
    profile = proj_facts.get("company_profile")
    profile_html = f'<p class="co-intro"><b>简介：</b>{h(profile)}</p>' if profile else ""

    tags = "".join(f'<span class="tag">{h(tag)}</span>' for tag in (event["industry_chain"], event["industry_node"] or "待核"))

    # Team: deterministic graphy baseline + optional editorial team_note
    team_text = _strip_md(str(ed.get("team") or ""))
    if not team_text:
        base_team = proj_facts.get("team_default") or "未公开"
        note = _strip_md(str(ed.get("team_note") or ""))
        team_text = f"{base_team} {note}".strip() if note else base_team
    team_html = key_values([("实控人与团队", team_text)])

    # 6-row relations: deterministic from Python, optional editorial override if non-empty
    det_relations = proj_facts.get("relations") or {}
    ed_relations = ed.get("relations") if isinstance(ed.get("relations"), dict) else {}
    rel_rows = [(k, _strip_md(str(ed_relations.get(k) or "")) or det_relations.get(k) or "未公开") for k in RELATIONS]
    relations_html = key_values(rel_rows, "kv2")

    # Financing supplemental line
    fin_note = _strip_md(str(ed.get("financing") or ""))
    if not fin_note:
        fin_note = f"入选依据：{proj_facts.get('reason', '本期重点样本')}。本轮出让比例：{proj_facts.get('equity_transfer_pct') or '未公开'}。"

    # Investment rationale (Block 5)
    facts_text = _strip_md(str(ed.get("facts") or "")) or f"本期完成{event['finance_round']}融资，披露金额{event['amount_display']}。"
    obs_text = _strip_md(str(ed.get("observation") or "")) or "后续持续跟踪商业化落地与产品交付进度。"

    # Peers (Block 6): Python-locked company/round/amount + editorial comparison text
    peer_rows = []
    if ed.get("peers") and isinstance(ed["peers"], list):
        for prow in ed["peers"]:
            peer_rows.append((prow["name"], prow.get("round") or "未公开", prow.get("amount") or "未披露", prow.get("comparison") or "可比同业"))
    else:
        comps = ed.get("peer_comparisons") if isinstance(ed.get("peer_comparisons"), dict) else {}
        for prow in proj_facts.get("peers_locked") or []:
            comp = str(comps.get(prow["name"]) or "").strip() or "同赛道可比企业（差异点待核）"
            peer_rows.append((prow["name"], prow.get("round") or "未公开", prow.get("amount") or "未披露", comp))
    peers_html = table("cmp", ["公司", "轮次", "金额", "差异点"], peer_rows)
    peer_gap = str(ed.get("peer_gap") or "").strip()

    return "".join(
        (
            '<article class="project-entry"><div class="company"><div class="co-head">',
            f'<h3>{h(proj_facts["company_name"])}</h3><span class="co-amount">{h(event["amount_display"])}</span></div>',
            f'<div class="co-meta">{metadata}</div>' if metadata else "",
            profile_html,
            "</div>",
            heading(1, "融资信息"),
            f'<div class="panel fin"><div class="row">{cells}</div>',
            f'<div class="row">{cell("本轮投资方", investors_text(event))}</div>',
            paragraphs([fin_note]),
            "</div>",
            heading(2, "产业标签"),
            f'<div class="panel tags-panel"><div class="tags">{tags}</div><p class="tag-note">口径：左为产业链分类，右为信源原始产业节点。</p></div>',
            heading(3, "实控人与核心团队"),
            team_html,
            heading(4, "关系网络表"),
            relations_html,
            heading(5, "投资理由"),
            '<div class="reason"><h4><span class="reason-ic" aria-hidden="true"></span>投资理由</h4>',
            paragraphs(["事实：" + facts_text, "观察：" + obs_text]),
            "</div>",
            heading(6, "同业对比"),
            peers_html,
            paragraphs([peer_gap]) if peer_gap else "",
            "</article>",
        )
    )


def _sanitize_filename(name: str) -> str:
    cleaned = "".join("-" if ch in '\\/:*?"<>|' else ch for ch in (name or "").strip())
    return cleaned.strip(" .") or "早期科技项目融资周报"


def build_report_title(scope: dict, summary: dict) -> str:
    """Deterministically build a descriptive Chinese report title from scope and period."""
    regions = scope.get("regions")
    if isinstance(regions, list) and regions:
        region_prefix = "·".join(regions[:2]) + ("等" if len(regions) > 2 else "")
    else:
        region = str(scope.get("region") or "").strip()
        region_prefix = region if region and region != "全国" else ""

    industry = str(scope.get("industry") or "").strip()
    tech_only = bool(scope.get("tech_only") or summary.get("tech_only"))
    if industry:
        subject = f"{industry}早期项目"
    elif tech_only:
        subject = "早期科技项目"
    else:
        subject = "早期项目"

    selected_rounds = [str(r).removesuffix("轮") for r in (summary.get("selected_rounds") or []) if str(r).strip()]
    if selected_rounds and set(selected_rounds) != set(DEFAULT_ROUNDS):
        if len(selected_rounds) == 1:
            round_part = f"{selected_rounds[0]}轮"
        else:
            round_part = "·".join(selected_rounds[:2]) + ("等" if len(selected_rounds) > 2 else "") + "轮"
    else:
        round_part = ""

    start_d = date.fromisoformat(summary["start_date"])
    end_d = date.fromisoformat(summary["end_date"])
    span_days = (end_d - start_d).days + 1
    if span_days <= 8:
        period_word = "周报"
    elif 25 <= span_days <= 35:
        period_word = "月度盘点"
    else:
        period_word = "阶段盘点"

    return f"{region_prefix}{subject}{round_part}融资{period_word}"


def build_output_filename(scope: dict, summary: dict) -> str:
    title = build_report_title(scope, summary)
    stem = _sanitize_filename(f"{title}_{summary['start_date']}至{summary['end_date']}")
    return f"{stem}.html"


def render(
    statistics: Path,
    output: Path | None = None,
    editorial: Path | None = None,
    *,
    out_dir: Path | None = None,
    receipt_dir: Path | None = None,
) -> dict:
    """Reuse a validated artifact only for identical inputs, mode, and destination."""
    report_data_path = statistics / "report-data.json"
    if not report_data_path.is_file():
        raise ValueError("缺少 statistics/report-data.json，请先完成后台取数")
    if output is None:
        if out_dir is None:
            raise ValueError("必须提供输出路径或 --out-dir")
        meta_data = read(report_data_path)
        output = out_dir / build_output_filename(meta_data.get("scope") or {}, meta_data["summary"])
    sources = [report_data_path]
    if editorial is not None:
        sources.append(editorial)
    sources.extend(
        [
            Path(__file__),
            SKILL / "scripts/weekly_brief.py",
            SKILL / "scripts/weekly_checks.py",
            VISUALS / "layout.html",
            VISUALS / "common.css",
        ]
    )
    signature = [sha256(path.read_bytes()).hexdigest() for path in sources]
    cache = receipt_dir if receipt_dir is not None else statistics
    cache.mkdir(parents=True, exist_ok=True)
    receipt_path = cache / ("weekly-report.json" if editorial else "dashboard.json")
    if receipt_path.is_file() and output.is_file():
        saved = read(receipt_path)
        if (
            saved["inputs"] == signature
            and saved["receipt"]["path"] == str(output)
            and saved["html_sha256"] == sha256(output.read_bytes()).hexdigest()
        ):
            return saved["receipt"]
    receipt, digest = render_page(report_data_path, output, editorial)
    with TemporaryDirectory(dir=cache) as temporary:
        checkpoint = Path(temporary) / "receipt.json"
        checkpoint.write_text(
            json.dumps({"inputs": signature, "html_sha256": digest, "receipt": receipt}, ensure_ascii=False),
            encoding="utf8",
        )
        checkpoint.replace(receipt_path)
    return receipt


def render_page(report_data_path: Path, output: Path, editorial: Path | None):
    data = read(report_data_path)
    s = data["summary"]
    events = data["events"]
    scope = data.get("scope") or {}
    notes = read(editorial) if editorial else {}
    choices = notes.get("node_choices") or {}

    reviewable_ids = {str(item["input_index"]) for item in data.get("node_review") or []}
    if choices and (choices.keys() - reviewable_ids):
        raise ValueError("节点核验包含本期核验清单外事件")

    raw_ind_map = data.get("raw_industry_map") or {}
    indexed = {}
    tag_frequency: Counter = Counter()
    for row in events:
        if isinstance(row.get("industry_node"), str) and row["industry_node"]:
            row["industry_node"] = clean_industry_label(row["industry_node"]) or None
        idx_str = str(row["input_index"])
        raw_labels = [
            clean_industry_label(lbl)
            for lbl in (raw_ind_map.get(idx_str) or ([row["industry_node"]] if row.get("industry_node") else []))
            if isinstance(lbl, str) and clean_industry_label(lbl)
        ]
        tag_frequency.update(raw_labels)
        choice = choices.get(idx_str)
        if choice:
            chosen_node = clean_industry_label(str(choice.get("node") or ""))
            if chosen_node not in raw_labels or not str(choice.get("evidence") or "").strip() or choice.get("company_name") != row["company_name"]:
                raise ValueError("节点核验须匹配本期事件、原始标签及依据")
            row["industry_node"] = chosen_node
            row["industry_chain"] = classify(chosen_node)
        indexed[idx_str] = row

    assigned = aggregates([r for r in events if r["industry_node"]], "industry_node", ranked=True)
    pending = [r for r in events if not r["industry_node"]]
    chains = aggregates(events, "industry_chain")
    top_projects = [indexed[str(r["input_index"])] for r in data["rankings"]["top_projects"] if str(r["input_index"]) in indexed]

    auto_sector_signals = [
        g for g in aggregates([r for r in events if r["industry_node"]], "industry_node") if g["event_count"] >= 3
    ][:3]

    # Auto signal blocks (concentration with capsules + amount/company anomalies)
    auto_signal_html = []
    for g in auto_sector_signals:
        chain_tag = classify(g["name"])
        tags = list(dict.fromkeys([t for t in (chain_tag, g["name"]) if t and t != "其他"]))
        tags_html = '<div class="sig-tags">' + "".join(f'<span class="tag">{h(t)}</span>' for t in tags) + "</div>"
        auto_signal_html.append(
            f'<div class="sig-card"><h3 class="sig-title">产业集中度：{h(g["name"])}</h3>{tags_html}'
            f'<p>{h(g["name"])}本期共 {g["event_count"]} 起，已披露金额合计 {h(g["amount_display"])}。</p></div>'
        )
    alerts = amount_alerts(events, Decimal(str(s.get("angel_threshold_wan", 10000)))) + list(data.get("company_anomalies") or [])
    if alerts:
        auto_signal_html.append(
            '<div class="sig-card"><h3 class="sig-title">金额与节奏异常线索</h3>' + paragraphs(alerts) + "</div>"
        )
    signals_html = "".join(auto_signal_html)

    # Verified controllers from graphy for the 8-col summary table
    verified_controllers = {
        p["company_name"]: p["controller_name"]
        for p in data.get("projects") or []
        if p.get("controller_source") == "graphy" and p.get("controller_name")
    }

    # Build project section, signals, insights, checks
    facts = metric_facts(events, s)
    checks_html = ""
    if editorial:
        proj_by_name = {p["company_name"]: p for p in data.get("projects") or []}
        batch_errors = _collect_editorial_errors(notes, facts, events, proj_by_name)
        if batch_errors:
            if len(batch_errors) == 1:
                raise ValueError(batch_errors[0])
            numbered = "\n".join(f"{idx}. {msg}" for idx, msg in enumerate(batch_errors, 1))
            raise ValueError(f"发现 {len(batch_errors)} 处问题，请用 write_file 一次性修正 editorial.json 后重跑渲染：\n{numbered}")
        ed_projects = notes.get("projects") or []
        names = [p["company_name"] for p in ed_projects]
        ed_by_name = {p["company_name"]: p for p in ed_projects}
        cards = []
        for pname in names:
            pf = proj_by_name[pname]
            ev = indexed[str(pf["input_index"])]
            ed_p = ed_by_name[pname]
            cards.append(project_card(pf, ev, ed_p))
        project_count = len(cards)
        projects_html = "".join(cards)
        if str(notes.get("project_gap") or "").strip():
            projects_html += paragraphs([notes["project_gap"]])
        signals_html += editorial_signals(notes.get("signals") or [], facts, True)
        insights_html = editorial_lines(notes.get("insights") or [], facts, True, as_insights=True, field_name="insights")
        checks_html = editorial_lines(notes.get("checks") or [], facts, True, field_name="checks")
    else:
        proj_list = data.get("projects") or []
        project_count = len(proj_list)
        projects_html = "".join(
            quick_project_card(indexed[str(p["input_index"])], p["reason"])
            for p in proj_list
            if str(p["input_index"]) in indexed
        )
        share = s["insight_metrics"]["top_three_disclosed_share_pct"]
        quick_insights = []
        if share is not None and top_projects:
            quick_insights.append(f"按披露金额排序，前 {len(top_projects)} 笔占本期披露总额的 {share}%。")
        if s["undisclosed_count"]:
            quick_insights.append(f"{s['event_count']} 起中有 {s['undisclosed_count']} 起未披露金额，金额排名仅覆盖已披露部分。")
        insights_html = insight_cards(quick_insights or ["本期暂无可归纳的额外洞察。"])

    if not signals_html:
        signals_html = paragraphs(["本期已归属节点中，未观察到三起及以上的集中信号。"])

    if pending:
        recurring = [(name, cnt) for name, cnt in tag_frequency.most_common(3) if cnt >= 3]
        if recurring:
            signals_html += paragraphs(
                [
                    "原始标签覆盖："
                    + "、".join(f"{name}（{cnt} 起）" for name, cnt in recurring)
                    + "。同一事件内同名标签只计一次，跨标签可重叠，仅统计事件数。"
                ]
            )

    dates = f"{s['start_date']} 至 {s['end_date']}"
    start_d, end_d = date.fromisoformat(s["start_date"]), date.fromisoformat(s["end_date"])
    period = (
        f"{end_d.isocalendar().year} 年第 {end_d.isocalendar().week} 周"
        if start_d.weekday() == 0 and (end_d - start_d).days == 6
        else dates
    )

    rounds_html = (
        '<div class="rounds">'
        + "".join(
            f'<div class="round">{h(k.removesuffix("轮"))}轮 <b>{v}</b> 起<span class="ring" aria-hidden="true"></span></div>'
            for k, v in s["round_counts"].items()
        )
        + "</div>"
    )
    top_html = table(
        "top3",
        ["项目", "轮次", "金额", "产业节点", "地区"],
        [(r["company_name"], r["finance_round"], r["amount_display"], r["industry_node"] or "待核", r["city"]) for r in top_projects],
    )
    nodes_html = node_ranking(assigned)
    pending_sum = sum((Decimal(str(r["amount_wan"])) for r in pending if r.get("amount_wan") is not None), Decimal(0))
    rest = sum((Decimal(str(g["amount_wan"])) for g in assigned[10:] if g.get("amount_wan") is not None), Decimal(0))
    rest_text = f"其余已归属节点披露金额 {amount(rest)}" if rest else "前十之外暂无已归属节点披露金额"
    if not pending:
        pending_text = "待核节点 0 起"
    elif pending_sum:
        pending_text = f"待核节点 {len(pending)} 起，其中已披露合计 {amount(pending_sum)}"
    else:
        pending_text = f"待核节点 {len(pending)} 起（均未披露金额）"
    nodes_html += (
        '<aside class="ranking-note"><h3><span class="ranking-note-icon" aria-hidden="true"></span>数据说明</h3>'
        + paragraphs(
            [
                f"本期 {s['event_count']} 起融资事件覆盖 {len(chains)} 个产业，"
                f"其中 {s['undisclosed_count']} 起未披露金额。{rest_text}；{pending_text}。"
            ]
        )
        + "</aside>"
    )

    region_scope_label = (
        "、".join(scope["regions"])
        if isinstance(scope.get("regions"), list) and scope["regions"]
        else (scope.get("region") or "全国")
    )
    industry_scope_label = (
        scope.get("industry")
        or ("14 类科技赛道" if scope.get("tech_only") or s.get("tech_only") else None)
        or ("指定产业" if scope.get("industry_code") else None)
    )
    scope_text = " · ".join(filter(None, [region_scope_label, industry_scope_label, "/".join(s["selected_rounds"])]))
    non_tech_excluded = s["exclusion_counts"].get("non_tech_excluded", 0)
    non_tech_note = f"、按 14 类科技产业链口径剔除非科技项目 {non_tech_excluded} 条" if non_tech_excluded else ""
    chain_note = "仅保留 14 类科技产业链。" if (scope.get("tech_only") or s.get("tech_only")) else "覆盖产业链含其他组。"
    notes_text = (
        f"按融资事件去重，{s['undisclosed_count']} 起金额未披露。每起只归属一个展示节点，待核单列。{chain_note}"
        f"剔除非选定轮次 {s['exclusion_counts'].get('round_not_selected', 0)} 条、占位投资方 {s['placeholder_investors_removed']} 处{non_tech_note}。"
    )
    sub_notes = list(data.get("substituted") or [])
    footer_blocks = (
        (f'<div class="checks-block"><h4>已核查说明</h4>{checks_html}</div>' if checks_html else "")
        + f'<h4>统计口径</h4>{paragraphs([notes_text, *s["data_notes"], *sub_notes])}'
    )

    sections = [
        section("rounds-sec", "轮次构成", rounds_html),
        section("top3-sec", "本期披露金额前三", top_html),
        section("top10-sec", "融资 TOP10 产业", nodes_html),
        section("weekly-sec", "本期融资情况速览", event_tables(events, verified_controllers)),
        section("project-sec", "重点关注项目" if editorial else "项目速览", projects_html),
        section("insight-sec", "本期赛道信号", signals_html),
        section("insight-sec", "本期核心洞察", insights_html),
        section("note", "已核查说明与统计口径" if checks_html else "统计口径", footer_blocks),
    ]

    def uri(path: Path, mime: str) -> str:
        return f"data:image/{mime};base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    n = s["event_count"]
    money = amount(s["disclosed_amount_wan"]).split()
    round_overview = "、".join(f"{k.removesuffix('轮')}轮 {v} 起" for k, v in s["round_counts"].items())
    overview = f"本期收录早期融资事件 {n} 起"
    if round_overview:
        overview += f"，其中{round_overview}"
    overview += f"。{s['disclosed_count']} 起披露金额，合计 {amount(s['disclosed_amount_wan'])}。"

    report_title = build_report_title(scope, s)
    slots = dict(
        document_title=h(report_title),
        common_css=(VISUALS / "common.css").read_text(encoding="utf8").replace("{{cover_src}}", uri(VISUALS / "cover.jpg", "jpeg")),
        header_logo=(VISUALS / "header-logo.html").read_text(encoding="utf8").strip(),
        period_label=period,
        scope_label=h(scope_text),
        date_label=dates,
        event_count=n,
        amount_value=money[0],
        amount_unit=money[1] if len(money) > 1 else "",
        industry_count=len(chains),
        project_count=project_count,
        overview_text=h(overview),
        report_sections="".join(sections),
        logo_src=uri(BRAND / "assets/logo.png", "png"),
        footer_note="数据截至 " + s["end_date"],
    )
    page = re.sub(r"\{\{(\w+)\}\}", lambda m: str(slots[m[1]]), (VISUALS / "layout.html").read_text(encoding="utf8"))

    if output.suffix.lower() != ".html":
        raise ValueError("输出路径需要 .html 后缀")
    violations = check_editorial_compliance(notes if editorial else None, events, page)
    if violations:
        raise ValueError(format_violations(violations))

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        draft = Path(tmp) / "report.html"
        draft.write_text(page, encoding="utf8")
        subprocess.run(
            [sys.executable, str(BRAND / "scripts/check_web_required.py"), str(draft), "--weekly-header"],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        digest = sha256(draft.read_bytes()).hexdigest()
        draft.replace(output)
    return (
        {
            "title": report_title,
            "path": str(output),
            "files": [str(output)],
            "events": n,
            "disclosed_amount": amount(s["disclosed_amount_wan"]),
            "industries": len(chains),
            "projects": project_count,
            "scope": f"{dates} · {scope_text}。{notes_text}",
            "status": "ready",
            "next_action": f'已通过全部合规自检并生成最终 HTML，请立即调用 present_files(filepaths=["{output}"]) 交付，禁止运行任何额外的 bash 检查命令。',
        },
        digest,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statistics", type=Path)
    parser.add_argument("output", nargs="?", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=None, help="output directory; filename is derived from scope and period")
    parser.add_argument("--editorial", type=Path)
    parser.add_argument("--receipt-dir", type=Path, help="writable cache for render receipts")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                render(args.statistics, args.output, args.editorial, out_dir=args.out_dir, receipt_dir=args.receipt_dir),
                ensure_ascii=False,
            )
        )
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"周报生成失败 {exc}")
