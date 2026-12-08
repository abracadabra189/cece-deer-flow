"""Fixed offline brand HTML + inline SVG renderer with built-in editorial compliance checks."""

from __future__ import annotations

import argparse
from datetime import date
import html
import json
from pathlib import Path
import re
from typing import Any

from report_data import read_json, write_json

SKILL_ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = SKILL_ROOT / "assets" / "visuals" / "report.css"

CN_NUMS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")
FORBIDDEN_WORDS = (
    "建议",
    "应当",
    "应加快",
    "举措",
    "抓手",
    "本报告期",
    "报告期",
    "暂无数据",
)
# Exclude standard prose where "本期" might appear only inside appendix quotes; disallow in main body
FORBIDDEN_PERIOD_WORDS = ("本期", "上期", "环比上期")


def _esc(val: Any) -> str:
    if val is None or val == "":
        return "—"
    return html.escape(str(val))


def _fmt_num(val: Any, *, digits: int = 0) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    if digits == 0:
        return f"{int(round(val)):,}"
    return f"{val:,.{digits}f}"


def _fmt_pct(val: Any) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    return f"{val:.1f}%"


class FigCounter:
    def __init__(self) -> None:
        self.n = 0
        self.records: list[tuple[int, str, str]] = []

    def next(self, title: str, source: str = "中经社行业洞察系统") -> tuple[int, str]:
        self.n += 1
        self.records.append((self.n, title, source))
        return self.n, f"<i>图表 {self.n}</i>{_esc(title)}"


def _bar_rows(items: list[tuple[str, float, str]], *, bar_class: str = "p") -> str:
    if not items:
        return ""
    max_v = max((v for _, v, _ in items if isinstance(v, (int, float)) and v > 0), default=1.0)
    out = []
    for label, val, disp in items:
        pct = min(100.0, max(1.0, (val / max_v) * 100.0)) if val > 0 else 0.0
        out.append(
            f'<div class="bar-row">'
            f'<div class="lb">{_esc(label)}</div>'
            f'<div class="tr"><i class="{bar_class}" style="width:{pct:.1f}%"></i></div>'
            f'<div class="vl">{disp}</div>'
            f"</div>"
        )
    return "\n".join(out)


def _svg_bar_chart(points: list[tuple[str, float]], *, unit: str = "", color: str = "#1f3a5f") -> str:
    if not points:
        return ""
    w, h = 460, 185
    pad_l, pad_r, pad_t, pad_b = 44, 16, 20, 32
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    max_v = max((v for _, v in points if isinstance(v, (int, float))), default=1.0) or 1.0
    step = cw / max(1, len(points))
    bw = min(30.0, step * 0.56)
    bars = []
    for i, (lbl, val) in enumerate(points):
        bh = max(2.0, (max(0.0, val) / max_v) * ch)
        x = pad_l + i * step + (step - bw) / 2
        y = pad_t + ch - bh
        bars.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>'
            f'<text x="{x + bw/2:.1f}" y="{y - 4:.1f}" text-anchor="middle" font-size="9" fill="#465061">{val:,.1f}</text>'
            f'<text x="{x + bw/2:.1f}" y="{h - 10}" text-anchor="middle" font-size="9" fill="#8b94a3">{_esc(lbl)}</text>'
        )
    axis = f'<line x1="{pad_l}" y1="{pad_t+ch}" x2="{w-pad_r}" y2="{pad_t+ch}" stroke="#e8ebef"/>'
    unit_lbl = f'<text x="{pad_l}" y="12" font-size="9" fill="#8b94a3">{_esc(unit)}</text>' if unit else ""
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{unit_lbl}{axis}{"".join(bars)}</svg>'


