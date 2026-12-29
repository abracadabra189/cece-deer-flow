#!/usr/bin/env python3
"""Deterministic builder, gate checker, and cecemate-format bridge for enterprise profiles."""

from __future__ import annotations

import argparse
from html import escape
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from profile_checks import validate_content_blocks, validate_editorial

SOURCE_BASE = "数据来源：行业洞察中台"


def _fmt(val: Any, fallback: str = "未披露") -> str:
    if val is None:
        return fallback
    s = str(val).strip()
    return s if s else fallback


def _render_score_svg(dimensions: list[dict[str, Any]], out_path: Path) -> bool:
    items = [d for d in dimensions if d.get("name") and d.get("score") is not None]
    if not items:
        return False
    width = 640
    row_h = 34
    top_pad = 36
    height = top_pad + len(items) * row_h + 24
    bar_x = 120
    bar_max_w = 430

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        '<text x="20" y="24" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="14" font-weight="bold" fill="#1E293B">企业价值评分六维细项（满分 100）</text>',
    ]
    for i, item in enumerate(items):
        y = top_pad + i * row_h
        name = escape(str(item["name"]))
        try:
            score = float(item["score"])
        except (TypeError, ValueError):
            score = 0.0
        clamped = max(0.0, min(100.0, score))
        bw = round(bar_max_w * (clamped / 100.0), 1)
        color = (
            "#1B4F9C" if clamped >= 80 else ("#2CBBEF" if clamped >= 60 else "#D97706")
        )
        lines.append(
            f'<text x="20" y="{y + 18}" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="12" fill="#334155">{name}</text>'
        )
        lines.append(
            f'<rect x="{bar_x}" y="{y + 6}" width="{bar_max_w}" height="16" rx="4" fill="#EEF2F6"/>'
        )
        lines.append(
            f'<rect x="{bar_x}" y="{y + 6}" width="{bw}" height="16" rx="4" fill="{color}"/>'
        )
        lines.append(
            f'<text x="{bar_x + bar_max_w + 10}" y="{y + 18}" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="12" font-weight="bold" fill="#0F172A">{score:.2f}</text>'
        )
    lines.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return True


def _render_ip_trend_svg(trends: list[dict[str, Any]], out_path: Path) -> bool:
    items = [t for t in trends if t.get("year")]
    if len(items) < 2:
        return False
    width = 640
    height = 240
    chart_x = 64
    chart_y = 42
    chart_w = 540
    chart_h = 150
    max_val = (
        max(max(int(t.get("stock") or 0), int(t.get("new") or 0)) for t in items) or 1
    )

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        f'<rect width="{width}" height="{height}" fill="#FFFFFF"/>',
        '<text x="20" y="24" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="14" font-weight="bold" fill="#1E293B">近年度知识产权存量与新增趋势（件）</text>',
        '<rect x="440" y="13" width="12" height="10" rx="2" fill="#1B4F9C"/>',
        '<text x="456" y="22" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="11" fill="#334155">年度存量</text>',
        '<rect x="520" y="13" width="12" height="10" rx="2" fill="#2CBBEF"/>',
        '<text x="536" y="22" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="11" fill="#334155">年度新增</text>',
        f'<line x1="{chart_x}" y1="{chart_y + chart_h}" x2="{chart_x + chart_w}" y2="{chart_y + chart_h}" stroke="#CBD5E1" stroke-width="1"/>',
    ]
    slot_w = chart_w / len(items)
    bar_w = min(28.0, slot_w * 0.3)
    for i, item in enumerate(items):
        cx = chart_x + slot_w * i + slot_w / 2.0
        stock = int(item.get("stock") or 0)
        new_cnt = int(item.get("new") or 0)
        sh = round(chart_h * (stock / max_val), 1)
        nh = round(chart_h * (new_cnt / max_val), 1)
        sy = chart_y + chart_h - sh
        ny = chart_y + chart_h - nh
        lines.append(
            f'<rect x="{cx - bar_w - 2:.1f}" y="{sy:.1f}" width="{bar_w:.1f}" height="{sh:.1f}" rx="3" fill="#1B4F9C"/>'
        )
        lines.append(
            f'<text x="{cx - bar_w / 2 - 2:.1f}" y="{sy - 4:.1f}" text-anchor="middle" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="10" fill="#1E293B">{stock}</text>'
        )
        lines.append(
            f'<rect x="{cx + 2:.1f}" y="{ny:.1f}" width="{bar_w:.1f}" height="{nh:.1f}" rx="3" fill="#2CBBEF"/>'
        )
        lines.append(
            f'<text x="{cx + bar_w / 2 + 2:.1f}" y="{ny - 4:.1f}" text-anchor="middle" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="10" fill="#0284C7">{new_cnt}</text>'
        )
        lines.append(
            f'<text x="{cx:.1f}" y="{chart_y + chart_h + 18}" text-anchor="middle" font-family="Noto Sans CJK SC, Microsoft YaHei, sans-serif" font-size="11" fill="#334155">{escape(str(item["year"]))}</text>'
        )

    lines.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return True


