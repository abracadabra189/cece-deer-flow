"""Compliance checks for weekly report editorial content and rendered HTML."""

from __future__ import annotations

import re
from typing import Any


ADVICE_RE = re.compile(
    r"建议关注|建议跟进|建议回避|强烈推荐|推荐关注|建议买入|建议持有|建议增持|建议减持|投资评级|买入评级|推荐评级"
)
LEAK_RE = re.compile(
    r"cece[-_]mcp|pevc_|enterprise_|entity_resolve_|get_company_graphy|get_enterprise_|get_person_"
    r"|search_financing_companies|amount_wan|controller_source|industry_code|industry_type"
    r"|brief\.json|editorial\.json|editorial-input\.json|summary\.json|evidence-summary\.json"
    r"|weekly_submit_collection|weekly_resolve_scope",
    re.I,
)
INDUSTRY_CODE_RE = re.compile(
    r"\b(?:industry_code|XHICC\d+|xh\d*_\d+|shsjj\d*_\d+|gb\d*_\d+|csf\d*_\d+|nsei\d*_\d+|de\d*_\d+)\b",
    re.I,
)
LAYOUT_RE = re.compile(
    r"版块[一二三四五六1-6]|第[一二三四五六]版块|每组独立表头|每组带表头|A4\s*打印|base64\s*内嵌|零外链|无\s*JS",
    re.I,
)
ZERO_YUAN_RE = re.compile(r"(?<!\d)0(?:\.0+)?\s*(?:万|亿)?元")
HANGYE_WHITELIST_RE = re.compile(r"行业解决方案|同行业")
MERGED_CHAIN_RE = re.compile(r"[与和及、/]")
PERCENT_RE = re.compile(r"\d+(?:\.\d+)?%")
UNAVAILABLE_RE = re.compile(r"未公开|未披露|未能穿透|待核|无自然人|暂无")


def _snippet(text: str, start: int, end: int, radius: int = 18) -> str:
    lo = max(0, start - radius)
    hi = min(len(text), end + radius)
    return text[lo:hi].replace("\n", " ")


def _iter_editorial_texts(notes: dict[str, Any]):
    if not isinstance(notes, dict):
        return
    if isinstance(notes.get("project_gap"), str) and notes["project_gap"].strip():
        yield "project_gap", notes["project_gap"]
    for idx, proj in enumerate(notes.get("projects") or []):
        if not isinstance(proj, dict):
            continue
        for key in ("financing", "team", "team_note", "facts", "observation", "peer_gap"):
            val = proj.get(key)
            if isinstance(val, str) and val.strip():
                yield f"projects[{idx}].{key}", val
        relations = proj.get("relations")
        if isinstance(relations, dict):
            for rkey, rval in relations.items():
                if isinstance(rval, str) and rval.strip():
                    yield f"projects[{idx}].relations.{rkey}", rval
        peer_comps = proj.get("peer_comparisons")
        if isinstance(peer_comps, dict):
            for pname, comp in peer_comps.items():
                if isinstance(comp, str) and comp.strip():
                    yield f"projects[{idx}].peer_comparisons.{pname}", comp
        for pidx, peer in enumerate(proj.get("peers") or []):
            if isinstance(peer, dict):
                comp = peer.get("comparison")
                if isinstance(comp, str) and comp.strip():
                    yield f"projects[{idx}].peers[{pidx}].comparison", comp
    for idx, sig in enumerate(notes.get("signals") or []):
        if isinstance(sig, str) and sig.strip():
            yield f"signals[{idx}]", sig
        elif isinstance(sig, dict):
            for key in ("title", "summary"):
                val = sig.get(key)
                if isinstance(val, str) and val.strip():
                    yield f"signals[{idx}].{key}", val
    for idx, ins in enumerate(notes.get("insights") or []):
        if isinstance(ins, str) and ins.strip():
            yield f"insights[{idx}]", ins
    for idx, chk in enumerate(notes.get("checks") or []):
        if isinstance(chk, str) and chk.strip():
            yield f"checks[{idx}]", chk


