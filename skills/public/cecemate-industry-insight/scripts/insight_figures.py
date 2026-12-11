"""SVG 图表：复用内部移植副本 `vendor/industry-insight-report/scripts/charts_svg.py` 渲染。

同一份 SVG 被 MD/HTML/DOCX/PDF 全部复用，不按格式重复渲染。
图表规格缺数据时整张跳过，由内容构建阶段删除对应图号并顺延编号。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from insight_materials import Materials, composite_dimension, six_dimensions
from insight_paths import INSIGHT_THEME, SkillDependencyError, load_charts_svg
from insight_text import to_float

FALLBACK_THEME: dict[str, Any] = {
    "chart_palette": ["#5B8FF9", "#A3B8F0", "#30BF78", "#9FE3BC", "#7B6FE0", "#B4A7F0", "#4FC3E8", "#F6903D"],
    "grade_colors": ["#E64545", "#F6903D", "#7BC96F", "#19B99E", "#0FA0A0"],
    "fonts": {"cn": "'Source Han Sans SC','Noto Sans CJK SC','Microsoft YaHei',sans-serif", "num": "Arial,sans-serif"},
}
GRADE_INDEX = {"E": 0, "D": 1, "C": 2, "B": 3, "A": 4}


def load_theme() -> dict[str, Any]:
    """读取内部移植副本的主题；缺失时使用等价内置主题，保证离线可渲染。"""
    if INSIGHT_THEME.is_file():
        try:
            loaded = json.loads(INSIGHT_THEME.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:  # pragma: no cover - 主题损坏时回退
            raise SkillDependencyError(f"图表主题不可读：{exc}") from exc
        if isinstance(loaded, dict) and loaded.get("fonts") and loaded.get("chart_palette"):
            return loaded
    return dict(FALLBACK_THEME)


def _numeric_items(rows: list[dict[str, Any]], name_key: str, value_key: str) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get(name_key) or "").strip()
        value = to_float(row.get(value_key))
        if not name or value is None:
            continue
        items.append({"name": name, "value": value, "count": value})
    return items


def _donut_items(rows: list[dict[str, Any]], name_key: str, count_key: str, share_key: str) -> tuple[list[dict[str, Any]], list[float]]:
    items: list[dict[str, Any]] = []
    derived: list[float] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get(name_key) or "").strip()
        count = to_float(row.get(count_key))
        if not name or count is None or count <= 0:
            continue
        share = to_float(row.get(share_key))
        if share is not None and share <= 1.0:
            share = round(share * 100.0, 2)
            derived.append(share)
        items.append({"name": name, "count": count, "share": share if share is not None else 0.0})
    total = sum(item["count"] for item in items)
    for item in items:
        if not item["share"] and total:
            item["share"] = round(item["count"] / total * 100.0, 2)
            derived.append(item["share"])
    return items, derived


def spec_l1_structure(materials: Materials) -> dict[str, Any] | None:
    items = _numeric_items(
        [row for row in (materials.ch01.get("l1_segments") or []) if isinstance(row, dict)],
        "name",
        "local_count",
    )
    if not items:
        return None
    return {"type": "hbar", "items": items}


def spec_chain_tree(materials: Materials) -> dict[str, Any] | None:
    tree = materials.tree or {}
    l1_nodes = [node for node in (tree.get("下级节点") or []) if isinstance(node, dict)]
    if not l1_nodes:
        return None
    root_name = str(tree.get("节点名称") or materials.industry_name)
    blocks: list[dict[str, Any]] = []
    for l1 in l1_nodes[:6]:
        mids: list[dict[str, Any]] = []
        for l2 in (l1.get("下级节点") or [])[:6]:
            if not isinstance(l2, dict):
                continue
            leaves = [
                str(l3.get("节点名称") or "").strip()
                for l3 in (l2.get("下级节点") or [])[:5]
                if isinstance(l3, dict) and str(l3.get("节点名称") or "").strip()
            ]
            mids.append({"name": str(l2.get("节点名称") or ""), "leaves": leaves})
        if not mids:
            continue
        blocks.append(
            {
                "name": str(l1.get("节点名称") or ""),
                "count": l1.get("企业数量"),
                "root": root_name,
                "mids": mids,
            }
        )
    if not blocks:
        return None
    return {"type": "tree", "blocks": blocks}


def spec_quality_entities(materials: Materials) -> dict[str, Any] | None:
    items = _numeric_items(
        [row for row in (materials.ch03.get("quality_entities") or []) if isinstance(row, dict)],
        "name",
        "local",
    )
    if not items:
        return None
    return {"type": "hbar", "items": items}


def spec_capital(materials: Materials) -> tuple[dict[str, Any] | None, list[float]]:
    items, derived = _donut_items(
        [row for row in (materials.ch03.get("capital_distribution") or []) if isinstance(row, dict)],
        "名称",
        "数量",
        "占比",
    )
    if not items:
        return None, derived
    return {"type": "donut", "items": items, "center_label": "注册资本", "center_value": "", "unit_word": "家"}, derived


def spec_age(materials: Materials) -> tuple[dict[str, Any] | None, list[float]]:
    items, derived = _donut_items(
        [row for row in (materials.ch03.get("age_distribution") or []) if isinstance(row, dict)],
        "名称",
        "数量",
        "占比",
    )
    if not items:
        return None, derived
    return {"type": "donut", "items": items, "center_label": "经营年限", "center_value": "", "unit_word": "家"}, derived


def _yearly_totals(rows: list[dict[str, Any]]) -> list[tuple[str, float]]:
    """按年汇总规模明细，得到历年企业数（存续或新注册口径）。"""
    out: list[tuple[str, float]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        year = str(row.get("年份") or "").strip()
        total = sum(
            to_float(item.get("企业数量")) or 0.0
            for item in (row.get("规模明细") or [])
            if isinstance(item, dict)
        )
        if year.isdigit() and total > 0:
            out.append((year, total))
    return out


def spec_stock_trend(materials: Materials) -> dict[str, Any] | None:
    """历年存续企业数量（登记口径存量，按年汇总）。"""
    rows = _yearly_totals(
        [row for row in (materials.ch01.get("scale_stock_trend") or []) if isinstance(row, dict)]
    )
    if len(rows) < 2:
        return None
    return {
        "type": "bar_grouped",
        "categories": [year for year, _ in rows],
        "series": [{"name": "存续企业数", "values": [value for _, value in rows]}],
        "unit": "(家)",
    }


def spec_new_registrations(materials: Materials) -> dict[str, Any] | None:
    """历年新注册企业数量（按年汇总）。"""
    rows = _yearly_totals(
        [row for row in (materials.ch01.get("scale_increment_trend") or []) if isinstance(row, dict)]
    )
    if len(rows) < 2:
        return None
    return {
        "type": "bar_grouped",
        "categories": [year for year, _ in rows],
        "series": [{"name": "新注册企业数", "values": [value for _, value in rows]}],
        "unit": "(家)",
    }


def spec_innovation(materials: Materials) -> dict[str, Any] | None:
    """创新产出累计量：优先用旧口径三件套，缺失时回退到专利类型分布。"""
    innovation = materials.ch03.get("innovation_local") or {}
    categories: list[str] = []
    values: list[float] = []
    for label, key in (("专利", "专利总量"), ("软件著作权", "软件著作权总量"), ("商标", "商标总量")):
        value = to_float(innovation.get(key))
        if value is None:
            continue
        categories.append(label)
        values.append(value)
    if not categories:
        full = materials.optional.get("patent_full") or {}
        for row in full.get("专利类型分布") or []:
            if not isinstance(row, dict):
                continue
            label = str(row.get("类型") or row.get("名称") or "").strip()
            value = to_float(row.get("数量"))
            if not label or value is None:
                continue
            categories.append(label)
            values.append(value)
    if not categories:
        return None
    return {
        "type": "bar_grouped",
        "categories": categories,
        "series": [{"name": "累计量", "values": values}],
        "unit": "(件)",
    }


def _financial_rows(materials: Materials) -> list[dict[str, Any]]:
    return [
        row
        for row in (materials.ch03.get("listed_financial_trend") or [])
        if isinstance(row, dict)
    ][-8:]


def _financial_spec(materials: Materials, keys: tuple[tuple[str, str], ...], unit: str) -> dict[str, Any] | None:
    rows = _financial_rows(materials)
    categories = [str(row.get("报告期") or row.get("年份") or "") for row in rows]
    series: list[dict[str, Any]] = []
    for label, key in keys:
        values = [to_float(row.get(key)) for row in rows]
        if any(value is None for value in values) or not values:
            continue
        series.append({"name": label, "values": [value for value in values if value is not None]})
    if not series or not categories:
        return None
    return {"type": "bar_grouped", "categories": categories, "series": series, "unit": unit}


def spec_financial(materials: Materials) -> dict[str, dict[str, Any]]:
    specs: dict[str, dict[str, Any]] = {}
    revenue = _financial_spec(materials, (("营业总收入", "营业总收入"),), "(平台口径)")
    if revenue:
        specs["fin_revenue"] = revenue
    profit = _financial_spec(
        materials, (("毛利率", "平均销售毛利率"), ("净利率", "平均销售净利率")), "(%)"
    )
    if profit:
        specs["fin_profit"] = profit
    turnover = _financial_spec(materials, (("总资产周转率", "总资产周转率"),), "(次)")
    if turnover:
        specs["fin_turnover"] = turnover
    debt = _financial_spec(materials, (("资产负债率", "平均资产负债率"),), "(%)")
    if debt:
        specs["fin_debt"] = debt
    return specs


def spec_financing_types(materials: Materials) -> tuple[dict[str, Any] | None, list[float]]:
    overview = materials.ch03.get("financing_overview") or {}
    items, derived = _donut_items(
        [row for row in (overview.get("融资类型分布") or []) if isinstance(row, dict)],
        "融资类型",
        "事件数",
        "占比",
    )
    if not items:
        return None, derived
    total = to_float(overview.get("事件数"))
    center = f"{int(total)} 笔" if total is not None else ""
    return (
        {"type": "donut", "items": items, "center_label": "融资事件", "center_value": center, "unit_word": "笔"},
        derived,
    )


def spec_financing_amounts(materials: Materials) -> tuple[dict[str, Any] | None, list[float]]:
    overview = materials.ch03.get("financing_overview") or {}
    items, derived = _donut_items(
        [row for row in (overview.get("金额区间分布") or []) if isinstance(row, dict)],
        "区间标签",
        "事件数",
        "占比",
    )
    if not items:
        return None, derived
    return (
        {"type": "donut", "items": items, "center_label": "金额区间", "center_value": "", "unit_word": "笔"},
        derived,
    )


def spec_vc_trend(materials: Materials) -> tuple[dict[str, Any] | None, list[float]]:
    """近 5 年创投融资趋势；年度键兼容「年份」与「年度」，金额按返回单位折亿元。"""
    trend = materials.ch03.get("financing_trend") or {}
    rows = [row for row in (trend.get("历年趋势") or []) if isinstance(row, dict)][-5:]
    categories: list[str] = []
    amounts: list[float] = []
    counts: list[float] = []
    derived: list[float] = []
    for row in rows:
        year = str(row.get("年份") or row.get("年度") or "").strip()
        amount = to_float(row.get("金额"))
        count = to_float(row.get("事件数"))
        if not year or amount is None or count is None:
            continue
        unit = str(row.get("单位") or "万元").strip()
        amount_wan = amount * 10000.0 if unit.startswith("亿") else amount
        amount_yi = round(amount_wan / 10000.0, 2)
        derived.append(amount_yi)
        categories.append(year)
        amounts.append(amount_yi)
        counts.append(count)
    if len(categories) < 2:
        return None, derived
    return (
        {
            "type": "dual_bar_line",
            "categories": categories,
            "bars": {"name": "融资金额", "values": amounts},
            "line": {"name": "融资事件数", "values": counts},
            "unit_left": "(亿元)",
            "unit_right": "(次)",
        },
        derived,
    )


def spec_score_card(materials: Materials) -> dict[str, Any] | None:
    composite = composite_dimension(materials)
    coords = materials.coords
    score = to_float(composite.get("评分", coords.get("score")))
    if score is None:
        return None
    grade = str(composite.get("等级") or coords.get("grade") or "").strip()
    rank = composite.get("全国排名", coords.get("national_rank"))
    denom = composite.get("全国同业数", coords.get("national_denom"))
    contrast_type = str(materials.ch04.get("contrast_type") or "同层级")
    return {
        "type": "score_bar",
        "title": "产业综合评分",
        "total": score,
        "year": composite.get("年份") or coords.get("eval_year") or "",
        "grade": grade or "—",
        "grade_index": GRADE_INDEX.get(grade.upper(), 2),
        "rank_national": [rank if rank is not None else "-", denom if denom is not None else "-"],
        "rank_region": ["-", "-"],
        "rank_national_label": f"全国{contrast_type}排名",
        "rank_region_label": "区域排名",
    }


def spec_six_dims(materials: Materials) -> dict[str, Any] | None:
    dims: list[dict[str, Any]] = []
    for row in six_dimensions(materials):
        score = to_float(row.get("评分"))
        name = str(row.get("维度") or "").strip()
        if score is None or not name:
            continue
        dims.append({"name": name, "score": score, "grade": str(row.get("等级") or "")})
    if len(dims) < 3:
        return None
    return {"type": "radar", "dims": dims}


def build_figures(materials: Materials, *, figures_dir: Path) -> dict[str, Any]:
    """渲染全部图表到 figures_dir，返回 {key: 相对路径} 与派生值清单。"""
    charts = load_charts_svg()
    theme = load_theme()
    figures_dir.mkdir(parents=True, exist_ok=True)

    specs: dict[str, dict[str, Any]] = {}
    derived: list[float] = []

    simple = {
        "l1_structure": spec_l1_structure(materials),
        "chain_tree": spec_chain_tree(materials),
        "quality_entities": spec_quality_entities(materials),
        "stock_trend": spec_stock_trend(materials),
        "new_reg_trend": spec_new_registrations(materials),
        "innovation": spec_innovation(materials),
        "six_dims": spec_six_dims(materials),
        "score_card": spec_score_card(materials),
    }
    for key, spec in simple.items():
        if spec:
            specs[key] = spec

    for key, builder in (
        ("capital_dist", spec_capital),
        ("age_dist", spec_age),
        ("fin_types", spec_financing_types),
        ("fin_amounts", spec_financing_amounts),
        ("vc_trend", spec_vc_trend),
    ):
        spec, extra = builder(materials)
        derived.extend(extra)
        if spec:
            specs[key] = spec

    specs.update(spec_financial(materials))

    rendered: dict[str, dict[str, Any]] = {}
    for key, spec in specs.items():
        svg, height_mm = charts.render(spec, theme)
        path = figures_dir / f"{key}.svg"
        path.write_text(svg, encoding="utf-8")
        rendered[key] = {
            "src": f"figures/{path.name}",
            "height_mm": round(float(height_mm), 1),
            "type": spec.get("type"),
        }
    return {"figures": rendered, "derived": sorted({round(value, 4) for value in derived})}
