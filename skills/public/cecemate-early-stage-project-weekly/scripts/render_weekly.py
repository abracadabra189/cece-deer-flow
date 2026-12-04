"""Render a validated, self-contained weekly report from completed statistics."""

import argparse
import base64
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

from prepare_data import display_amount

SKILL = Path(__file__).resolve().parents[1]
VISUALS = SKILL / "assets/visuals"
BRAND = SKILL.parent / "cecemate-format"
EMPTY = "本期无符合口径的记录。"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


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
                    r["industry_node"],
                    f"{controller}（待核）" if controller else None,
                    investors(r),
                    r["city"],
                )
            )
        groups.append(
            f'<div class="group"><div class="g-head"><b>{h(chain)}</b></div>'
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
            + "</div>"
        )
    return "".join(groups)


def card(row):
    return (
        f'<article class="company"><div class="co-head"><h3>{h(row["company_name"])}</h3>'
        f'<span class="co-amount">{h(row["amount_display"])}</span></div>'
        f"<p>{h(row['finance_round'])} · {h(row['event_date'])} · {h(row['city'])}</p>"
        f'<p class="co-intro">{h(row["industry_chain"])} · 本轮投资方 {h(investors(row))}</p></article>'
    )


def paragraphs(items):
    return "".join(f"<p>{h(item)}</p>" for item in items)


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
    return (
        len(projects),
        "".join(card(row) for row in projects),
        paragraphs(signals or ["本期未观察到同一产业标签组合达到三起的集中信号。"]),
        paragraphs(insights),
    )


def render(statistics, output, editorial=None):
    """Reuse a validated artifact only for the same inputs, mode and destination."""
    sources = [statistics / name for name in (
        "progress.json", "summary.json", "events.json", "rankings.json", "raw/input.json"
    )]
    if editorial is not None:
        sources.append(editorial)
    signature = [sha256(path.read_bytes()).hexdigest() for path in sources]
    receipt_path = statistics / ("weekly-report.json" if editorial else "dashboard.json")
    if receipt_path.is_file() and output.is_file():
        saved = read(receipt_path)
        if (saved["inputs"] == signature and saved["receipt"]["path"] == str(output)
                and saved["html_sha256"] == sha256(output.read_bytes()).hexdigest()):
            return saved["receipt"]
    receipt, digest = render_page(statistics, output, editorial)
    with TemporaryDirectory(dir=statistics) as temporary:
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
    scope = read(statistics / "raw/input.json").get("scope", {})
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
        notes = read(editorial)
        known = {r["company_name"] for r in events}
        names = [p["company_name"] for p in notes["projects"]]
        if len(set(names)) != len(names) or set(names) - known:
            raise ValueError("重点项目须来自本期且主体唯一")
        count = len(names)
        projects = "".join(project_card(p) for p in notes["projects"])
        signals = paragraphs(notes["signals"])
        insights = paragraphs(notes["insights"])
        checks = paragraphs(notes["checks"])
    rounds = (
        '<div class="rounds">'
        + "".join(
            f'<div class="round">{h(k)}轮 <b>{v}</b> 起</div>'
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
                r["industry_node"],
                r["city"],
            )
            for r in ranks["top_projects"]
        ],
    )
    nodes = table(
        "top10",
        ["排名", "产业节点", "已披露金额", "事件数"],
        [
            (i, r["name"], amount(r["amount_wan"]), r["event_count"])
            for i, r in enumerate(ranks["industry_nodes"], 1)
            if r["disclosed_count"]
        ],
    )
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
    notes_text = f"按融资事件去重，{s['undisclosed_count']} 起金额未披露。产业节点保留原始标签组合。剔除非选定轮次 {s['exclusion_counts'].get('round_not_selected', 0)} 条、占位投资方 {s['placeholder_investors_removed']} 处。"
    sections = [
        section("rounds-sec", "轮次构成", rounds),
        section("top3-sec", "本期披露金额前三", top),
        section("top10-sec", "融资 TOP10 产业", nodes),
        section("weekly-sec", "本期融资情况速览", event_tables(events)),
        section("project-sec", "重点关注项目", projects),
        section("insight-sec", "本周赛道信号", signals),
        section("insight-sec", "本周核心洞察", insights),
        section(
            "note", "统计口径", checks + paragraphs([notes_text, *s["data_notes"]])
        ),
    ]

    def uri(path, mime):
        return f"data:image/{mime};base64," + base64.b64encode(
            path.read_bytes()
        ).decode("ascii")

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
        industry_count=s["industry_node_count"],
        project_count=count,
        overview_text=f"本期共 {n} 起融资，{s['disclosed_count']} 起披露金额，选列 {count} 家项目。",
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
        "industries": s["industry_node_count"],
        "projects": count,
        "scope": f"{dates} · {scope_text}。{notes_text}",
        "status": "ready",
    }, digest


def project_card(p):
    relations = [
        "股东线",
        "实控人穿透",
        "员工持股平台",
        "投资方线",
        "任职线",
        "关联企业",
    ]
    return (
        f'<article class="company"><h3>{h(p["company_name"])}</h3><h4>融资信息</h4>{paragraphs([p["financing"]])}'
        + "<h4>产业标签</h4>"
        + "".join(f'<span class="tag">{h(t)}</span>' for t in p["tags"])
        + "<h4>实控人与核心团队</h4>"
        + paragraphs([p["team"]])
        + "<h4>关系网络表</h4>"
        + table(
            "kv2",
            ["关系", "核查结果"],
            [(key, p["relations"].get(key)) for key in relations],
        )
        + "<h4>投资理由</h4>"
        + paragraphs([p["facts"], p["observation"]])
        + "<h4>同业对比</h4>"
        + table(
            "cmp",
            ["公司", "对比依据"],
            [(r["name"], r["comparison"]) for r in p["peers"]],
        )
        + "</article>"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("statistics", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--editorial", type=Path)
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                render(args.statistics, args.output, args.editorial), ensure_ascii=False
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