def _svg_line_chart(
    labels: list[str],
    series: list[tuple[str, list[float | None], str]],
    *,
    unit: str = "%",
) -> str:
    if not labels or not series:
        return ""
    w, h = 460, 185
    pad_l, pad_r, pad_t, pad_b = 44, 16, 22, 32
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    vals = [v for _, pts, _ in series for v in pts if isinstance(v, (int, float))]
    if not vals:
        return ""
    vmin = min(0.0, min(vals))
    vmax = max(vals)
    span = (vmax - vmin) or 1.0
    n = max(1, len(labels) - 1)
    parts = [
        f'<line x1="{pad_l}" y1="{pad_t+ch}" x2="{w-pad_r}" y2="{pad_t+ch}" stroke="#e8ebef"/>',
        f'<text x="{pad_l}" y="12" font-size="9" fill="#8b94a3">{_esc(unit)}</text>',
    ]
    # Legend
    lx = w - pad_r - 10
    for name, _, col in reversed(series):
        parts.append(f'<text x="{lx}" y="12" text-anchor="end" font-size="9" fill="{col}">● {_esc(name)}</text>')
        lx -= max(58, len(name) * 11 + 16)
    for i, lbl in enumerate(labels):
        if len(labels) <= 8 or i % 2 == 0 or i == len(labels) - 1:
            x = pad_l + (i / n) * cw if len(labels) > 1 else pad_l + cw / 2
            parts.append(f'<text x="{x:.1f}" y="{h-10}" text-anchor="middle" font-size="9" fill="#8b94a3">{_esc(lbl)}</text>')
    for _, pts, col in series:
        coords = []
        for i, v in enumerate(pts):
            if not isinstance(v, (int, float)):
                continue
            x = pad_l + (i / n) * cw if len(labels) > 1 else pad_l + cw / 2
            y = pad_t + ch - ((v - vmin) / span) * ch
            coords.append((x, y, v))
        if len(coords) >= 2:
            d = " ".join(f"{'M' if idx == 0 else 'L'}{x:.1f},{y:.1f}" for idx, (x, y, _) in enumerate(coords))
            parts.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="2"/>')
        for x, y, _ in coords:
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.6" fill="{col}"/>')
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _render_ptree(tree: dict[str, Any]) -> str:
    l1_list = tree.get("下级节点") or []
    if not l1_list:
        return ""
    # Cap at 6 columns per zip spec
    shown_l1 = l1_list[:6]
    cols_html = []
    for l1 in shown_l1:
        l1_name = l1.get("节点名称") or ""
        l1_cnt = _fmt_num(l1.get("企业数量"))
        rows = []
        leaf_count = 0
        extra_count = 0
        extra_sum = 0
        for l2 in l1.get("下级节点") or []:
            l2_kids = l2.get("下级节点") or []
            tri = '<span class="tri">▾</span>' if l2_kids else ""
            rows.append(
                f'<div class="tn d1"><span class="nm">{tri}{_esc(l2.get("节点名称"))}</span>'
                f'<span class="num">{_fmt_num(l2.get("企业数量"))}</span></div>'
            )
            for l3 in l2_kids:
                l3_kids = l3.get("下级节点") or []
                if leaf_count >= 12 and not l3_kids:
                    extra_count += 1
                    extra_sum += int(l3.get("企业数量") or 0)
                    continue
                tri3 = '<span class="tri">▾</span>' if l3_kids else ""
                rows.append(
                    f'<div class="tn d2"><span class="nm">{tri3}{_esc(l3.get("节点名称"))}</span>'
                    f'<span class="num">{_fmt_num(l3.get("企业数量"))}</span></div>'
                )
                if not l3_kids:
                    leaf_count += 1
                for l4 in l3_kids[:6]:
                    if leaf_count >= 12:
                        extra_count += 1
                        extra_sum += int(l4.get("企业数量") or 0)
                        continue
                    rows.append(
                        f'<div class="tn d3"><span class="nm">{_esc(l4.get("节点名称"))}</span>'
                        f'<span class="num">{_fmt_num(l4.get("企业数量"))}</span></div>'
                    )
                    leaf_count += 1
        if extra_count > 0:
            rows.append(
                f'<div class="tn d2"><span class="nm">其余 {extra_count} 个节点合计</span>'
                f'<span class="num">{_fmt_num(extra_sum)}</span></div>'
            )
        cols_html.append(
            f'<div class="ptree-col">'
            f'<div class="ptree-hd">{_esc(l1_name)}<b>{l1_cnt} 家</b></div>'
            f'<div class="ptree-th"><span>产业节点</span><span>企业数</span></div>'
            f'<div class="ptree-body">{"".join(rows)}</div>'
            f"</div>"
        )
    return f'<div class="ptree" style="grid-template-columns:repeat({len(shown_l1)},1fr)">{"".join(cols_html)}</div>'


def _cn_sub(idx: int) -> str:
    return f"（{CN_NUMS[idx]}）" if idx < len(CN_NUMS) else f"（{idx + 1}）"


def _find_editorial_hits(editorial: dict[str, Any], word: str) -> list[str]:
    hits: list[str] = []
    for k, v in editorial.items():
        if isinstance(v, str) and word in v:
            idx = v.index(word)
            snippet = v[max(0, idx - 18) : idx + len(word) + 18]
            hits.append(f"{k}:「...{snippet}...」")
        elif isinstance(v, list):
            for i, item in enumerate(v):
                if isinstance(item, dict):
                    for sk, sv in item.items():
                        if isinstance(sv, str) and word in sv:
                            idx = sv.index(word)
                            snippet = sv[max(0, idx - 15) : idx + len(word) + 15]
                            hits.append(f"{k}[{i}].{sk}:「...{snippet}...」")
    return hits[:3]


