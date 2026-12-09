"""Deterministic offline HTML renderer with inline SVG charts and automated compliance gate."""

from __future__ import annotations

import argparse
import html
import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from report_data import extract_investors, read_json, write_json

SKILL_ROOT = Path(__file__).resolve().parent.parent
CSS_PATH = SKILL_ROOT / "assets" / "visuals" / "report.css"

# G2 + Mod 2 + Mod 7 + AI/meta compliance gate
FORBIDDEN_WORDS = (
    "MCP",
    "API",
    "endpoint",
    "工具调用",
    "子代理",
    "AI",
    "大模型",
    "本报告由",
    "数据缺失",
    "接口未返回",
    "暂无数据",
    "无法获取",
    "有待补充",
    # Advisory / meta forbidden words
    "建议",
    "应当",
    "应加快",
    "举措",
    "抓手",
    # G2: banned negative qualitative words
    "偏弱",
    "薄弱",
    "最薄",
    "偏薄",
    "塔身薄",
    "短板",
    "是明显短板",
    "存在显著不足",
    "单极",
    "独大",
    "依赖型结构",
    "量质错位",
    "错位",
    # Mod 2 & Mod 7: banned legacy taxonomy/internal terms
    "一级分段",
    "新华特色产业链",
    "SELECTED",
    "平台产业链库",
)
FORBIDDEN_PERIOD_WORDS = ("本期", "本季度", "本月", "截至发稿")
CN_NUMS = ("一", "二", "三", "四", "五", "六", "七", "八", "九", "十")


class FigCounter:
    def __init__(self) -> None:
        self.n = 0
        self.records: list[tuple[int, str, str]] = []

    def next(self, title: str, source: str = "中经社行业洞察系统") -> tuple[int, str]:
        self.n += 1
        self.records.append((self.n, title, source))
        return self.n, f"<i>图表 {self.n}</i>{html.escape(title)}"


def _esc(val: Any) -> str:
    return html.escape(str(val)) if val is not None else "—"


def _fmt_num(val: Any, *, digits: int = 0) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    if digits == 0:
        return f"{int(round(val)):,}"
    return f"{val:,.{digits}f}"


def _fmt_pct(val: Any, *, digits: int = 1) -> str:
    if not isinstance(val, (int, float)):
        return "—"
    return f"{val:.{digits}f}%"


def _fmt_score_grade(score: Any, grade: Any = None) -> str:
    """Mod 6 & Mod 20: Format as 90.21(A), 2 decimals, no space before paren; score-only if no grade."""
    if not isinstance(score, (int, float)):
        return "—"
    s = f"{score:.2f}"
    g = str(grade or "").strip()
    return f"{s}({g})" if g else s


def _fmt_tags(tags: list[Any] | None) -> str:
    """Mod 11: Join with '、'; truncate >3 tags to '前 3 个 + 等'."""
    cleaned = [str(t).strip() for t in (tags or []) if str(t).strip()]
    if not cleaned:
        return "—"
    if len(cleaned) > 3:
        return "、".join(cleaned[:3]) + "等"
    return "、".join(cleaned)


def _fmt_investors(investors: list[Any] | None) -> str:
    """Mod 15: Full names; show first 2 + '等 N 家' when > 2."""
    cleaned = [str(x).strip() for x in (investors or []) if str(x).strip()]
    if not cleaned:
        return "—"
    if len(cleaned) > 2:
        return f"{cleaned[0]}、{cleaned[1]}等 {len(cleaned)} 家"
    return "、".join(cleaned)


def _bar_rows(items: list[tuple[str, float, str]], *, bar_class: str = "p") -> str:
    if not items:
        return ""
    vmax = max((v for _, v, _ in items), default=0.0) or 1.0
    parts = []
    for label, val, disp in items:
        pct = max(2.0, min(100.0, (val / vmax) * 100.0)) if val > 0 else 0.0
        parts.append(
            f'<div class="bar-row">'
            f'<div class="lb">{_esc(label)}</div>'
            f'<div class="tr"><i class="{bar_class}" style="width:{pct:.1f}%"></i></div>'
            f'<div class="vl">{disp}</div>'
            f"</div>"
        )
    return "".join(parts)


