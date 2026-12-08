"""Render a validated, self-contained weekly report from completed statistics."""

import argparse
import base64
from datetime import date
from decimal import Decimal
from collections import Counter
from hashlib import sha256
from html import escape
from itertools import groupby
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from prepare_data import aggregates, amount_alerts, classify, display_amount, industry_candidates, select_industry_node
from weekly_brief import RELATIONS, metric_facts, node_review

SKILL = Path(__file__).resolve().parents[1]
VISUALS = SKILL / "assets/visuals"
BRAND = SKILL.parent / "cecemate-format"
EMPTY = "本期无符合口径的记录。"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), parse_float=Decimal)


def h(value):
    return escape(str(value if value is not None else "未公开"))


def amount(value):
    return display_amount(Decimal(value) if value is not None else None)


def table(style, columns, rows):
    head = "".join(f"<th>{h(x)}</th>" for x in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{h(x)}</td>" for x in row) + "</tr>" for row in rows
    )
    if not body:
        body = f'<tr><td colspan="{len(columns)}">{EMPTY}</td></tr>'
    return f'<div class="tbl-wrap"><table class="tbl {style}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def section(style, title, body):
    return f'<section class="sec {style}"><h2 class="sec-title">{title}</h2>{body or EMPTY}</section>'


def node_ranking(groups):
    headers = ("序号", "产业节点", "融资金额", "金额对比", "事件数")
    rows = []
    for rank, group in enumerate(groups[:10], 1):
        width = group["amount_wan"] * 100 / groups[0]["amount_wan"]
        badge = f'rank medal m{rank}' if rank <= 3 else 'rank'
        rows.append(
            f'<tr><td><span class="{badge}">{rank}</span></td><td>{h(group["name"])}</td>'
            f'<td>{h(amount(group["amount_wan"]))}</td><td><div class="bar" aria-label="榜首的 {width:.2f}%">'
            f'<i style="width:{width:.2f}%"></i></div></td><td class="count">{group["event_count"]} 起</td></tr>'
        )
    body = "".join(rows) or '<tr><td colspan="5">暂无已归属且披露金额的节点。</td></tr>'
    return ('<div class="tbl-wrap"><table class="tbl top10"><thead><tr>'
            + "".join(f"<th>{name}</th>" for name in headers)
            + f"</tr></thead><tbody>{body}</tbody></table></div>")


def editorial_lines(items, facts, structured, *, as_insights=False):
    def resolve(match):
        if match[1] not in facts:
            raise ValueError(f"文案统计引用不存在：{match[1]}")
        return facts[match[1]]

    lines = []
    for item in items:
        if not isinstance(item, str):
            raise ValueError("signals、insights、checks 的条目须为文本")
        if structured and re.search(r"(?:均值|中位数|平均(?:金额)?)[为约是\s]*(?:人民币)?\d+(?:\.\d+)?\s*(?:亿|万)元", item):
            raise ValueError("本期汇总均值和中位数请引用 {{metric:disclosed}}、{{metric:after_top1}} 或 {{metric:after_top3}}")
        if structured:
            for match in re.finditer(r"(\d{4}-\d{2}-\d{2})\s*[（(]?\s*(?:星期|周)([一二三四五六日天])", item):
                weekday = "一二三四五六日"[date.fromisoformat(match[1]).weekday()]
                if weekday != match[2].replace("天", "日"):
                    raise ValueError("日期与星期不一致，请核对或引用 {{metric:period}}")
            week = re.search(r"(?:周|星期)([一二三四五六日天])\s*(?:至|到|[–—-])\s*(?:周|星期)([一二三四五六日天])", item)
            if week and re.search(r"本期|本周|统计区间|统计期间|自然周", item):
                expected = re.findall(r"（周(.)）", facts["period"])
                if [d.replace("天", "日") for d in week.groups()] != expected:
                    raise ValueError("报告周期与星期不一致，请引用 {{metric:period}}")
        lines.append(re.sub(r"\{\{metric:([^{}]+)\}\}", resolve, item))
    return insight_cards(lines) if as_insights else paragraphs(lines)


def investors(row):
    names = row["investors"]
    return (
        "、".join(names[:3]) + (f" 等 {len(names)} 家" if len(names) > 3 else "")
        if names
        else "未公开"
    )