def check_editorial_compliance(
    notes: dict[str, Any] | None,
    events: list[dict[str, Any]],
    rendered_html: str,
) -> list[dict[str, str]]:
    """Return structured compliance violations with exact editorial.json field paths."""
    violations: list[dict[str, str]] = []

    if notes:
        for field, text in _iter_editorial_texts(notes):
            for rule, pattern, fix in (
                ("no_investment_advice", ADVICE_RE, "删除投资建议或评级措辞，改为客观事实与边界观察"),
                ("no_tool_or_field_leak", LEAK_RE, "删除底层工具、接口、文件名或内部字段名，改用业务语言"),
                ("no_industry_code", INDUSTRY_CODE_RE, "删除内部产业编码（如 XHICC/xh_/industry_code），仅使用中文产业名称"),
                ("no_section_numbers_or_layout", LAYOUT_RE, "删除版块序号或版式排版说明，仅保留业务与数据陈述"),
                ("no_zero_yuan", ZERO_YUAN_RE, "金额缺失/为 0 须写「未公开」或「未披露」，不得出现「0 元」"),
            ):
                match = pattern.search(text)
                if match:
                    violations.append(
                        {
                            "field": field,
                            "rule": rule,
                            "snippet": _snippet(text, match.start(), match.end()),
                            "fix": fix,
                        }
                    )
            cleaned = HANGYE_WHITELIST_RE.sub("", text)
            hangye = re.search(r"行业", cleaned)
            if hangye:
                violations.append(
                    {
                        "field": field,
                        "rule": "no_hangye_misuse",
                        "snippet": _snippet(cleaned, hangye.start(), hangye.end()),
                        "fix": "将「行业」改为「产业」或「赛道」（专有名词「行业解决方案」除外）",
                    }
                )

        for idx, proj in enumerate(notes.get("projects") or []):
            if not isinstance(proj, dict):
                continue
            relations = proj.get("relations")
            if not isinstance(relations, dict):
                continue
            penetration = relations.get("实控人穿透")
            if isinstance(penetration, str) and PERCENT_RE.search(penetration) and not UNAVAILABLE_RE.search(penetration):
                has_direct = "直接" in penetration
                has_control = "控制" in penetration
                if has_direct != has_control:
                    violations.append(
                        {
                            "field": f"projects[{idx}].relations.实控人穿透",
                            "rule": "controller_penetration_clarity",
                            "snippet": penetration[:60],
                            "fix": "实控人穿透须将「直接持股」与「控制比例」分开写明，缺项写「未公开」",
                        }
                    )

    for row in events:
        chain = str(row.get("industry_chain") or "")
        if MERGED_CHAIN_RE.search(chain):
            violations.append(
                {
                    "field": f"events[{row.get('input_index')}].industry_chain",
                    "rule": "no_merged_chain_name",
                    "snippet": chain,
                    "fix": "一条产业链只对应单个产业，不得使用合并写法",
                }
            )

    visible = re.sub(r"<style\b[^>]*>.*?</style>", "", rendered_html, flags=re.S | re.I)
    visible = re.sub(r"<[^>]+>", " ", visible)
    zero_match = ZERO_YUAN_RE.search(visible)
    if zero_match and not any(v["rule"] == "no_zero_yuan" for v in violations):
        violations.append(
            {
                "field": "rendered_html",
                "rule": "no_zero_yuan",
                "snippet": _snippet(visible, zero_match.start(), zero_match.end()),
                "fix": "页面正文不得出现「0 元」，未披露金额统一显示「未披露」",
            }
        )
    code_match = INDUSTRY_CODE_RE.search(visible)
    if code_match and not any(v["rule"] == "no_industry_code" for v in violations):
        violations.append(
            {
                "field": "rendered_html",
                "rule": "no_industry_code",
                "snippet": _snippet(visible, code_match.start(), code_match.end()),
                "fix": "生成的 HTML 制品中不得出现 industry_code 或内部产业编码（XHICC/xh_），请仅展示中文产业名称",
            }
        )

    return violations


def format_violations(violations: list[dict[str, str]]) -> str:
    lines = ["合规自检未通过，请按以下字段精确修改 editorial.json 后重跑渲染："]
    for idx, item in enumerate(violations, 1):
        lines.append(
            f"{idx}. [{item['rule']}] 字段 `{item['field']}` 命中「{item['snippet']}」→ {item['fix']}"
        )
    return "\n".join(lines)
