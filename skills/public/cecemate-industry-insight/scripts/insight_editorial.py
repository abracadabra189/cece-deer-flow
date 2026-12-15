"""确定性编辑生成：五章判断句全部由分章材料与政策/舆情明细派生，不需要大模型。

规则：
- 只使用采集到的字段，不引入外部事实与外部来源；
- 正向/中性表述，禁用词以监测技能词表为准；
- 政策核心内容优先取政策详情摘要，舆情核心内容取事件摘要；
- 缺数据的小节对应字段留空字符串，由内容构建阶段整节删除并重新编号，
  绝不输出占位说明。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from insight_analysis import Analysis, build_analysis
from insight_collect import write_json
from insight_materials import (
    Materials,
    benchmark_peers,
    composite_dimension,
    load_materials,
    metric_definitions,
    opinions,
    policies,
    policy_detail,
    six_dimensions,
)
from insight_text import (
    DASH,
    clean_inline,
    clamp_text,
    first_sentences,
    fmt_date_cn,
    fmt_num,
    fmt_pct,
    fmt_score_grade,
    is_compliant,
    join_names,
    strip_source_tag,
    to_float,
)

EDITORIAL_FILE = "editorial.json"
EDITORIAL_META_FILE = "editorial_meta.json"

# 与监测技能正面经营事件白名单对齐的方向词表。
OPINION_DIRECTIONS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("扩产与产能建设", ("投产", "扩产", "扩建", "竣工", "开工", "产能", "产线", "基地")),
    ("订单与市场拓展", ("中标", "订单", "签约", "大单", "采购合同", "渠道", "门店", "出海", "海外", "拓展")),
    ("新品与技术突破", ("新品", "新产品", "发布", "量产", "流片", "交付", "专利", "突破", "首台", "首个", "认证", "获批", "注册证", "临床")),
    ("融资与资本引入", ("融资", "增资", "领投", "战略投资", "获投")),
    ("合作与生态协同", ("战略合作", "合作协议", "联合")),
    ("业绩增长", ("预增", "扭亏", "增长", "营收", "净利润")),
)

POLICY_NEUTRAL_THEME = "产业培育与链条协同"


@dataclass
class EditorialContext:
    materials: Materials
    derived: list[float] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    peers: list[dict[str, Any]] = field(default_factory=list)

    def add_derived(self, *values: Any) -> None:
        for value in values:
            number = to_float(value)
            if number is not None:
                self.derived.append(round(number, 4))

    def note(self, message: str) -> None:
        if message not in self.notes:
            self.notes.append(message)


# --------------------------------------------------------------------- 通用
def _non_empty(value: Any) -> bool:
    return value not in (None, "", [], {})


def _num(value: Any) -> float | None:
    return to_float(value)


def _sorted_by(rows: list[dict[str, Any]], key: str, *, reverse: bool = True) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: _num(row.get(key)) or 0.0, reverse=reverse)


def _top_share_sentence(items: list[tuple[str, Any, Any]], *, label: str) -> str:
    """items: (名称, 数量, 占比)"""
    parts = [
        f"{name}{label} {fmt_num(count)} 家、占本地 {fmt_pct(share)}"
        for name, count, share in items
        if _non_empty(name) and _non_empty(count)
    ]
    return "，".join(parts)


# --------------------------------------------------------------------- 第一章
def gen_ch1_lead(ctx: EditorialContext) -> str:
    coords = ctx.materials.coords
    sentences: list[str] = []
    head = f"截至 {fmt_date_cn(ctx.materials.as_of)}，{ctx.materials.full_region_name}{ctx.materials.industry_name}产业"
    body = []
    if _non_empty(coords.get("local_total")):
        body.append(f"集聚企业 {fmt_num(coords.get('local_total'))} 家")
    if _non_empty(coords.get("national_share_pct")):
        body.append(f"占全国比重 {fmt_pct(coords.get('national_share_pct'))}")
    if body:
        sentences.append(head + "，".join(body) + "。")
    if _non_empty(coords.get("score")):
        grade = str(coords.get("grade") or "").strip()
        clause = f"行业洞察平台产业综合评分 {fmt_num(coords.get('score'), digits=2)} 分"
        if grade:
            clause += f"（{grade} 级）"
        if _non_empty(coords.get("national_rank")) and _non_empty(coords.get("national_denom")):
            clause += (
                f"，在全国 {fmt_num(coords.get('national_denom'))} 个同层级地区中"
                f"居第 {fmt_num(coords.get('national_rank'))} 位"
            )
        sentences.append(clause + "。")
    segments = _sorted_by(
        [row for row in (ctx.materials.ch01.get("l1_segments") or []) if isinstance(row, dict)],
        "local_count",
    )
    if segments:
        top = segments[0]
        sentences.append(
            f"{top.get('name')}环节本地企业 {fmt_num(top.get('local_count'))} 家、"
            f"占本地 {fmt_pct(top.get('local_share_pct'))}，为本地产业主体的主要承载环节。"
        )
    return "".join(sentences)


def gen_ch1_definition_comment(ctx: EditorialContext) -> str:
    segments = [
        row for row in (ctx.materials.ch01.get("l1_segments") or []) if isinstance(row, dict)
    ]
    industry = ctx.materials.industry_name
    if not segments:
        return (
            f"按行业洞察新华产业链口径，报告围绕{industry}在"
            f"{ctx.materials.full_region_name}的产业主体、核心环节与政策环境展开分析。"
        )
    names = join_names([row.get("name") for row in segments], limit=6)
    top = _sorted_by(segments, "local_count")[0]
    sentence = (
        f"按行业洞察新华产业链口径，{industry}产业链划分为{names}等 {len(segments)} 个一级结构；"
        f"{ctx.materials.full_region_name}产业主体主要分布在{top.get('name')}，"
        f"该结构本地企业 {fmt_num(top.get('local_count'))} 家、占本地 {fmt_pct(top.get('local_share_pct'))}。"
    )
    ctx.add_derived(len(segments))
    return sentence


def gen_ch1_structure_narrative(ctx: EditorialContext) -> str:
    """只讲企业数、占比、核心环节与分布形态，不出现评分、排名与分母。"""
    segments = [
        row for row in (ctx.materials.ch01.get("l1_segments") or []) if isinstance(row, dict)
    ]
    core_rows = [
        row for row in (ctx.materials.ch03.get("core_segments") or []) if isinstance(row, dict)
    ]
    if not segments and not core_rows:
        return ""
    sentences: list[str] = []
    if segments:
        ordered = _sorted_by(segments, "local_count")
        parts = [
            f"{row.get('name')}本地企业 {fmt_num(row.get('local_count'))} 家、"
            f"占本地 {fmt_pct(row.get('local_share_pct'))}"
            for row in ordered[:4]
        ]
        sentences.append("从一级结构看，" + "，".join(parts) + "。")
    if core_rows:
        top_rows = _sorted_by(core_rows, "local_count")[:2]
        described = []
        for row in top_rows:
            sub = str(row.get("sub_name") or "").strip()
            core = str(row.get("core_name") or "").strip()
            label = f"{core}（{sub}）" if sub and sub != DASH else core
            described.append(f"{label}（本地企业 {fmt_num(row.get('local_count'))} 家）")
        sentences.append("核心环节集中在" + "、".join(described) + "。")
        if segments:
            ordered = _sorted_by(segments, "local_count")
            top_share = _num(ordered[0].get("local_share_pct")) or 0.0
            if top_share >= 50.0:
                shape = f"本地产业主体向{ordered[0].get('name')}环节集中，链条各环节均有主体覆盖。"
            else:
                shape = "本地产业主体在多个一级结构间均衡分布，链条各环节均有主体覆盖。"
            sentences.append(shape)
    return "".join(sentences)


def gen_ch1_region_lead(ctx: EditorialContext) -> str:
    rows = [
        row
        for row in (ctx.materials.ch01.get("region_distribution") or [])
        if isinstance(row, dict) and not row.get("is_other")
    ]
    if not rows:
        return ""
    ordered = _sorted_by(rows, "count")
    top = ordered[0]
    sentence = (
        f"从下辖区域分布看，{top.get('name')}集聚企业 {fmt_num(top.get('count'))} 家、"
        f"占本地 {fmt_pct(top.get('ratio_pct'))}"
    )
    if len(ordered) > 1:
        second = ordered[1]
        sentence += (
            f"，{second.get('name')}集聚企业 {fmt_num(second.get('count'))} 家、"
            f"占本地 {fmt_pct(second.get('ratio_pct'))}"
        )
    score = _num(top.get("score"))
    if score is not None:
        sentence += f"；{top.get('name')}产业评分 {fmt_score_grade(score, top.get('grade'))}，居各下辖区域前列"
    return sentence + "。"


def gen_ch1_park_lead(ctx: EditorialContext) -> str:
    rows = [
        row for row in (ctx.materials.ch01.get("park_distribution") or []) if isinstance(row, dict)
    ]
    if not rows:
        return ""
    ordered = _sorted_by(rows, "count")
    top = ordered[0]
    sentence = f"园区载体方面，{top.get('name')}承载本产业企业 {fmt_num(top.get('count'))} 家"
    if not ctx.materials.ch01.get("hide_park_ratio") and _non_empty(top.get("ratio_pct")):
        sentence += f"，占园区企业总数 {fmt_pct(top.get('ratio_pct'))}"
    if len(ordered) > 1:
        sentence += f"；{ordered[1].get('name')}承载本产业企业 {fmt_num(ordered[1].get('count'))} 家"
    return sentence + "，重点园区成为本地产业主体的主要承载空间。"


# --------------------------------------------------------------------- 第二章
def _policy_themes(rows: list[dict[str, Any]]) -> str:
    tags: list[str] = []
    for row in rows:
        value = row.get("tags")
        if isinstance(value, list):
            tags.extend(str(item).strip() for item in value if str(item).strip())
        elif isinstance(value, str) and value.strip():
            tags.append(value.strip())
    unique = list(dict.fromkeys(tags))
    return join_names(unique, limit=4) or POLICY_NEUTRAL_THEME


def _policy_types(rows: list[dict[str, Any]]) -> str:
    types = list(
        dict.fromkeys(
            str(row.get("type") or "").strip() for row in rows if str(row.get("type") or "").strip()
        )
    )
    return join_names(types, limit=3)


def gen_ch2_policy_narrative(ctx: EditorialContext) -> str:
    national, local = policies(ctx.materials)
    if not national and not local:
        return ""
    industry = ctx.materials.industry_name
    region = ctx.materials.full_region_name
    sentences: list[str] = []
    if national:
        issuers = join_names([row.get("issuer") for row in national], limit=3)
        types = _policy_types(national)
        clause = f"国家层面，{issuers}等围绕{industry}出台政策文件"
        if types:
            clause += f"，以{types}为主要形式"
        sentences.append(clause + f"，聚焦{_policy_themes(national)}。")
    if local:
        issuers = join_names([row.get("issuer") for row in local], limit=3)
        sentences.append(
            f"地方层面，{issuers}等结合本地产业基础发布配套政策，推动{_policy_themes(local)}。"
        )
    levels = list(
        dict.fromkeys(
            str(row.get("level") or "").strip()
            for row in national + local
            if str(row.get("level") or "").strip()
        )
    )
    tail = (
        f"从政策层级看，{join_names(levels, limit=3)}政策衔接推进"
        if levels
        else "从政策取向看，国家与地方政策衔接推进"
    )
    sentences.append(
        f"{tail}，为{region}{industry}产业链上下游协同、主体培育与要素保障提供持续支撑。"
    )
    return "".join(sentences)


def _template_policy_summary(policy: dict[str, Any], industry: str) -> str:
    issuer = str(policy.get("issuer") or "").strip() or "相关部门"
    title = clean_inline(policy.get("title") or "")
    level = str(policy.get("level") or "").strip()
    ptype = str(policy.get("type") or "").strip()
    date = str(policy.get("date") or "").strip()
    candidates = []
    if title:
        head = f"{issuer}印发《{title}》"
        if level or ptype:
            head += f"，属于{level}{ptype}"
        if date:
            head += f"，于{date}发布"
        candidates.append(
            head + f"，围绕{industry}产业发展明确支持方向与实施路径，为本地产业链上下游主体提供政策保障。"
        )
    candidates.append(
        f"{issuer}围绕{industry}产业发展印发政策文件，明确支持方向与实施路径，"
        "为本地产业链上下游主体提供政策保障。"
    )
    candidates.append(
        f"该政策围绕{industry}产业发展明确支持方向与实施路径，为本地产业链上下游主体提供政策保障。"
    )
    for candidate in candidates:
        if is_compliant(candidate):
            return candidate
    return candidates[-1]


def _pad_policy_summary(text: str, policy: dict[str, Any]) -> str:
    """摘要过短时补一条来自采集字段的事实子句，不引入外部信息。"""
    if len(text) >= 60:
        return text
    issuer = str(policy.get("issuer") or "").strip()
    date = str(policy.get("date") or "").strip()
    level = str(policy.get("level") or "").strip()
    ptype = str(policy.get("type") or "").strip()
    clause_parts = []
    if issuer:
        clause_parts.append(f"该政策由{issuer}")
        if date:
            clause_parts.append(f"于{date}发布")
        else:
            clause_parts.append("发布")
        if level or ptype:
            clause_parts.append(f"，属于{level}{ptype}")
    if not clause_parts:
        return text
    padded = text.rstrip("。；") + "。" + "".join(clause_parts) + "。"
    return padded if is_compliant(padded) else text


def _policy_core_summary(ctx: EditorialContext, policy: dict[str, Any]) -> str:
    industry = ctx.materials.industry_name
    detail = policy_detail(ctx.materials, policy)
    for raw in (detail.get("abstract"), detail.get("body_excerpt")):
        text = strip_source_tag(first_sentences(clean_inline(raw), max_sentences=2, max_chars=100))
        if text and len(text) >= 20 and is_compliant(text):
            return _pad_policy_summary(text, policy)
    if detail:
        ctx.note("政策摘要含禁用词或过短，已改用结构化事实摘要")
    return _template_policy_summary(policy, industry)


def gen_ch2_selected_policies(ctx: EditorialContext) -> list[dict[str, Any]]:
    national, local = policies(ctx.materials)
    selected: list[dict[str, Any]] = []
    for group, rows in (("national", national), ("local", local)):
        ordered = sorted(rows, key=lambda row: str(row.get("date") or ""), reverse=True)[:5]
        for row in ordered:
            selected.append(
                {
                    "policy_id": row.get("policy_id"),
                    "group": group,
                    "title": clean_inline(row.get("title") or ""),
                    "date": row.get("date") or DASH,
                    "issuer": row.get("issuer") or DASH,
                    "core_summary": _policy_core_summary(ctx, row),
                }
            )
    return selected


# --------------------------------------------------------------------- 第三章
def gen_ch3_segment_lead(ctx: EditorialContext) -> str:
    rows = [
        row for row in (ctx.materials.ch03.get("core_segments") or []) if isinstance(row, dict)
    ]
    if not rows:
        return ""
    top = _sorted_by(rows, "local_count")[0]
    core = str(top.get("core_name") or "").strip()
    sub = str(top.get("sub_name") or "").strip()
    sentence = (
        f"核心环节方面，{ctx.materials.full_region_name}{ctx.materials.industry_name}产业"
        f"在{core}环节集聚企业 {fmt_num(top.get('local_count'))} 家"
    )
    if _non_empty(top.get("national_share_pct")):
        sentence += f"，占全国比重 {fmt_pct(top.get('national_share_pct'))}"
    sentence += "。"
    if sub and sub != DASH:
        sentence += f"其中{sub}本地企业 {fmt_num(top.get('local_count'))} 家，为该环节企业数最高的细分节点。"
    return sentence


def gen_ch3_subject_overview(ctx: EditorialContext) -> str:
    rows = [
        row for row in (ctx.materials.ch03.get("quality_entities") or []) if isinstance(row, dict)
    ]
    coords = ctx.materials.coords
    base = _num(coords.get("national_share_pct"))
    region = ctx.materials.full_region_name
    if not rows:
        return ""
    if base is None:
        top = _sorted_by(rows, "local")[0]
        return (
            f"{region}十一类优质市场主体中，{top.get('name')}本地企业 {fmt_num(top.get('local'))} 家、"
            f"占全国 {fmt_pct(top.get('share_pct'))}，优质主体培育覆盖多类资质口径。"
        )
    above = [
        row
        for row in rows
        if (_num(row.get("share_pct")) or 0.0) > base and _non_empty(row.get("local"))
    ]
    if above:
        described = [
            f"{row.get('name')}（{fmt_num(row.get('local'))} 家，占全国 {fmt_pct(row.get('share_pct'))}）"
            for row in _sorted_by(above, "share_pct")[:3]
        ]
        return (
            f"以本地企业总数占全国 {fmt_pct(base)} 为基准线，{region}在十一类优质市场主体中，"
            + "、".join(described)
            + "占全国比重高于基准线，呈现多层次梯队格局。"
        )
    top = _sorted_by(rows, "local")[0]
    return (
        f"以本地企业总数占全国 {fmt_pct(base)} 为基准线，{region}十一类优质市场主体均有分布，"
        f"其中{top.get('name')}本地企业 {fmt_num(top.get('local'))} 家、占全国 {fmt_pct(top.get('share_pct'))}。"
    )


def gen_ch3_company_lead(ctx: EditorialContext) -> str:
    companies = [
        row for row in (ctx.materials.ch03.get("companies") or []) if isinstance(row, dict)
    ]
    if not companies:
        return ""
    districts: dict[str, int] = {}
    tags: dict[str, int] = {}
    for row in companies:
        district = str(row.get("district") or "").strip()
        if district:
            districts[district] = districts.get(district, 0) + 1
        for tag in row.get("qualifications") or []:
            label = str(tag).strip()
            if label:
                tags[label] = tags.get(label, 0) + 1
    sentence = "重点企业清单显示"
    if districts:
        top_district = sorted(districts.items(), key=lambda item: item[1], reverse=True)[0]
        ctx.add_derived(top_district[1])
        sentence += f"，{top_district[0]}集聚企业 {fmt_num(top_district[1])} 家"
    if tags:
        top_tags = [name for name, _ in sorted(tags.items(), key=lambda item: item[1], reverse=True)[:3]]
        sentence += f"，{join_names(top_tags)}等优质标签在头部企业中较为集中"
    return sentence + "。"


def gen_ch3_structure_lead(ctx: EditorialContext) -> str:
    capital = [
        row for row in (ctx.materials.ch03.get("capital_distribution") or []) if isinstance(row, dict)
    ]
    age = [row for row in (ctx.materials.ch03.get("age_distribution") or []) if isinstance(row, dict)]
    if not capital and not age:
        return ""
    parts: list[str] = []
    if capital:
        top = _sorted_by(capital, "数量")[0]
        parts.append(f"注册资本集中在{top.get('名称')}区间（{fmt_num(top.get('数量'))} 家）")
    if age:
        top = _sorted_by(age, "数量")[0]
        parts.append(f"经营年限以{top.get('名称')}区间为主（{fmt_num(top.get('数量'))} 家）")
    return "从企业结构看，" + "，".join(parts) + "，本地产业主体以该类区间企业为主。"


def gen_ch3_innovation_narrative(ctx: EditorialContext) -> str:
    innovation = ctx.materials.ch03.get("innovation_local") or {}
    patents = innovation.get("专利总量")
    software = innovation.get("软件著作权总量")
    trademarks = innovation.get("商标总量")
    if not any(_non_empty(value) for value in (patents, software, trademarks)):
        return ""
    year = str(innovation.get("年份") or "").strip()
    head = f"创新产出方面，截至 {year} 年，" if year else "创新产出方面，"
    parts = []
    if _non_empty(patents):
        parts.append(f"累计专利 {fmt_num(patents)} 件")
    if _non_empty(software):
        parts.append(f"软件著作权 {fmt_num(software)} 件")
    if _non_empty(trademarks):
        parts.append(f"商标 {fmt_num(trademarks)} 件")
    return (
        head
        + f"{ctx.materials.full_region_name}{ctx.materials.industry_name}产业"
        + "、".join(parts)
        + "，创新成果积累为产业链技术升级提供支撑。"
    )


def gen_ch3_financial_lead(ctx: EditorialContext) -> str:
    rows = [
        row
        for row in (ctx.materials.ch03.get("listed_financial_trend") or [])
        if isinstance(row, dict)
    ]
    if not rows:
        return ""
    last = rows[-1]
    period = str(last.get("报告期") or last.get("年份") or "").strip()
    clauses: list[str] = []
    if _non_empty(last.get("营业总收入")):
        clauses.append(f"营业总收入 {fmt_num(last.get('营业总收入'), digits=2)}")
    if _non_empty(last.get("平均销售毛利率")):
        clauses.append(f"平均销售毛利率 {fmt_pct(last.get('平均销售毛利率'))}")
    if _non_empty(last.get("平均销售净利率")):
        clauses.append(f"平均销售净利率 {fmt_pct(last.get('平均销售净利率'))}")
    if _non_empty(last.get("平均资产负债率")):
        clauses.append(f"平均资产负债率 {fmt_pct(last.get('平均资产负债率'))}")
    if not clauses:
        return ""
    head = f"上市企业财务指标显示，{period} " if period else "上市企业财务指标显示，"
    sentence = head + "、".join(clauses) + "。"
    if len(rows) >= 2:
        previous = rows[-2]
        current_value = _num(last.get("营业总收入"))
        previous_value = _num(previous.get("营业总收入"))
        previous_period = str(previous.get("报告期") or previous.get("年份") or "").strip()
        if current_value is not None and previous_value:
            growth = round((current_value - previous_value) / previous_value * 100.0, 1)
            # 回落时正文渲染绝对值，需一并登记以便数字回溯。
            ctx.add_derived(growth, abs(growth))
            if growth >= 0:
                sentence += (
                    f"与{previous_period}相比，营业总收入增长 {fmt_pct(growth)}，"
                    "龙头主体经营规模持续扩张。"
                )
            else:
                sentence += f"与{previous_period}相比，营业总收入回落 {fmt_pct(abs(growth))}。"
    return sentence


def gen_ch3_financing_lead(ctx: EditorialContext) -> str:
    overview = ctx.materials.ch03.get("financing_overview") or {}
    trend = ctx.materials.ch03.get("financing_trend") or {}
    events = ctx.materials.ch03.get("financing_events") or []
    investors = [
        row for row in (ctx.materials.ch03.get("active_investors") or []) if isinstance(row, dict)
    ]
    if not (overview.get("事件数") or (trend.get("历年趋势") or []) or events or investors):
        return ""
    year = str(overview.get("年份") or "").strip()
    sentences: list[str] = []
    if _non_empty(overview.get("事件数")):
        head = f"{year} 年（截至 {ctx.materials.as_of}），" if year else f"截至 {ctx.materials.as_of}，"
        clause = (
            f"{head}{ctx.materials.full_region_name}{ctx.materials.industry_name}产业"
            f"共披露融资事件 {fmt_num(overview.get('事件数'))} 笔"
        )
        dominant = str(overview.get("第一大融资类型") or "").strip()
        if not dominant:
            types = [row for row in (overview.get("融资类型分布") or []) if isinstance(row, dict)]
            if types:
                dominant = str(_sorted_by(types, "事件数")[0].get("融资类型") or "").strip()
        if dominant:
            clause += f"，{dominant}为主要融资方式"
        sentences.append(clause + "。")
    yearly = [row for row in (trend.get("历年趋势") or []) if isinstance(row, dict)]
    if len(yearly) >= 2:
        first, last = yearly[0], yearly[-1]
        first_year = str(first.get("年份") or first.get("年度") or "")
        last_year = str(last.get("年份") or last.get("年度") or "")
        sentences.append(
            f"近 {len(yearly)} 年创投融资事件由 {first_year} 年 {fmt_num(first.get('事件数'))} 笔"
            f"变化至 {last_year} 年 {fmt_num(last.get('事件数'))} 笔。"
        )
        ctx.add_derived(len(yearly))
    if investors:
        top = investors[0]
        sentences.append(
            f"{top.get('name')}等机构在产业内投资活跃度较高，多元资本渠道持续赋能产业链主体发展。"
        )
    return "".join(sentences)


# --------------------------------------------------------------------- 第四章
def gen_ch4_score_lead(ctx: EditorialContext) -> str:
    composite = composite_dimension(ctx.materials)
    dims = six_dimensions(ctx.materials)
    coords = ctx.materials.coords
    score = composite.get("评分", coords.get("score"))
    if not _non_empty(score):
        return ""
    grade = str(composite.get("等级") or coords.get("grade") or "").strip()
    rank = composite.get("全国排名", coords.get("national_rank"))
    denom = composite.get("全国同业数", coords.get("national_denom"))
    contrast_type = str(ctx.materials.ch04.get("contrast_type") or "同层级").strip()
    sentence = (
        f"{ctx.materials.full_region_name}{ctx.materials.industry_name}产业综合评分 "
        f"{fmt_num(score, digits=2)} 分"
    )
    if grade:
        sentence += f"、等级 {grade}"
    if _non_empty(rank) and _non_empty(denom):
        sentence += f"，在全国 {fmt_num(denom)} 个{contrast_type}地区中居第 {fmt_num(rank)} 位"
    sentence += "。"
    if dims:
        best = _sorted_by(dims, "评分")[0]
        clause = f"{best.get('维度')}维度评分 {fmt_num(best.get('评分'), digits=2)} 分"
        if _non_empty(best.get("全国排名")):
            clause += f"、居全国第 {fmt_num(best.get('全国排名'))} 位"
        sentence += clause + "。"
    return sentence


def gen_ch4_score_post_six_dims(ctx: EditorialContext) -> str:
    dims = six_dimensions(ctx.materials)
    if not dims:
        return ""
    ordered = _sorted_by(dims, "评分")
    best = ordered[0]
    sentences = [
        f"六维中{best.get('维度')}评分最高（{fmt_num(best.get('评分'), digits=2)} 分"
        + (f"，全国第 {fmt_num(best.get('全国排名'))} 位" if _non_empty(best.get("全国排名")) else "")
        + "）。"
    ]
    if len(ordered) > 1:
        second = ordered[1]
        sentences.append(
            f"{second.get('维度')}评分 {fmt_num(second.get('评分'), digits=2)} 分"
            + (f"、居第 {fmt_num(second.get('全国排名'))} 位" if _non_empty(second.get("全国排名")) else "")
            + "。"
        )
    scores = [_num(row.get("评分")) for row in ordered if _num(row.get("评分")) is not None]
    if len(scores) >= 2:
        low, high = min(scores), max(scores)
        ctx.add_derived(low, high)
        sentences.append(f"其余维度评分区间为 {fmt_num(low, digits=2)}—{fmt_num(high, digits=2)} 分。")
    return "".join(sentences)


def gen_ch4_metric_lead(ctx: EditorialContext) -> str:
    """重点指标对标导语；对标地区与六维评分对标表保持同一组。"""
    peers = ctx.peers
    if not peers:
        return ""
    definitions = metric_definitions(ctx.materials)
    leading: list[str] = []
    for name, local_value, peer_key in definitions:
        local = _num(local_value)
        if local is None:
            continue
        peer_values = [_num((peer.get("metrics") or {}).get(peer_key)) for peer in peers]
        peer_values = [value for value in peer_values if value is not None]
        if peer_values and local >= max(peer_values):
            leading.append(name)
    region = ctx.materials.full_region_name
    sentence = f"横向对比对标地区，{region}产业企业数 {fmt_num(ctx.materials.coords.get('local_total'))} 家"
    if leading:
        sentence += f"，{join_names(leading, limit=3)}指标居对标地区首位"
    sentence += "。"
    peer_names = join_names([peer.get("region_name") for peer in peers], limit=3)
    if peer_names:
        sentence += f"{peer_names}等地区在产业主体规模与优质载体储备方面形成对照。"
    return sentence


def gen_ch4_node_lead(ctx: EditorialContext) -> str:
    rows = [
        row for row in (ctx.materials.ch04.get("core_node_contrast") or []) if isinstance(row, dict)
    ]
    peers = ctx.peers
    if not rows:
        return ""
    local_code = ctx.materials.region_code
    peer_codes = [str(peer.get("region_code") or "") for peer in peers]
    leading: list[tuple[str, float]] = []
    gaps: list[tuple[str, float, float]] = []
    for row in rows:
        scores = row.get("region_scores") or {}
        local_entry = scores.get(local_code) or {}
        local_score = _num(local_entry.get("score"))
        if local_score is None:
            continue
        peer_scores = [
            _num((scores.get(code) or {}).get("score")) for code in peer_codes
        ]
        peer_scores = [value for value in peer_scores if value is not None]
        label = str(row.get("sub_name") or row.get("core_name") or "").strip()
        if not label or label == DASH:
            label = str(row.get("core_name") or "").strip()
        if not peer_scores:
            continue
        if local_score >= max(peer_scores):
            leading.append((label, local_score))
        gaps.append((label, local_score, max(peer_scores)))
    region = ctx.materials.full_region_name
    sentence = f"在核心环节横向评分对比中，{region}"
    if leading:
        described = [
            f"{label}（{fmt_num(score, digits=2)} 分）" for label, score in sorted(leading, key=lambda item: item[1], reverse=True)[:3]
        ]
        sentence += "在" + "、".join(described) + "等环节评分领先"
    else:
        sentence += "在各核心环节均保持稳定评分表现"
    sentence += "。"
    if gaps:
        worst = max(gaps, key=lambda item: item[2] - item[1])
        if worst[2] - worst[1] > 0:
            ctx.add_derived(worst[2] - worst[1])
            sentence += (
                f"{worst[0]}环节本地评分 {fmt_num(worst[1], digits=2)} 分，"
                f"与对标地区最高分 {fmt_num(worst[2], digits=2)} 分存在差距。"
            )
    return sentence


# --------------------------------------------------------------------- 第五章
def _opinion_directions(rows: list[dict[str, Any]]) -> list[str]:
    hits: dict[str, int] = {}
    for row in rows:
        text = f"{row.get('title') or ''} {row.get('summary') or ''}"
        for name, keywords in OPINION_DIRECTIONS:
            if any(keyword in text for keyword in keywords):
                hits[name] = hits.get(name, 0) + 1
    return [name for name, _ in sorted(hits.items(), key=lambda item: item[1], reverse=True)]


def gen_ch5_company_news_narrative(ctx: EditorialContext) -> str:
    rows = opinions(ctx.materials)
    if not rows:
        return ""
    directions = _opinion_directions(rows)
    companies = list(dict.fromkeys(str(row.get("company") or "").strip() for row in rows))
    companies = [name for name in companies if name]
    ctx.add_derived(len(companies))
    sentence = f"近一年，{ctx.materials.full_region_name}{ctx.materials.industry_name}重点企业经营动态"
    if directions:
        sentence += f"集中在{join_names(directions, limit=3)}方向"
    if companies:
        sentence += f"，涉及企业 {fmt_num(len(companies))} 家"
    sentence += "。"
    if companies:
        sentence += f"{join_names(companies, limit=2)}等企业围绕产能建设、产品交付与合作拓展持续推进经营布局。"
    return sentence + "企业扩产、新品与合作的持续推进，为本地产业链上下游协同提供支撑。"


def _opinion_core_summary(ctx: EditorialContext, row: dict[str, Any]) -> str:
    company = str(row.get("company") or "").strip()
    title = clean_inline(row.get("title") or "")
    summary = clean_inline(row.get("summary") or "")
    for candidate in (summary, title):
        text = strip_source_tag(first_sentences(candidate, max_sentences=2, max_chars=120))
        if text and is_compliant(text):
            return text
    fallback = f"{company}围绕产能建设与产品交付推进经营布局。" if company else "企业围绕产能建设与产品交付推进经营布局。"
    ctx.note("舆情摘要含禁用词或缺失，已改用结构化事实摘要")
    return fallback


def gen_ch5_selected_opinions(ctx: EditorialContext) -> list[dict[str, Any]]:
    rows = opinions(ctx.materials)
    selected: list[dict[str, Any]] = []
    per_company: dict[str, int] = {}
    for row in rows:
        company = str(row.get("company") or "").strip()
        if company:
            if per_company.get(company, 0) >= 2:
                continue
            per_company[company] = per_company.get(company, 0) + 1
        selected.append(
            {
                "company": company,
                "title": clean_inline(row.get("title") or ""),
                "date": row.get("date") or DASH,
                "source": row.get("source") or "",
                "core_summary": _opinion_core_summary(ctx, row),
            }
        )
        if len(selected) >= 10:
            break
    return selected


# --------------------------------------------------------------------- 编排
STRING_GENERATORS: dict[str, Callable[[EditorialContext], str]] = {
    "ch1_lead": gen_ch1_lead,
    "ch1_definition_comment": gen_ch1_definition_comment,
    "ch1_structure_narrative": gen_ch1_structure_narrative,
    "ch1_region_lead": gen_ch1_region_lead,
    "ch1_park_lead": gen_ch1_park_lead,
    "ch2_policy_narrative": gen_ch2_policy_narrative,
    "ch3_segment_lead": gen_ch3_segment_lead,
    "ch3_subject_overview": gen_ch3_subject_overview,
    "ch3_company_lead": gen_ch3_company_lead,
    "ch3_structure_lead": gen_ch3_structure_lead,
    "ch3_innovation_narrative": gen_ch3_innovation_narrative,
    "ch3_financial_lead": gen_ch3_financial_lead,
    "ch3_financing_lead": gen_ch3_financing_lead,
    "ch4_score_lead": gen_ch4_score_lead,
    "ch4_score_post_six_dims": gen_ch4_score_post_six_dims,
    "ch4_metric_lead": gen_ch4_metric_lead,
    "ch4_node_lead": gen_ch4_node_lead,
    "ch5_company_news_narrative": gen_ch5_company_news_narrative,
}

LIST_GENERATORS: dict[str, Callable[[EditorialContext], list[dict[str, Any]]]] = {
    "ch2_selected_policies": gen_ch2_selected_policies,
    "ch5_selected_opinions": gen_ch5_selected_opinions,
}

# 自检删除的小节：对应字段必须留空，不生成任何替代文字。
DELETED_SECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "ch1_region_dist": ("ch1_region_lead",),
    "ch1_park_dist": ("ch1_park_lead",),
    "ch4_policy": ("ch2_policy_narrative", "ch2_selected_policies"),
    "ch2_segments": ("ch3_segment_lead",),
    "ch2_financial": ("ch3_financial_lead",),
    "ch2_financing": ("ch3_financing_lead",),
    "ch3_benchmark": (
        "ch4_score_lead",
        "ch4_score_post_six_dims",
        "ch4_metric_lead",
        "ch4_node_lead",
    ),
    "ch5_company_news": ("ch5_company_news_narrative", "ch5_selected_opinions"),
}


def build_editorial(
    work_dir: Path,
    *,
    materials: Materials | None = None,
    analysis: Analysis | None = None,
) -> dict[str, Any]:
    """生成 editorial.json 与 editorial_meta.json，返回 {"editorial", "derived", "notes"}。

    `analysis` 缺省时按材料重算一次，保证对标导语与对标表使用同一组对标地区。
    """
    data = materials or load_materials(work_dir)
    derived_analysis = analysis or build_analysis(data)
    ctx = EditorialContext(
        materials=data,
        peers=list((derived_analysis.data.get("peers") or {}).get("peers") or []),
    )
    ctx.derived.extend(derived_analysis.derived)

    blocked: set[str] = set()
    for section, fields in DELETED_SECTION_FIELDS.items():
        if not data.available(section):
            blocked.update(fields)

    keys = list(STRING_GENERATORS) + list(LIST_GENERATORS)
    for key in data.template:
        if key not in keys and isinstance(data.template.get(key), str):
            keys.append(key)

    editorial: dict[str, Any] = {}
    for key in keys:
        if key in LIST_GENERATORS:
            editorial[key] = [] if key in blocked else LIST_GENERATORS[key](ctx)
            continue
        generator = STRING_GENERATORS.get(key)
        if generator is None or key in blocked:
            editorial[key] = ""
            continue
        try:
            editorial[key] = generator(ctx)
        except Exception as exc:  # noqa: BLE001 - 单字段失败不影响整体
            ctx.note(f"字段 {key} 生成失败：{type(exc).__name__}: {exc}")
            editorial[key] = ""

    for key, value in list(editorial.items()):
        if isinstance(value, str) and not is_compliant(value):
            ctx.note(f"字段 {key} 命中禁用词，已置空")
            editorial[key] = ""

    derived = sorted({value for value in ctx.derived})
    write_json(work_dir / EDITORIAL_FILE, editorial)
    write_json(
        work_dir / EDITORIAL_META_FILE,
        {"derived_values": derived, "notes": ctx.notes, "blocked_fields": sorted(blocked)},
    )
    return {"editorial": editorial, "derived": derived, "notes": ctx.notes}