def _can_embed_svg(formats_str: str) -> bool:
    """Return True if SVG figures can be rendered cleanly for the requested formats."""
    fmts = {f.strip().lower() for f in formats_str.split(",") if f.strip()}
    if "docx" not in fmts:
        return True
    return (
        importlib.util.find_spec("fitz") is not None
        or importlib.util.find_spec("cairosvg") is not None
    )


def _fmt_year_span(first_year: Any, latest_year: Any) -> str:
    y1 = _fmt(first_year, "")
    y2 = _fmt(latest_year, "")
    if y1 and y2:
        return y1 if y1 == y2 else f"{y1}–{y2}"
    return y1 or y2 or "未披露"


def build_content_json(
    profile: dict[str, Any],
    editorial: dict[str, Any],
    *,
    work_dir: Path,
    embed_svg: bool = True,
) -> dict[str, Any]:
    """Deterministically assemble a CeCeMate content.json payload from profile_data + editorial."""
    scope = profile["scope"]
    basic = profile["basic"]
    score = profile["score"]
    gov = profile["governance"]
    own = profile["ownership"]
    risk = profile["risk"]
    op = profile["opinions"]
    ip = profile["ip"]
    fin = profile["finance"]
    sc = profile["supply_chain"]
    td = profile["tender"]
    fp = profile["financing"]
    ops = profile["operations"]

    cname = basic["company_name"]
    ccode = basic["credit_code"] or "未披露"
    as_of = scope["as_of"]
    collected_at = scope["collected_at"]
    depth = scope.get("depth") or "standard"
    depth_label = "标准全景版" if depth == "standard" else "极速速览版"

    table_seq = 0
    fig_seq = 0

    def next_table_caption(title: str) -> str:
        nonlocal table_seq
        table_seq += 1
        return f"表 {table_seq}　{title}"

    def next_fig_caption(title: str) -> str:
        nonlocal fig_seq
        fig_seq += 1
        return f"图 {fig_seq}　{title}"

    src_line = f"{SOURCE_BASE}，采集时间 {collected_at}"
    blocks: list[dict[str, Any]] = []

    # ---- Executive Summary ----
    blocks.append(
        {
            "type": "heading",
            "level": 1,
            "text": "执行摘要",
            "region": "summary",
            "numbered": False,
        }
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": f"**整体定位：** {editorial['overall_positioning'].strip()}",
        }
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": f"**重要风险与核查边界：** {editorial['risk_and_scope_alert'].strip()}",
        }
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": f"**一句话画像：** {editorial['one_sentence_profile'].strip()}",
        }
    )

    # Core KPI summary table
    age_str = (
        f"{basic['age_years']} 年（{basic['established_date']} 成立）"
        if basic.get("age_years") is not None
        else _fmt(basic.get("established_date"))
    )
    if score.get("available"):
        score_str = f"价值分 {_fmt(score.get('value_score'))}（{_fmt(score.get('value_grade'))}） / 科创分 {_fmt(score.get('tech_score'))}（{_fmt(score.get('tech_grade'))}）"
    else:
        score_str = "本次未获取"

    bo_bits = [
        f"{b['name']}（受益股份 {b['ratio']}）" if b.get("ratio") else b["name"]
        for b in own.get("beneficial_owners") or []
    ]
    ctrl_summary = _fmt(own.get("controller_name"))
    if bo_bits:
        ctrl_summary = f"{ctrl_summary}；受益所有人：{'、'.join(bo_bits)}"

    if not risk.get("available"):
        risk_kpi = "本次未核验"
    elif (
        risk.get("judicial_total") is not None
        or risk.get("operation_total") is not None
    ):
        totals_note = f"（司法风险 {_fmt(risk.get('judicial_total'), '0')} 条 / 经营风险 {_fmt(risk.get('operation_total'), '0')} 条）"
        if risk["redline_hit_count"] > 0:
            risk_kpi = f"命中 {risk['redline_hit_count']} 项核心红线{totals_note}"
        else:
            risk_kpi = f"核心 6 项红线未发现公开记录{totals_note}"
    elif risk["redline_hit_count"] > 0:
        risk_kpi = f"命中 {risk['redline_hit_count']} 项核心红线（已针对核心 6 项红线逐项核查）"
    else:
        risk_kpi = "核心 6 项红线未发现公开记录（已针对核心 6 项红线逐项核查）"

    ip_kpi = (
        f"专利 {ip['patent_total']} 件（发明 {ip['invention']} 件） / 商标 {ip['trademark']} 件 / 软著 {ip['software_copyright']} 件 / 网站备案 {ip['website_icp']} 个"
        if ip.get("available")
        else "本次未获取"
    )

    cap_parts = []
    if fp["listing"].get("is_listed"):
        cap_parts.append(f"已上市（{_fmt(fp['listing'].get('board'))}）")
    elif fp["listing"].get("stage"):
        cap_parts.append(f"IPO 进程：{fp['listing']['stage']}")
    if fp["financing_stats"].get("available") and fp["financing_stats"].get(
        "total_events"
    ):
        cap_parts.append(f"累计融资 {fp['financing_stats']['total_events']} 笔")
    cap_kpi = "；".join(cap_parts) if cap_parts else "未见公开上市或融资记录"

    kpi_rows = [
        ["目标企业 / 统一社会信用代码", f"{cname}（{ccode}）"],
        ["成立年限与登记状态", f"{age_str}；{_fmt(basic.get('status'))}"],
        ["综合能力评分", score_str],
        ["实际控制人与受益所有人", ctrl_summary],
        ["治理稳定性", _fmt(gov.get("stability_label"))],
        ["核心风险面", risk_kpi],
        ["知识产权资产", ip_kpi],
        ["资本市场与融资状态", cap_kpi],
    ]
    blocks.append(
        {
            "type": "table",
            "caption": next_table_caption("企业核心画像速览"),
            "source": src_line,
            "columns": [
                {"label": "关键维度", "align": "left", "width_cm": 5.0},
                {"label": "核查结果", "align": "left", "width_cm": 12.18},
            ],
            "rows": kpi_rows,
        }
    )

    # Optional score dimensions chart (falls back to compact table if SVG->PNG engine unavailable)
    figures_dir = work_dir / "figures"
    score_dims = score.get("dimensions") or []
    score_svg = figures_dir / "score_dims.svg"
    if score.get("available") and score_dims:
        if embed_svg and _render_score_svg(score_dims, score_svg):
            blocks.append(
                {
                    "type": "figure",
                    "src": "figures/score_dims.svg",
                    "caption": next_fig_caption("企业价值评分六维细项分布"),
                    "source": f"{SOURCE_BASE}，评分日期 {_fmt(score.get('score_date'), as_of)}",
                }
            )
        else:
            dim_rows = [
                [str(d["name"]), f"{float(d['score']):.2f}"]
                for d in score_dims
                if d.get("name") and d.get("score") is not None
            ]
            if dim_rows:
                blocks.append(
                    {
                        "type": "table",
                        "caption": next_table_caption("企业价值评分六维细项"),
                        "source": f"{SOURCE_BASE}，评分日期 {_fmt(score.get('score_date'), as_of)}",
                        "columns": [
                            {"label": "评价维度", "align": "left", "width_cm": 8.59},
                            {
                                "label": "维度得分（满分 100）",
                                "align": "right",
                                "width_cm": 8.59,
                            },
                        ],
                        "rows": dim_rows,
                    }
                )

    # ---- Chapter 1: Basic Registration & Governance Continuity ----
    blocks.append(
        {
            "type": "heading",
            "level": 1,
            "text": "基础工商与主体延续性",
            "region": "body",
        }
    )
    blocks.append({"type": "paragraph", "text": editorial["basic_commentary"].strip()})

    ind_gb = "、".join(basic.get("gb_industries") or []) or "本次未返回"
    ind_xh = "、".join(basic.get("xinhua_industries") or []) or "本次未返回"
    ind_zx = "、".join(basic.get("zhanxin_industries") or []) or "本次未返回"
    prod_str = (
        "、".join(p["name"] for p in (basic.get("products") or [])) + "（非完整目录）"
        if basic.get("products")
        else "本次未取得主营产品清单"
    )
    basic_rows = [
        ["企业全称", cname],
        ["统一社会信用代码", ccode],
        ["法定代表人", _fmt(basic.get("legal_rep"))],
        ["登记状态", _fmt(basic.get("status"))],
        ["成立日期", _fmt(basic.get("established_date"))],
        [
            "注册资本 / 实缴资本",
            f"{_fmt(basic.get('registered_capital'))} / {_fmt(basic.get('paid_capital'))}",
        ],
        [
            "企业类型 / 企业性质",
            f"{_fmt(basic.get('company_type'))} / {_fmt(basic.get('company_nature'))}",
        ],
        [
            "企业规模 / 参保人数",
            f"{_fmt(basic.get('scale'))} / {_fmt(basic.get('insured_count'))}",
        ],
        ["所属地区", _fmt(basic.get("region_hierarchy"))],
        ["注册地址", _fmt(basic.get("reg_address"))],
        ["所属集团", _fmt(basic.get("group_summary"), "未识别归属集团")],
        ["国标行业（单层）", ind_gb],
        ["新华产业标签", ind_xh],
        ["国战新产业标签", ind_zx],
        ["公开产品服务", prod_str],
        ["治理稳定性", _fmt(gov.get("stability_label"))],
    ]
    blocks.append(
        {
            "type": "table",
            "caption": next_table_caption("基本工商登记与产业标签信息"),
            "source": src_line,
            "columns": [
                {"label": "项目", "align": "left", "width_cm": 5.0},
                {"label": "内容", "align": "left", "width_cm": 12.18},
            ],
            "rows": basic_rows,
        }
    )
    if gov.get("note"):
        blocks.append(
            {"type": "paragraph", "text": f"**主体延续性口径说明：** {gov['note']}"}
        )

    # ---- Chapter 2: Ownership & Key Person Landscape ----
    blocks.append({"type": "heading", "level": 1, "text": "股权结构与核心人物版图"})
    blocks.append(
        {"type": "paragraph", "text": editorial["ownership_commentary"].strip()}
    )

    blocks.append({"type": "heading", "level": 2, "text": "股权结构"})
    sh_list = own.get("shareholders") or []
    if sh_list:
        sh_rows = [
            [
                str(i),
                s["name"],
                _fmt(s.get("ratio")),
                _fmt(s.get("shares")),
                _fmt(s.get("type")),
            ]
            for i, s in enumerate(sh_list, 1)
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("主要股东构成"),
                "source": src_line,
                "columns": [
                    {"label": "序号", "align": "right", "width_cm": 1.38},
                    {"label": "股东名称", "align": "left", "width_cm": 7.4},
                    {"label": "持股比例", "align": "right", "width_cm": 2.8},
                    {"label": "持股数/出资额", "align": "right", "width_cm": 3.0},
                    {"label": "股东类型", "align": "left", "width_cm": 2.6},
                ],
                "rows": sh_rows,
            }
        )
    if own.get("shareholders_note"):
        blocks.append({"type": "paragraph", "text": own["shareholders_note"]})

    blocks.append({"type": "heading", "level": 2, "text": "实际控制人与受益所有人"})
    ctrl_rows = []
    if own.get("controller_name"):
        ctrl_rows.append(
            [
                own["controller_name"],
                f"实际控制人（{_fmt(own.get('controller_type'), '自然人/机构')}）",
                "未单独披露直接/表决权比例",
            ]
        )
    for bo in own.get("beneficial_owners") or []:
        ctrl_rows.append(
            [
                bo["name"],
                f"受益所有人（{_fmt(bo.get('type'))}）",
                f"受益股份 {_fmt(bo.get('ratio'))}",
            ]
        )
    if ctrl_rows:
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("实际控制人与受益所有人信息"),
                "source": src_line,
                "columns": [
                    {"label": "主体名称", "align": "left", "width_cm": 5.0},
                    {"label": "控制/受益身份", "align": "left", "width_cm": 6.18},
                    {"label": "披露权益比例", "align": "left", "width_cm": 6.0},
                ],
                "rows": ctrl_rows,
            }
        )
    else:
        blocks.append(
            {
                "type": "paragraph",
                "text": "本次查询范围内未获取到实际控制人或受益所有人公开记录。",
            }
        )

    blocks.append({"type": "heading", "level": 2, "text": "核心人物商业版图与限高线索"})
    kp_list = own.get("key_persons") or []
    if kp_list:
        kp_rows = []
        for p in kp_list:
            if p.get("matched"):
                ent_desc = f"关联 {_fmt(p.get('total_enterprises'), '0')} 家（法代 {_fmt(p.get('legal_rep_count'), '0')} / 实控 {_fmt(p.get('controller_count'), '0')}）"
                st_desc = f"样本存续 {p.get('sample_active', 0)} / 注销 {p.get('sample_cancelled', 0)} / 吊销 {p.get('sample_revoked', 0)}"
                role_desc = _fmt(p.get("target_role_tag"), p["identity"])
            else:
                ent_desc = "未唯一匹配人物档案"
                st_desc = "本次未核验"
                role_desc = p["identity"]
            kp_rows.append([p["name"], role_desc, ent_desc, st_desc])
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("核心人物商业关联概览"),
                "source": src_line,
                "columns": [
                    {"label": "关键人", "align": "left", "width_cm": 2.6},
                    {"label": "目标企业身份", "align": "left", "width_cm": 5.0},
                    {"label": "关联企业规模", "align": "left", "width_cm": 5.0},
                    {"label": "样本企业状态分布", "align": "left", "width_cm": 4.58},
                ],
                "rows": kp_rows,
            }
        )
    else:
        blocks.append(
            {
                "type": "paragraph",
                "text": "未识别到可匹配的自然人实控人或法定代表人档案。",
            }
        )

    rp_note = (
        f"企业自身限制高消费记录中涉及限制人员：{'、'.join(risk['restricted_persons'])}。"
        if risk.get("restricted_persons")
        else "企业自身限制高消费记录中未发现涉及限制人员。"
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": f"{rp_note}口径提示：当前数据源不覆盖自然人个人司法失信、个人被执行及限制出境库，相关个人红线须在正式尽调中专项核验。",
        }
    )

    # ---- Chapter 3: Core Risk & Negative Opinions ----
    blocks.append({"type": "heading", "level": 1, "text": "核心风险面与重要舆情"})
    blocks.append({"type": "paragraph", "text": editorial["risk_commentary"].strip()})

    blocks.append({"type": "heading", "level": 2, "text": "企业自身核心风险红线速览"})
    redline_rows = [[r["dimension"], r["display"]] for r in risk["redlines"]]
    blocks.append(
        {
            "type": "table",
            "caption": next_table_caption("企业自身六项核心风险红线核查结果"),
            "source": src_line,
            "columns": [
                {"label": "核心风险维度", "align": "left", "width_cm": 8.0},
                {"label": "核查结果", "align": "left", "width_cm": 9.18},
            ],
            "rows": redline_rows,
        }
    )

    if risk.get("hit_summaries"):
        blocks.append({"type": "heading", "level": 2, "text": "命中红线维度客观简述"})
        items = [
            f"**{h['dimension']}（{h['display']}）**：{h['sample']}"
            if h.get("sample")
            else f"**{h['dimension']}（{h['display']}）**：命中公开记录，未取全量明细。"
            for h in risk["hit_summaries"]
        ]
        blocks.append({"type": "list", "ordered": False, "items": items})

    if risk.get("other_hits"):
        blocks.append(
            {"type": "heading", "level": 2, "text": "其他命中司法与经营风险维度"}
        )
        other_rows = [
            [o["dimension"], o["display"], _fmt(o.get("sample"), "未取明细")]
            for o in risk["other_hits"]
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("其他命中风险维度样本概览"),
                "source": src_line,
                "columns": [
                    {"label": "风险维度", "align": "left", "width_cm": 3.4},
                    {"label": "命中规模", "align": "left", "width_cm": 2.6},
                    {"label": "代表性记录摘要", "align": "left", "width_cm": 11.18},
                ],
                "rows": other_rows,
            }
        )

    blocks.append({"type": "heading", "level": 2, "text": "重要负面与预警舆情"})
    if op.get("items"):
        op_rows = [
            [
                _fmt(item.get("date")),
                f"{item['title']}（来源：{_fmt(item.get('source'))}）",
                _fmt(item.get("event_type"), "预警事件"),
                item["verification"],
            ]
            for item in op["items"]
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("重要负面与预警舆情线索"),
                "source": src_line,
                "columns": [
                    {"label": "发布日期", "align": "left", "width_cm": 2.6},
                    {"label": "事件标题与来源", "align": "left", "width_cm": 8.0},
                    {"label": "事件分类", "align": "left", "width_cm": 2.8},
                    {"label": "核实状态", "align": "left", "width_cm": 3.78},
                ],
                "rows": op_rows,
            }
        )
    elif op.get("available"):
        blocks.append(
            {
                "type": "paragraph",
                "text": f"截至 {as_of}，在本次查询范围与预警舆情核查中未发现明确负面舆情记录（已过滤非负面误标资讯）。",
            }
        )
    else:
        blocks.append({"type": "paragraph", "text": "企业舆情数据本次未核验。"})

    # ---- Chapter 4: Intellectual Property & Innovation ----
    blocks.append({"type": "heading", "level": 1, "text": "知识产权与科创实力"})
    blocks.append({"type": "paragraph", "text": editorial["ip_commentary"].strip()})
    if ip.get("available"):
        ip_rows = [
            [
                "专利总数",
                f"{ip['patent_total']} 件（发明 {ip['invention']} / 实用新型 {ip['utility_model']} / 外观设计 {ip['design']}）",
            ],
            ["商标", f"{ip['trademark']} 件"],
            ["软件著作权", f"{ip['software_copyright']} 件"],
            ["作品著作权", f"{ip['work_copyright']} 件"],
            ["网站备案（域名）", f"{ip['website_icp']} 个"],
            ["核心科技资质标签", "、".join(basic.get("tech_tags") or []) or "未披露"],
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("知识产权资产与科技资质概览"),
                "source": src_line,
                "columns": [
                    {"label": "知产类别", "align": "left", "width_cm": 5.0},
                    {"label": "数量与结构", "align": "left", "width_cm": 12.18},
                ],
                "rows": ip_rows,
            }
        )
        ip_svg = figures_dir / "ip_trend.svg"
        ip_trends = ip.get("trends") or []
        if len(ip_trends) >= 2:
            if embed_svg and _render_ip_trend_svg(ip_trends, ip_svg):
                blocks.append(
                    {
                        "type": "figure",
                        "src": "figures/ip_trend.svg",
                        "caption": next_fig_caption("知识产权年度存量与新增趋势"),
                        "source": src_line,
                    }
                )
            else:
                tr_rows = [
                    [str(t["year"]), str(t.get("stock", 0)), str(t.get("new", 0))]
                    for t in ip_trends
                ]
                blocks.append(
                    {
                        "type": "table",
                        "caption": next_table_caption("知识产权近年度存量与新增趋势"),
                        "source": src_line,
                        "columns": [
                            {"label": "年份", "align": "left", "width_cm": 5.18},
                            {
                                "label": "年度存量（件）",
                                "align": "right",
                                "width_cm": 6.0,
                            },
                            {
                                "label": "年度新增（件）",
                                "align": "right",
                                "width_cm": 6.0,
                            },
                        ],
                        "rows": tr_rows,
                    }
                )
    else:
        blocks.append({"type": "paragraph", "text": "知识产权数据本次未获取。"})

    # ---- Chapter 5: Business, Finance & Capital Benchmarks ----
    blocks.append({"type": "heading", "level": 1, "text": "经营概况、融资与赛道对标"})
    blocks.append(
        {"type": "paragraph", "text": editorial["business_commentary"].strip()}
    )

    if depth == "quick":
        quick_biz_rows = [
            [
                "上市 / IPO 状态",
                _fmt(fp["listing"].get("summary"), "未见公开上市或申报记录"),
            ],
            [
                "融资统计概览",
                _fmt(fp["financing_stats"].get("summary"), "未见公开融资统计"),
            ],
            [
                "科技与标准标签",
                "、".join(
                    (basic.get("tech_tags") or [])[:5]
                    + (basic.get("standard_tags") or [])[:3]
                )
                or "未披露",
            ],
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("资本与经营概况速览（极速模式）"),
                "source": src_line,
                "columns": [
                    {"label": "指标", "align": "left", "width_cm": 5.0},
                    {"label": "内容", "align": "left", "width_cm": 12.18},
                ],
                "rows": quick_biz_rows,
            }
        )
    else:
        # 5.1 Finance & Revenue Segments
        blocks.append({"type": "heading", "level": 2, "text": "财务快照与主营构成"})
        if fin.get("available"):
            if fin.get("indicators"):
                fin_rows = []
                for ind in fin["indicators"][:8]:
                    pts = " / ".join(
                        f"{pt['year']}：{pt['value']}" for pt in ind["series"]
                    )
                    fin_rows.append([ind["name"], _fmt(ind.get("unit"), "-"), pts])
                blocks.append(
                    {
                        "type": "table",
                        "caption": next_table_caption("核心财务指标快照"),
                        "source": src_line,
                        "columns": [
                            {"label": "财务指标", "align": "left", "width_cm": 4.5},
                            {"label": "单位", "align": "left", "width_cm": 2.18},
                            {"label": "近年度数值", "align": "left", "width_cm": 10.5},
                        ],
                        "rows": fin_rows,
                    }
                )
            if fin.get("segments"):
                seg_rows = [
                    [s["name"], _fmt(s.get("ratio")), _fmt(s.get("amount"))]
                    for s in fin["segments"]
                ]
                blocks.append(
                    {
                        "type": "table",
                        "caption": next_table_caption(
                            f"主营业务构成（{_fmt(fin.get('segment_year'))} {_fmt(fin.get('segment_dim'))}）"
                        ),
                        "source": src_line,
                        "columns": [
                            {
                                "label": "业务/产品分部",
                                "align": "left",
                                "width_cm": 8.18,
                            },
                            {"label": "营收占比", "align": "right", "width_cm": 4.5},
                            {"label": "披露金额", "align": "right", "width_cm": 4.5},
                        ],
                        "rows": seg_rows,
                    }
                )
        else:
            blocks.append(
                {
                    "type": "paragraph",
                    "text": "公开财报与主营构成数据未披露或本次未获取。",
                }
            )

        # 5.2 Supply Chain & Tendering
        blocks.append(
            {"type": "heading", "level": 2, "text": "供应链集中度与招投标活跃度"}
        )
        sc_td_rows = []
        if sc.get("available"):
            sc_td_rows.append(["供应链覆盖概览", _fmt(sc.get("summary"))])
            sc_td_rows.append(
                ["客户前五大集中度", _fmt(sc.get("customer_top5_ratio"), "未披露")]
            )
            sc_td_rows.append(
                ["供应商前五大集中度", _fmt(sc.get("supplier_top5_ratio"), "未披露")]
            )
            if sc.get("customers"):
                top_c = "；".join(
                    f"{c['name']}（{_fmt(c.get('ratio'), _fmt(c.get('amount_wan')) + '万元')}）"
                    for c in sc["customers"][:3]
                )
                sc_td_rows.append(["代表客户（前3）", top_c])
            if sc.get("suppliers"):
                top_s = "；".join(
                    f"{s['name']}（{_fmt(s.get('ratio'), _fmt(s.get('amount_wan')) + '万元')}）"
                    for s in sc["suppliers"][:3]
                )
                sc_td_rows.append(["代表供应商（前3）", top_s])
        if td.get("available"):
            sc_td_rows.append(["招投标活跃度", _fmt(td.get("summary"))])
        if sc_td_rows:
            blocks.append(
                {
                    "type": "table",
                    "caption": next_table_caption("供应链与招投标活跃度概览"),
                    "source": src_line,
                    "columns": [
                        {"label": "维度", "align": "left", "width_cm": 4.8},
                        {"label": "核查结果", "align": "left", "width_cm": 12.38},
                    ],
                    "rows": sc_td_rows,
                }
            )
        else:
            blocks.append(
                {"type": "paragraph", "text": "供应链与招投标记录本次未发现公开数据。"}
            )

        # 5.3 Financing, IPO & Competitor Benchmark
        blocks.append(
            {"type": "heading", "level": 2, "text": "融资历程、上市进程与竞品对标"}
        )
        fin_cap_summary = []
        if fp["listing"].get("available"):
            fin_cap_summary.append(
                f"**上市/IPO 状态**：{_fmt(fp['listing'].get('summary')).rstrip('。')}"
            )
        if fp["financing_stats"].get("available"):
            fin_cap_summary.append(
                f"**融资汇总**：{_fmt(fp['financing_stats'].get('summary')).rstrip('。')}"
            )
        if fin_cap_summary:
            blocks.append(
                {"type": "paragraph", "text": "；".join(fin_cap_summary) + "。"}
            )

        if fp.get("recent_events"):
            ev_rows = [
                [e["date"], e["type"], e["round"], e["amount"], e["investors"]]
                for e in fp["recent_events"]
            ]
            blocks.append(
                {
                    "type": "table",
                    "caption": next_table_caption("近期公开融资事件（前5笔）"),
                    "source": src_line,
                    "columns": [
                        {"label": "日期", "align": "left", "width_cm": 2.4},
                        {"label": "类型", "align": "left", "width_cm": 2.2},
                        {"label": "轮次/子类型", "align": "left", "width_cm": 2.5},
                        {"label": "金额", "align": "right", "width_cm": 2.8},
                        {"label": "主要投资方", "align": "left", "width_cm": 7.28},
                    ],
                    "rows": ev_rows,
                }
            )

        if fp.get("peers"):
            peer_rows = []
            sb = fp.get("self_benchmark") or {}
            if sb.get("name"):
                peer_rows.append(
                    [
                        f"{sb['name']}（目标）",
                        _fmt(sb.get("latest_round")),
                        _fmt_year_span(sb.get("first_year"), sb.get("latest_year")),
                        _fmt(sb.get("total_wan")),
                    ]
                )
            for p in fp["peers"]:
                peer_rows.append(
                    [
                        p["name"],
                        _fmt(p.get("latest_round")),
                        _fmt_year_span(p.get("first_year"), p.get("latest_year")),
                        _fmt(p.get("total_wan")),
                    ]
                )
            blocks.append(
                {
                    "type": "table",
                    "caption": next_table_caption("同赛道竞品融资阶段对标"),
                    "source": src_line,
                    "columns": [
                        {"label": "企业名称", "align": "left", "width_cm": 7.18},
                        {"label": "最新轮次", "align": "left", "width_cm": 3.0},
                        {"label": "融资年份跨度", "align": "left", "width_cm": 3.5},
                        {
                            "label": "累计融资（万元）",
                            "align": "right",
                            "width_cm": 3.5,
                        },
                    ],
                    "rows": peer_rows,
                }
            )

        # 5.4 Outbound Investment, Credit Ratings, Recruitment & Honors
        blocks.append(
            {"type": "heading", "level": 2, "text": "对外投资、信用评级与经营活跃度"}
        )
        inv = ops["outbound_investment"]
        cr = ops["credit_rating"]
        rec = ops["recruitment"]
        hon = ops["honors"]
        ops_rows = [
            [
                "对外直接投资",
                f"共 {inv['total']} 家被投企业"
                if inv.get("total") is not None
                else "本次未获取",
            ],
            [
                "分支机构",
                f"共 {ops['branch_total']} 家"
                if ops.get("branch_total") is not None
                else "无公开记录或未获取",
            ],
            [
                "信用评级（税/关/债）",
                _fmt(cr.get("summary"), "未见公开信用评级")
                if cr.get("available")
                else "本次未获取",
            ],
            [
                "招聘活跃度",
                f"在招/公开岗位 {_fmt(rec.get('total_jobs'), '0')} 个（最新公告 {_fmt(rec.get('latest_date'))}）"
                + (
                    "；近期季度趋势："
                    + " / ".join(
                        f"{t['quarter']}({t['count']})" for t in rec["recent_trends"]
                    )
                    if rec.get("recent_trends")
                    else ""
                )
                if rec.get("available")
                else "未披露",
            ],
            [
                "资质荣誉与标准制定",
                _fmt(hon.get("summary"), "未见公开资质荣誉").rstrip("。")
                + (
                    f"；代表资质：{'、'.join(hon['tech_highlights'][:5])}"
                    if hon.get("tech_highlights")
                    else ""
                )
                if hon.get("available")
                else "本次未获取",
            ],
        ]
        blocks.append(
            {
                "type": "table",
                "caption": next_table_caption("对外布局、信用评级与经营活跃度"),
                "source": src_line,
                "columns": [
                    {"label": "经营维度", "align": "left", "width_cm": 4.8},
                    {"label": "核查结果", "align": "left", "width_cm": 12.38},
                ],
                "rows": ops_rows,
            }
        )

        # 5.5 Listed / Bond-issuer Capital Market Extras (omit completely if empty)
        cap_ex = ops["capital_market_extras"]
        if (
            cap_ex.get("announcements")
            or cap_ex.get("research_reports")
            or cap_ex.get("credit_line_summary")
            or cap_ex.get("bond_holder_count")
        ):
            blocks.append({"type": "heading", "level": 2, "text": "资本市场与授信动态"})
            cap_lines = []
            if cap_ex.get("credit_line_summary"):
                cap_lines.append(f"**银行授信额度**：{cap_ex['credit_line_summary']}")
            if cap_ex.get("bond_holder_count"):
                cap_lines.append(
                    f"**债券持有人记录**：共 {cap_ex['bond_holder_count']} 条"
                )
            for a in cap_ex.get("announcements") or []:
                cap_lines.append(f"**[{a['market']}公告] {a['date']}**：{a['title']}")
            for r in cap_ex.get("research_reports") or []:
                cap_lines.append(
                    f"**[券商研报] {r['date']} {r['org']}（{_fmt(r.get('rating'), '未评级')}）**：{r['title']}"
                )
            blocks.append({"type": "list", "ordered": False, "items": cap_lines})

    # ---- Chapter 6: Closing Conclusion & Disclaimer ----
    blocks.append(
        {"type": "heading", "level": 1, "text": "初筛结论与免责声明", "numbered": False}
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": f"**一句话结论：** {editorial['closing_conclusion'].strip()}",
        }
    )
    blocks.append(
        {
            "type": "list",
            "ordered": True,
            "items": [
                f"数据来源：本报告全部企业工商、股权、风险、知产、财务、供销与融资数据均实时采自行业洞察中台（采集时间：{collected_at}，深度模式：{depth_label}）。",
                "边界提示："
                + "；".join(
                    profile.get("data_gaps")
                    or [
                        "数据为查询时点公开记录快照，未披露代持或协议控制安排无法穿透识别。"
                    ]
                ),
                "免责声明：本报告为企业画像速览，仅供项目初步筛查、立项前浏览与营销前准备参考，不得直接作为投资、授信或合作审批决策依据；进入正式决策阶段须升级至专项尽职调查。",
            ],
        }
    )

    report_id = (
        f"EP-{ccode[-8:] if len(ccode) >= 8 else '00000000'}-{as_of.replace('-', '')}"
    )
    return {
        "schema": "cecemate-content/v1",
        "meta": {
            "numbering": "chapter",
            "title": f"{cname}企业画像报告",
            "subtitle": f"企业画像速览（{depth_label}）",
            "filename": f"{cname}企业画像报告",
            "report_id": report_id,
            "scope": f"单户企业全貌核查（{depth_label}）",
            "author": "CeCeMate 企业画像引擎",
            "date": as_of,
            "cover_month": as_of[:7],
            "version": "v1.0",
            "header_title": f"{cname}企业画像报告",
        },
        "blocks": blocks,
    }