def event_tables(events):
    def order(row):
        money = row["amount_wan"]
        return row["industry_chain"], money is None, -Decimal(money or "0")

    groups = []
    index = 0
    for chain, members in groupby(
        sorted(events, key=order), key=lambda r: r["industry_chain"]
    ):
        rows = []
        for r in members:
            index += 1
            controller = r.get("reported_controller")
            rows.append(
                (
                    index,
                    r["company_name"],
                    r["finance_round"],
                    r["amount_display"],
                    r["industry_node"] or "待核",
                    f"{controller}（待核）" if controller else None,
                    investors(r),
                    r["city"],
                )
            )
        groups.append(
            f'<div class="group"><span class="g-ic" aria-hidden="true"></span><b>{h(chain)}</b></div>'
            + table(
                "wk",
                [
                    "序号",
                    "项目",
                    "轮次",
                    "金额",
                    "产业节点",
                    "实控人",
                    "投资机构",
                    "地区",
                ],
                rows,
            )
        )
    return "".join(groups)


def card(row, reason):
    return (
        f'<article class="company"><div class="co-head"><h3>{h(row["company_name"])}</h3>'
        f'<span class="co-amount">{h(row["amount_display"])}</span></div>'
        f"<p>{h(row['finance_round'])} · {h(row['event_date'])} · {h(row['city'])}</p>"
        f"<p>产业节点：{h(row['industry_node'] or '待核')}。入选依据：{h(reason)}。</p>"
        f'<p class="co-intro">{h(row["industry_chain"])} · 本轮投资方 {h(investors(row))}</p></article>'
    )


def paragraphs(items):
    return "".join(f"<p>{h(item)}</p>" for item in items)


def key_values(rows, classes=""):
    body = "".join(f'<tr><td class="lb">{h(label)}</td><td>{h(value)}</td></tr>' for label, value in rows)
    return f'<table class="kv {classes}"><tbody>{body}</tbody></table>'


def badge(number):
    return f'<span class="bn"><span class="bn-e" aria-hidden="true"></span><span class="bn-num">{number:02}</span></span>'


def insight_cards(lines):
    cards = []
    for i, line in enumerate(lines, 1):
        parts = re.split(r"(现象|解读|线索)[：:]", line)
        title = parts[0].strip(" \n：:；;")
        rows = [(label, value.strip(" \n；;")) for label, value in zip(parts[1::2], parts[2::2])]
        if not rows:
            title, rows = "", [("现象", line)]
        heading = f"<h3>{h(title)}</h3>" if title else ""
        cards.append(f'<div class="insight"><div class="insight-h">{badge(i)}{heading}</div>{key_values(rows, "insight-kv")}</div>')
    return "".join(cards)


def dashboard_sections(s, ranks):
    projects = ranks["featured_projects"]
    signals = [
        f"{item['name']}共 {item['event_count']} 起，已披露金额合计{item['amount_display']}。"
        for item in s["sector_signals"]
        if item["kind"] == "industry_node"
    ]
    share = s["insight_metrics"]["top_three_disclosed_share_pct"]
    insights = (
        [
            f"按披露金额排序，前 {len(ranks['top_projects'])} 笔占本期披露总额的 {share}%。"
        ]
        if share is not None
        else []
    )
    if ranks["top_projects"] and s["disclosed_amount_wan"]:
        lead = ranks["top_projects"][0]
        weight = lead["amount_wan"] * 100 / Decimal(str(s["disclosed_amount_wan"]))
        insights.append(f"{lead['company_name']}占披露金额 {weight:.1f}%。" +
                        ("单笔交易贡献过半，本期总额对该项目较敏感。" if weight > 50 else "该比例反映最大单笔交易对总额的贡献。"))
    if s["undisclosed_count"]:
        insights.append(f"{s['event_count']} 起中有 {s['undisclosed_count']} 起未披露金额，金额排名仅覆盖已披露部分。")
    return (
        len(projects),
        "".join(card(row, "位列本期披露金额前三" if row in ranks["top_projects"] else
                     "本期大天使轮样本" if row["angel_size"] == "large" else "按产业覆盖和披露金额选取的样本") for row in projects),
        paragraphs(signals or ["本期已归属节点中，未观察到三起及以上的集中信号。"]),
        insight_cards(insights),
    )


