"""Assemble report content and render self-contained DOCX (and optional PDF/XLSX)."""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from risk_checks import check_editorial_compliance
from risk_docx_renderer import AVAILABLE_THEMES, render_risk_docx


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def supports_uno_toc() -> bool:
    """Detect whether LibreOffice + UNO Python are available for automatic DOCX TOC update."""
    executable = shutil.which("soffice") or shutil.which("libreoffice")
    if not executable:
        return False
    candidates = [
        os.environ.get("CECE_UNO_PYTHON"),
        "/usr/bin/python3",
        sys.executable,
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            try:
                probe = subprocess.run(
                    [candidate, "-c", "import uno"],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                if probe.returncode == 0:
                    return True
            except Exception:
                continue
    return False


def _strip_risk_step_prefix(text: str, label: str) -> str:
    """Strip redundant leading step numbers/labels like '①事件还原：' or '1. 事件还原：'."""
    cleaned = (text or "").strip()
    if not cleaned:
        return ""
    pattern = (
        r"^(?:\*{0,2})"
        r"(?:[①②③④]|[（(]?\d+[）).、\s])*\s*"
        r"(?:\*{0,2})"
        + re.escape(label)
        + r"(?:\*{0,2})\s*[:：]\s*"
    )
    cleaned = re.sub(pattern, "", cleaned)
    # Also strip bare leading circled numerals if label wasn't repeated
    cleaned = re.sub(r"^[①②③④]\s*", "", cleaned)
    return cleaned.strip()


def _condense_paragraph(text: str, *, max_chars: int = 220) -> str:
    """Keep the first paragraph of a long commentary, trimmed cleanly at a sentence boundary."""
    raw = (text or "").strip()
    if not raw:
        return ""
    first_para = next((p.strip() for p in re.split(r"\n\s*\n", raw) if p.strip()), "")
    if len(first_para) <= max_chars:
        return first_para
    window = first_para[: max_chars + 1]
    cut = max(window.rfind("。"), window.rfind("；"), window.rfind("！"), window.rfind("？"))
    if cut >= int(max_chars * 0.45):
        return window[: cut + 1].rstrip("；") + ("。" if window[cut] == "；" else "")
    return first_para[:max_chars].rstrip("，、；：") + "。"


def _sanitize_filename(title: str) -> str:
    cleaned = "".join("-" if ch in '\\/:*?"<>|' else ch for ch in (title or "").strip())
    return cleaned.strip(" .") or "企业风险监测报告"


def _export_new_registered_excel(new_reg: dict[str, Any], out_path: Path) -> Path | None:
    try:
        import openpyxl
    except ImportError:
        return None
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "新注册企业名录"
    headers = ["企业名称", "统一社会信用代码", "成立日期", "注册资本", "法定代表人", "企业性质", "注册地址"]
    ws.append(headers)
    for row in new_reg.get("excel_rows") or new_reg.get("appendix_rows") or []:
        ws.append(
            [
                row.get("name", ""),
                row.get("credit_code", ""),
                row.get("established_date", ""),
                row.get("registered_capital", ""),
                row.get("legal_rep", ""),
                row.get("nature", ""),
                row.get("address", ""),
            ]
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)
    return out_path


def build_content_document(
    report_data: dict[str, Any],
    editorial: dict[str, Any],
    *,
    include_toc: bool = False,
) -> dict[str, Any]:
    """Deterministically build a cecemate-content/v1 document from report_data + editorial."""
    meta = report_data["meta"]
    overview = report_data["overview"]
    title = meta["title"]
    period = meta["period"]
    source_note = f"数据来源：行业洞察中台，监测周期 {period}"

    blocks: list[dict[str, Any]] = []
    if include_toc:
        blocks.append({"type": "toc", "title": "目录"})

    table_idx = 0

    def next_table(
        caption_title: str,
        columns: list[dict[str, Any]],
        rows: list[list[str]],
        source: str = source_note,
    ) -> dict[str, Any]:
        nonlocal table_idx
        table_idx += 1
        return {
            "type": "table",
            "caption": f"表 {table_idx}　{caption_title}",
            "source": source,
            "columns": columns,
            "rows": rows,
        }

    # ---------------- 第一章：报告概述 ----------------
    blocks.append({"type": "heading", "level": 1, "text": "报告概述", "region": "body"})
    blocks.append({"type": "heading", "level": 2, "text": "监测说明"})
    mode_desc = (
        f"本次监测共匹配企业 {overview['total_matched_count']} 家（超过 200 家，按整体画像与头部 {overview['scanned_count']} 家轻量扫描口径执行）"
        if overview.get("effective_mode") == "overview"
        else f"本次共监测企业 {overview['scanned_count']} 家，实现全量轻量扫描与重点企业深度穿透"
    )
    web_clause = (
        "，并结合公开联网检索补充当期行业动态与政策事件"
        if meta.get("web_search_used")
        else ""
    )
    blocks.append(
        {
            "type": "paragraph",
            "text": (
                f"本报告围绕{overview['dominant_region']}相关企业集合开展周期性风险与动态监测，"
                f"监测周期为 {period}。{mode_desc}，覆盖 {overview['industry_count']} 个主要行业板块。"
                f"监测维度涵盖司法风险、经营风险、工商变更、企业舆情、股权结构与对外投资布局{web_clause}。"
            ),
        }
    )
    if overview.get("effective_mode") == "overview":
        blocks.append(
            {
                "type": "callout",
                "tone": "info",
                "text": (
                    f"规模提示：当前监测范围较大（共 {overview['total_matched_count']} 家）。"
                    f"本报告已提供整体画像与头部 {overview['scanned_count']} 家扫描结果；"
                    "后续可按行业或区域进一步收敛范围，或直接点名关注企业开展逐户深度研判。"
                ),
            }
        )

    blocks.append({"type": "heading", "level": 2, "text": "总体监测情况"})
    blocks.append({"type": "paragraph", "text": str(editorial.get("overview_summary") or "").strip()})
    blocks.append(
        next_table(
            "本期企业风险与舆情监测核心指标",
            [
                {"label": "监测指标", "align": "left", "width_cm": 6.68},
                {"label": "本期数值", "align": "right", "width_cm": 3.5},
                {"label": "口径说明", "align": "left", "width_cm": 7.0},
            ],
            [
                ["监测企业总数（家）", str(overview["scanned_count"]), f"匹配总量 {overview['total_matched_count']} 家"],
                ["本期有动态企业（家）", str(overview["active_company_count"]), "含风险事件、工商变更或舆情动态"],
                ["司法风险事件（条）", str(overview["judicial_risk_total"]), "去重合并后当期明细条数"],
                ["经营风险事件（条）", str(overview["operation_risk_total"]), "含行政处罚、欠税、股权出质等"],
                ["工商变更记录（条）", str(overview["change_total"]), "含增减资、法人/股东/高管变更"],
                ["企业舆情事件（条）", str(overview["opinion_total"]), f"正面 {overview['opinion_positive_total']} 条 / 负面 {overview['opinion_negative_total']} 条"],
                ["重点关注企业（家）", str(overview["watch_count"]), f"积极信号 {overview['positive_count']} 家 / 平稳 {overview['stable_count']} 家"],
            ],
        )
    )

    # ---------------- 第二章：行业分析 ----------------
    blocks.append({"type": "heading", "level": 1, "text": "行业分析"})
    ed_ind_map = {
        item.get("industry"): item
        for item in (editorial.get("industries") or [])
        if isinstance(item, dict)
    }
    for sec in report_data.get("industries") or []:
        ind_name = sec["industry"]
        ed_ind = ed_ind_map.get(ind_name) or {}
        blocks.append({"type": "heading", "level": 2, "text": ind_name})

        trend_text = str(ed_ind.get("industry_trend") or "").strip()
        if trend_text and not trend_text.startswith("【行业动态】"):
            trend_text = f"**【行业动态】**{trend_text}"
        blocks.append({"type": "paragraph", "text": trend_text or "【行业动态】本期行业政策与研报信号保持平稳推进。"})

        raw_local_text = str(ed_ind.get("local_dynamics") or "").strip()
        local_text = raw_local_text
        if local_text and not local_text.startswith("【区内动态】"):
            local_text = f"**【区内动态】**{local_text}"
        blocks.append(
            {
                "type": "paragraph",
                "text": local_text
                or f"**【区内动态】**本集合该行业共覆盖 {sec['company_count']} 家企业，其中 {sec['active_count']} 家本期有新增动态。",
            }
        )

        active_rows = sec.get("active_table") or []
        if active_rows:
            tj = ed_ind.get("table_judgments") or {}
            entries = []
            for row in active_rows:
                cname = row["name"]
                judgment = str(tj.get(cname) or row.get("count_summary") or "").strip()
                entries.append(
                    {
                        "company": cname,
                        "sub_industry": row.get("sub_industry") or ind_name,
                        "dynamics": row.get("dynamics") or "本期动态见正文",
                        "judgment": judgment,
                    }
                )
            blocks.append(
                {
                    "type": "industry_dynamics",
                    "title": f"{ind_name}重点企业本期动态",
                    "entries": entries,
                }
            )
        elif not raw_local_text:
            blocks.append(
                {
                    "type": "paragraph",
                    "text": f"本监测周期内，{ind_name}板块纳入监测的 {sec['company_count']} 家企业均未出现新增风险事件或重大变更动态。",
                }
            )

    # ---------------- 第三章：重点企业深化分析 ----------------
    focus_records = report_data.get("focus_enterprises") or []
    ed_focus_map = {
        item.get("name"): item
        for item in (editorial.get("focus_enterprises") or [])
        if isinstance(item, dict)
    }
    if focus_records:
        blocks.append({"type": "heading", "level": 1, "text": "重点企业深化分析"})
        for rec in focus_records:
            cname = rec["name"]
            ed_fc = ed_focus_map.get(cname) or {}
            deep = rec.get("deep") or {}
            blocks.append({"type": "heading", "level": 2, "text": cname})

            # 1) 重要动态
            blocks.append({"type": "heading", "level": 3, "text": "重要动态"})
            dyn = str(rec.get("dynamic_summary") or "本期未监测到新增风险事件与重大变更").strip().rstrip("。")
            blocks.append(
                {
                    "type": "paragraph",
                    "indent": False,
                    "text": (
                        f"{cname}注册于{rec['region_label']}，所属细分行业为{rec['sub_industry']}，"
                        f"注册资本{rec['registered_capital']}，数据风险分级为{rec['risk_level']}风险（{rec['count_summary']}）。"
                        f"本期核心动态如下：{dyn}。"
                    ),
                }
            )

            # 2) 股东结构
            blocks.append({"type": "heading", "level": 3, "text": "股东结构"})
            sh_rows = deep.get("shareholders") or []
            ctrl = deep.get("controller") or "未披露"
            if sh_rows:
                blocks.append(
                    {
                        "type": "paragraph",
                        "indent": False,
                        "text": f"据工商登记及公开股权穿透数据，该企业实际控制人为{ctrl}，主要股东构成见下表。",
                    }
                )
                blocks.append(
                    next_table(
                        f"{cname}主要股东结构",
                        [
                            {"label": "股东名称", "align": "left", "width_cm": 5.68},
                            {"label": "股东类型", "align": "left", "width_cm": 2.5},
                            {"label": "持股比例", "align": "right", "width_cm": 2.5},
                            {"label": "认缴出资额", "align": "right", "width_cm": 3.5},
                            {"label": "认缴日期", "align": "left", "width_cm": 3.0},
                        ],
                        [
                            [
                                s.get("name", "未披露"),
                                s.get("type", "未披露"),
                                s.get("ratio", "未披露"),
                                s.get("subscribed", "未披露"),
                                s.get("date", "未披露"),
                            ]
                            for s in sh_rows[:8]
                        ],
                    )
                )
            else:
                blocks.append(
                    {
                        "type": "paragraph",
                        "indent": False,
                        "text": f"实际控制人：{ctrl}；工商股东明细暂未披露完整持股比例记录。",
                    }
                )

            # 3) 业务布局
            blocks.append({"type": "heading", "level": 3, "text": "业务布局"})
            ob_cnt = deep.get("outbound_count", 0)
            ob_top = deep.get("outbound_top") or []
            ob_desc = (
                f"对外直接投资 {ob_cnt} 家企业，主要被投主体包括"
                + "、".join(f"{o['name']}（持股{o['ratio']}）" for o in ob_top[:3])
                + "。"
                if ob_cnt and ob_top
                else "当前公开渠道未见大规模对外直接投资记录。"
            )
            ip_counts = deep.get("ip_counts") or {}
            ip_desc = (
                "知识产权方面，累计拥有"
                + "、".join(f"{k}{v}件" for k, v in list(ip_counts.items())[:3])
                + "（专利指标单列统计，不计入涉诉计数）。"
                if ip_counts
                else ""
            )
            layout_comment = str(ed_fc.get("business_layout") or "").strip()
            blocks.append(
                {
                    "type": "paragraph",
                    "indent": False,
                    "text": f"{ob_desc}{ip_desc}\n\n{layout_comment}" if layout_comment else f"{ob_desc}{ip_desc}",
                }
            )

            # 4) 风险分析（四步推导）
            blocks.append({"type": "heading", "level": 3, "text": "风险分析"})
            ra = ed_fc.get("risk_analysis") or {}
            steps_text = [
                f"**事件还原**：{_strip_risk_step_prefix(str(ra.get('event_restore') or ''), '事件还原')}",
                f"**影响判断**：{_strip_risk_step_prefix(str(ra.get('impact') or ''), '影响判断')}",
                f"**传导路径**：{_strip_risk_step_prefix(str(ra.get('transmission') or ''), '传导路径')}",
                f"**处置建议**：{_strip_risk_step_prefix(str(ra.get('action') or ''), '处置建议')}",
            ]
            blocks.append({"type": "list", "ordered": True, "indent": False, "items": steps_text})

    # ---------------- 第四章：本期企业信号提示 ----------------
    blocks.append({"type": "heading", "level": 1, "text": "本期企业信号提示"})
    sig_data = report_data.get("signals") or {}
    ed_sig = editorial.get("signal_judgments") or {}

    for group_label, desc in (
        ("重点关注", "以下企业本期出现高风险司法/经营事件、重大负向变更或集中负面舆情，建议纳入重点跟踪名单："),
        ("积极信号", "以下企业本期呈现增资、项目合作或正面业务拓展信号，经营韧性较好："),
    ):
        rows_src = sig_data.get(group_label) or []
        blocks.append({"type": "heading", "level": 2, "text": group_label})
        if rows_src:
            blocks.append({"type": "paragraph", "text": desc})
            ed_map = ed_sig.get(group_label) or {}
            t_rows = [
                [
                    r["name"],
                    r.get("sub_industry") or r.get("industry") or "未分类",
                    r.get("count_summary") or "本期有动态",
                    str(ed_map.get(r["name"]) or "持续跟踪后续进展").strip(),
                ]
                for r in rows_src[:12]
            ]
            blocks.append(
                next_table(
                    f"本期{group_label}企业清单",
                    [
                        {"label": "企业名称", "align": "left", "width_cm": 3.8},
                        {"label": "细分行业", "align": "left", "width_cm": 2.5},
                        {"label": "主要事实依据", "align": "left", "width_cm": 5.38},
                        {"label": "影响方向与建议动作", "align": "left", "width_cm": 5.5},
                    ],
                    t_rows,
                )
            )
        else:
            blocks.append({"type": "paragraph", "text": f"本期监测集合中暂无归入「{group_label}」类别的企业。"})

    blocks.append({"type": "heading", "level": 2, "text": "平稳运行"})
    blocks.append(
        {
            "type": "paragraph",
            "text": f"本期共有 {overview['stable_count']} 家企业运行平稳，未监测到重大司法风险、经营异常或显著负面舆情，维持常规月度巡检即可。",
        }
    )

    # ---------------- 第五章：新注册企业追踪（按需） ----------------
    new_reg = report_data.get("new_registered")
    if new_reg and new_reg.get("total_count", 0) > 0:
        blocks.append({"type": "heading", "level": 1, "text": "新注册企业追踪"})
        cap_dist = new_reg.get("capital_distribution") or {}
        dist_str = "、".join(f"{k}{v}家" for k, v in cap_dist.items()) if cap_dist else "详见名录"
        capital_stats = new_reg.get("capital_stats")
        capital_summary = ""
        if capital_stats:
            capital_summary = (
                f"样本中 {capital_stats['disclosed_count']} 家披露注册资本，"
                f"合计 {capital_stats['total_wan']:,.2f} 万元，均值 {capital_stats['mean_wan']:,.2f} 万元，"
                f"中位数 {capital_stats['median_wan']:,.2f} 万元。"
            )
        nr_summary = str(editorial.get("new_registered_summary") or "").strip()
        blocks.append(
            {
                "type": "paragraph",
                "text": (
                    f"监测周期内目标区域共新注册企业 {new_reg['total_count']} 家，按量级归入「{new_reg['tier_label']}」口径处理；"
                    f"样本注册资本分布为：{dist_str}。"
                    + capital_summary
                    + (f"\n\n{nr_summary}" if nr_summary else "")
                ),
            }
        )
        spotlight = new_reg.get("spotlight") or []
        if spotlight:
            blocks.append(
                next_table(
                    "本期重点新注册企业特写",
                    [
                        {"label": "企业名称", "align": "left", "width_cm": 4.8},
                        {"label": "成立日期", "align": "left", "width_cm": 2.4},
                        {"label": "注册资本", "align": "right", "width_cm": 2.6},
                        {"label": "法定代表人", "align": "left", "width_cm": 2.2},
                        {"label": "注册地址", "align": "left", "width_cm": 5.18},
                    ],
                    [
                        [
                            r["name"],
                            r["established_date"],
                            r["registered_capital"],
                            r["legal_rep"],
                            r["address"][:40],
                        ]
                        for r in spotlight[:8]
                    ],
                )
            )

    # ---------------- 第六章：总体研判与后续监测建议 ----------------
    blocks.append({"type": "heading", "level": 1, "text": "总体研判与后续监测建议"})
    blocks.append({"type": "paragraph", "text": str(editorial.get("overall_judgment") or "").strip()})

    gaps = report_data.get("gaps") or {}
    unresolved = gaps.get("unresolved_companies") or []
    failed_steps = gaps.get("failed_steps") or []
    if unresolved or failed_steps:
        gap_notes: list[str] = []
        if unresolved:
            gap_notes.append(f"未在工商库精准匹配企业 {len(unresolved)} 家（示例：{'、'.join(unresolved[:5])}）")
        if failed_steps:
            gap_notes.append(f"个别接口调用异常 {len(failed_steps)} 次，已跳过并保留其余核实结果")
        blocks.append(
            {
                "type": "callout",
                "tone": "warning",
                "text": "数据口径与缺口说明：" + "；".join(gap_notes) + "。空结果或接口限制不代表无相关风险事实。",
            }
        )

    # ---------------- 附录：监测企业全量名录（Figma 145:1749 无边框浅灰头+斑马纹样式） ----------------
    all_rows = report_data.get("all_companies") or []
    app1_rows = all_rows[:50]
    has_app2 = bool(new_reg and new_reg.get("appendix_rows"))
    app1_prefix = "附录1" if has_app2 else "附录"
    app1_title = (
        f"{app1_prefix} 监测企业名录（展示前 50 家，共 {len(all_rows)} 家）"
        if len(all_rows) > 50
        else f"{app1_prefix} 监测企业全量名录"
    )
    blocks.append({"type": "heading", "level": 1, "text": app1_title, "numbered": False, "page_break_before": True})
    blocks.append(
        {
            "type": "table",
            "variant": "appendix",
            "caption": "",
            "source": None,
            "columns": [
                {"label": "序号", "align": "center", "width_cm": 0.95},
                {"label": "企业名称", "align": "left", "width_cm": 5.25},
                {"label": "注册地", "align": "left", "width_cm": 2.65},
                {"label": "所属行业", "align": "center", "width_cm": 2.45},
                {"label": "细分行业", "align": "center", "width_cm": 2.45},
                {"label": "注册资本", "align": "right", "width_cm": 2.20},
                {"label": "信号分级", "align": "center", "width_cm": 1.85},
            ],
            "rows": [
                [
                    str(idx),
                    r["name"],
                    r["region"],
                    r["industry"],
                    r["sub_industry"],
                    r["registered_capital"],
                    r["signal"],
                ]
                for idx, r in enumerate(app1_rows, 1)
            ],
        }
    )

    # ---------------- 附录 2：新注册企业名录（按需，同 Figma 145:1749 样式） ----------------
    if has_app2:
        app_title = (
            "附录2 新注册企业重点精选名录（Top 30）"
            if new_reg.get("needs_excel_export")
            else "附录2 新注册企业名录"
        )
        blocks.append({"type": "heading", "level": 1, "text": app_title, "numbered": False, "page_break_before": True})
        if new_reg.get("needs_excel_export"):
            blocks.append(
                {
                    "type": "paragraph",
                    "text": f"本期新注册企业总数达 {new_reg['total_count']} 家，为保证 Word 在线预览流畅，正表精选注册资本与综合评分前 30 家展示，完整名录已同步输出为配套 Excel 附件。",
                }
            )
        blocks.append(
            {
                "type": "table",
                "variant": "appendix",
                "caption": "",
                "source": None,
                "columns": [
                    {"label": "序号", "align": "center", "width_cm": 0.95},
                    {"label": "企业名称", "align": "left", "width_cm": 4.95},
                    {"label": "成立日期", "align": "center", "width_cm": 2.40},
                    {"label": "注册资本", "align": "right", "width_cm": 2.50},
                    {"label": "法定代表人", "align": "center", "width_cm": 2.20},
                    {"label": "注册地址", "align": "left", "width_cm": 4.80},
                ],
                "rows": [
                    [
                        str(idx),
                        r["name"],
                        r["established_date"],
                        r["registered_capital"],
                        r["legal_rep"],
                        r["address"][:36],
                    ]
                    for idx, r in enumerate(new_reg["appendix_rows"], 1)
                ],
            }
        )

    return {
        "schema": "cecemate-content/v1",
        "meta": {
            "numbering": "chapter",
            "title": title,
            "subtitle": f"监测周期：{period}",
            "period": period,
            "scope": f"{overview['dominant_region']}企业风险监测（{overview['scanned_count']}家）",
            "author": "CeCeMate 行业洞察",
            "date": date.today().isoformat(),
            "header_title": title[:40],
            "chapter_page_break": False,
        },
        "blocks": blocks,
    }


def _convert_docx_to_pdf(docx_path: Path, out_dir: Path) -> Path | None:
    """Convert rendered DOCX to PDF directly via LibreOffice headless."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        return None
    proc = subprocess.run(
        [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(docx_path)],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        return None
    pdf_path = out_dir / f"{docx_path.stem}.pdf"
    return pdf_path if pdf_path.is_file() else None


def _build_summary_paragraphs(report_data: dict[str, Any], editorial: dict[str, Any]) -> list[str]:
    """Compose 2-3 concise paragraphs for the standalone Summary page (Figma 6690:79539)."""
    meta = report_data["meta"]
    overview = report_data["overview"]
    period = meta["period"]
    new_reg = report_data.get("new_registered") or {}
    new_reg_clause = (
        f"，并对当期新注册的 {new_reg['total_count']} 家企业进行追踪"
        if new_reg.get("total_count", 0) > 0
        else ""
    )
    p1 = (
        f"本报告围绕{overview['dominant_region']}重点企业开展全维度动态监测，涵盖工商变更、司法诉讼、"
        f"经营异常、知识产权、企业融资及舆情动态等维度。监测周期为 {period}，"
        f"本期共监测企业 {overview['scanned_count']} 家（匹配总量 {overview['total_matched_count']} 家，"
        f"覆盖 {overview['industry_count']} 个行业板块）{new_reg_clause}。"
    )
    p2_raw = str(editorial.get("overview_summary") or "").strip() or (
        f"本期共监测到有动态企业 {overview['active_company_count']} 家，司法风险 {overview['judicial_risk_total']} 条、"
        f"经营风险 {overview['operation_risk_total']} 条、工商变更 {overview['change_total']} 条、"
        f"企业舆情 {overview['opinion_total']} 条（正面 {overview['opinion_positive_total']} 条 / 负面 {overview['opinion_negative_total']} 条），"
        f"其中重点关注 {overview['watch_count']} 家、积极信号 {overview['positive_count']} 家、平稳运行 {overview['stable_count']} 家。"
    )
    p2 = _condense_paragraph(p2_raw, max_chars=260)
    p3 = _condense_paragraph(str(editorial.get("overall_judgment") or "").strip(), max_chars=220)
    return [p for p in (p1, p2, p3) if p]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Validate editorial.json and render self-contained enterprise risk report DOCX/PDF/XLSX"
    )
    parser.add_argument("statistics_dir", type=Path, help="Path to published statistics directory")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output directory (e.g. /mnt/user-data/outputs)")
    parser.add_argument("--editorial", type=Path, required=True, help="Path to editorial.json")
    parser.add_argument("--formats", default="docx,pdf", help="Comma-separated: docx,pdf (default) or docx")
    parser.add_argument(
        "--theme",
        choices=("random",) + AVAILABLE_THEMES,
        default="random",
        help="Cover/back-cover visual theme (default: random choice between blue_wave and blue_silk)",
    )
    parser.add_argument("--toc", choices=("auto", "on", "off"), default="on")
    parser.add_argument("--receipt-dir", type=Path, default=None, help="Directory to store content.json and receipt")
    args = parser.parse_args()

    stats_dir = args.statistics_dir
    if (stats_dir / "statistics" / "report-data.json").is_file():
        stats_dir = stats_dir / "statistics"
    report_data_path = stats_dir / "report-data.json"
    if not report_data_path.is_file():
        print(f"找不到 report-data.json：{report_data_path}", file=sys.stderr)
        return 1

    report_data = _read_json(report_data_path)
    editorial = _read_json(args.editorial)

    violations = check_editorial_compliance(editorial, report_data)
    receipt_dir = args.receipt_dir or (args.out_dir / ".risk-render-tmp")
    receipt_dir.mkdir(parents=True, exist_ok=True)

    if violations:
        payload = {"status": "violations", "count": len(violations), "violations": violations}
        _write_json(receipt_dir / "render-receipt.json", payload)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        print(f"合规门禁拦截：发现 {len(violations)} 处违规，请按字段路径修改 editorial.json 后重跑。", file=sys.stderr)
        return 2

    include_toc = args.toc != "off"
    content_doc = build_content_document(report_data, editorial, include_toc=False)
    content_path = receipt_dir / "content.json"
    _write_json(content_path, content_doc)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = _sanitize_filename(content_doc["meta"]["title"])
    docx_path = args.out_dir / f"{stem}.docx"
    summary_paras = _build_summary_paragraphs(report_data, editorial)

    requested_formats = [f.strip().lower() for f in args.formats.split(",") if f.strip()]
    if not requested_formats:
        requested_formats = ["docx", "pdf"]
    want_pdf = "pdf" in requested_formats
    target_pdf_path = args.out_dir / f"{stem}.pdf"
    if want_pdf:
        target_pdf_path.unlink(missing_ok=True)

    try:
        render_meta = render_risk_docx(
            content_doc,
            docx_path,
            theme=args.theme,
            summary_paragraphs=summary_paras,
            include_toc=include_toc,
            pdf_output_path=target_pdf_path if want_pdf else None,
        )
    except Exception as exc:
        payload = {"status": "render_error", "stderr": str(exc)}
        _write_json(receipt_dir / "render-receipt.json", payload)
        print(str(exc), file=sys.stderr)
        return 1

    produced_files: list[str] = []
    if "docx" in requested_formats:
        if docx_path.is_file():
            produced_files.append(str(docx_path))
    if want_pdf:
        pdf_path = (
            Path(render_meta["pdf_output"])
            if render_meta.get("pdf_output")
            else _convert_docx_to_pdf(docx_path, args.out_dir)
        )
        if not pdf_path or not pdf_path.is_file():
            err_msg = "PDF 导出失败：请确认运行环境已安装 LibreOffice (soffice) 且可正常执行 --convert-to pdf。"
            payload = {"status": "render_error", "stderr": err_msg}
            _write_json(receipt_dir / "render-receipt.json", payload)
            print(err_msg, file=sys.stderr)
            return 1
        produced_files.append(str(pdf_path))

    new_reg = report_data.get("new_registered")
    if new_reg and new_reg.get("needs_excel_export"):
        xlsx_path = _export_new_registered_excel(
            new_reg, args.out_dir / f"{stem}-新注册企业名录.xlsx"
        )
        if xlsx_path:
            produced_files.append(str(xlsx_path))

    receipt = {
        "status": "ready",
        "title": content_doc["meta"]["title"],
        "period": content_doc["meta"]["period"],
        "theme": render_meta["theme"],
        "toc_enabled": include_toc,
        "files": produced_files,
        "summary": {
            "scanned_count": report_data["overview"]["scanned_count"],
            "total_matched_count": report_data["overview"]["total_matched_count"],
            "watch_count": report_data["overview"]["watch_count"],
            "judicial_risk_total": report_data["overview"]["judicial_risk_total"],
            "operation_risk_total": report_data["overview"]["operation_risk_total"],
            "opinion_total": report_data["overview"]["opinion_total"],
            "focus_count": len(report_data.get("focus_enterprises") or []),
            "unresolved_count": len((report_data.get("gaps") or {}).get("unresolved_companies") or []),
        },
    }
    _write_json(receipt_dir / "render-receipt.json", receipt)
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