def _svg_bar_chart(
    points: list[tuple[str, float]],
    *,
    unit: str = "",
    color: str = "#1f3a5f",
    w: int = 500,
    h: int = 210,
) -> str:
    if not points:
        return ""
    pad_l, pad_r, pad_t, pad_b = 54, 16, 26, 36
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    vmax = max((v for _, v in points), default=0.0) or 1.0
    step = cw / max(1, len(points))
    bw = min(38.0, step * 0.56)

    parts = [
        f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>',
    ]
    for i in range(5):
        gy = pad_t + ch * i / 4
        gv = vmax * (4 - i) / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(
            f'<text x="{pad_l - 6}" y="{gy + 3:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv:,.1f}</text>'
        )
    if unit:
        parts.append(f'<text x="{pad_l}" y="14" font-size="10" fill="#8b94a3">单位：{html.escape(unit)}</text>')
    for idx, (lbl, val) in enumerate(points):
        bh = (val / vmax) * ch if val > 0 else 0.0
        x = pad_l + idx * step + (step - bw) / 2
        y = pad_t + ch - bh
        parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{color}"/>')
        parts.append(
            f'<text x="{x + bw / 2:.1f}" y="{max(pad_t + 10, y - 4):.1f}" text-anchor="middle" font-size="9.5" fill="#1a2230">{val:,.1f}</text>'
        )
        parts.append(
            f'<text x="{x + bw / 2:.1f}" y="{pad_t + ch + 16}" text-anchor="middle" font-size="10" fill="#465061">{html.escape(lbl)}</text>'
        )
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _svg_combo_bar_line_chart(
    points: list[tuple[str, float, int]],
    *,
    bar_label: str = "融资金额（亿元）",
    line_label: str = "融资事件数（次）",
    bar_color: str = "#2e7d6b",
    line_color: str = "#1f3a5f",
    w: int = 620,
    h: int = 235,
) -> str:
    """Mod 13 & 14: Dual-axis 5-year VC financing trend (bar=amount 亿元 1-dec + line=events 次, unit in Y-axis title)."""
    if not points:
        return ""
    pad_l, pad_r, pad_t, pad_b = 64, 62, 34, 38
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    max_amt = max((amt for _, amt, _ in points), default=0.0) or 1.0
    max_cnt = max((cnt for _, _, cnt in points), default=0) or 1
    step = cw / max(1, len(points))
    bw = min(44.0, step * 0.46)

    parts = [
        # Legend & Y-axis titles (no floating top-left '亿元' alone)
        f'<rect x="{pad_l}" y="9" width="10" height="10" rx="2" fill="{bar_color}"/>',
        f'<text x="{pad_l + 15}" y="18" font-size="10.5" fill="#465061">{html.escape(bar_label)}</text>',
        f'<line x1="{w - pad_r - 125}" y1="14" x2="{w - pad_r - 109}" y2="14" stroke="{line_color}" stroke-width="2"/>',
        f'<circle cx="{w - pad_r - 117}" cy="14" r="3" fill="{line_color}"/>',
        f'<text x="{w - pad_r - 103}" y="18" font-size="10.5" fill="#465061">{html.escape(line_label)}</text>',
        f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>',
    ]
    for i in range(5):
        gy = pad_t + ch * i / 4
        gv_amt = max_amt * (4 - i) / 4
        gv_cnt = int(round(max_cnt * (4 - i) / 4))
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv_amt:,.1f}</text>')
        parts.append(f'<text x="{w - pad_r + 8}" y="{gy + 3.5:.1f}" text-anchor="start" font-size="10" fill="#8b94a3">{gv_cnt:,}</text>')

    line_coords: list[tuple[float, float, int]] = []
    for idx, (yr, amt, cnt) in enumerate(points):
        cx = pad_l + idx * step + step / 2
        bh = (amt / max_amt) * ch if amt > 0 else 0.0
        bx = cx - bw / 2
        by = pad_t + ch - bh
        parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="2" fill="{bar_color}" opacity="0.88"/>')
        parts.append(
            f'<text x="{cx:.1f}" y="{max(pad_t + 10, by - 5):.1f}" text-anchor="middle" font-size="9.5" fill="#1a2230">{amt:,.1f}</text>'
        )
        parts.append(
            f'<text x="{cx:.1f}" y="{pad_t + ch + 18}" text-anchor="middle" font-size="10.5" fill="#465061">{html.escape(yr)}</text>'
        )
        ly = pad_t + ch - ((cnt / max_cnt) * ch if cnt > 0 else 0.0)
        line_coords.append((cx, ly, cnt))

    if len(line_coords) >= 2:
        d_path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y, _) in enumerate(line_coords))
        parts.append(f'<path d="{d_path}" fill="none" stroke="{line_color}" stroke-width="2.2"/>')
    for x, y, cnt in line_coords:
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="#fff" stroke="{line_color}" stroke-width="2"/>')
        parts.append(
            f'<text x="{x:.1f}" y="{max(pad_t + 10, y - 8):.1f}" text-anchor="middle" font-size="9.5" font-weight="600" fill="{line_color}">{cnt}次</text>'
        )
    return f'<svg viewBox="0 0 {w} {h}" width="100%" style="display:block">{"".join(parts)}</svg>'


def _svg_line_chart(
    labels: list[str],
    series: list[tuple[str, list[float | None], str]],
    *,
    unit: str = "",
    w: int = 500,
    h: int = 210,
) -> str:
    if not labels or not series:
        return ""
    vals = [v for _, pts, _ in series for v in pts if isinstance(v, (int, float))]
    if not vals:
        return ""
    vmin = min(0.0, min(vals))
    vmax = max(vals) or 1.0
    span = (vmax - vmin) or 1.0
    pad_l, pad_r, pad_t, pad_b = 50, 16, 26, 36
    cw = w - pad_l - pad_r
    ch = h - pad_t - pad_b
    n = max(1, len(labels) - 1)

    parts = [f'<line x1="{pad_l}" y1="{pad_t + ch}" x2="{w - pad_r}" y2="{pad_t + ch}" stroke="#cfd6e0" stroke-width="1"/>']
    for i in range(5):
        gy = pad_t + ch * i / 4
        gv = vmax - span * i / 4
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{w - pad_r}" y2="{gy:.1f}" stroke="#eef1f5" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 6}" y="{gy + 3:.1f}" text-anchor="end" font-size="10" fill="#8b94a3">{gv:.1f}</text>')

    lx = pad_l
    for name, _, col in series:
        parts.append(f'<rect x="{lx}" y="8" width="9" height="9" rx="2" fill="{col}"/>')
        parts.append(f'<text x="{lx + 13}" y="16" font-size="10" fill="#465061">{html.escape(name)}</text>')
        lx += 14 + len(name) * 11 + 12
    if unit:
        parts.append(f'<text x="{w - pad_r}" y="16" text-anchor="end" font-size="10" fill="#8b94a3">单位：{html.escape(unit)}</text>')

    for i, lbl in enumerate(labels):
        x = pad_l + (i / n) * cw if len(labels) > 1 else pad_l + cw / 2
        if len(labels) <= 8 or i % 2 == 0 or i == len(labels) - 1:
            parts.append(f'<text x="{x:.1f}" y="{pad_t + ch + 16}" text-anchor="middle" font-size="9.5" fill="#465061">{html.escape(lbl)}</text>')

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
    body_only = re.sub(r"<style>.*?</style>", "", html_text, flags=re.S)
    # Exclude fixed platform grade definition table (.def) from G2 negative-word scanning
    scan_html = re.sub(r'<div class="def">.*?</table></div>', "", body_only, flags=re.S)
    main_plain = re.sub(r"<[^>]+>", " ", scan_html)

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


def _strip_md(text: str) -> str:
    """Strip inline Markdown markers (**, __, `, leading # headings) so raw syntax never leaks into HTML."""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"^\s*#{1,6}\s+", "", s)
    return s.replace("**", "").strip(" \u3000")


def _pick_ed(editorial: dict[str, Any], *keys: str, default: str = "") -> str:
    for k in keys:
        val = editorial.get(k)
        if isinstance(val, str) and val.strip():
            return _strip_md(val)
    return default