def render(statistics, output, editorial=None, *, receipt_dir=None):
    """Reuse a validated artifact only for the same inputs, mode and destination."""
    sources = [statistics / name for name in (
        "progress.json", "summary.json", "events.json", "rankings.json", "raw/input.json"
    )]
    if editorial is not None:
        sources.append(editorial)
    if editorial and (statistics / "brief.json").exists():
        sources.append(statistics / "brief.json")
    sources.extend([Path(__file__), SKILL / "scripts/prepare_data.py", SKILL / "scripts/weekly_brief.py",
                    VISUALS / "layout.html", VISUALS / "common.css"])
    signature = [sha256(path.read_bytes()).hexdigest() for path in sources]
    cache = receipt_dir if receipt_dir is not None else statistics
    cache.mkdir(parents=True, exist_ok=True)
    receipt_path = cache / ("weekly-report.json" if editorial else "dashboard.json")
    if receipt_path.is_file() and output.is_file():
        saved = read(receipt_path)
        if (saved["inputs"] == signature and saved["receipt"]["path"] == str(output)
                and saved["html_sha256"] == sha256(output.read_bytes()).hexdigest()):
            return saved["receipt"]
    receipt, digest = render_page(statistics, output, editorial)
    with TemporaryDirectory(dir=cache) as temporary:
        checkpoint = Path(temporary) / "receipt.json"
        checkpoint.write_text(json.dumps({
            "inputs": signature, "html_sha256": digest, "receipt": receipt
        }, ensure_ascii=False), encoding="utf8")
        checkpoint.replace(receipt_path)
    return receipt