def _check_compliance(
    html_text: str,
    cover_html: str,
    expected_figs: int,
    editorial: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    violations: list[dict[str, str]] = []
    # Strip style block and exclude appendix section before scanning main body prose
    body_only = re.sub(r"<style>.*?</style>", "", html_text, flags=re.S)
    main_html = body_only.split('<section class="chapter" id="sa">')[0]
    main_plain = re.sub(r"<[^>]+>", " ", main_html)

    for w in FORBIDDEN_WORDS + FORBIDDEN_PERIOD_WORDS:
        if w in main_plain:
            locs = _find_editorial_hits(editorial or {}, w)
            loc_str = f"（定位：{'; '.join(locs)}）" if locs else ""
            violations.append({"code": "forbidden_word", "detail": f"正文出现禁用词「{w}」{loc_str}"})

    if re.search(r"XHICC\d+|dz_[a-zA-Z0-9_]+|\b\d{6}\b", cover_html):
        violations.append({"code": "cover_internal_id", "detail": "封面包含产业编码或区域代码等内部标识"})

    fig_nums = [int(m) for m in re.findall(r"<i>图表\s+(\d+)</i>", html_text)]
    if fig_nums != list(range(1, expected_figs + 1)):
        violations.append(
            {
                "code": "figure_numbering",
                "detail": f"图表编号不连续：实际 {fig_nums}，期望 1..{expected_figs}",
            }
        )
    if "{{" in body_only or "}}" in body_only:
        violations.append({"code": "unfilled_placeholder", "detail": "存在未替换的占位符"})
    return violations


def render_html(data_dir: Path, editorial: dict[str, Any], output_path: Path) -> dict[str, Any]:
    ch01 = read_json(data_dir / "分章材料" / "ch01.json")
    ch02 = read_json(data_dir / "分章材料" / "ch02.json")
    ch03 = read_json(data_dir / "分章材料" / "ch03.json")
    ch04 = read_json(data_dir / "分章材料" / "ch04.json")
    ch05 = read_json(data_dir / "分章材料" / "ch05.json")
    appendix = read_json(data_dir / "分章材料" / "appendix.json")
    checks = read_json(data_dir / "缺项.json")
    tree = read_json(data_dir / "chart_data" / "chain_tree.json")

    scope = appendix["scope"]
    deleted = set(checks.get("deleted_sections") or [])
    coords = ch01["basic_coords"]
    region_name = scope["region_name"]
    industry_name = scope["industry_name"]
    as_of_str = scope["as_of"]
    d = date.fromisoformat(as_of_str)
    ym_str = f"{d.year} 年 {d.month} 月"
    as_of_cn = f"{d.year} 年 {d.month} 月 {d.day} 日"
    report_title = f"{region_name}{industry_name}产业发展监测报告"

    css = CSS_PATH.read_text(encoding="utf-8") if CSS_PATH.is_file() else ""
    figs = FigCounter()

    # Cover (strictly 3 items: institution, report title, YYYY 年 M 月)
    cover_html = (
        '<header class="cover">'
        '<div class="brand">新华社中国经济信息社</div>'
        f"<h1>{_esc(report_title)}</h1>"
        f'<div class="date">{_esc(ym_str)}</div>'
        "</header>"
    )

    # Determine visible chapters
    has_ch3 = "ch3_benchmark" not in deleted and bool(ch03.get("ranking_rows"))
    has_ch4 = "ch4_policy" not in deleted and bool(
        ch04.get("national_policies") or ch04.get("local_policies")
    )
    has_ch5 = "ch5_company_news" not in deleted and bool(ch05.get("company_opinions"))

    toc_entries = [
        ("s1", "01", "一、区域产业概况", "定义分类、产业链结构与空间承载格局"),
        ("s2", "02", "二、产业活跃度监测", "环节分布、主体资质、上市财务与资金动态"),
    ]
    if has_ch3:
        toc_entries.append(("s3", "03", "三、区域对标分析", "综合评分、六维差距、重点指标与环节位次"))
    if has_ch4:
        toc_entries.append(("s4", "04", "四、产业政策", "国家与地方层面宏观及产业指导政策"))
    if has_ch5:
        toc_entries.append(("s5", "05", "五、重点企业动向", "代表企业近一年经营与舆情动态"))
    toc_entries.append(("sa", "附录", "附录", "数据引用说明、缺失记录、产业结构树与名词解释"))

    toc_page = (
        '<section class="tocpage">'
        '<div class="tocpage-hd">目　录<span>CONTENTS</span></div>'
        '<div class="toc-list">'
        + "".join(
            f'<a href="#{aid}"><b>{num}</b><span class="t">{_esc(t)}</span><span class="d">{_esc(desc)}</span></a>'
            for aid, num, t, desc in toc_entries
        )
        + "</div></section>"
    )
    sticky_nav = (
        '<nav class="toc">'
        + "".join(
            f'<a href="#{aid}"><b>{num}</b>{_esc(t.split("、")[-1])}</a>'
            for aid, num, t, _ in toc_entries
        )
        + "</nav>"
    )

    # ---------------- Chapter 1 ----------------
    c1_sub = 0
    c1_parts = [
        '<section class="chapter" id="s1">',
        '<div class="ch-head"><div class="num">01</div><h2>一、区域产业概况</h2><div class="en">OVERVIEW</div></div>',
    ]
    lead_text = editorial.get("ch1_lead") or (
        f"截至 {as_of_cn}，{region_name}{industry_name}产业集聚企业 {_fmt_num(coords.get('local_total'))} 家，"
        f"占全国比重 {_fmt_pct(coords.get('national_share_pct'))}；产业综合评分 {_fmt_num(coords.get('score'), digits=2)} 分"
        f"（{coords.get('grade') or '—'} 级），在全国 {coords.get('national_denom') or '—'} 个同层级地区中居第 "
        f"{coords.get('national_rank') or '—'} 位。"
    )
    c1_parts.append(f'<p class="lead">{_esc(lead_text)}</p>')
    c1_parts.append(
        '<div class="kpis">'
        f'<div class="kpi"><div class="k">本地产业企业数</div><div class="v">{_fmt_num(coords.get("local_total"))}<small>家</small></div>'
        f'<div class="s">占全国 {_fmt_pct(coords.get("national_share_pct"))}</div></div>'
        f'<div class="kpi"><div class="k">综合评分与等级</div><div class="v">{_fmt_num(coords.get("score"), digits=2)}<small>{_esc(coords.get("grade"))} 级</small></div>'
        f'<div class="s">评价年份 {_esc(coords.get("eval_year"))}</div></div>'
        f'<div class="kpi"><div class="k">全国同层级位次</div><div class="v">第 {_esc(coords.get("national_rank"))}<small>/ {_esc(coords.get("national_denom"))}</small></div>'
        f'<div class="s">同层级对标</div></div>'
        f'<div class="kpi"><div class="k">产业链一级分段</div><div class="v">{len(ch01.get("l1_segments") or [])}<small>段</small></div>'
        f'<div class="s">数据截至 {_esc(as_of_str)}</div></div>'
        "</div>"
    )

    # 1(1) Definition & Classification
    c1_parts.append(f"<h3>{_cn_sub(c1_sub)}定义及分类</h3>")
    c1_sub += 1
    if ch01.get("definition_brief"):
        c1_parts.append(f"<p>{_esc(ch01['definition_brief'])}</p>")
    if editorial.get("ch1_definition_comment"):
        c1_parts.append(f"<p>{_esc(editorial['ch1_definition_comment'])}</p>")
    l1_segs = ch01.get("l1_segments") or []
    if l1_segs:
        max_l1 = max((s.get("local_count") or 0 for s in l1_segs), default=0)
        _, ftitle = figs.next(f"{region_name}{industry_name}产业链一级分段结构")
        cards = "".join(
            f'<div class="{"on" if (s.get("local_count") or 0) == max_l1 and max_l1 > 0 else ""}">'
            f'<h5>{_esc(s.get("name"))}</h5>'
            f'<p>本地 {_fmt_num(s.get("local_count"))} 家 · 评分 {_fmt_num(s.get("score"), digits=2)}</p></div>'
            for s in l1_segs
        )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f'<div class="chain">{cards}</div>'
            '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
        )

    # 1(2) Chain structure
    c1_parts.append(f"<h3>{_cn_sub(c1_sub)}产业链结构</h3>")
    c1_sub += 1
    if editorial.get("ch1_structure_narrative"):
        c1_parts.append(f"<p>{_esc(editorial['ch1_structure_narrative'])}</p>")
    if tree:
        _, ftitle = figs.next(f"{region_name}{industry_name}产业链层级结构树")
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f"{_render_ptree(tree)}"
            '<div class="fig-src">资料来源：中经社行业洞察系统（各一级分段企业数因多标签可大于根节点总数，不配平）</div></div>'
        )

    # 1(3) Region distribution (if present)
    reg_dist = ch01.get("region_distribution") or []
    if "ch1_region_dist" not in deleted and reg_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}区域产业分布</h3>")
        c1_sub += 1
        bar_items = []
        for r in reg_dist[:16]:
            nm = r.get("区域名称") or r.get("区域") or ""
            cnt = float(r.get("企业数量") or r.get("企业数") or 0)
            ratio = r.get("企业数量比例") or r.get("占比")
            disp = f"<b>{_fmt_num(cnt)}</b> 家" + (f" · {ratio}" if ratio is not None else "")
            bar_items.append((nm, cnt, disp))
        _, ftitle = figs.next(f"{region_name}{industry_name}下辖区域企业分布")
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f'{_bar_rows(bar_items, bar_class="p")}'
            '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
        )
        if editorial.get("ch1_region_judgment"):
            c1_parts.append(f"<p>{_esc(editorial['ch1_region_judgment'])}</p>")

    # 1(4) Park distribution (kept when data exists!)
    park_dist = ch01.get("park_distribution") or []
    if "ch1_park_dist" not in deleted and park_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}园区分布</h3>")
        c1_sub += 1
        _, ftitle = figs.next(f"{region_name}{industry_name}重点园区承载分布")
        rows_html = "".join(
            "<tr>"
            f"<td>{_esc(p.get('园区名称') or p.get('park_name'))}</td>"
            f"<td>{_esc(p.get('园区级别') or p.get('park_class'))}</td>"
            f'<td class="n">{_fmt_num(p.get("本产业企业数") or p.get("company_count") or p.get("企业数量"))}</td>'
            f'<td class="n">{_fmt_num(p.get("园区企业总数") or p.get("park_total_company_count"))}</td>'
            f'<td class="n">{_esc(p.get("产业密度") or p.get("ratio"))}</td>'
            "</tr>"
            for p in park_dist[:10]
        )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>园区名称</th><th>园区级别</th><th class="n">本产业企业数</th><th class="n">园区企业总数</th><th class="n">产业密度</th>'
            f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
        )
        if editorial.get("ch1_park_judgment"):
            c1_parts.append(f"<p>{_esc(editorial['ch1_park_judgment'])}</p>")

    c1_parts.append("</section>")

    # ---------------- Chapter 2 ----------------
    c2_sub = 0
    c2_parts = [
        '<section class="chapter" id="s2">',
        '<div class="ch-head"><div class="num">02</div><h2>二、产业活跃度监测</h2><div class="en">ACTIVITY</div></div>',
    ]

    # 2(1) Segment activity
    segs = ch02.get("segments") or []
    if "ch2_segments" not in deleted and segs:
        c2_parts.append(f"<h3>{_cn_sub(c2_sub)}产业环节活跃度</h3>")
        c2_sub += 1
        _, ftitle = figs.next(f"{region_name}{industry_name}主要产业环节企业规模对比（{ch02.get('granularity_note') or 'L3'}）")
        rows_html = "".join(
            "<tr>"
            f"<td>{_esc(s.get('name'))}</td>"
            f'<td class="n">{_fmt_num(s.get("local_count"))}</td>'
            f'<td class="n">{_fmt_num(s.get("national_count"))}</td>'
            f'<td class="n">{_fmt_pct(s.get("share_pct"))}</td>'
            "</tr>"
            for s in segs[:20]
        )
        c2_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>产业环节</th><th class="n">本地企业数</th><th class="n">全国企业数</th><th class="n">本地占全国</th>'
            f"</tr></thead><tbody>{rows_html}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统（按本地企业数降序排列）</div></div>'
        )
        if editorial.get("ch2_segment_judgment"):
            c2_parts.append(f"<p>{_esc(editorial['ch2_segment_judgment'])}</p>")

    # 2(2) Subject activity (11 quality entities + key companies + structure + innovation)
    c2_parts.append(f"<h3>{_cn_sub(c2_sub)}主体活跃度</h3>")
    c2_sub += 1
    qrows = ch02.get("quality_entities") or []
    _, ftitle = figs.next(f"{region_name}{industry_name}十一类优质主体分布")
    q_html = "".join(
        "<tr>"
        f"<td>{_esc(q.get('name'))}</td>"
        f'<td class="n">{_fmt_num(q.get("local"))}</td>'
        f'<td class="n">{_fmt_num(q.get("national"))}</td>'
        f'<td class="n">{_fmt_pct(q.get("share_pct"))}</td>'
        "</tr>"
        for q in qrows
    )
    c2_parts.append(
        f'<div class="fig"><div class="fig-title">{ftitle}</div>'
        '<div class="tbl-wrap"><table><thead><tr>'
        '<th>主体类型</th><th class="n">本地企业数</th><th class="n">全国企业数</th><th class="n">本地占全国</th>'
        f"</tr></thead><tbody>{q_html}</tbody></table></div>"
        '<div class="fig-src">资料来源：中经社行业洞察系统（科技资质均为有效口径，各类互不排斥，不设合计行）</div></div>'
    )
    if editorial.get("ch2_quality_judgment"):
        c2_parts.append(f"<p>{_esc(editorial['ch2_quality_judgment'])}</p>")

    companies = ch02.get("companies") or []
    if companies:
        _, ftitle = figs.next(f"{region_name}{industry_name}重点企业清单")
        comp_rows = "".join(
            "<tr>"
            f'<td class="n">{idx}</td>'
            f"<td>{_esc(c.get('name'))}</td>"
            f"<td>{_esc(c.get('district'))}</td>"
            f'<td class="n">{_esc(c.get("registered_capital"))}</td>'
            f'<td class="n">{_esc(c.get("established_year"))}</td>'
            f'<td>{_esc("、".join((c.get("qualifications") or [])[:4]))}</td>'
            "</tr>"
            for idx, c in enumerate(companies[:20], 1)
        )
        c2_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>企业名称</th><th>所在区</th><th class="n">注册资本</th><th class="n">成立年份</th><th>主要资质</th>'
            f"</tr></thead><tbody>{comp_rows}</tbody></table></div>"
            f'<div class="fig-src">资料来源：中经社行业洞察系统（{_esc(ch02.get("companies_sort_note"))}）</div></div>'
        )
        if editorial.get("ch2_company_judgment"):
            c2_parts.append(f"<p>{_esc(editorial['ch2_company_judgment'])}</p>")

    # Structure (capital & age side-by-side)
    cap_dist = ch02.get("capital_distribution") or []
    age_dist = ch02.get("age_distribution") or []
    if cap_dist or age_dist:
        _, ftitle = figs.next(f"{region_name}{industry_name}企业注册资本与经营年限分布")
        cap_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in cap_dist],
            bar_class="p",
        )
        age_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in age_dist],
            bar_class="a",
        )
        c2_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="cols2">'
            f'<div><div class="ch">注册资本分布</div>{cap_bars}</div>'
            f'<div><div class="ch">经营年限分布</div>{age_bars}</div>'
            "</div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
        )
        if editorial.get("ch2_structure_judgment"):
            c2_parts.append(f"<p>{_esc(editorial['ch2_structure_judgment'])}</p>")

    # Innovation narrative (in-prose per zip spec)
    innov = ch02.get("innovation_local") or {}
    if editorial.get("ch2_innovation_narrative"):
        c2_parts.append(f"<p>{_esc(editorial['ch2_innovation_narrative'])}</p>")
    elif innov:
        c2_parts.append(
            f"<p>创新产出方面，截至 {_esc(innov.get('年份') or d.year)} 年，{region_name}{industry_name}产业累计专利 "
            f"{_fmt_num(innov.get('专利总量'))} 件、软件著作权 {_fmt_num(innov.get('软件著作权总量'))} 件、"
            f"商标 {_fmt_num(innov.get('商标总量'))} 件。</p>"
        )

    # 2(3) Listed Financial (2x2 grid)
    fin_rows = ch02.get("listed_financial_trend") or []
    if "ch2_financial" not in deleted and fin_rows:
        c2_parts.append(f"<h3>{_cn_sub(c2_sub)}产业财务分析</h3>")
        c2_sub += 1
        recent = fin_rows[-8:]
        labels = [str(r.get("报告期") or r.get("年份") or r.get("日期") or "") for r in recent]
        rev_pts = [(lbl, float(r.get("营业总收入") or r.get("营收总额") or 0)) for lbl, r in zip(labels, recent)]
        gm_vals = [float(r["平均销售毛利率"]) if isinstance(r.get("平均销售毛利率"), (int, float)) else None for r in recent]
        nm_vals = [float(r["平均销售净利率"]) if isinstance(r.get("平均销售净利率"), (int, float)) else None for r in recent]
        to_vals = [float(r["总资产周转率"]) if isinstance(r.get("总资产周转率"), (int, float)) else None for r in recent]
        dr_vals = [float(r["平均资产负债率"]) if isinstance(r.get("平均资产负债率"), (int, float)) else None for r in recent]

        _, ft1 = figs.next(f"{region_name}{industry_name}上市企业营业总收入走势")
        _, ft2 = figs.next(f"{region_name}{industry_name}上市企业盈利能力走势")
        _, ft3 = figs.next(f"{region_name}{industry_name}上市企业营运能力走势")
        _, ft4 = figs.next(f"{region_name}{industry_name}上市企业偿债能力走势")
        c2_parts.append(
            '<div class="figgrid">'
            f'<div class="fig"><div class="fig-title">{ft1}</div>{_svg_bar_chart(rev_pts, unit="亿元/万元")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft2}</div>{_svg_line_chart(labels, [("毛利率", gm_vals, "#1f3a5f"), ("净利率", nm_vals, "#2e7d6b")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft3}</div>{_svg_line_chart(labels, [("总资产周转率", to_vals, "#1f3a5f")], unit="次")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft4}</div>{_svg_line_chart(labels, [("资产负债率", dr_vals, "#b4553f")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            "</div>"
        )
        if editorial.get("ch2_financial_judgment"):
            c2_parts.append(f"<p>{_esc(editorial['ch2_financial_judgment'])}</p>")

    # 2(4) Financing Activity
    fin_ov = ch02.get("financing_overview") or {}
    fin_tr = ch02.get("financing_trend") or {}
    inv = ch02.get("investors") or {}
    if "ch2_financing" not in deleted and (fin_ov.get("事件数") or fin_tr.get("历年趋势")):
        c2_parts.append(f"<h3>{_cn_sub(c2_sub)}资金活跃度</h3>")
        c2_sub += 1
        ftypes = fin_ov.get("融资类型分布") or []
        famt = fin_ov.get("金额区间分布") or []
        if ftypes or famt:
            _, ft_fin = figs.next(f"{region_name}{industry_name}融资类型与金额区间分布（{_esc(fin_ov.get('年份') or d.year)} 年）")
            t_bars = _bar_rows(
                [(str(x.get("融资类型") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in ftypes],
                bar_class="p",
            )
            a_bars = _bar_rows(
                [(str(x.get("区间标签") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in famt],
                bar_class="a",
            )
            c2_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_fin}</div>'
                f'<div class="cols2"><div><div class="ch">融资类型分布（共 {_fmt_num(fin_ov.get("事件数"))} 笔）</div>{t_bars}</div>'
                f'<div><div class="ch">金额区间分布</div>{a_bars}</div></div>'
                '<div class="fig-src">资料来源：中经社行业洞察系统（披露制全口径）</div></div>'
            )
        yearly = fin_tr.get("历年趋势") or []
        if yearly:
            _, ft_tr = figs.next(f"{region_name}{industry_name}历年融资金额趋势")
            pts = [(str(y.get("年份") or ""), float(y.get("金额") or 0) / 10000.0) for y in yearly]
            c2_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_tr}</div>'
                f'{_svg_bar_chart(pts, unit="亿元", color="#2e7d6b")}'
                '<div class="fig-src">资料来源：中经社行业洞察系统（金额按折人民币汇总，单位亿元；未过完年度不计同比）</div></div>'
            )
        inv_rows = inv.get("投资方") or []
        if inv_rows:
            _, ft_inv = figs.next(f"{region_name}{industry_name}活跃投资机构与资方清单")
            i_html = "".join(
                "<tr>"
                f"<td>{_esc(x.get('投资方名称'))}</td>"
                f'<td class="n">{_fmt_num(x.get("投资金额"), digits=2)} {_esc(x.get("投资金额单位") or "万元")}</td>'
                f'<td class="n">{_fmt_num(x.get("事件数"))}</td>'
                f"<td>{_esc(x.get('首次投资日期'))}</td>"
                "</tr>"
                for x in inv_rows[:10]
            )
            c2_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_inv}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th>机构名称</th><th class="n">披露金额</th><th class="n">事件数</th><th>首次投资日期</th>'
                f"</tr></thead><tbody>{i_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统（全口径披露，含商业银行及创投机构）</div></div>'
            )
        if editorial.get("ch2_financing_judgment"):
            c2_parts.append(f"<p>{_esc(editorial['ch2_financing_judgment'])}</p>")

    c2_parts.append("</section>")

    # ---------------- Chapter 3 ----------------
    c3_parts: list[str] = []
    if has_ch3:
        c3_sub = 0
        c3_parts.extend([
            '<section class="chapter" id="s3">',
            '<div class="ch-head"><div class="num">03</div><h2>三、区域对标分析</h2><div class="en">BENCHMARK</div></div>',
        ])
        # 3(1) Score & grade + explanatory table (not counted in figure numbers per zip spec)
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}综合评分与等级</h3>")
        c3_sub += 1
        c3_parts.append(
            "<p>产业链评价模型从产业规模、优质企业、创新能力、融资能力、产业效益、成长能力六大维度切入，"
            "整合超 60 项细分指标，对区域产业链发展水平进行量化分析，输出 0—100 分的产业综合评分与各维度分项评分，"
            "并据此划定 A、B、C、D、E 五个等级。</p>"
            '<div class="def"><div class="def-hd">产业链综合评价等级说明（说明性表格，不入图号）</div>'
            "<table><thead><tr><th>等级</th><th>分数区间</th><th>含义</th></tr></thead><tbody>"
            '<tr><td class="nw">A 优秀</td><td>85—100 分</td><td>区域的该产业在全国范围内具有领先优势</td></tr>'
            '<tr><td class="nw">B 良好</td><td>70—84 分</td><td>区域的该产业在全国范围内表现良好</td></tr>'
            '<tr><td class="nw">C 一般</td><td>60—69 分</td><td>区域的该产业竞争力处于中等水平</td></tr>'
            '<tr><td class="nw">D 较弱</td><td>50—59 分</td><td>区域的该产业竞争力处于偏下水平</td></tr>'
            '<tr><td class="nw">E 薄弱</td><td>0—49 分</td><td>区域的该产业竞争力存在显著不足</td></tr>'
            "</tbody></table></div>"
        )
        r_rows = ch03.get("ranking_rows") or []
        _, ft_rank = figs.next(f"全国同层级{industry_name}综合评分对标（前 {min(15, len(r_rows))} 位）")
        rk_html = "".join(
            f'<tr class="{"hl" if str(r.get("区域代码") or "") == scope["region_code"] else ""}">'
            f'<td class="n">{_esc(r.get("全国排名"))}</td>'
            f"<td>{_esc(r.get('区域名称'))}</td>"
            f'<td class="n">{_fmt_num(r.get("产业综合得分"), digits=2)}</td>'
            f"<td>{_esc(r.get('产业等级'))}</td>"
            f'<td class="n">{_fmt_num(r.get("产业规模得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("优质企业得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("创新能力得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("融资能力得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("产业效益得分"), digits=2)}</td>'
            f'<td class="n">{_fmt_num(r.get("成长能力得分"), digits=2)}</td>'
            "</tr>"
            for r in r_rows[:15]
        )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_rank}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">位次</th><th>地区</th><th class="n">综合</th><th>等级</th>'
            '<th class="n">规模</th><th class="n">优质</th><th class="n">创新</th>'
            '<th class="n">融资</th><th class="n">效益</th><th class="n">成长</th>'
            f"</tr></thead><tbody>{rk_html}</tbody></table></div>"
            f'<div class="fig-src">资料来源：中经社行业洞察系统（同层级共 {_esc(ch03.get("total_matched"))} 个地区参评）</div></div>'
        )
        if editorial.get("ch3_score_judgment"):
            c3_parts.append(f"<p>{_esc(editorial['ch3_score_judgment'])}</p>")

        # 3(2) Six-dimension comparison
        six = (ch03.get("local_evaluation") or {}).get("six_dims") or []
        if six:
            c3_parts.append(f"<h3>{_cn_sub(c3_sub)}分维度对标</h3>")
            c3_sub += 1
            _, ft_six = figs.next(f"{region_name}{industry_name}六维评分明细与全国位次")
            s_html = "".join(
                "<tr>"
                f"<td>{_esc(x.get('维度'))}</td>"
                f'<td class="n">{_fmt_num(x.get("评分"), digits=2)}</td>'
                f"<td>{_esc(x.get('等级'))}</td>"
                f'<td class="n">{_esc(x.get("全国排名"))} / {_esc(x.get("全国同业数"))}</td>'
                "</tr>"
                for x in six
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_six}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th>评价维度</th><th class="n">本区评分</th><th>等级</th><th class="n">全国位次</th>'
                f"</tr></thead><tbody>{s_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
            )
            if editorial.get("ch3_dim_judgment"):
                c3_parts.append(f"<p>{_esc(editorial['ch3_dim_judgment'])}</p>")

        # 3(3) Key absolute metrics comparison
        peers = ch03.get("benchmark_peers") or []
        if peers:
            c3_parts.append(f"<h3>{_cn_sub(c3_sub)}重点指标对标</h3>")
            c3_sub += 1
            _, ft_met = figs.next(f"{region_name}与对标地区{industry_name}重点指标绝对值对比")
            qmap_local = {q["name"]: q.get("local") for q in qrows}
            p_cols = peers[:4]
            headers = "".join(f'<th class="n">{_esc(p.get("region_name"))}</th>' for p in p_cols)
            metric_defs = [
                ("产业企业数", "工商登记，本产业打标", coords.get("local_total"), "company_total"),
                ("高新技术企业", "有效资质", qmap_local.get("高新技术企业"), "high_tech"),
                ("专精特新小巨人", "有效资质", qmap_local.get("专精特新小巨人"), "little_giant"),
                ("A股上市企业", "主板/创业板/科创板/北交所", qmap_local.get("A股上市"), "a_share"),
                ("发明及专利累计", "平台统计口径", (ch02.get("innovation_local") or {}).get("专利总量"), "patent_total"),
            ]
            m_html = "".join(
                "<tr>"
                f"<td>{mname}</td><td>{mcal}</td>"
                f'<td class="n"><strong>{_fmt_num(lval)}</strong></td>'
                + "".join(f'<td class="n">{_fmt_num(p.get(pkey))}</td>' for p in p_cols)
                + "</tr>"
                for mname, mcal, lval, pkey in metric_defs
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_met}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                f'<th>指标</th><th>口径</th><th class="n">{_esc(region_name)}</th>{headers}'
                f"</tr></thead><tbody>{m_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统（同一时点、同一产业编码重跑）</div></div>'
            )
            if editorial.get("ch3_metric_judgment"):
                c3_parts.append(f"<p>{_esc(editorial['ch3_metric_judgment'])}</p>")

        # 3(4) Node contrast
        if segs:
            c3_parts.append(f"<h3>{_cn_sub(c3_sub)}重点环节对标</h3>")
            c3_sub += 1
            _, ft_nd = figs.next(f"{region_name}{industry_name}主要环节评分与全国位次")
            nd_rows = "".join(
                "<tr>"
                f"<td>{_esc(s.get('name'))}</td>"
                f'<td class="n">{_fmt_num(s.get("score"), digits=2)}</td>'
                f'<td class="n">{_esc(s.get("national_rank"))}</td>'
                f'<td class="n">{_fmt_num(s.get("local_count"))}</td>'
                "</tr>"
                for s in segs[:15]
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_nd}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th>产业环节</th><th class="n">综合评分</th><th class="n">全国位次</th><th class="n">本地企业数</th>'
                f"</tr></thead><tbody>{nd_rows}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
            )
            if editorial.get("ch3_node_judgment"):
                c3_parts.append(f"<p>{_esc(editorial['ch3_node_judgment'])}</p>")
        c3_parts.append("</section>")

    # ---------------- Chapter 4 ----------------
    c4_parts: list[str] = []
    if has_ch4:
        c4_parts.extend([
            '<section class="chapter" id="s4">',
            '<div class="ch-head"><div class="num">04</div><h2>四、产业政策</h2><div class="en">POLICY</div></div>',
        ])
        if editorial.get("ch4_policy_narrative"):
            c4_parts.append(f"<p>{_esc(editorial['ch4_policy_narrative'])}</p>")
        sel_pols = editorial.get("ch4_selected_policies") or (
            ch04.get("national_policies", []) + ch04.get("local_policies", [])
        )
        nat_pols = [p for p in sel_pols if p.get("group") == "national"]
        loc_pols = [p for p in sel_pols if p.get("group") != "national"]
        _, ft_pol = figs.next(f"{region_name}{industry_name}近两年重点产业政策清单")
        idx = 1
        p_rows: list[str] = []
        if nat_pols:
            p_rows.append('<tr class="grp"><td colspan="3">国家层面</td></tr>')
            for p in nat_pols:
                core = p.get("core_summary") or f"{p.get('date') or ''}，{p.get('issuer') or ''}印发《{p.get('title') or ''}》。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(p.get("title"))}</td><td>{_esc(core)}</td></tr>'
                )
                idx += 1
        if loc_pols:
            p_rows.append('<tr class="grp"><td colspan="3">地方层面</td></tr>')
            for p in loc_pols:
                core = p.get("core_summary") or f"{p.get('date') or ''}，{p.get('issuer') or ''}印发《{p.get('title') or ''}》。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(p.get("title"))}</td><td>{_esc(core)}</td></tr>'
                )
                idx += 1
        c4_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_pol}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>政策标题</th><th>核心内容</th>'
            f'</tr></thead><tbody>{"".join(p_rows)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察系统政策库</div></div>'
            "</section>"
        )

    # ---------------- Chapter 5 ----------------
    c5_parts: list[str] = []
    if has_ch5:
        c5_parts.extend([
            '<section class="chapter" id="s5">',
            '<div class="ch-head"><div class="num">05</div><h2>五、重点企业动向</h2><div class="en">DYNAMICS</div></div>',
        ])
        if editorial.get("ch5_company_news_narrative"):
            c5_parts.append(f"<p>{_esc(editorial['ch5_company_news_narrative'])}</p>")
        sel_ops = editorial.get("ch5_selected_opinions") or ch05.get("company_opinions") or []
        _, ft_op = figs.next(f"{region_name}{industry_name}重点企业近一年动态清单")
        op_rows = "".join(
            f'<tr><td class="n">{i}</td><td>{_esc(o.get("title"))}</td>'
            f'<td>{_esc(o.get("core_summary") or o.get("summary") or "")}'
            f'{("（" + _esc(o.get("source")) + "）") if o.get("source") and o.get("source") not in str(o.get("core_summary") or "") else ""}</td></tr>'
            for i, o in enumerate(sel_ops[:12], 1)
        )
        c5_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_op}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>动态标题</th><th>核心内容</th>'
            f"</tr></thead><tbody>{op_rows}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统舆情库</div></div>'
            "</section>"
        )

    # ---------------- Appendix ----------------
    miss_rows = "".join(
        f"<tr><td>{_esc(m.get('module'))}</td><td>{_esc(m.get('reason'))}</td></tr>"
        for m in (checks.get("missing_modules") or [])
    )
    src_rows = "".join(
        f'<tr><td class="n">图表 {num}</td><td>{_esc(title)}</td><td>{_esc(src)}</td></tr>'
        for num, title, src in figs.records
    )
    glossary = editorial.get("appendix_glossary") or [
        {"term": "新华特色产业链（SELECTED）", "desc": "中国经济信息社行业洞察系统构建的标准产业链分类体系。"}
    ]
    gloss_html = "".join(
        f"<p><strong>{_esc(g.get('term'))}</strong>：{_esc(g.get('desc'))}</p>"
        for g in glossary
    )
    chain_note = (
        "定制化产业链（非新华特色产业链），不与新华链报告横向比较。"
        if scope.get("is_custom_chain")
        else "新华特色产业链（SELECTED）。"
    )
    cc = checks.get("cross_interface_counts") or {}
    appendix_html = (
        '<section class="chapter" id="sa">'
        '<div class="ch-head"><div class="num">附录</div><h2>附录</h2><div class="en">APPENDIX</div></div>'
        "<h3>（一）数据引用与口径说明</h3>"
        f"<p>本报告数据均来自「行业洞察系统」（中国经济信息社自研产业大数据平台，https://sh.ceis.cn），"
        f"数据截至 {as_of_cn}。所选产业节点：{ _esc(industry_name) }（编码 { _esc(scope.get('industry_code')) }，"
        f"区域代码 { _esc(scope.get('region_code')) }），体系：{chain_note}"
        f"主口径企业总数取自产业画像（{_fmt_num(cc.get('portrait'))} 家）；产业详情（{_fmt_num(cc.get('detail'))} 家）、"
        f"产业树根节点（{_fmt_num(cc.get('tree_root'))} 家）与企业筛选列表（{_fmt_num(cc.get('find_companies'))} 家）因统计口径差异分列呈现，不强行配平。</p>"
        '<div class="tbl-wrap"><table><thead><tr><th class="n">图表编号</th><th>图表标题</th><th>资料来源</th></tr></thead>'
        f"<tbody>{src_rows}</tbody></table></div>"
        "<h3>（二）缺失模块说明</h3>"
        '<div class="tbl-wrap"><table><thead><tr><th>缺失模块</th><th>原因</th></tr></thead>'
        f"<tbody>{miss_rows}</tbody></table></div>"
        "<h3>（三）名词解释</h3>"
        f"{gloss_html}"
        "</section>"
    )

    footer_html = (
        '<footer style="padding:24px 64px 12px;border-top:1px solid var(--line);font-size:11.5px;color:var(--ink3);display:flex;justify-content:space-between;">'
        f"<span>新华社中国经济信息社 · {_esc(report_title)}</span>"
        f"<span>数据截至 {_esc(as_of_cn)}</span>"
        "</footer>"
    )

    full_html = (
        "<!DOCTYPE html>\n"
        '<html lang="zh-CN">\n<head>\n<meta charset="UTF-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{_esc(report_title)}（{_esc(ym_str)}）</title>\n"
        f"<style>\n{css}\n</style>\n</head>\n<body>\n<div class=\"page\">\n"
        f"{cover_html}\n{toc_page}\n{sticky_nav}\n"
        f'{"".join(c1_parts)}\n{"".join(c2_parts)}\n{"".join(c3_parts)}\n'
        f'{"".join(c4_parts)}\n{"".join(c5_parts)}\n{appendix_html}\n{footer_html}\n'
        "</div>\n</body>\n</html>\n"
    )

    violations = _check_compliance(full_html, cover_html, figs.n, editorial)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(full_html, encoding="utf-8")

    status = "ready" if not violations else "violations"
    receipt = {
        "status": status,
        "output": str(output_path),
        "figure_count": figs.n,
        "deleted_sections": sorted(deleted),
        "violations": violations,
    }
    if status == "ready":
        receipt["next_action"] = (
            f"已通过全部合规自检并生成最终 HTML，请立即调用 present_files(filepaths=['{output_path}']) 交付，"
            "禁止运行任何额外的 bash 文件检查命令。"
        )
    return receipt


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_dir", type=Path, help="Published region-* workspace directory")
    parser.add_argument("output_html", type=Path, help="Target HTML output path")
    parser.add_argument("--editorial", type=Path, default=None, help="Path to editorial.json")
    parser.add_argument("--receipt-dir", type=Path, default=None, help="Optional directory to write render receipt")
    args = parser.parse_args()

    editorial = read_json(args.editorial) if args.editorial and args.editorial.is_file() else {}
    receipt = render_html(args.data_dir, editorial, args.output_html)
    if args.receipt_dir:
        write_json(args.receipt_dir / "render_receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    if receipt["status"] != "ready":
        parser.exit(1)


if __name__ == "__main__":
    main()
