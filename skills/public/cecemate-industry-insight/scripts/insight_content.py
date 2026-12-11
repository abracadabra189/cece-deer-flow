"""规范化内容构建：监测分章材料 + 确定性编辑稿 → CeCeMate content.json 与 SVG 图形。

纪律：
- 只使用 DOCX/PDF/HTML 渲染器都支持的块（heading / paragraph / list / table /
  figure / callout / data_note），不依赖只在 Web 生效的组件块；
- 缺失模块整节删除并顺延图表编号，绝不输出占位说明；
- 表格、图形编号由本模块按文档顺序统一编排（渲染器只负责版式）。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Iterable, Sequence

from insight_analysis import Analysis, build_analysis
from insight_collect import write_json
from insight_enhanced import (
    emit_appendix,
    emit_concept_and_scope,
    emit_conclusions,
    emit_enterprise_companies,
    emit_enterprise_structure,
    emit_executive_summary,
    emit_financing_analysis,
    emit_innovation_analysis,
    emit_policy_analysis,
    emit_scale_and_structure,
    emit_score_analysis,
)
from insight_figures import build_figures
from insight_materials import (
    Materials,
    benchmark_peers,
    data_limitations,
    metric_definitions,
    opinions,
    policies,
)
from insight_text import (
    DASH,
    clean_inline,
    fmt_amount_wan,
    fmt_investors,
    fmt_num,
    fmt_pct,
    fmt_score_grade,
    fmt_tags,
    scrub_internal_names,
    to_float,
)

CONTENT_SCHEMA = "cecemate-content/v1"
CONTENT_FILE = "content.json"
CONTENT_PLAN_FILE = "content_plan.json"
TABLE_WIDTH_CM = 17.18
SOURCE_PLATFORM = "数据来源：中经社行业洞察系统"
# 增强分析块的私有标记：只豁免监测禁用词扫描，数字回溯与来源校验照常生效。
ENHANCED_FLAG = "_enhanced_analysis"
GRADE_DEFINITION_ROWS: tuple[tuple[str, str, str], ...] = (
    ("A 优秀", "85—100 分", "区域的该产业在全国范围内具有领先优势"),
    ("B 良好", "70—84 分", "区域的该产业在全国范围内表现良好"),
    ("C 一般", "60—69 分", "区域的该产业竞争力处于中等水平"),
    ("D 较弱", "50—59 分", "区域的该产业竞争力处于偏下水平"),
    ("E 薄弱", "0—49 分", "区域的该产业竞争力存在显著不足"),
)
PLATFORM_MODEL_TEXT = (
    "行业洞察平台产业链评价模型从产业规模、优质企业、创新能力、融资能力、产业效益、成长能力"
    "六大维度切入，整合超 60 项细分指标，对区域产业链发展水平进行量化分析，"
    "输出 0—100 分的产业评分与各维度分项评分，并据此划定 A、B、C、D、E 五个等级。"
)


def _columns(specs: Sequence[tuple[str, str, float]]) -> list[dict[str, Any]]:
    total = sum(weight for _, _, weight in specs) or 1.0
    return [
        {"label": label, "align": align, "width_cm": round(TABLE_WIDTH_CM * weight / total, 2)}
        for label, align, weight in specs
    ]


class ContentBuilder:
    """按文档顺序编排块，并维护表号/图号。"""

    def __init__(self, materials: Materials, editorial: dict[str, Any], figures: dict[str, Any]):
        self.materials = materials
        self.editorial = editorial
        self.figures = figures
        self.blocks: list[dict[str, Any]] = []
        self.chapters: list[str] = []
        self.dropped: list[dict[str, str]] = []
        self.table_count = 0
        self.figure_count = 0

    # ------------------------------------------------------------ 基础块
    @staticmethod
    def _text(value: Any) -> str:
        """正文统一清洗：去行内标记，并把内部标识替换为中性中文说法。"""
        return scrub_internal_names(clean_inline(value))

    def heading(
        self,
        level: int,
        text: str,
        *,
        region: str | None = None,
        numbered: bool | None = None,
    ) -> None:
        text = self._text(text)
        if not text:
            return
        block: dict[str, Any] = {"type": "heading", "level": level, "text": text}
        if region:
            block["region"] = region
        if numbered is False:
            block["numbered"] = False
        if level == 1:
            self.chapters.append(text)
        self.blocks.append(block)

    def paragraph(self, text: Any, *, enhanced: bool = False) -> None:
        value = self._text(text)
        if value:
            block: dict[str, Any] = {"type": "paragraph", "text": value}
            if enhanced:
                block[ENHANCED_FLAG] = True
            self.blocks.append(block)

    def callout(self, text: Any, *, tone: str = "info", enhanced: bool = False) -> None:
        value = self._text(text)
        if value:
            block: dict[str, Any] = {"type": "callout", "tone": tone, "text": value}
            if enhanced:
                block[ENHANCED_FLAG] = True
            self.blocks.append(block)

    def bullets(self, items: Iterable[Any], *, enhanced: bool = False) -> None:
        cleaned = [self._text(item) for item in items]
        cleaned = [item for item in cleaned if item]
        if cleaned:
            block: dict[str, Any] = {"type": "list", "ordered": False, "items": cleaned}
            if enhanced:
                block[ENHANCED_FLAG] = True
            self.blocks.append(block)

    def table(
        self,
        title: str,
        source: str,
        columns: Sequence[tuple[str, str, float]],
        rows: Sequence[Sequence[Any]],
        *,
        exempt: bool = False,
        enhanced: bool = False,
    ) -> None:
        if not rows:
            return
        self.table_count += 1
        block: dict[str, Any] = {
            "type": "table",
            "caption": f"表 {self.table_count}　{self._text(title)}",
            "source": self._text(source),
            "columns": _columns(columns),
            "rows": [[scrub_internal_names(str(cell)) for cell in row] for row in rows],
        }
        if exempt:
            # 平台等级定义表为说明性内容，按监测技能的既有规则不参与禁用词与数字回溯扫描。
            block["_compliance_exempt"] = True
        if enhanced:
            # 增强分析块只豁免禁用词扫描，数字仍须回溯到材料或派生值。
            block[ENHANCED_FLAG] = True
        self.blocks.append(block)

    def figure(self, key: str, title: str, source: str) -> None:
        entry = self.figures.get(key)
        if not entry:
            self.dropped.append({"kind": "figure", "key": key, "reason": "图表数据缺失"})
            return
        self.figure_count += 1
        self.blocks.append(
            {
                "type": "figure",
                "src": entry["src"],
                "caption": f"图 {self.figure_count}　{self._text(title)}",
                "source": self._text(source),
            }
        )

    def data_note(self, **fields: Any) -> None:
        block: dict[str, Any] = {"type": "data_note"}
        for key, value in fields.items():
            if not value:
                continue
            if isinstance(value, str):
                block[key] = scrub_internal_names(value)
            elif isinstance(value, (list, tuple)):
                block[key] = [scrub_internal_names(str(item)) for item in value]
            else:
                block[key] = value
        self.blocks.append(block)

    def drop(self, section: str, reason: str) -> None:
        self.dropped.append({"kind": "section", "key": section, "reason": reason})


def _source(materials: Materials, extra: str = "") -> str:
    base = f"{SOURCE_PLATFORM}，统计截至 {materials.as_of}" if materials.as_of else SOURCE_PLATFORM
    return f"{base}（{extra}）" if extra else base


# ------------------------------------------------------------------ 各章构建
def _chapter_overview(builder: ContentBuilder, analysis: Analysis) -> None:
    materials = builder.materials
    coords = materials.coords
    builder.heading(1, "区域产业概况", region="body")
    builder.paragraph(builder.editorial.get("ch1_lead"))

    rows: list[list[str]] = []
    if to_float(coords.get("local_total")) is not None:
        rows.append(
            [
                "本地产业企业数",
                f"{fmt_num(coords.get('local_total'))} 家",
                f"占全国 {fmt_pct(coords.get('national_share_pct'))}",
            ]
        )
    if to_float(coords.get("score")) is not None:
        grade = str(coords.get("grade") or "").strip()
        rows.append(
            [
                "综合评分与等级",
                f"{fmt_num(coords.get('score'), digits=2)} 分" + (f"（{grade} 级）" if grade else ""),
                f"评价年份 {coords.get('eval_year') or DASH}",
            ]
        )
    if to_float(coords.get("national_rank")) is not None:
        rows.append(
            [
                "全国同层级位次",
                f"第 {fmt_num(coords.get('national_rank'))} 位",
                f"参评地区 {fmt_num(coords.get('national_denom'))} 个",
            ]
        )
    builder.table(
        f"{materials.region_name}{materials.industry_name}产业基本坐标",
        _source(materials),
        (("指标", "left", 5.0), ("数值", "right", 6.0), ("说明", "left", 6.18)),
        rows,
    )

    builder.heading(2, "定义及分类")
    builder.paragraph(materials.ch01.get("definition_brief"))
    builder.paragraph(builder.editorial.get("ch1_definition_comment"))
    builder.figure(
        "l1_structure",
        f"{materials.region_name}{materials.industry_name}产业链一级结构企业分布",
        _source(materials, "行业洞察新华产业链口径"),
    )
    emit_concept_and_scope(builder, materials, analysis)

    builder.heading(2, "产业规模与结构")
    builder.paragraph(builder.editorial.get("ch1_structure_narrative"))
    builder.figure(
        "chain_tree",
        f"{materials.region_name}{materials.industry_name}产业链层级结构",
        _source(materials, "各一级结构企业数因多标签可大于根节点总数，不配平"),
    )
    emit_scale_and_structure(builder, materials, analysis)

    region_rows = [
        row
        for row in (materials.ch01.get("region_distribution") or [])
        if isinstance(row, dict)
    ]
    if materials.available("ch1_region_dist") and region_rows:
        builder.heading(2, "区域产业分布")
        builder.paragraph(builder.editorial.get("ch1_region_lead"))
        builder.table(
            f"{materials.region_name}{materials.industry_name}区域产业分布",
            _source(materials, "按企业数降序展示前 10 位，占比＝区县企业数 ÷ 本地合计"),
            (("区域", "left", 6.0), ("企业数", "right", 3.5), ("占比", "right", 3.5), ("产业评分(评级)", "right", 4.18)),
            [
                [
                    str(row.get("name") or DASH),
                    fmt_num(row.get("count")),
                    fmt_pct(row.get("ratio_pct")),
                    DASH if row.get("is_other") else fmt_score_grade(row.get("score"), row.get("grade")),
                ]
                for row in region_rows[:11]
            ],
        )
    else:
        builder.drop("ch1_region_dist", "平台未返回下级区域分布")

    park_rows = [row for row in (materials.ch01.get("park_distribution") or []) if isinstance(row, dict)]
    if materials.available("ch1_park_dist") and park_rows:
        hide_ratio = bool(materials.ch01.get("hide_park_ratio"))
        builder.heading(2, "园区分布")
        builder.paragraph(builder.editorial.get("ch1_park_lead"))
        columns: list[tuple[str, str, float]] = [
            ("园区名称", "left", 6.0),
            ("园区级别", "left", 3.0),
            ("本产业企业数", "right", 4.0),
            ("园区企业总数", "right", 4.18),
        ]
        if not hide_ratio:
            columns = [
                ("园区名称", "left", 5.5),
                ("园区级别", "left", 2.8),
                ("本产业企业数", "right", 3.5),
                ("园区企业总数", "right", 3.5),
                ("占比", "right", 1.88),
            ]
        builder.table(
            f"{materials.region_name}{materials.industry_name}重点园区承载分布",
            _source(
                materials,
                "各园区企业总数未公开，不展示占比列" if hide_ratio else "占比＝本产业企业数 ÷ 园区企业总数",
            ),
            columns,
            [
                [
                    str(row.get("name") or DASH),
                    str(row.get("level") or DASH),
                    fmt_num(row.get("count")),
                    fmt_num(row.get("park_total")),
                ]
                + ([] if hide_ratio else [fmt_pct(row.get("ratio_pct"))])
                for row in park_rows[:10]
            ],
        )
    else:
        builder.drop("ch1_park_dist", "平台未返回园区分布数据")


def _chapter_policy(builder: ContentBuilder, analysis: Analysis) -> None:
    materials = builder.materials
    national, local = policies(materials)
    if not materials.available("ch4_policy") or not (national or local):
        builder.drop("ch4_policy", "近两年未检索到符合条件的产业政策")
        return
    policy_rows = (analysis.data.get("policy") or {}).get("rows") or []
    if not policy_rows:
        builder.drop("ch4_policy", "未采集到产业政策明细")
        return
    builder.heading(1, "产业政策")
    # 政策清单统一由 sheet2 对齐表呈现（序号、名称、发文单位、发布时间、层级、关键句），
    # 不再重复输出国家、地方两张清单表与编辑稿叙述。
    emit_policy_analysis(builder, materials, analysis)


def _has_enterprise_structure(analysis: Analysis) -> bool:
    """企业结构小节是否有内容：注册资本、年限、区域集中度或区县优势环节。"""
    capital = analysis.data.get("capital") or {}
    age = analysis.data.get("age") or {}
    region = analysis.data.get("region") or {}
    node_region = analysis.data.get("node_region") or {}
    return bool(
        capital.get("bands")
        or age.get("bands")
        or region.get("concentration")
        or node_region.get("districts")
    )


def _has_companies(analysis: Analysis) -> bool:
    """优质企业小节是否有龙头企业画像。"""
    companies = analysis.data.get("companies") or {}
    return bool(companies.get("companies"))


def _has_innovation(analysis: Analysis) -> bool:
    """产业创新小节是否有专利或研报内容。"""
    patent = analysis.data.get("patent") or {}
    research = analysis.data.get("research") or {}
    return bool(
        patent.get("types")
        or patent.get("indicators")
        or patent.get("keywords")
        or research.get("reports")
    )


def _chapter_activity(builder: ContentBuilder, analysis: Analysis) -> None:
    materials = builder.materials
    builder.heading(1, "产业活跃度监测")

    core_rows = [row for row in (materials.ch03.get("core_segments") or []) if isinstance(row, dict)]
    if materials.available("ch2_segments") and core_rows:
        builder.heading(2, "产业环节活跃度")
        builder.paragraph(builder.editorial.get("ch3_segment_lead"))
        builder.table(
            f"{materials.region_name}{materials.industry_name}核心环节与主要细分节点企业分布",
            _source(materials, "聚焦上游与中游核心环节，同一核心环节内按本地企业数降序"),
            (
                ("核心环节", "left", 3.4),
                ("主要细分节点", "left", 3.4),
                ("本地企业数", "right", 2.4),
                ("本省企业数", "right", 2.4),
                ("占本省比例", "right", 2.4),
                ("全国企业数", "right", 2.4),
                ("占全国比例", "right", 2.78),
            ),
            [
                [
                    str(row.get("core_name") or DASH),
                    str(row.get("sub_name") or DASH),
                    fmt_num(row.get("local_count")),
                    fmt_num(row.get("prov_count")),
                    fmt_pct(row.get("prov_share_pct")),
                    fmt_num(row.get("national_count")),
                    fmt_pct(row.get("national_share_pct")),
                ]
                for row in core_rows[:20]
            ],
        )
    else:
        builder.drop("ch2_segments", "所选节点为平台末级或未返回核心环节")

    quality_rows = [row for row in (materials.ch03.get("quality_entities") or []) if isinstance(row, dict)]
    companies = [row for row in (materials.ch03.get("companies") or []) if isinstance(row, dict)]
    capital = [row for row in (materials.ch03.get("capital_distribution") or []) if isinstance(row, dict)]
    age = [row for row in (materials.ch03.get("age_distribution") or []) if isinstance(row, dict)]
    innovation = materials.ch03.get("innovation_local") or {}
    structure_ready = bool(capital or age) or _has_enterprise_structure(analysis)
    quality_ready = bool(quality_rows or companies) or _has_companies(analysis)
    innovation_ready = bool(
        innovation or builder.editorial.get("ch3_innovation_narrative")
    ) or _has_innovation(analysis)

    if structure_ready or quality_ready or innovation_ready:
        builder.heading(2, "主体活跃度")
    else:
        builder.drop("ch3_subject", "未采集到主体结构、优质主体与创新数据")

    if structure_ready:
        builder.heading(3, "企业结构")
        if capital or age:
            builder.paragraph(builder.editorial.get("ch3_structure_lead"))
            builder.figure(
                "capital_dist",
                f"{materials.region_name}{materials.industry_name}企业注册资本分布",
                _source(materials),
            )
            builder.figure(
                "age_dist",
                f"{materials.region_name}{materials.industry_name}企业经营年限分布",
                _source(materials),
            )
        emit_enterprise_structure(builder, materials, analysis)

    if quality_ready:
        builder.heading(3, "优质企业")
        builder.paragraph(builder.editorial.get("ch3_subject_overview"))
        builder.figure(
            "quality_entities",
            f"{materials.region_name}{materials.industry_name}十一类优质主体本地企业分布",
            _source(materials, "科技资质均为有效口径，各类互不排斥、不设合计行"),
        )
        builder.table(
            f"{materials.region_name}{materials.industry_name}十一类优质主体分布",
            _source(materials, "按本地企业数降序，各类互不排斥、不设合计行"),
            (
                ("主体类型", "left", 4.18),
                ("本地企业数", "right", 2.6),
                ("本省企业数", "right", 2.6),
                ("占本省比例", "right", 2.6),
                ("全国企业数", "right", 2.6),
                ("占全国比例", "right", 2.6),
            ),
            [
                [
                    str(row.get("name") or DASH),
                    fmt_num(row.get("local")),
                    fmt_num(row.get("prov")),
                    fmt_pct(row.get("prov_share_pct")),
                    fmt_num(row.get("national")),
                    fmt_pct(row.get("share_pct")),
                ]
                for row in quality_rows
            ],
        )
        if companies:
            builder.paragraph(builder.editorial.get("ch3_company_lead"))
            builder.table(
                f"{materials.region_name}{materials.industry_name}重点企业清单",
                _source(materials, "按产业相关度降序取前 20 家，优质标签超过 3 项时展示前 3 项"),
                (
                    ("序号", "right", 1.2),
                    ("企业名称", "left", 5.5),
                    ("所在区", "left", 2.6),
                    ("注册资本", "right", 2.8),
                    ("成立年份", "right", 2.0),
                    ("优质标签", "left", 3.08),
                ),
                [
                    [
                        str(index),
                        str(row.get("name") or DASH),
                        str(row.get("district") or DASH),
                        str(row.get("registered_capital") or DASH),
                        str(row.get("established_year") or DASH),
                        fmt_tags(row.get("qualifications")),
                    ]
                    for index, row in enumerate(companies[:20], 1)
                ],
            )
        emit_enterprise_companies(builder, materials, analysis)

    if innovation_ready:
        builder.heading(3, "产业创新")
        if innovation or builder.editorial.get("ch3_innovation_narrative"):
            builder.paragraph(builder.editorial.get("ch3_innovation_narrative"))
            builder.figure(
                "innovation",
                f"{materials.region_name}{materials.industry_name}创新产出累计量",
                _source(materials),
            )
        emit_innovation_analysis(builder, materials, analysis)

    financial_rows = [
        row for row in (materials.ch03.get("listed_financial_trend") or []) if isinstance(row, dict)
    ]
    if materials.available("ch2_financial") and financial_rows:
        builder.heading(2, "产业财务分析")
        builder.paragraph(builder.editorial.get("ch3_financial_lead"))
        for key, title in (
            ("fin_revenue", "上市企业营业总收入走势"),
            ("fin_profit", "上市企业盈利能力走势"),
            ("fin_turnover", "上市企业营运能力走势"),
            ("fin_debt", "上市企业偿债能力走势"),
        ):
            builder.figure(key, f"{materials.region_name}{materials.industry_name}{title}", _source(materials, "上市企业口径"))
    else:
        builder.drop("ch2_financial", "平台未返回上市企业财务趋势")

    overview = materials.ch03.get("financing_overview") or {}
    trend = materials.ch03.get("financing_trend") or {}
    events = [row for row in (materials.ch03.get("financing_events") or []) if isinstance(row, dict)]
    investors = [row for row in (materials.ch03.get("active_investors") or []) if isinstance(row, dict)]
    has_financing = bool(
        overview.get("事件数") or (trend.get("历年趋势") or []) or events or investors
    )
    if materials.available("ch2_financing") and has_financing:
        builder.heading(2, "资金活跃度")
        builder.paragraph(builder.editorial.get("ch3_financing_lead"))
        year = str(overview.get("年份") or (materials.as_of[:4] if materials.as_of else "")).strip()
        trend_years = len(
            [row for row in (trend.get("历年趋势") or []) if isinstance(row, dict)][-5:]
        )
        trend_label = f"近 {trend_years} 年" if trend_years else "趋势"
        builder.paragraph("资金活跃度统计口径说明如下。")
        builder.bullets(
            [
                f"统计期间：{year}-01-01 至 {materials.as_of}（数据截至日）。" if year else f"统计期间：截至 {materials.as_of}（数据截至日）。",
                "事件口径：仅统计已公开披露的融资事件；未披露金额的事件计入事件数、不计入金额。",
                "金额口径：按接口返回单位折算为亿元，保留 1—2 位小数。",
                f"类型口径：融资类型含创投、股票、债券、应收账款、租赁、信托、银行借款、其他；{trend_label}趋势图仅统计创投类事件。",
                f"主体口径：融资企业按注册地归属本地；活跃投资机构按「{year} 年累计投资全国企业次数」统计，不限本地。",
                "交叉提示：同一事件可对应多个投资方，事件数与金额不按投资方拆分累加。",
            ]
        )
        builder.figure(
            "fin_types",
            f"{materials.region_name}{materials.industry_name}融资类型分布",
            _source(materials, "已公开披露全口径"),
        )
        builder.figure(
            "fin_amounts",
            f"{materials.region_name}{materials.industry_name}融资金额区间分布",
            _source(materials, "已公开披露全口径"),
        )
        builder.figure(
            "vc_trend",
            f"{materials.region_name}{materials.industry_name}{trend_label}创投融资趋势",
            _source(materials, "仅统计创投类事件；金额按折人民币汇总，单位亿元"),
        )
        if events:
            builder.table(
                f"{materials.region_name}{materials.industry_name}融资事件明细（近 10 条）",
                _source(materials, "按融资日期降序取近 10 条，同日按融资金额降序；金额单位为万元"),
                (
                    ("序号", "right", 1.1),
                    ("融资企业", "left", 4.2),
                    ("融资轮次", "left", 2.2),
                    ("融资日期", "left", 2.2),
                    ("融资金额（万元）", "right", 2.6),
                    ("投资方", "left", 3.0),
                    ("投资持股比例", "right", 1.88),
                ),
                [
                    [
                        str(index),
                        str(row.get("company") or DASH),
                        str(row.get("round") or DASH),
                        str(row.get("date") or DASH),
                        fmt_amount_wan(row.get("amount_wan")),
                        fmt_investors(row.get("investors")),
                        fmt_pct(row.get("equity_ratio"), digits=2)
                        if to_float(row.get("equity_ratio")) is not None
                        else DASH,
                    ]
                    for index, row in enumerate(events[:10], 1)
                ],
            )
        if investors:
            builder.table(
                f"活跃投资机构（{year} 年累计投资全国企业次数）" if year else "活跃投资机构",
                _source(materials, f"按 {year} 年累计投资全国企业次数降序取前 10 位" if year else "按投资事件数降序取前 10 位"),
                (
                    ("序号", "right", 1.2),
                    ("投资机构", "left", 6.0),
                    ("机构类型", "left", 3.0),
                    ("最新投资时间", "left", 3.5),
                    ("投资事件数", "right", 3.48),
                ),
                [
                    [
                        str(index),
                        str(row.get("name") or DASH),
                        str(row.get("type") or "其他"),
                        str(row.get("latest_date") or DASH),
                        f"{fmt_num(row.get('event_count'))} 次"
                        if to_float(row.get("event_count")) is not None
                        else DASH,
                    ]
                    for index, row in enumerate(investors[:10], 1)
                ],
            )
    else:
        builder.drop("ch2_financing", "平台未返回有效融资数据")
    emit_financing_analysis(builder, materials, analysis)


def _chapter_benchmark(builder: ContentBuilder, analysis: Analysis) -> None:
    materials = builder.materials
    ranking = [row for row in (materials.ch04.get("ranking_rows") or []) if isinstance(row, dict)]
    if not materials.available("ch3_benchmark") or not ranking:
        builder.drop("ch3_benchmark", "平台未返回同层级区域对比榜")
        return
    builder.heading(1, "区域对标分析")
    builder.heading(2, "产业评分及分维度对标分析")
    builder.paragraph(PLATFORM_MODEL_TEXT)
    builder.table(
        "产业链综合评价等级说明",
        _source(materials, "平台评价模型说明性内容，不参与合规词扫描"),
        (("等级", "left", 3.0), ("分数区间", "left", 4.0), ("含义", "left", 10.18)),
        [list(row) for row in GRADE_DEFINITION_ROWS],
        exempt=True,
    )
    builder.paragraph(builder.editorial.get("ch4_score_lead"))
    builder.figure(
        "score_card",
        f"{materials.region_name}{materials.industry_name}产业综合评分",
        _source(materials),
    )
    builder.table(
        f"全国同层级{materials.industry_name}产业评分及分维度对标（前 {min(15, len(ranking))} 位）",
        _source(materials, f"同层级共 {materials.ch04.get('total_matched') or DASH} 个地区参评"),
        (
            ("位次", "right", 1.2),
            ("地区", "left", 3.6),
            ("产业评分", "right", 1.8),
            ("产业评级", "left", 1.6),
            ("产业规模", "right", 1.5),
            ("优质企业", "right", 1.5),
            ("创新能力", "right", 1.5),
            ("融资能力", "right", 1.5),
            ("产业效益", "right", 1.5),
            ("成长能力", "right", 1.48),
        ),
        [
            [
                fmt_num(row.get("全国排名")),
                str(row.get("full_name") or row.get("区域名称") or DASH),
                fmt_num(row.get("产业综合得分"), digits=2),
                str(row.get("产业等级") or DASH),
                fmt_num(row.get("产业规模得分"), digits=2),
                fmt_num(row.get("优质企业得分"), digits=2),
                fmt_num(row.get("创新能力得分"), digits=2),
                fmt_num(row.get("融资能力得分"), digits=2),
                fmt_num(row.get("产业效益得分"), digits=2),
                fmt_num(row.get("成长能力得分"), digits=2),
            ]
            for row in ranking[:15]
        ],
    )
    builder.paragraph(builder.editorial.get("ch4_score_post_six_dims"))
    builder.figure(
        "six_dims",
        f"{materials.region_name}{materials.industry_name}六维评分",
        _source(materials),
    )
    emit_score_analysis(builder, materials, analysis)

    # 重点指标对标与重点环节对标必须与六维评分对标使用同一组对标地区。
    peers = [peer for peer in ((analysis.data.get("peers") or {}).get("peers") or [])]
    same_scale = bool((analysis.data.get("peers") or {}).get("same_scale"))
    if peers:
        builder.heading(2, "重点指标对标")
        builder.paragraph(builder.editorial.get("ch4_metric_lead"))
        definitions = metric_definitions(materials)
        columns: list[tuple[str, str, float]] = [("指标", "left", 4.0)]
        columns.append(("本地", "right", 2.6))
        columns.extend((str(peer.get("region_name") or DASH), "right", 2.6) for peer in peers)
        rows = []
        for name, local_value, peer_key in definitions:
            row = [name, fmt_num(local_value)]
            row.extend(fmt_num((peer.get("metrics") or {}).get(peer_key)) for peer in peers)
            rows.append(row)
        scale_note = (
            "同一时点、同一产业口径；科技资质为有效口径；对标地区与六维评分对标表一致"
            + ("（同能级、同体量）" if same_scale else "（同能级，体量存在差异）")
        )
        builder.table(
            f"{materials.region_name}与对标地区{materials.industry_name}重点指标绝对值对比",
            _source(materials, scale_note),
            columns,
            rows,
        )

    node_rows = [row for row in (analysis.data.get("node_contrast") or []) if isinstance(row, dict)]
    if node_rows:
        builder.heading(2, "重点环节对标")
        builder.paragraph(builder.editorial.get("ch4_node_lead"))
        local_code = materials.region_code
        columns = [("核心环节", "left", 3.4), ("主要细分节点", "left", 3.4)]
        columns.append((materials.full_region_name, "right", 2.6))
        columns.extend((str(peer.get("region_name") or DASH), "right", 2.6) for peer in peers)
        rows = []
        for row in node_rows[:20]:
            scores = row.get("region_scores") or {}
            local_entry = scores.get(local_code) or {}
            cells = [
                str(row.get("core_name") or DASH),
                str(row.get("sub_name") or DASH),
                fmt_score_grade(local_entry.get("score"), local_entry.get("grade")),
            ]
            for peer in peers:
                entry = scores.get(str(peer.get("region_code") or "")) or {}
                cells.append(fmt_score_grade(entry.get("score"), entry.get("grade")))
            rows.append(cells)
        builder.table(
            f"{materials.region_name}与对标地区核心环节评分对比",
            _source(
                materials,
                "单元格格式为「评分(评级)」，环节结构与核心环节企业分布表一致；"
                "对标地区与六维评分对标表一致，平台未返回评分的地区显示为破折号",
            ),
            columns,
            rows,
        )


def _chapter_dynamics(builder: ContentBuilder) -> None:
    materials = builder.materials
    rows = opinions(materials)
    selected = builder.editorial.get("ch5_selected_opinions") or []
    if not materials.available("ch5_company_news") or not (rows or selected):
        builder.drop("ch5_company_news", "近一年未检索到重点企业重要舆情")
        return
    builder.heading(1, "重点企业动向")
    builder.paragraph(builder.editorial.get("ch5_company_news_narrative"))
    use_rows = selected or rows
    builder.table(
        f"{materials.region_name}{materials.industry_name}重点企业近一年动态清单",
        _source(materials, "精选近一年企业经营拓展正面动态，按发布日期降序"),
        (
            ("序号", "right", 1.2),
            ("发布日期", "left", 2.4),
            ("动态标题", "left", 6.0),
            ("核心内容", "left", 7.58),
        ),
        [
            [
                str(index),
                str(row.get("date") or DASH),
                clean_inline(row.get("title") or "") or DASH,
                clean_inline(row.get("core_summary") or row.get("summary") or "") or DASH,
            ]
            for index, row in enumerate(use_rows[:10], 1)
        ],
    )


def build_content(
    materials: Materials,
    editorial: dict[str, Any],
    *,
    content_dir: Path,
    title: str | None = None,
    derived_values: Sequence[float] | None = None,
    analysis: Analysis | None = None,
) -> dict[str, Any]:
    """生成 content.json、figures/*.svg 与 content_plan.json。"""
    content_dir.mkdir(parents=True, exist_ok=True)
    figure_result = build_figures(materials, figures_dir=content_dir / "figures")
    builder = ContentBuilder(materials, editorial, figure_result["figures"])
    derived_analysis = analysis or build_analysis(materials)

    emit_executive_summary(builder, materials, derived_analysis)
    _chapter_overview(builder, derived_analysis)
    _chapter_policy(builder, derived_analysis)
    _chapter_activity(builder, derived_analysis)
    _chapter_benchmark(builder, derived_analysis)
    _chapter_dynamics(builder)
    emit_conclusions(builder, materials, derived_analysis)
    emit_appendix(builder, materials, derived_analysis)

    limitations = data_limitations(materials)
    if materials.checks.get("drilldown_parallel_mode"):
        level = materials.scope.get("drilldown_level") or "下级"
        limitations.append(f"根节点无有效数据，已下钻至 {level} 并列节点，并列节点不合并求和")
    cross = materials.checks.get("cross_interface_counts") or {}
    if cross:
        limitations.append("跨接口企业数存在口径差异，主口径以产业画像接口为准")
    builder.data_note(
        source="中经社行业洞察系统",
        scope=f"{materials.full_region_name}{materials.industry_name}产业",
        period=f"数据截至 {materials.as_of}" if materials.as_of else "",
        limitations=limitations,
    )

    report_title = scrub_internal_names(
        title or f"{materials.region_name}{materials.industry_name}产业洞察报告"
    )
    as_of = materials.as_of or date.today().isoformat()
    try:
        parsed = date.fromisoformat(as_of)
        subtitle = f"{parsed.year} 年 {parsed.month} 月"
    except ValueError:  # pragma: no cover - as_of 非法时回退到原始字符串
        subtitle = as_of
    content = {
        "schema": CONTENT_SCHEMA,
        "meta": {
            "numbering": "chapter",
            "title": report_title,
            "subtitle": subtitle,
            "period": f"数据截至 {as_of}",
            "scope": f"{materials.full_region_name}{materials.industry_name}产业",
            "author": "中经社行业洞察系统",
            "date": as_of,
            "version": "v1.0",
            "header_title": report_title[:40],
        },
        "blocks": builder.blocks,
    }
    content_path = content_dir / CONTENT_FILE
    write_json(content_path, content)

    derived = sorted(
        {
            round(float(value), 4)
            for value in list(derived_values or [])
            + list(figure_result["derived"])
            + list(derived_analysis.derived)
        }
    )
    plan = {
        "chapters": builder.chapters,
        "tables": builder.table_count,
        "figures": builder.figure_count,
        "dropped": builder.dropped,
        "figures_written": sorted(figure_result["figures"]),
        "derived_values": derived,
        "analysis_notes": derived_analysis.notes,
    }
    write_json(content_dir / CONTENT_PLAN_FILE, plan)
    return {"content_path": content_path, "content": content, "plan": plan, "derived": derived}