def render_page(statistics, output, editorial):
    s = read(statistics / "summary.json")
    events = read(statistics / "events.json")
    ranks = read(statistics / "rankings.json")
    progress = read(statistics / "progress.json")
    if progress["status"] != "complete" or len(events) != s["event_count"]:
        raise ValueError("融资统计尚未完成或事件数不一致")
    source = read(statistics / "raw/input.json")
    scope = source.get("scope", {})
    notes = read(editorial) if editorial else {}
    brief_path = statistics / "brief.json"
    brief = read(brief_path) if editorial and brief_path.exists() else None
    if brief and brief["scope"] != source.get("scope"):
        raise ValueError("核验清单与统计范围不符")
    choices = notes.get("node_choices", {})
    if choices:
        projects_for_review = brief["projects"] if brief else ranks["featured_projects"]
        reviewable = node_review(events, source["events"], projects_for_review)
        if choices.keys() - {str(item["input_index"]) for item in reviewable}:
            raise ValueError("节点核验包含本期核验清单外事件")
    indexed = {}
    tag_frequency = Counter()
    for row in events:
        index = row["input_index"]
        raw = source["events"][index]
        tag_frequency.update(industry_candidates(raw))
        node = select_industry_node(raw)
        choice = choices.get(str(index))
        if choice:
            if choice["node"] not in industry_candidates(raw) or not choice["evidence"].strip() or choice["company_name"] != row["company_name"]:
                raise ValueError("节点核验须匹配本期事件、原始标签及依据")
            node = choice["node"]
        row["industry_node"] = node
        row["industry_chain"] = raw.get("industry_chain") or classify(node or "")
        if row["amount_wan"] is not None:
            row["amount_wan"] = Decimal(str(row["amount_wan"]))
        indexed[index] = row
    if choices.keys() - {str(index) for index in indexed}:
        raise ValueError("节点核验包含范围外事件")
    for key in ("top_projects", "featured_projects"):
        ranks[key] = [indexed[r["input_index"]] for r in ranks[key]]
    assigned = aggregates([r for r in events if r["industry_node"]], "industry_node", ranked=True)
    pending = [r for r in events if not r["industry_node"]]
    s["sector_signals"] = [
        {**g, "kind": "industry_node", "amount_display": amount(g["amount_wan"])}
        for g in aggregates([r for r in events if r["industry_node"]], "industry_node") if g["event_count"] >= 3
    ][:3]
    chains = aggregates(events, "industry_chain")
    dates = f"{s['start_date']} 至 {s['end_date']}"
    start, end = (date.fromisoformat(s[k]) for k in ("start_date", "end_date"))
    period = (
        f"{end.isocalendar().year} 年第 {end.isocalendar().week} 周"
        if start.weekday() == 0 and (end - start).days == 6
        else dates
    )
    count, projects, signals, insights = dashboard_sections(s, ranks)
    checks = ""
    if editorial:
        known = {r["company_name"] for r in events}
        names = [p["company_name"] for p in notes["projects"]]
        if len(set(names)) != len(names) or set(names) - known:
            raise ValueError("重点项目须来自本期且主体唯一")
        if len(names) > (brief["project_limit"] if brief else 5):
            raise ValueError("重点项目数量超过本次上限，扩展报告须在取数时明确 --project-limit")
        representatives = {p["company_name"]: indexed[p["input_index"]] for p in (brief or {}).get("projects", [])}
        if brief and set(names) - representatives.keys():
            raise ValueError("重点项目须来自本次核验名单")
        if brief and set(names) != representatives.keys() and not notes.get("project_gap", "").strip():
            raise ValueError("重点项目证据不足时请在 project_gap 说明未收录原因")
        for p in notes["projects"]:
            if brief and (not all(str(p.get(k) or "").strip() for k in ("financing", "team", "facts", "observation"))
                          or not all(str(p["relations"].get(k) or "").strip() for k in RELATIONS)):
                raise ValueError(f'{p["company_name"]} 的六块文案未完成，缺证据的字段请写明缺口')
            peers = [row["name"].strip() for row in p["peers"]]
            if len(set(peers)) != len(peers) or any(name in ("", p["company_name"], "本公司融资快照", "本公司") for name in peers):
                raise ValueError(f'{p["company_name"]} 的同业须为其他独立主体')
            if brief and (len(peers) > 4 or (len(peers) < 2 and not p.get("peer_gap", "").strip())):
                raise ValueError("同业目标 2–4 家，可比证据不足时填写 peer_gap")
        count = len(names)
        for r in ranks["featured_projects"] + events:
            representatives.setdefault(r["company_name"], r)
        cards = []
        for project in notes["projects"]:
            event = representatives[project["company_name"]]
            cards.append(project_card(project, event, source["events"][event["input_index"]]))
        projects = "".join(cards)
        if notes.get("project_gap"):
            projects += paragraphs([notes["project_gap"]])
        facts = metric_facts(events, s)
        signals += editorial_lines(notes["signals"], facts, brief is not None)
        insights = editorial_lines(notes["insights"], facts, brief is not None, as_insights=True)
        checks = editorial_lines(notes["checks"], facts, brief is not None)
    rounds = (
        '<div class="rounds">'
        + "".join(
            f'<div class="round">{h(k.removesuffix("轮"))}轮 <b>{v}</b> 起<span class="ring" aria-hidden="true"></span></div>'
            for k, v in s["round_counts"].items()
        )
        + "</div>"
    )
    top = table(
        "top3",
        ["项目", "轮次", "金额", "产业节点", "地区"],
        [
            (
                r["company_name"],
                r["finance_round"],
                r["amount_display"],
                r["industry_node"] or "待核",
                r["city"],
            )
            for r in ranks["top_projects"]
        ],
    )
    nodes = node_ranking(assigned)
    pending_sum = sum((r["amount_wan"] or 0 for r in pending), Decimal(0))
    rest = sum((g["amount_wan"] for g in assigned[10:]), Decimal(0))
    nodes += paragraphs([f"其余已归属节点披露金额 {amount(rest)}；待核节点 {len(pending)} 起，其中已披露合计 {amount(pending_sum)}。"])
    signals += paragraphs(amount_alerts(events, Decimal(str(s.get("angel_threshold_wan", 10000)))))
    if pending:
        recurring = [(name, count) for name, count in tag_frequency.most_common(3) if count >= 3]
        if recurring:
            signals += paragraphs(["原始标签覆盖：" + "、".join(f"{name}（{count} 起）" for name, count in recurring)
                                   + "。同一事件内同名标签只计一次，跨标签可重叠，仅统计事件数。"])
    n = s["event_count"]
    money = amount(s["disclosed_amount_wan"]).split()
    scope_text = " · ".join(
        filter(
            None,
            [
                scope.get("region") or "全国",
                scope.get("industry") or scope.get("industry_code"),
                "/".join(s["selected_rounds"]),
            ],
        )
    )
    notes_text = f"按融资事件去重，{s['undisclosed_count']} 起金额未披露。每起只归属一个展示节点，待核单列。覆盖产业链含其他组。剔除非选定轮次 {s['exclusion_counts'].get('round_not_selected', 0)} 条、占位投资方 {s['placeholder_investors_removed']} 处。"
    sections = [
        section("rounds-sec", "轮次构成", rounds),
        section("top3-sec", "本期披露金额前三", top),
        section("top10-sec", "融资 TOP10 产业", nodes),
        section("weekly-sec", "本期融资情况速览", event_tables(events)),
        section("project-sec", "重点关注项目" if editorial else "项目速览", projects),
        section("insight-sec", "本期赛道信号", signals),
        section("insight-sec", "本期核心洞察", insights),
        section(
            "note", "统计口径", checks + paragraphs([notes_text, *s["data_notes"]])
        ),
    ]

    def uri(path, mime):
        return f"data:image/{mime};base64," + base64.b64encode(
            path.read_bytes()
        ).decode("ascii")

    round_overview = "、".join(f"{k.removesuffix('轮')}轮 {v} 起" for k, v in s["round_counts"].items())
    overview = f"本期收录早期融资事件 {n} 起"
    if round_overview:
        overview += f"，其中{round_overview}"
    overview += f"。{s['disclosed_count']} 起披露金额，合计 {amount(s['disclosed_amount_wan'])}。"
    slots = dict(
        document_title="早期科技项目融资周报",
        common_css=(VISUALS / "common.css")
        .read_text(encoding="utf8")
        .replace("{{cover_src}}", uri(VISUALS / "cover.jpg", "jpeg")),
        header_logo=(VISUALS / "header-logo.html").read_text(encoding="utf8").strip(),
        period_label=period,
        scope_label=h(scope_text),
        date_label=dates,
        event_count=n,
        amount_value=money[0],
        amount_unit=money[1] if len(money) > 1 else "",
        industry_count=len(chains),
        project_count=count,
        overview_text=h(overview),
        report_sections="".join(sections),
        logo_src=uri(BRAND / "assets/logo.png", "png"),
        footer_note="数据截至 " + s["end_date"],
    )
    page = re.sub(
        r"\{\{(\w+)\}\}",
        lambda m: str(slots[m[1]]),
        (VISUALS / "layout.html").read_text(encoding="utf8"),
    )
    if output.suffix.lower() != ".html":
        raise ValueError("输出路径需要 .html 后缀")
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        draft = Path(tmp) / "report.html"
        draft.write_text(page, encoding="utf8")
        subprocess.run(
            [
                sys.executable,
                str(BRAND / "scripts/check_web_required.py"),
                str(draft),
                "--weekly-header",
            ],
            stdout=subprocess.DEVNULL,
            check=True,
        )
        digest = sha256(draft.read_bytes()).hexdigest()
        draft.replace(output)
    return {
        "path": str(output),
        "events": n,
        "disclosed_amount": amount(s["disclosed_amount_wan"]),
        "industries": len(chains),
        "projects": count,
        "scope": f"{dates} · {scope_text}。{notes_text}",
        "status": "ready",
    }, digest