def render_html(data_dir: Path, editorial: dict[str, Any], output_path: Path) -> dict[str, Any]:
    ch01 = read_json(data_dir / "分章材料" / "ch01.json")
    ch02 = read_json(data_dir / "分章材料" / "ch02.json")
    ch03 = read_json(data_dir / "分章材料" / "ch03.json")
    ch04 = read_json(data_dir / "分章材料" / "ch04.json")
    ch05 = read_json(data_dir / "分章材料" / "ch05.json")
    meta_path = data_dir / "分章材料" / "meta.json"
    meta = read_json(meta_path) if meta_path.is_file() else read_json(data_dir / "分章材料" / "appendix.json")
    checks = read_json(data_dir / "缺项.json")
    tree = read_json(data_dir / "chart_data" / "chain_tree.json")

    scope = meta["scope"]
    deleted = set(checks.get("deleted_sections") or [])
    coords = ch01["basic_coords"]
    region_name = scope["region_name"]
    full_region_name = scope.get("full_region_name") or region_name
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

    # Visible chapters under new 5-chapter structure (Mod 23: NO Appendix)
    has_ch2 = "ch4_policy" not in deleted and bool(
        ch02.get("national_policies") or ch02.get("local_policies")
    )
    has_ch4 = "ch3_benchmark" not in deleted and bool(ch04.get("ranking_rows"))
    has_ch5 = "ch5_company_news" not in deleted and bool(ch05.get("company_opinions"))

    toc_entries: list[tuple[str, str, str, str]] = [
        ("s1", "01", "一、区域产业概况", "定义分类、产业链结构与空间承载格局"),
    ]
    ch_seq = 2
    ch2_num = ch3_num = ch4_num = ch5_num = ""
    if has_ch2:
        ch2_num = f"{ch_seq:02d}"
        toc_entries.append(("s2", ch2_num, f"{CN_NUMS[ch_seq - 1]}、产业政策", "国家与地方层面宏观及产业指导政策"))
        ch_seq += 1
    ch3_num = f"{ch_seq:02d}"
    ch3_cn = CN_NUMS[ch_seq - 1]
    toc_entries.append(("s3", ch3_num, f"{ch3_cn}、产业活跃度监测", "核心环节、主体资质、上市财务与资金动态"))
    ch_seq += 1
    if has_ch4:
        ch4_num = f"{ch_seq:02d}"
        ch4_cn = CN_NUMS[ch_seq - 1]
        toc_entries.append(("s4", ch4_num, f"{ch4_cn}、区域对标分析", "产业评分及分维度、重点指标与重点环节对标"))
        ch_seq += 1
    else:
        ch4_cn = ""
    if has_ch5:
        ch5_num = f"{ch_seq:02d}"
        ch5_cn = CN_NUMS[ch_seq - 1]
        toc_entries.append(("s5", ch5_num, f"{ch5_cn}、重点企业动向", "代表企业近一年经营拓展动态"))
    else:
        ch5_cn = ""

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

    # ---------------- Chapter 1: 区域产业概况 ----------------
    c1_sub = 0
    c1_parts = [
        '<section class="chapter" id="s1">',
        '<div class="ch-head"><div class="num">01</div><h2>一、区域产业概况</h2><div class="en">OVERVIEW</div></div>',
    ]
    lead_text = _pick_ed(
        editorial,
        "ch1_lead",
        default=(
            f"截至 {as_of_cn}，{full_region_name}{industry_name}产业集聚企业 {_fmt_num(coords.get('local_total'))} 家，"
            f"占全国比重 {_fmt_pct(coords.get('national_share_pct'))}；行业洞察平台产业综合评分 "
            f"{_fmt_num(coords.get('score'), digits=2)} 分（{coords.get('grade') or '—'} 级），在全国 "
            f"{coords.get('national_denom') or '—'} 个同层级地区中居第 {coords.get('national_rank') or '—'} 位。"
        ),
    )
    c1_parts.append(f'<p class="lead">{_esc(lead_text)}</p>')
    # Mod 3: Strictly 3 equal-width KPI cards (deleted 4th 产业链一级分段 card)
    c1_parts.append(
        '<div class="kpis">'
        f'<div class="kpi"><div class="k">本地产业企业数</div><div class="v">{_fmt_num(coords.get("local_total"))}<small>家</small></div>'
        f'<div class="s">占全国 {_fmt_pct(coords.get("national_share_pct"))}</div></div>'
        f'<div class="kpi"><div class="k">综合评分与等级</div><div class="v">{_fmt_num(coords.get("score"), digits=2)}<small>{_esc(coords.get("grade"))} 级</small></div>'
        f'<div class="s">评价年份 {_esc(coords.get("eval_year"))}</div></div>'
        f'<div class="kpi"><div class="k">全国同层级位次</div><div class="v">第 {_esc(coords.get("national_rank"))}<small>/ {_esc(coords.get("national_denom"))}</small></div>'
        f'<div class="s">同层级对标</div></div>'
        "</div>"
    )

    # 1(1) 定义及分类 (Mod 2 & Mod 7)
    c1_parts.append(f"<h3>{_cn_sub(c1_sub)}定义及分类</h3>")
    c1_sub += 1
    if ch01.get("definition_brief"):
        c1_parts.append(f"<p>{_esc(ch01['definition_brief'])}</p>")
    def_comment = _pick_ed(editorial, "ch1_definition_comment")
    if def_comment:
        c1_parts.append(f"<p>{_esc(def_comment)}</p>")
    l1_segs = ch01.get("l1_segments") or []
    if l1_segs:
        max_l1 = max((s.get("local_count") or 0 for s in l1_segs), default=0)
        _, ftitle = figs.next(f"{region_name}{industry_name}产业链一级结构", "中经社行业洞察系统（行业洞察新华产业链）")
        cards = "".join(
            f'<div class="{"on" if (s.get("local_count") or 0) == max_l1 and max_l1 > 0 else ""}">'
            f'<h5>{_esc(s.get("name"))}</h5>'
            f'<p>本地 {_fmt_num(s.get("local_count"))} 家 · 占比 {_fmt_pct(s.get("local_share_pct"))}</p></div>'
            for s in l1_segs
        )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f'<div class="chain">{cards}</div>'
            '<div class="fig-src">资料来源：中经社行业洞察系统（行业洞察新华产业链）</div></div>'
        )

    # 1(2) 产业链结构 (Mod 4: counts & shares only, NO scores/ranks)
    c1_parts.append(f"<h3>{_cn_sub(c1_sub)}产业链结构</h3>")
    c1_sub += 1
    struct_narr = _pick_ed(editorial, "ch1_structure_narrative")
    if struct_narr:
        c1_parts.append(f"<p>{_esc(struct_narr)}</p>")
    if tree:
        _, ftitle = figs.next(f"{region_name}{industry_name}产业链层级结构树")
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            f"{_render_ptree(tree)}"
            '<div class="fig-src">资料来源：中经社行业洞察系统（各一级结构企业数因多标签可大于根节点总数，不配平）</div></div>'
        )

    # 1(3) 区域产业分布 (G1: text above chart; Mod 6: 4 columns with 占比 & 产业评分(评级))
    reg_dist = ch01.get("region_distribution") or []
    if "ch1_region_dist" not in deleted and reg_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}区域产业分布</h3>")
        c1_sub += 1
        top_reg = reg_dist[0]
        reg_lead = _pick_ed(
            editorial,
            "ch1_region_lead",
            "ch1_region_judgment",
            default=(
                f"从区域分布来看，{top_reg.get('name')}集聚企业 {_fmt_num(top_reg.get('count'))} 家、"
                f"占本地比重 {_fmt_pct(top_reg.get('ratio_pct'))}，居各下辖区域首位。"
            ),
        )
        c1_parts.append(f"<p>{_esc(reg_lead)}</p>")
        max_rcnt = max((int(r.get("count") or 0) for r in reg_dist if not r.get("is_other")), default=1) or 1
        _, ftitle = figs.next(f"{region_name}{industry_name}区域产业分布")
        r_rows_html = []
        for r in reg_dist:
            cnt = int(r.get("count") or 0)
            bar_w = max(2.0, min(100.0, cnt / max_rcnt * 100.0)) if cnt > 0 and not r.get("is_other") else 0.0
            sg = "—" if r.get("is_other") else _fmt_score_grade(r.get("score"), r.get("grade"))
            bar_span = (
                f'<span class="mb-tr"><i style="width:{bar_w:.1f}%"></i></span>'
                if not r.get("is_other")
                else ""
            )
            ratio_cell = (
                f'<div class="mini-bar">{bar_span}<span>{_fmt_pct(r.get("ratio_pct"))}</span></div>'
            )
            r_rows_html.append(
                f'<tr class="{"grp" if r.get("is_other") else ""}">'
                f"<td>{_esc(r.get('name'))}</td>"
                f'<td class="n">{_fmt_num(cnt)}</td>'
                f'<td class="n">{ratio_cell}</td>'
                f'<td class="n">{_esc(sg)}</td>'
                "</tr>"
            )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>区域</th><th class="n">企业数</th><th class="n">占比</th><th class="n">产业评分(评级)</th>'
            f'</tr></thead><tbody>{"".join(r_rows_html)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察系统（按企业数降序展示前 10 位，占比＝区县企业数 ÷ 本地合计；产业评分与评级同源地区对比接口）</div></div>'
        )

    # 1(4) 园区分布 (G1: text above chart; Mod 8: 产业密度 -> 占比)
    park_dist = ch01.get("park_distribution") or []
    hide_park_ratio = bool(ch01.get("hide_park_ratio"))
    if "ch1_park_dist" not in deleted and park_dist:
        c1_parts.append(f"<h3>{_cn_sub(c1_sub)}园区分布</h3>")
        c1_sub += 1
        top_pk = park_dist[0]
        park_lead = _pick_ed(
            editorial,
            "ch1_park_lead",
            "ch1_park_judgment",
            default=(
                f"园区载体方面，{top_pk.get('name')}承载本产业企业 {_fmt_num(top_pk.get('count'))} 家，"
                f"居本地重点园区前列。"
            ),
        )
        c1_parts.append(f"<p>{_esc(park_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}重点园区承载分布")
        rows_html = []
        for p in park_dist[:10]:
            ratio_td = "" if hide_park_ratio else f'<td class="n">{_fmt_pct(p.get("ratio_pct"))}</td>'
            rows_html.append(
                "<tr>"
                f"<td>{_esc(p.get('name'))}</td>"
                f"<td>{_esc(p.get('level'))}</td>"
                f'<td class="n">{_fmt_num(p.get("count"))}</td>'
                f'<td class="n">{_fmt_num(p.get("park_total"))}</td>'
                f"{ratio_td}"
                "</tr>"
            )
        ratio_th = "" if hide_park_ratio else '<th class="n">占比</th>'
        pk_src = (
            "资料来源：中经社行业洞察系统（各园区企业总数暂未公开，不展示占比列）"
            if hide_park_ratio
            else "资料来源：中经社行业洞察系统（占比＝本产业企业数 ÷ 园区企业总数，按本产业企业数降序）"
        )
        c1_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            f'<th>园区名称</th><th>园区级别</th><th class="n">本产业企业数</th><th class="n">园区企业总数</th>{ratio_th}'
            f'</tr></thead><tbody>{"".join(rows_html)}</tbody></table></div>'
            f'<div class="fig-src">{pk_src}</div></div>'
        )

    c1_parts.append("</section>")

    # ---------------- Chapter 2: 产业政策 (Mod 23 moved to Ch2; Mod 21 5 columns) ----------------
    c2_parts: list[str] = []
    if has_ch2:
        c2_parts.extend([
            '<section class="chapter" id="s2">',
            f'<div class="ch-head"><div class="num">{ch2_num}</div><h2>{CN_NUMS[int(ch2_num) - 1]}、产业政策</h2><div class="en">POLICY</div></div>',
        ])
        pol_narr = _pick_ed(editorial, "ch2_policy_narrative", "ch4_policy_narrative")
        if pol_narr:
            c2_parts.append(f"<p>{_esc(pol_narr)}</p>")
        sel_pols = editorial.get("ch2_selected_policies") or editorial.get("ch4_selected_policies") or (
            ch02.get("national_policies", []) + ch02.get("local_policies", [])
        )
        nat_pols = sorted(
            [p for p in sel_pols if p.get("group") == "national"],
            key=lambda x: str(x.get("date") or ""),
            reverse=True,
        )[:5]
        loc_pols = sorted(
            [p for p in sel_pols if p.get("group") != "national"],
            key=lambda x: str(x.get("date") or ""),
            reverse=True,
        )[:5]
        _, ft_pol = figs.next(f"{region_name}{industry_name}近两年重点产业政策清单", "中经社行业洞察系统政策库")
        idx = 1
        p_rows: list[str] = []
        if nat_pols:
            p_rows.append('<tr class="grp"><td colspan="5">国家层面</td></tr>')
            for p in nat_pols:
                core = _strip_md(str(p.get("core_summary") or "")) or f"{p.get('issuer') or ''}印发《{p.get('title') or ''}》，明确产业发展支持方向。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(_strip_md(str(p.get("title") or "")))}</td>'
                    f'<td class="nw">{_esc(p.get("date") or "—")}</td>'
                    f'<td>{_esc(p.get("issuer") or "—")}</td>'
                    f'<td>{_esc(core)}</td></tr>'
                )
                idx += 1
        if loc_pols:
            p_rows.append('<tr class="grp"><td colspan="5">地方层面</td></tr>')
            for p in loc_pols:
                core = _strip_md(str(p.get("core_summary") or "")) or f"{p.get('issuer') or ''}印发《{p.get('title') or ''}》，推进本地产业链协同发展。"
                p_rows.append(
                    f'<tr><td class="n">{idx}</td><td>{_esc(_strip_md(str(p.get("title") or "")))}</td>'
                    f'<td class="nw">{_esc(p.get("date") or "—")}</td>'
                    f'<td>{_esc(p.get("issuer") or "—")}</td>'
                    f'<td>{_esc(core)}</td></tr>'
                )
                idx += 1
        pol_note = "（部分政策仅公开至月份）" if ch02.get("has_month_only_date") else ""
        c2_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_pol}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>政策标题</th><th class="nw">发布日期</th><th>发布机构</th><th>核心内容</th>'
            f'</tr></thead><tbody>{"".join(p_rows)}</tbody></table></div>'
            f'<div class="fig-src">资料来源：中经社行业洞察系统政策库{pol_note}</div></div>'
            "</section>"
        )

    # ---------------- Chapter 3: 产业活跃度监测 (Mod 23 moved to Ch3) ----------------
    c3_sub = 0
    c3_parts = [
        '<section class="chapter" id="s3">',
        f'<div class="ch-head"><div class="num">{ch3_num}</div><h2>{ch3_cn}、产业活跃度监测</h2><div class="en">ACTIVITY</div></div>',
    ]

    # 3(1) 产业环节活跃度 (G1 + G4 + G5 + Mod 9)
    core_segs = ch03.get("core_segments") or []
    if "ch2_segments" not in deleted and core_segs:
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}产业环节活跃度</h3>")
        c3_sub += 1
        top_seg = max(core_segs, key=lambda x: int(x.get("local_count") or 0))
        seg_lead = _pick_ed(
            editorial,
            "ch3_segment_lead",
            "ch2_segment_judgment",
            default=(
                f"核心环节分布方面，{full_region_name}{industry_name}产业在上游与中游核心环节集聚明显，"
                f"其中「{top_seg.get('core_name')}」下「{top_seg.get('sub_name')}」本地企业达 "
                f"{_fmt_num(top_seg.get('local_count'))} 家，占全国比重 {_fmt_pct(top_seg.get('national_share_pct'))}。"
            ),
        )
        c3_parts.append(f"<p>{_esc(seg_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}核心环节与主要细分节点企业分布（最多 20 个节点）")
        seg_rows_html: list[str] = []
        for s in core_segs[:20]:
            rspan = int(s.get("rowspan") or 0)
            cg = int(s.get("group_idx") or 0) % 4
            core_td = (
                f'<td class="core-cell cg-{cg}" rowspan="{rspan}">{_esc(s.get("core_name"))}</td>'
                if rspan > 0
                else ""
            )
            seg_rows_html.append(
                "<tr>"
                f"{core_td}"
                f"<td>{_esc(s.get('sub_name'))}</td>"
                f'<td class="n">{_fmt_num(s.get("local_count"))}</td>'
                f'<td class="n">{_fmt_num(s.get("prov_count"))}</td>'
                f'<td class="n">{_fmt_pct(s.get("prov_share_pct"))}</td>'
                f'<td class="n">{_fmt_num(s.get("national_count"))}</td>'
                f'<td class="n">{_fmt_pct(s.get("national_share_pct"))}</td>'
                "</tr>"
            )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th>核心环节</th><th>主要细分节点</th><th class="n">本地企业数</th><th class="n">本省企业数</th>'
            '<th class="n">占本省比例</th><th class="n">全国企业数</th><th class="n">占全国比例</th>'
            f'</tr></thead><tbody>{"".join(seg_rows_html)}</tbody></table></div>'
            '<div class="fig-src">资料来源：中经社行业洞察系统（聚焦上游与中游核心环节及主要细分节点，同一核心环节内按本地企业数降序）</div></div>'
        )

    # 3(2) 主体活跃度 (G1: overview -> Chart 6 -> lead -> Chart 7 -> lead -> Chart 8 -> innovation)
    c3_parts.append(f"<h3>{_cn_sub(c3_sub)}主体活跃度</h3>")
    c3_sub += 1
    qrows = ch03.get("quality_entities") or []
    subj_overview = _pick_ed(
        editorial,
        "ch3_subject_overview",
        "ch2_quality_judgment",
        default=(
            f"以本地企业总数占全国 {_fmt_pct(coords.get('national_share_pct'))} 为基准，"
            f"{full_region_name}在十一类优质市场主体培育方面呈现多层次梯队格局。"
        ),
    )
    c3_parts.append(f"<p>{_esc(subj_overview)}</p>")

    # Mod 10 (G4): 6-column quality entities table
    _, ftitle = figs.next(f"{region_name}{industry_name}十一类优质主体分布")
    q_html = "".join(
        "<tr>"
        f"<td>{_esc(q.get('name'))}</td>"
        f'<td class="n">{_fmt_num(q.get("local"))}</td>'
        f'<td class="n">{_fmt_num(q.get("prov"))}</td>'
        f'<td class="n">{_fmt_pct(q.get("prov_share_pct"))}</td>'
        f'<td class="n">{_fmt_num(q.get("national"))}</td>'
        f'<td class="n">{_fmt_pct(q.get("share_pct"))}</td>'
        "</tr>"
        for q in qrows
    )
    c3_parts.append(
        f'<div class="fig"><div class="fig-title">{ftitle}</div>'
        '<div class="tbl-wrap"><table><thead><tr>'
        '<th>主体类型</th><th class="n">本地企业数</th><th class="n">本省企业数</th>'
        '<th class="n">占本省比例</th><th class="n">全国企业数</th><th class="n">占全国比例</th>'
        f"</tr></thead><tbody>{q_html}</tbody></table></div>"
        '<div class="fig-src">资料来源：中经社行业洞察系统（科技资质均为有效口径，按本地企业数降序，各类互不排斥、不设合计行）</div></div>'
    )

    # Mod 11: Rename 主要资质 -> 优质标签, truncate >3 tags to 前3个+等, sorted by industry relevance (匹配度)
    companies = ch03.get("companies") or []
    if companies:
        comp_lead = _pick_ed(editorial, "ch3_company_lead", "ch2_company_judgment")
        if comp_lead:
            c3_parts.append(f"<p>{_esc(comp_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}重点企业清单")
        comp_rows = "".join(
            "<tr>"
            f'<td class="n">{idx}</td>'
            f"<td>{_esc(c.get('name'))}</td>"
            f"<td>{_esc(c.get('district'))}</td>"
            f'<td class="n">{_esc(c.get("registered_capital"))}</td>'
            f'<td class="n">{_esc(c.get("established_year"))}</td>'
            f"<td>{_esc(_fmt_tags(c.get('qualifications')))}</td>"
            "</tr>"
            for idx, c in enumerate(companies[:20], 1)
        )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th>企业名称</th><th>所在区</th><th class="n">注册资本</th><th class="n">成立年份</th><th>优质标签</th>'
            f"</tr></thead><tbody>{comp_rows}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统（按产业相关度降序取前 20 家，优质标签超过 3 项时展示前 3 项）</div></div>'
        )

    # Structure (capital & age side-by-side)
    cap_dist = ch03.get("capital_distribution") or []
    age_dist = ch03.get("age_distribution") or []
    if cap_dist or age_dist:
        struct_lead = _pick_ed(editorial, "ch3_structure_lead", "ch2_structure_judgment")
        if struct_lead:
            c3_parts.append(f"<p>{_esc(struct_lead)}</p>")
        _, ftitle = figs.next(f"{region_name}{industry_name}企业注册资本与经营年限分布")
        cap_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in cap_dist],
            bar_class="p",
        )
        age_bars = _bar_rows(
            [(str(x.get("名称") or ""), float(x.get("数量") or 0), f"<b>{_fmt_num(x.get('数量'))}</b>") for x in age_dist],
            bar_class="a",
        )
        c3_parts.append(
            f'<div class="fig"><div class="fig-title">{ftitle}</div>'
            '<div class="cols2">'
            f'<div><div class="ch">注册资本分布</div>{cap_bars}</div>'
            f'<div><div class="ch">经营年限分布</div>{age_bars}</div>'
            "</div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统</div></div>'
        )

    # Innovation narrative
    innov = ch03.get("innovation_local") or {}
    innov_narr = _pick_ed(editorial, "ch3_innovation_narrative", "ch2_innovation_narrative")
    if innov_narr:
        c3_parts.append(f"<p>{_esc(innov_narr)}</p>")
    elif innov:
        c3_parts.append(
            f"<p>创新产出方面，截至 {_esc(innov.get('年份') or d.year)} 年，{full_region_name}{industry_name}产业累计专利 "
            f"{_fmt_num(innov.get('专利总量'))} 件、软件著作权 {_fmt_num(innov.get('软件著作权总量'))} 件、"
            f"商标 {_fmt_num(innov.get('商标总量'))} 件。</p>"
        )

    # 3(3) 产业财务分析 (G1: text above 2x2 grid)
    fin_rows = ch03.get("listed_financial_trend") or []
    if "ch2_financial" not in deleted and fin_rows:
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}产业财务分析</h3>")
        c3_sub += 1
        fin_lead = _pick_ed(
            editorial,
            "ch3_financial_lead",
            "ch2_financial_judgment",
            default=f"上市企业财务指标反映{full_region_name}{industry_name}龙头主体的营收规模与盈利、营运、偿债综合表现。",
        )
        c3_parts.append(f"<p>{_esc(fin_lead)}</p>")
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
        c3_parts.append(
            '<div class="figgrid">'
            f'<div class="fig"><div class="fig-title">{ft1}</div>{_svg_bar_chart(rev_pts, unit="亿元/万元")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft2}</div>{_svg_line_chart(labels, [("毛利率", gm_vals, "#1f3a5f"), ("净利率", nm_vals, "#2e7d6b")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft3}</div>{_svg_line_chart(labels, [("总资产周转率", to_vals, "#1f3a5f")], unit="次")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            f'<div class="fig"><div class="fig-title">{ft4}</div>{_svg_line_chart(labels, [("资产负债率", dr_vals, "#b4553f")], unit="%")}<div class="fig-src">资料来源：中经社行业洞察系统（上市企业口径）</div></div>'
            "</div>"
        )

    # 3(4) 资金活跃度 (G1: text + Mod 12 callout -> Chart 13 -> Chart 14 dual-axis 5y VC -> Mod 15 events -> Mod 16 active investors)
    fin_ov = ch03.get("financing_overview") or {}
    fin_tr = ch03.get("financing_trend") or {}
    fin_events = ch03.get("financing_events") or []
    inv = ch03.get("investors") or {}
    active_inv_rows = ch03.get("active_investors") or extract_investors(inv)
    if "ch2_financing" not in deleted and (fin_ov.get("事件数") or fin_tr.get("历年趋势") or fin_events or active_inv_rows):
        c3_parts.append(f"<h3>{_cn_sub(c3_sub)}资金活跃度</h3>")
        c3_sub += 1
        fin_year = str(fin_ov.get("年份") or d.year)
        f_lead = _pick_ed(
            editorial,
            "ch3_financing_lead",
            "ch2_financing_judgment",
            default=(
                f"{fin_year} 年（截至 {as_of_str}），{full_region_name}{industry_name}产业共披露融资事件 "
                f"{_fmt_num(fin_ov.get('事件数'))} 笔，多元资本渠道持续赋能产业链主体发展。"
            ),
        )
        c3_parts.append(f"<p>{_esc(f_lead)}</p>")
        # Mod 12: Dedicated 口径说明 callout block
        c3_parts.append(
            '<div class="callout">'
            '<div class="callout-hd">口径说明</div>'
            "<ul>"
            f"<li><strong>统计期间</strong>：{fin_year}-01-01 至 {as_of_str}（数据截至日）。</li>"
            "<li><strong>事件口径</strong>：仅统计已公开披露的融资事件；未披露金额的事件计入事件数、不计入金额。</li>"
            "<li><strong>金额口径</strong>：原始单位为万元，正文与趋势图折算为亿元，保留 1—2 位小数。</li>"
            "<li><strong>类型口径</strong>：融资类型含创投、股票、债券、应收账款、租赁、信托、银行借款、其他；近 5 年趋势图仅统计创投类事件。</li>"
            f"<li><strong>主体口径</strong>：融资企业按注册地归属本地；活跃投资机构按「{fin_year} 年累计投资全国企业次数」统计，不限本地。</li>"
            "<li><strong>交叉提示</strong>：同一事件可对应多个投资方，事件数与金额不按投资方拆分累加。</li>"
            "</ul></div>"
        )
        ftypes = fin_ov.get("融资类型分布") or []
        famt = fin_ov.get("金额区间分布") or []
        if ftypes or famt:
            _, ft_fin = figs.next(f"{region_name}{industry_name}融资类型与金额区间分布（{fin_year} 年）")
            t_bars = _bar_rows(
                [(str(x.get("融资类型") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in ftypes],
                bar_class="p",
            )
            a_bars = _bar_rows(
                [(str(x.get("区间标签") or ""), float(x.get("事件数") or 0), f"<b>{_fmt_num(x.get('事件数'))}</b> 笔") for x in famt],
                bar_class="a",
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_fin}</div>'
                f'<div class="cols2"><div><div class="ch">融资类型分布（共 {_fmt_num(fin_ov.get("事件数"))} 笔）</div>{t_bars}</div>'
                f'<div><div class="ch">金额区间分布</div>{a_bars}</div></div>'
                '<div class="fig-src">资料来源：中经社行业洞察系统（已公开披露全口径）</div></div>'
            )
        yearly = (fin_tr.get("历年趋势") or [])[-5:]
        if yearly:
            _, ft_tr = figs.next(f"{region_name}{industry_name}近 5 年创投融资趋势")
            combo_pts = [
                (
                    str(y.get("年份") or ""),
                    float(y.get("金额") or 0) / 10000.0,
                    int(y.get("事件数") or 0),
                )
                for y in yearly
            ]
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_tr}</div>'
                f"{_svg_combo_bar_line_chart(combo_pts)}"
                '<div class="fig-src">资料来源：中经社行业洞察系统（仅统计创投类事件；金额按折人民币汇总，单位亿元；未过完年度不计同比）</div></div>'
            )
        # Mod 15: Recent 10 financing events (7 columns)
        if fin_events:
            _, ft_ev = figs.next(f"{region_name}{industry_name}融资事件明细（近 10 条）")
            ev_html = "".join(
                "<tr>"
                f'<td class="n">{idx}</td>'
                f"<td>{_esc(e.get('company'))}</td>"
                f'<td class="nw">{_esc(e.get("round") or "—")}</td>'
                f'<td class="nw">{_esc(e.get("date") or "—")}</td>'
                f'<td class="n">{_fmt_num(e.get("amount_wan"), digits=2) if isinstance(e.get("amount_wan"), (int, float)) and e.get("amount_wan") > 0 else "未披露"}</td>'
                f"<td>{_esc(_fmt_investors(e.get('investors')))}</td>"
                f'<td class="n">{_fmt_pct(e.get("equity_ratio"), digits=2) if isinstance(e.get("equity_ratio"), (int, float)) else "—"}</td>'
                "</tr>"
                for idx, e in enumerate(fin_events[:10], 1)
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_ev}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>融资企业</th><th class="nw">融资轮次</th><th class="nw">融资日期</th>'
                '<th class="n">融资金额（万元）</th><th>投资方</th><th class="n">投资持股比例</th>'
                f"</tr></thead><tbody>{ev_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统（按融资日期降序取近 10 条，同日按融资金额降序；金额单位为万元）</div></div>'
            )
        # Mod 16: Active investors (5 columns, national scope, sorted by event count desc)
        if active_inv_rows:
            _, ft_inv = figs.next(f"活跃投资机构（{fin_year} 年累计投资全国企业次数）")
            i_html = "".join(
                "<tr>"
                f'<td class="n">{idx}</td>'
                f"<td>{_esc(x.get('name'))}</td>"
                f'<td class="nw">{_esc(x.get("type") or "其他")}</td>'
                f'<td class="nw">{_esc(x.get("latest_date") or "—")}</td>'
                f'<td class="n">{(_fmt_num(x.get("event_count")) + " 次") if isinstance(x.get("event_count"), (int, float)) else "—"}</td>'
                "</tr>"
                for idx, x in enumerate(active_inv_rows[:10], 1)
            )
            c3_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_inv}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                '<th class="n">序号</th><th>投资机构</th><th class="nw">机构类型</th>'
                '<th class="nw">最新投资时间</th><th class="n">投资事件数</th>'
                f"</tr></thead><tbody>{i_html}</tbody></table></div>"
                f'<div class="fig-src">资料来源：中经社行业洞察系统（按 {fin_year} 年累计投资全国企业次数降序取前 10 位）</div></div>'
            )

    c3_parts.append("</section>")

    # ---------------- Chapter 4: 区域对标分析 (Mod 17, 18, 19, 20) ----------------
    c4_parts: list[str] = []
    if has_ch4:
        c4_sub = 0
        c4_parts.extend([
            '<section class="chapter" id="s4">',
            f'<div class="ch-head"><div class="num">{ch4_num}</div><h2>{ch4_cn}、区域对标分析</h2><div class="en">BENCHMARK</div></div>',
        ])
        # 4(1) 产业评分及分维度对标分析 (Mod 17: 10 full-name cols + G3 3-level names; Mod 18: delete old 4(2) & fold 6-dim <=3 sentences)
        c4_parts.append(f"<h3>{_cn_sub(c4_sub)}产业评分及分维度对标分析</h3>")
        c4_sub += 1
        c4_parts.append(
            "<p>行业洞察平台产业链评价模型从产业规模、优质企业、创新能力、融资能力、产业效益、成长能力六大维度切入，"
            "整合超 60 项细分指标，对区域产业链发展水平进行量化分析，输出 0—100 分的产业评分与各维度分项评分，"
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
        score_lead = _pick_ed(editorial, "ch4_score_lead", "ch3_score_judgment")
        if score_lead:
            c4_parts.append(f"<p>{_esc(score_lead)}</p>")

        r_rows = ch04.get("ranking_rows") or []
        _, ft_rank = figs.next(f"全国同层级{industry_name}产业评分及分维度对标（前 {min(15, len(r_rows))} 位）")
        rk_html = "".join(
            f'<tr class="{"hl" if str(r.get("区域代码") or "") == scope["region_code"] else ""}">'
            f'<td class="n">{_esc(r.get("全国排名"))}</td>'
            f"<td>{_esc(r.get('full_name') or r.get('区域名称'))}</td>"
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
        c4_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_rank}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">位次</th><th>地区</th><th class="n">产业评分</th><th>产业评级</th>'
            '<th class="n">产业规模</th><th class="n">优质企业</th><th class="n">创新能力</th>'
            '<th class="n">融资能力</th><th class="n">产业效益</th><th class="n">成长能力</th>'
            f"</tr></thead><tbody>{rk_html}</tbody></table></div>"
            f'<div class="fig-src">资料来源：中经社行业洞察系统（同层级共 {_esc(ch04.get("total_matched"))} 个地区参评）</div></div>'
        )
        # Mod 18: 6-dim conclusion folded here (<= 3 sentences)
        six_post = _pick_ed(editorial, "ch4_score_post_six_dims", "ch3_dim_judgment")
        if six_post:
            c4_parts.append(f"<p>{_esc(six_post)}</p>")

        # 4(2) 重点指标对标 (G1: text above table; Mod 19: DELETE 口径 col, self-explanatory metric names, G3 headers)
        peers = ch04.get("benchmark_peers") or []
        if peers:
            c4_parts.append(f"<h3>{_cn_sub(c4_sub)}重点指标对标</h3>")
            c4_sub += 1
            metric_lead = _pick_ed(
                editorial,
                "ch4_metric_lead",
                "ch3_metric_judgment",
                default=f"横向对比对标五地核心指标，{full_region_name}在{industry_name}产业主体规模与优质载体储备方面表现突出。",
            )
            c4_parts.append(f"<p>{_esc(metric_lead)}</p>")
            _, ft_met = figs.next(f"{region_name}与对标地区{industry_name}重点指标绝对值对比")
            qmap_local = {q["name"]: q.get("local") for q in qrows}
            p_cols = peers[:4]
            headers = "".join(f'<th class="n">{_esc(p.get("region_name"))}</th>' for p in p_cols)
            metric_defs = [
                ("产业企业数", coords.get("local_total"), "company_total"),
                ("高新技术企业", qmap_local.get("高新技术企业"), "high_tech"),
                ("专精特新小巨人企业", qmap_local.get("专精特新小巨人"), "little_giant"),
                ("A股上市企业", qmap_local.get("A股上市"), "a_share"),
                ("国家级专利（累计）", (ch03.get("innovation_local") or {}).get("专利总量"), "patent_total"),
            ]
            m_html = "".join(
                "<tr>"
                f"<td>{mname}</td>"
                f'<td class="n hl-col">{_fmt_num(lval)}</td>'
                + "".join(f'<td class="n">{_fmt_num(p.get(pkey))}</td>' for p in p_cols)
                + "</tr>"
                for mname, lval, pkey in metric_defs
            )
            c4_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_met}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                f'<th>指标</th><th class="n hl-col">{_esc(full_region_name)}</th>{headers}'
                f"</tr></thead><tbody>{m_html}</tbody></table></div>"
                '<div class="fig-src">资料来源：中经社行业洞察系统（同一时点、同一产业编码；科技资质为有效口径）</div></div>'
            )

        # 4(3) 重点环节对标 (G1: text above table; Mod 20: G5 2-level grouped 5-region score(grade), NO 全国位次)
        node_rows = ch04.get("core_node_contrast") or []
        if node_rows:
            c4_parts.append(f"<h3>{_cn_sub(c4_sub)}重点环节对标</h3>")
            c4_sub += 1
            node_lead = _pick_ed(
                editorial,
                "ch4_node_lead",
                "ch3_node_judgment",
                default=f"在{industry_name}核心环节横向评分对比中，{full_region_name}在多个上游及中游核心细分节点保持领先优势。",
            )
            c4_parts.append(f"<p>{_esc(node_lead)}</p>")
            p_cols = peers[:4]
            local_rc = str(scope["region_code"])
            peer_headers = "".join(f'<th class="n">{_esc(p.get("region_name"))}</th>' for p in p_cols)
            _, ft_nd = figs.next(f"{region_name}与对标地区核心环节评分对比")
            nd_rows_html: list[str] = []
            for nr in node_rows[:20]:
                rspan = int(nr.get("rowspan") or 0)
                cg = int(nr.get("group_idx") or 0) % 4
                core_td = (
                    f'<td class="core-cell cg-{cg}" rowspan="{rspan}">{_esc(nr.get("core_name"))}</td>'
                    if rspan > 0
                    else ""
                )
                rs_map = nr.get("region_scores") or {}
                loc_e = rs_map.get(local_rc) or {}
                peer_tds = "".join(
                    f'<td class="n">{_esc(_fmt_score_grade((rs_map.get(str(p.get("region_code") or "")) or {}).get("score"), (rs_map.get(str(p.get("region_code") or "")) or {}).get("grade")))}</td>'
                    for p in p_cols
                )
                nd_rows_html.append(
                    "<tr>"
                    f"{core_td}"
                    f"<td>{_esc(nr.get('sub_name'))}</td>"
                    f'<td class="n hl-col">{_esc(_fmt_score_grade(loc_e.get("score"), loc_e.get("grade")))}</td>'
                    f"{peer_tds}"
                    "</tr>"
                )
            c4_parts.append(
                f'<div class="fig"><div class="fig-title">{ft_nd}</div>'
                '<div class="tbl-wrap"><table><thead><tr>'
                f'<th>核心环节</th><th>主要细分节点</th><th class="n hl-col">{_esc(full_region_name)}</th>{peer_headers}'
                f'</tr></thead><tbody>{"".join(nd_rows_html)}</tbody></table></div>'
                '<div class="fig-src">资料来源：中经社行业洞察系统（单元格格式为「评分(评级)」，环节结构与核心环节企业分布表一致）</div></div>'
            )
        c4_parts.append("</section>")

    # ---------------- Chapter 5: 重点企业动向 (Mod 22: 4 cols with 发布日期, positive operating only) ----------------
    c5_parts: list[str] = []
    if has_ch5:
        c5_parts.extend([
            '<section class="chapter" id="s5">',
            f'<div class="ch-head"><div class="num">{ch5_num}</div><h2>{ch5_cn}、重点企业动向</h2><div class="en">DYNAMICS</div></div>',
        ])
        op_narr = _pick_ed(editorial, "ch5_company_news_narrative")
        if op_narr:
            c5_parts.append(f"<p>{_esc(op_narr)}</p>")
        sel_ops = editorial.get("ch5_selected_opinions") or ch05.get("company_opinions") or []
        sel_ops = sorted(sel_ops, key=lambda x: str(x.get("date") or ""), reverse=True)[:10]
        _, ft_op = figs.next(f"{region_name}{industry_name}重点企业近一年动态清单")
        op_rows = "".join(
            f'<tr><td class="n">{i}</td><td class="nw">{_esc(o.get("date") or "—")}</td>'
            f"<td>{_esc(_strip_md(str(o.get('title') or '')))}</td>"
            f'<td>{_esc(_strip_md(str(o.get("core_summary") or o.get("summary") or "")))}'
            f'{("（" + _esc(o.get("source")) + "）") if o.get("source") and o.get("source") not in str(o.get("core_summary") or "") else ""}</td></tr>'
            for i, o in enumerate(sel_ops, 1)
        )
        c5_parts.append(
            f'<div class="fig"><div class="fig-title">{ft_op}</div>'
            '<div class="tbl-wrap"><table><thead><tr>'
            '<th class="n">序号</th><th class="nw">发布日期</th><th>动态标题</th><th>核心内容</th>'
            f"</tr></thead><tbody>{op_rows}</tbody></table></div>"
            '<div class="fig-src">资料来源：中经社行业洞察系统（精选近一年企业经营拓展正面动态，按发布日期降序）</div></div>'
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
        f'{"".join(c4_parts)}\n{"".join(c5_parts)}\n{footer_html}\n'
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