def _default_format_renderer() -> Path:
    return (
        Path(__file__).resolve().parents[2]
        / "cecemate-format"
        / "scripts"
        / "render.py"
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="校验并渲染 CeCeMate 企业画像报告（对接 cecemate-format）"
    )
    parser.add_argument(
        "material_dir", type=Path, help="采集产物目录（含 profile_data.json）"
    )
    parser.add_argument("--out-dir", type=Path, required=True, help="成品输出目录")
    parser.add_argument(
        "--editorial", type=Path, required=True, help="editorial.json 路径"
    )
    parser.add_argument(
        "--formats",
        default="docx,pdf",
        help="输出格式，逗号分隔：md,html,docx,pdf（默认 docx,pdf）",
    )
    parser.add_argument(
        "--receipt-dir", type=Path, required=True, help="渲染中间产物与回执目录"
    )
    parser.add_argument(
        "--format-renderer",
        type=Path,
        help="覆盖 cecemate-format/scripts/render.py 路径",
    )
    parser.add_argument(
        "--skip-render",
        action="store_true",
        help="仅校验并生成 content.json（离线测试用）",
    )
    args = parser.parse_args()

    profile = json.loads(
        (args.material_dir / "profile_data.json").read_text(encoding="utf-8-sig")
    )
    editorial = json.loads(args.editorial.read_text(encoding="utf-8-sig"))

    args.receipt_dir.mkdir(parents=True, exist_ok=True)
    violations = validate_editorial(editorial, profile)
    if violations:
        receipt = {"status": "violations", "violations": violations}
        (args.receipt_dir / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(receipt, ensure_ascii=False))
        return 1

    content = build_content_json(
        profile,
        editorial,
        work_dir=args.receipt_dir,
        embed_svg=_can_embed_svg(args.formats),
    )
    content_violations = validate_content_blocks(content)
    if content_violations:
        receipt = {"status": "violations", "violations": content_violations}
        (args.receipt_dir / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(receipt, ensure_ascii=False))
        return 1

    content_path = args.receipt_dir / "content.json"
    content_path.write_text(
        json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if args.skip_render:
        receipt = {
            "status": "ready",
            "content_json": str(content_path),
            "files": [str(content_path)],
        }
        (args.receipt_dir / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(json.dumps(receipt, ensure_ascii=False))
        return 0

    renderer = args.format_renderer or _default_format_renderer()
    if not renderer.is_file():
        print(f"未找到 cecemate-format 渲染器：{renderer}", file=sys.stderr)
        return 1

    args.out_dir.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [
        sys.executable,
        str(renderer),
        str(content_path),
        "--out",
        str(args.out_dir),
        "--formats",
        args.formats,
    ]
    proc = subprocess.run(
        cmd,
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if proc.returncode != 0:
        receipt = {
            "status": "failed",
            "error": (proc.stderr or proc.stdout).strip(),
            "content_json": str(content_path),
        }
        (args.receipt_dir / "receipt.json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(proc.stderr or proc.stdout, file=sys.stderr)
        print(json.dumps(receipt, ensure_ascii=False))
        return proc.returncode

    files = [
        line.strip()
        for line in proc.stdout.splitlines()
        if line.strip() and Path(line.strip()).exists()
    ]
    receipt = {
        "status": "ready",
        "content_json": str(content_path),
        "files": files,
    }
    (args.receipt_dir / "receipt.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(receipt, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