def project_card(project, event, raw):
    def heading(number, title):
        style = "block-h block-h-first" if number == 1 else "block-h"
        return f'<div class="{style}">{badge(number)}<h3>{title}</h3></div>'

    def cell(label, value):
        return f'<span class="cell"><span class="k">{label}：</span><span class="v">{h(value)}</span></span>'

    fields = (
        ("融资轮次", event["finance_round"]),
        ("融资金额", event["amount_display"]),
        ("融资时间", event["event_date"]),
    )
    cells = "".join(cell(label, value) for label, value in fields)
    meta = [("成立日期", raw.get("established_date")), ("注册资本", raw.get("registered_capital"))]
    metadata = "".join(f"<span>{label}：{h(value)}</span>" for label, value in meta if value)
    profile = raw.get("company_profile")
    profile_html = f'<p class="co-intro"><b>简介：</b>{h(profile)}</p>' if profile else ""
    tags = "".join(f'<span class="tag">{h(tag)}</span>' for tag in (event["industry_chain"], event["industry_node"] or "待核"))
    team = key_values([("实控人与团队", project["team"])])
    relations = key_values([(key, project["relations"].get(key)) for key in RELATIONS], "kv2")
    peers = table(
        "cmp",
        ["公司", "轮次", "金额", "差异点"],
        [(row["name"], row.get("round"), row.get("amount"), row["comparison"]) for row in project["peers"]],
    )
    return "".join((
        '<article class="project-entry"><div class="company"><div class="co-head">',
        f'<h3>{h(project["company_name"])}</h3><span class="co-amount">{h(event["amount_display"])}</span></div>',
        f'<div class="co-meta">{metadata}</div>' if metadata else "",
        profile_html, "</div>",
        heading(1, "融资信息"), f'<div class="panel fin"><div class="row">{cells}</div>',
        f'<div class="row">{cell("本轮投资方", investors(event))}</div>',
        paragraphs([project["financing"]]), "</div>",
        heading(2, "产业标签"), f'<div class="panel tags">{tags}</div>',
        heading(3, "实控人与核心团队"), team,
        heading(4, "关系网络表"), relations,
        heading(5, "同业对比"), peers,
        paragraphs([project["peer_gap"]]) if project.get("peer_gap") else "",
        '<div class="reason"><h4><span class="reason-ic" aria-hidden="true"></span>投资理由</h4>',
        paragraphs(["事实：" + project["facts"], "观察：" + project["observation"]]), "</div></article>",
    ))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statistics", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--editorial", type=Path)
    parser.add_argument("--receipt-dir", type=Path, help="writable cache for render receipts when statistics are published by the Gateway")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                render(args.statistics, args.output, args.editorial, receipt_dir=args.receipt_dir), ensure_ascii=False
            )
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        sys.exit(f"周报生成失败 {exc}")
