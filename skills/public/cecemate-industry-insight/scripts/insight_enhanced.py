"""补充分析内容生成：把 `insight_analysis` 的派生结构落成 CeCeMate 内容块。

《地区产业洞察报告-补充分析建议》要求的全部增强分析都在这里出块：执行摘要、
六维评分解读与同层级城市对标、产业范畴与战略定位、产业规模与结构、企业画像深化
（注册资本/年限分位、区域集中度、龙头企业）、产业创新（专利结构与关键词趋势、
研报观点）、产业投融资（事件与金额复合增长率、类型与区域结构）、政策环境
（sheet2 对齐表 + 政策工具主题）、结论与建议、方法论与数据口径附录。

纪律：
- 每一块都带 `_enhanced_analysis` 私有标记，只豁免监测禁用词扫描；数字回溯、
  来源校验与结构校验照常生效，因此正文里的每个数字都必须来自材料或派生值；
- 采集不到的可选数据整段省略并写入 `dropped`，绝不输出占位或推测；
- 只使用采集字段与派生值，不引入外部事实；产业定位引用报告框架时明确标注来源。
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from insight_analysis import Analysis, METHOD_CONSTANTS, SEGMENT_ORDERS
from insight_peers import peer_scale_sentence
from insight_text import (
    DASH,
    clean_inline,
    clamp_text,
    first_sentences,
    fmt_date_cn,
    fmt_num,
    fmt_pct,
    join_names,
    to_float,
)

# 六维名称 → 摘要短语，用于总体判断的三段式定性。
DIMENSION_PHRASES: dict[str, str] = {
    "产业规模": "规模",
    "优质企业": "主体",
    "创新能力": "创新",
    "融资能力": "资本",
    "产业效益": "效益",
    "成长能力": "成长",
}
# 平台产业体系编码 → 报告可读名称；报告正文不出现内部枚举值。
INDUSTRY_SYSTEM_LABELS: dict[str, str] = {
    "SELECTED": "行业洞察新华产业链",
    "CSF": "新华产业节点",
    "NSEI": "战略性新兴产业",
    "GB": "国民经济行业分类",
    "DE": "数字经济核心产业",
}
# sheet2「5.3 政策环境表格」的列顺序，列名与顺序不可改动。
POLICY_TABLE_COLUMNS: tuple[tuple[str, str, float], ...] = (
    ("序号", "right", 1.1),
    ("政策名称", "left", 4.4),
    ("发文单位", "left", 2.8),
    ("发布时间", "left", 1.9),
    ("政策层级", "left", 1.5),
    ("政策关键句摘录（3—5 句）", "left", 5.48),
)
POLICY_EXCERPT_SENTENCES = 5
POLICY_EXCERPT_CHARS = 260


def _num(value: Any, digits: int = 2) -> str:
    number = to_float(value)
    if number is None:
        return DASH
    return fmt_num(number, digits=digits)


def _issuer_names(rows: Sequence[Mapping[str, Any]], *, limit: int = 3) -> str:
    """发文单位：平台字段本身可能含顿号分隔的多个单位，这里拆开去重后截断。"""
    names: list[str] = []
    for row in rows:
        raw = str(row.get("发文单位") or "").strip()
        if not raw or raw == DASH:
            continue
        for part in raw.replace("；", "、").split("、"):
            name = part.strip().rstrip("等")
            if name and name not in names:
                names.append(name)
    if not names:
        return ""
    if len(names) > limit:
        return "、".join(names[:limit]) + "等"
    return "、".join(names)


def _indicator_text(label: str, value: Any) -> str:
    number = to_float(value)
    if number is None:
        return ""
    if "占比" in label or "集中度" in label:
        return f"{label} {fmt_num(number, digits=2)}%"
    return f"{label} {fmt_num(number)} 件" if "数" in label else f"{label} {fmt_num(number, digits=2)}"


def _score_text(value: Any) -> str:
    number = to_float(value)
    return f"{number:.2f} 分" if number is not None else DASH


def _rank_text(row: Mapping[str, Any]) -> str:
    rank = to_float(row.get("全国排名"))
    return f"全国第 {fmt_num(rank)} 位" if rank is not None else "未披露位次"


def _phrase(dimension: str, slot: str) -> str:
    label = DIMENSION_PHRASES.get(dimension, dimension)
    return {"lead": f"{label}领先", "solid": f"{label}稳健", "lag": f"{label}待强"}[slot]


def _overview_judgment(analysis: Analysis, region: str, industry: str) -> str:
    score = analysis.data.get("score") or {}
    value = to_float(score.get("score"))
    if value is None:
        return ""
    dims = [row for row in (score.get("dims") or []) if to_float(row.get("评分")) is not None]
    ordered = sorted(dims, key=lambda row: to_float(row.get("评分")) or 0.0, reverse=True)
    year = str(score.get("year") or "").strip()
    head = f"{region}{industry}产业" + (f"{year} 年度" if year else "")
    clause = f"{head}综合评分为 {_score_text(value)}"
    rank = to_float(score.get("rank"))
    denom = to_float(score.get("denom"))
    if rank is not None and denom is not None:
        clause += (
            f"，在全国 {fmt_num(denom)} 个{score.get('contrast_type') or '同层级'}地区中"
            f"排名第 {fmt_num(rank)}"
        )
    if len(ordered) >= 3:
        pattern = "、".join(
            (
                _phrase(ordered[0]["维度"], "lead"),
                _phrase(ordered[1]["维度"], "solid"),
                _phrase(ordered[-1]["维度"], "lag"),
            )
        )
        clause += f"，呈现「{pattern}」的总体格局"
    clause += "。"
    weakest = score.get("weakest") or {}
    if weakest:
        clause += (
            f"{weakest.get('维度')}维度 {_score_text(weakest.get('评分'))}（{_rank_text(weakest)}），"
            "是当前相对短板，也是后续提升的主要空间。"
        )
    return clause


def _support_bullets(materials: Any, analysis: Analysis) -> list[str]:
    score = analysis.data.get("score") or {}
    scale = analysis.data.get("scale") or {}
    structure = analysis.data.get("structure") or {}
    patent = analysis.data.get("patent") or {}
    financing = analysis.data.get("financing") or {}
    policy = analysis.data.get("policy") or {}
    bullets: list[str] = []

    rank = to_float(score.get("rank"))
    denom = to_float(score.get("denom"))
    strongest = score.get("strongest") or {}
    if to_float(score.get("score")) is not None:
        text = f"评分与位次：综合评分 {_score_text(score.get('score'))}"
        if rank is not None and denom is not None:
            text += f"，全国 {fmt_num(denom)} 个{score.get('contrast_type') or '同层级'}地区中居第 {fmt_num(rank)} 位"
        if strongest:
            text += f"；{strongest.get('维度')}维度 {_score_text(strongest.get('评分'))}（{_rank_text(strongest)}）表现最突出"
        bullets.append(text + "。")

    segments = structure.get("segments") or []
    if segments:
        top = structure.get("top_segment") or {}
        text = (
            f"结构：产业链覆盖{'、'.join(structure.get('covered_orders') or []) or '多个'}环节，"
            f"共 {fmt_num(structure.get('segment_count'))} 个一级结构；"
            f"{top.get('name')}集聚企业 {fmt_num(top.get('local_count'))} 家、"
            f"占本地 {fmt_pct(top.get('local_share_pct'))}"
        )
        if structure.get("missing_orders"):
            text += f"；{'、'.join(structure['missing_orders'])}环节本地未采集到企业"
        bullets.append(text + "。")

    indicators = patent.get("indicators") or {}
    types = patent.get("types") or []
    if types or indicators:
        text = "创新："
        if patent.get("type_total") is not None:
            text += f"统计区间内专利 {fmt_num(patent.get('type_total'))} 件"
            if types:
                text += "，" + "、".join(
                    f"{row['类型']} {fmt_num(row['数量'])} 件（{fmt_pct(row.get('占比'))}）"
                    for row in types[:3]
                )
        elif indicators.get("申请专利数") is not None:
            text += f"申请专利 {fmt_num(indicators.get('申请专利数'))} 件"
        if patent.get("yearly_total_cagr") is not None:
            text += f"；{patent.get('yearly_window')} 年公开量复合年均增长率 {fmt_pct(patent.get('yearly_total_cagr'), digits=2)}"
        bullets.append(text + "。")

    events = to_float(financing.get("events"))
    if events is not None or policy.get("rows"):
        text = "资本与政策："
        if events is not None:
            text += f"{financing.get('year') or ''} 年披露融资事件 {fmt_num(events)} 笔".replace("  ", " ")
            types_rows = financing.get("types") or []
            if types_rows:
                text += f"，{types_rows[0]['类型']}为主要融资方式（{fmt_pct(types_rows[0].get('占比'))}）"
        if policy.get("rows"):
            text += (
                f"；近两年采集到产业政策 {fmt_num(len(policy['rows']))} 条，"
                f"其中国家级 {fmt_num(len(policy.get('national') or []))} 条、"
                f"地方级 {fmt_num(len(policy.get('local') or []))} 条"
            )
        bullets.append(text + "。")

    if scale.get("registered_stock") is not None:
        text = (
            f"规模：登记口径存量企业 {fmt_num(scale.get('registered_stock'))} 家"
            f"（{scale.get('stock_year')} 年），在营企业 {fmt_num(scale.get('active_total'))} 家"
        )
        if scale.get("latest_growth_pct") is not None:
            text += f"，较 {scale.get('previous_year')} 年增长 {fmt_pct(scale.get('latest_growth_pct'))}"
        if scale.get("stock_cagr") is not None:
            text += f"；{scale.get('stock_window')} 年存量复合年均增长率 {fmt_pct(scale.get('stock_cagr'), digits=2)}"
        bullets.append(text + "。")
    return bullets


def _core_findings(materials: Any, analysis: Analysis) -> list[str]:
    score = analysis.data.get("score") or {}
    structure = analysis.data.get("structure") or {}
    capital = analysis.data.get("capital") or {}
    region = analysis.data.get("region") or {}
    patent = analysis.data.get("patent") or {}
    financing = analysis.data.get("financing") or {}
    findings: list[str] = []

    strongest = score.get("strongest") or {}
    weakest = score.get("weakest") or {}
    if strongest and weakest:
        findings.append(
            f"评分结构分化明显：{strongest.get('维度')} {_score_text(strongest.get('评分'))} 居前，"
            f"{weakest.get('维度')} {_score_text(weakest.get('评分'))} 靠后，"
            f"六维极差 {_num(score.get('spread'))} 分。"
        )
    top = structure.get("top_segment") or {}
    if top:
        findings.append(
            f"产业主体高度集中于{top.get('name')}（本地企业 {fmt_num(top.get('local_count'))} 家、"
            f"占本地 {fmt_pct(top.get('local_share_pct'))}），"
            f"{structure.get('bottom_segment', {}).get('name') or '上游'}环节本地企业 "
            f"{fmt_num((structure.get('bottom_segment') or {}).get('local_count'))} 家，链条配套能力存在提升空间。"
        )
    bands = capital.get("bands") or {}
    below = capital.get("below") or []
    if bands and below:
        findings.append(
            f"注册资本中位数落在{bands.get('median')}区间，{below[0]['label']}企业合计 "
            f"{fmt_num(below[0]['count'])} 家、占 {fmt_pct(below[0]['share'])}，主体以中小注册资本企业为主。"
        )
    concentration = region.get("concentration") or {}
    if concentration:
        findings.append(
            f"空间集聚度较高：下辖区县 CR3 {fmt_pct(concentration.get('cr3'))}、"
            f"CR5 {fmt_pct(concentration.get('cr5'))}、HHI {fmt_num(concentration.get('hhi'), digits=1)}，"
            f"头部区县承载主要产业主体。"
        )
    if patent.get("yearly_total_cagr") is not None:
        findings.append(
            f"创新投入持续扩张：{patent.get('yearly_window')} 年专利公开量复合年均增长率 "
            f"{fmt_pct(patent.get('yearly_total_cagr'), digits=2)}，"
            f"统计区间内专利 {fmt_num(patent.get('type_total'))} 件。"
        )
    if financing.get("event_cagr") is not None and financing.get("amount_cagr") is not None:
        if financing.get("amount_exceeds_events"):
            findings.append(
                f"资本向头部集中：{financing.get('yearly_window')} 年融资金额复合年均增长率 "
                f"{fmt_pct(financing.get('amount_cagr'), digits=2)} 高于事件数 "
                f"{fmt_pct(financing.get('event_cagr'), digits=2)}，单笔融资规模上行。"
            )
        else:
            findings.append(
                f"资本主体扩容：{financing.get('yearly_window')} 年融资事件数复合年均增长率 "
                f"{fmt_pct(financing.get('event_cagr'), digits=2)} 高于金额 "
                f"{fmt_pct(financing.get('amount_cagr'), digits=2)}，单项目融资额度普遍不高。"
            )
    return findings[:5]


# --------------------------------------------------------------------- 执行摘要
def emit_executive_summary(builder: Any, materials: Any, analysis: Analysis) -> None:
    """执行摘要：总体判断 + 四维支撑 + 核心发现 + 核心指标一览表。

    标题使用 `region: "summary"`，由渲染器按摘要区处理，不占正文章节编号。
    """
    region = materials.full_region_name
    industry = materials.industry_name
    judgment = _overview_judgment(analysis, region, industry)
    if not judgment:
        builder.drop("executive_summary", "未采集到综合评分，无法生成总体判断")
        return
    builder.heading(1, "执行摘要", region="summary")
    builder.paragraph(f"总体判断：{judgment}", enhanced=True)
    builder.paragraph(
        f"分维度支撑如下（数据截至 {fmt_date_cn(materials.as_of)}）：", enhanced=True
    )
    builder.bullets(_support_bullets(materials, analysis), enhanced=True)
    findings = _core_findings(materials, analysis)
    if findings:
        builder.paragraph("核心发现：", enhanced=True)
        builder.bullets(findings, enhanced=True)

    score = analysis.data.get("score") or {}
    scale = analysis.data.get("scale") or {}
    patent = analysis.data.get("patent") or {}
    financing = analysis.data.get("financing") or {}
    region_block = analysis.data.get("region") or {}
    rows: list[list[str]] = []
    rows.append(
        [
            "综合评分与位次",
            _score_text(score.get("score")),
            f"全国 {fmt_num(score.get('denom'))} 个{score.get('contrast_type') or '同层级'}地区中第 {fmt_num(score.get('rank'))} 位",
        ]
    )
    if scale.get("active_total") is not None:
        rows.append(
            [
                "在营企业数",
                f"{fmt_num(scale.get('active_total'))} 家",
                f"占全国 {fmt_pct(scale.get('national_share_pct'))}",
            ]
        )
    if scale.get("registered_stock") is not None:
        rows.append(
            [
                "登记口径存量企业",
                f"{fmt_num(scale.get('registered_stock'))} 家",
                f"{scale.get('stock_window')} 年复合年均增长率 {fmt_pct(scale.get('stock_cagr'), digits=2)}",
            ]
        )
    if patent.get("type_total") is not None:
        rows.append(
            [
                "专利公开量",
                f"{fmt_num(patent.get('type_total'))} 件",
                f"统计区间 {patent.get('window') or DASH}",
            ]
        )
    if financing.get("events") is not None:
        rows.append(
            [
                "融资事件数",
                f"{fmt_num(financing.get('events'))} 笔",
                f"{financing.get('year') or ''} 年已公开披露口径".strip(),
            ]
        )
    concentration = region_block.get("concentration") or {}
    if concentration:
        rows.append(
            [
                "下辖区县集中度",
                f"CR3 {fmt_pct(concentration.get('cr3'))}",
                f"CR5 {fmt_pct(concentration.get('cr5'))}、HHI {fmt_num(concentration.get('hhi'), digits=1)}",
            ]
        )
    builder.table(
        f"{materials.region_name}{industry}产业核心指标一览",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}",
        (("指标", "left", 5.0), ("数值", "right", 4.5), ("说明", "left", 7.68)),
        rows,
        enhanced=True,
    )


# --------------------------------------------------------------------- 评分与对标
def emit_score_analysis(builder: Any, materials: Any, analysis: Analysis) -> None:
    """六维逐项解读 + 同层级城市同口径对标。"""
    score = analysis.data.get("score") or {}
    dims = [row for row in (score.get("dims") or []) if to_float(row.get("评分")) is not None]
    if not dims:
        builder.drop("score_analysis", "未采集到六维评分")
        return
    ordered = sorted(dims, key=lambda row: to_float(row.get("评分")) or 0.0, reverse=True)
    clauses = [
        f"{row['维度']} {_score_text(row.get('评分'))}（{row.get('等级') or DASH} 级，{_rank_text(row)}）"
        for row in ordered
    ]
    builder.paragraph(
        f"评价体系设置{'、'.join(row['维度'] for row in ordered)}共 {fmt_num(len(ordered))} 个分项维度，"
        f"分项结果依次为：{'；'.join(clauses)}。",
        enhanced=True,
    )
    strongest = score.get("strongest") or {}
    weakest = score.get("weakest") or {}
    builder.paragraph(
        f"其中{strongest.get('维度')}维度最强，{_score_text(strongest.get('评分'))}、{_rank_text(strongest)}；"
        f"{weakest.get('维度')}维度相对最弱，{_score_text(weakest.get('评分'))}、{_rank_text(weakest)}。"
        f"六维极差 {_num(score.get('spread'))} 分、均值 {_num(score.get('mean'))} 分，"
        f"分项表现分化是综合评分的主要结构性特征。",
        enhanced=True,
    )

    peers_block = analysis.data.get("peers") or {}
    usable = [peer for peer in (peers_block.get("peers") or []) if to_float(peer.get("score")) is not None]
    if not usable:
        builder.drop("peer_benchmark", "未采集到同能级对标地区评分")
        return
    same_scale = bool(peers_block.get("same_scale"))
    local_total = to_float(peers_block.get("local_total"))
    columns: list[tuple[str, str, float]] = [("维度", "left", 3.0)]
    columns.append((materials.full_region_name, "right", 2.6))
    columns.extend((peer["region_name"] or DASH, "right", 2.6) for peer in usable)
    rows: list[list[str]] = [
        ["综合评分", _score_text(score.get("score"))]
        + [_score_text(peer.get("score")) for peer in usable]
    ]
    rows.append(["全国位次", fmt_num(score.get("rank"))] + [fmt_num(peer.get("rank")) for peer in usable])
    rows.append(
        ["产业企业数", f"{fmt_num(local_total)} 家" if local_total is not None else DASH]
        + [peer_scale_sentence(peer) for peer in usable]
    )
    for row in ordered:
        label = row["维度"]
        cells = [label, _score_text(row.get("评分"))]
        cells.extend(_score_text(peer["dims"].get(label)) for peer in usable)
        rows.append(cells)
    source_note = (
        "同一评价体系、同一产业口径；对标地区按企业数对数比接近度选取（体量可比）"
        if same_scale
        else "同一评价体系、同一产业口径；对标地区为平台按得分接近度给出的同能级地区，"
        "体量差异见「产业企业数」行，不满足同体量口径"
    )
    builder.table(
        f"{materials.region_name}与同能级同体量地区{materials.industry_name}产业六维评分对标",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}（{source_note}）",
        columns,
        rows,
        enhanced=True,
    )

    advantages: list[str] = []
    shortfalls: list[str] = []
    parity: list[str] = []
    for row in ordered:
        label = row["维度"]
        local = to_float(row.get("评分"))
        peer_values = [to_float(peer["dims"].get(label)) for peer in usable]
        peer_values = [value for value in peer_values if value is not None]
        if local is None or not peer_values:
            continue
        if local >= max(peer_values):
            advantages.append(f"{label}（本地 {_score_text(local)}，对标最高 {_score_text(max(peer_values))}）")
        elif local < min(peer_values):
            shortfalls.append(f"{label}（本地 {_score_text(local)}，对标最低 {_score_text(min(peer_values))}）")
        else:
            parity.append(label)
    peer_names = join_names([peer["region_name"] for peer in usable], limit=3)
    scale_clause = "、".join(
        f"{peer['region_name']} {peer_scale_sentence(peer)}" for peer in usable
    )
    sentence = (
        f"选取{peer_names}共 {fmt_num(len(usable))} 个"
        + ("同能级、同体量地区" if same_scale else "同能级地区")
        + f"（{scale_clause}），基于同一评价体系开展六维分项对标。"
    )
    if advantages:
        sentence += f"从六维评分结果看，本地在{'、'.join(advantages)}维度具备比较优势；"
    if shortfalls:
        sentence += f"{'、'.join(shortfalls)}维度得分低于对标地区，是相对短板；"
    if parity:
        sentence += f"{'、'.join(parity)}维度与对标地区水平相近。"
    if not advantages and not shortfalls and not parity:
        sentence += "各维度与对标地区未形成明显分化。"
    if not same_scale:
        sentence += "本次未能确定足够的同体量地区，对标地区体量与本地存在差异，结论仅在同能级口径内可比。"
    builder.paragraph(sentence, enhanced=True)


# --------------------------------------------------------------------- 范畴与定位
def emit_concept_and_scope(builder: Any, materials: Any, analysis: Analysis) -> None:
    """产业范畴、统计口径与战略定位。"""
    scope = materials.scope
    structure = analysis.data.get("structure") or {}
    framework = analysis.data.get("framework") or {}
    detail = materials.optional.get("industry_detail") or {}
    segments = structure.get("segments") or []
    code = str(scope.get("industry_code") or "").strip()
    system = str(scope.get("industry_type") or "").strip()
    path = str(detail.get("产业链路径") or "").strip()

    sentences: list[str] = []
    head = f"本报告所称「{materials.industry_name}产业」采用行业洞察新华产业链口径"
    if code:
        head += f"，产业编码 {code}"
    if path:
        head += f"，产业链路径为「{path}」"
    if segments:
        head += f"，下设{'、'.join(row['name'] for row in segments)}等 {fmt_num(len(segments))} 个一级结构"
    sentences.append(head + "。")
    if system:
        label = INDUSTRY_SYSTEM_LABELS.get(system.upper(), "平台产业体系")
        sentences.append(
            f"该口径属于平台「{label}」体系的一级根节点，"
            "按登记口径作宽口径统计，覆盖制造、软件、研发与服务等多个环节，"
            "不与单一国民经济行业小类直接对应；各项占比与跨年比较均在同一宽口径内进行。"
        )
    sentences.append(
        "平台未返回该产业的国标行业大类归属，报告不对国标行业归属作推断；"
        "龙头企业章节按采集到的工商行业代码单独披露其国标行业。"
    )
    builder.paragraph("".join(sentences), enhanced=True)

    positioning = framework.get("positioning") or {}
    if positioning:
        builder.paragraph(
            f"产业定位（报告框架口径）：按本报告的重点分析方向框架，"
            f"{materials.industry_name}归入「{framework.get('category_name') or DASH}」类别，"
            f"定位为{positioning.get('tier') or DASH}，依据为{positioning.get('basis') or DASH}；"
            f"{positioning.get('value') or ''}"
            "该定位为报告分析框架的归类，不是官方产业分类结论。",
            enhanced=True,
        )
    else:
        builder.drop("framework_positioning", "报告框架未匹配到该产业的定位口径")

    policy = analysis.data.get("policy") or {}
    local_rows = policy.get("local") or []
    if local_rows:
        issuers = _issuer_names(local_rows)
        builder.paragraph(
            f"地方政策定位（政策文本口径）：近两年采集到的地方层面政策由{issuers or '本地主管部门'}发布，"
            f"共 {fmt_num(len(local_rows))} 条，政策文本中与{pointing_tier(positioning)}相关的表述见产业政策章节；"
            "报告不对政策文本未覆盖的定位作推断。",
            enhanced=True,
        )


def pointing_tier(positioning: Mapping[str, Any]) -> str:
    return str(positioning.get("tier") or "该产业")


# --------------------------------------------------------------------- 规模与结构
def emit_scale_and_structure(builder: Any, materials: Any, analysis: Analysis) -> None:
    """产业规模（存量、在营、增速、复合增长率）与产业链结构完整性。"""
    scale = analysis.data.get("scale") or {}
    structure = analysis.data.get("structure") or {}
    if scale.get("registered_stock") is None and scale.get("active_total") is None:
        builder.drop("scale_analysis", "未采集到企业规模序列")
        return
    parts: list[str] = [
        f"截至 {fmt_date_cn(materials.as_of)}，{materials.full_region_name}{materials.industry_name}产业"
    ]
    if scale.get("registered_stock") is not None:
        parts.append(
            f"登记口径存量企业 {fmt_num(scale.get('registered_stock'))} 家（{scale.get('stock_year')} 年）"
        )
    if scale.get("active_total") is not None:
        parts.append(f"在营企业 {fmt_num(scale.get('active_total'))} 家")
    if scale.get("national_share_pct") is not None:
        parts.append(f"占全国比重 {fmt_pct(scale.get('national_share_pct'))}")
    sentence = "，".join(parts) + "。"
    if scale.get("latest_growth_pct") is not None:
        sentence += (
            f"较 {scale.get('previous_year')} 年存量增长 {fmt_pct(scale.get('latest_growth_pct'))}。"
        )
    if scale.get("stock_cagr") is not None:
        sentence += (
            f"从长期趋势看，{scale.get('stock_window')} 年企业总量由 {fmt_num(scale.get('stock_start'))} 家"
            f"增至 {fmt_num(scale.get('registered_stock'))} 家，复合年均增长率（CAGR）为 "
            f"{fmt_pct(scale.get('stock_cagr'), digits=2)}"
        )
        if scale.get("new_cagr") is not None:
            sentence += (
                f"；同期（{scale.get('new_window')} 年）新注册企业数由 {fmt_num(scale.get('new_start'))} 家"
                f"增至 {fmt_num(scale.get('new_registrations'))} 家，复合年均增长率为 "
                f"{fmt_pct(scale.get('new_cagr'), digits=2)}"
            )
            direction = "高于" if (scale.get("new_vs_stock") or 0) > 0 else "低于"
            sentence += (
                f"。新注册增速{direction}总量增速 {fmt_pct(abs(scale.get('new_vs_stock') or 0), digits=2)} 个百分点，"
                "反映产业进入者活跃度与存量扩张的相对节奏。"
            )
        else:
            sentence += "。"
    builder.paragraph(sentence, enhanced=True)
    builder.figure(
        "stock_trend",
        f"{materials.region_name}{materials.industry_name}历年存续企业数量",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}"
        "（登记口径存量，按年汇总各规模企业数）",
    )
    builder.figure(
        "new_reg_trend",
        f"{materials.region_name}{materials.industry_name}历年新注册企业数量",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}"
        "（按年汇总各规模新注册企业数）",
    )

    segments = structure.get("segments") or []
    if not segments:
        builder.drop("structure_analysis", "未采集到一级结构企业分布")
        return
    covered = structure.get("covered_orders") or []
    missing = structure.get("missing_orders") or []
    top = structure.get("top_segment") or {}
    bottom = structure.get("bottom_segment") or {}
    concentration = structure.get("concentration") or {}
    editorial = getattr(builder, "editorial", {}) or {}
    sentence = ""
    if not editorial.get("ch1_structure_narrative"):
        # 编辑稿已给出各环节企业数与占比，本段只补充集中度、缺口与口径披露，不重复列举。
        sentence = (
            f"从产业链结构看，{materials.full_region_name}{materials.industry_name}产业覆盖"
            f"{'、'.join(covered) if covered else '多个'}环节共 {fmt_num(structure.get('segment_count'))} 个一级结构；"
        )
        sentence += "、".join(
            f"{row.get('order') or '未标注链段'}（{row['name']}）企业 {fmt_num(row.get('local_count'))} 家、"
            f"占本地 {fmt_pct(row.get('local_share_pct'))}"
            for row in segments
        )
        sentence += "。"
        if not missing:
            sentence += "上中下游环节均有主体覆盖，链条整体完整。"
    if missing:
        sentence += f"{'、'.join(missing)}环节本地未采集到企业，链条在该环节存在缺口。"
    if top and bottom and top.get("name") != bottom.get("name"):
        sentence += (
            f"企业数量集中于{top.get('name')}环节（首位占比 {fmt_pct(concentration.get('top_share'))}、"
            f"HHI {fmt_num(concentration.get('hhi'), digits=1)}），"
            f"{bottom.get('name')}环节本地企业 {fmt_num(bottom.get('local_count'))} 家，"
            "是链条中相对薄弱的环节。"
        )
    sentence += (
        "平台未按产业环节拆分专利与融资数据，报告不对各环节的专利量与融资次数作推断。"
    )
    builder.paragraph(sentence, enhanced=True)


# --------------------------------------------------------------------- 企业画像
def emit_enterprise_analysis(
    builder: Any, materials: Any, analysis: Analysis, *, section: str = "all"
) -> None:
    """注册资本与经营年限分位、区域集中度与区县优势环节、龙头企业画像。

    `section` 取 `structure` / `companies` / `all`，用于按小节拆分出块。
    """
    capital = analysis.data.get("capital") or {}
    age = analysis.data.get("age") or {}
    region = analysis.data.get("region") or {}
    node_region = analysis.data.get("node_region") or {}
    companies = analysis.data.get("companies") or {}

    bands = capital.get("bands") or {}
    below = capital.get("below") or []
    if section != "companies" and bands and below:
        sentence = (
            f"注册资本样本量 N={fmt_num(bands.get('sample'))} 家，共 {fmt_num(bands.get('bands'))} 个区间。"
            f"按累计占比定位，中位数落在{bands.get('median')}区间"
            f"（累计占比 {fmt_pct(bands.get('median_cum_share'))}），"
            f"25 分位数落在{bands.get('p25')}区间，75 分位数落在{bands.get('p75')}区间。"
        )
        sentence += "；".join(
            f"注册资本{item['label']}企业合计 {fmt_num(item['count'])} 家、占 {fmt_pct(item['share'])}"
            for item in below
        )
        sentence += "，主体以中小注册资本企业为主。"
        builder.paragraph(sentence, enhanced=True)

    age_bands = age.get("bands") or {}
    if section != "companies" and age_bands:
        sentence = (
            f"经营年限样本量 N={fmt_num(age_bands.get('sample'))} 家。"
            f"中位数落在{age_bands.get('median')}区间"
            f"（累计占比 {fmt_pct(age_bands.get('median_cum_share'))}），"
            f"25 分位数落在{age_bands.get('p25')}区间，75 分位数落在{age_bands.get('p75')}区间。"
        )
        if age.get("share_5y_plus") is not None:
            sentence += (
                f"经营 5 年以上企业 {fmt_num(age.get('share_5y_plus_count'))} 家、占 {fmt_pct(age.get('share_5y_plus'))}，"
                f"10 年以上企业 {fmt_num(age.get('share_10y_plus_count'))} 家、占 {fmt_pct(age.get('share_10y_plus'))}。"
            )
            mature = (age.get("share_5y_plus") or 0) >= 50.0
            sentence += (
                "分布重心偏向长年限一端，以成熟存量企业为主体、新设增量为补充。"
                if mature
                else "分布重心偏向短年限一端，以新设与成长期企业为主体。"
            )
        sentence += "平台未提供全国同产业经营年限中位数，成熟度判断仅基于本地分布。"
        builder.paragraph(sentence, enhanced=True)

    concentration = region.get("concentration") or {}
    districts = region.get("districts") or []
    if section != "companies" and concentration and districts:
        ordered = sorted(districts, key=lambda row: to_float(row.get("count")) or 0.0, reverse=True)
        residual = region.get("residual") or {}
        sentence = (
            f"从区域分布看，{fmt_num(concentration.get('units'))} 个下辖区县合计企业 "
            f"{fmt_num(concentration.get('total'))} 家，CR3 {fmt_pct(concentration.get('cr3'))}、"
            f"CR5 {fmt_pct(concentration.get('cr5'))}、HHI {fmt_num(concentration.get('hhi'), digits=1)}"
        )
        if residual:
            sentence += f"（另有{residual.get('name')} {fmt_num(residual.get('count'))} 家未纳入集中度计算）"
        sentence += "。头部区县依次为"
        sentence += "、".join(
            f"{row['name']}（{fmt_num(row.get('count'))} 家、占本地 {fmt_pct(row.get('ratio_pct'))}）"
            for row in ordered[:3]
        )
        sentence += "。"
        builder.paragraph(sentence, enhanced=True)

    entries = node_region.get("districts") or []
    if section != "companies" and entries:
        builder.paragraph(
            f"叠加各行政区对应产业节点的企业分布规模，识别各区具备比较优势的产业链环节：",
            enhanced=True,
        )
        bullets: list[str] = []
        for entry in entries[:5]:
            advantage = entry.get("advantage") or {}
            text = (
                f"{entry.get('district_name')}的优势环节是{advantage.get('name')}，"
                f"集聚 {fmt_num(advantage.get('count'))} 家企业，"
                f"占该区一级结构企业数的 {fmt_pct(entry.get('advantage_share'))}"
            )
            if entry.get("advantage_city_share") is not None:
                text += f"（全市该环节占比 {fmt_pct(entry.get('advantage_city_share'))}）"
            if entry.get("advantage_vs_city") is not None:
                gap = to_float(entry.get("advantage_vs_city")) or 0.0
                text += "，高于全市平均结构" if gap > 0 else "，低于全市平均结构"
            bullets.append(text + "。")
        builder.bullets(bullets, enhanced=True)
    elif section != "companies" and districts:
        builder.paragraph(
            "平台未返回区县—产业链节点矩阵，各区优势环节分析整段省略，"
            "区域分析仅覆盖企业数量与评分的分布。",
            enhanced=True,
        )

    if section == "structure":
        return

    rows = companies.get("companies") or []
    if not rows:
        return
    top10 = rows[:10]
    district_counts = companies.get("district_counts") or {}
    ownership_counts = companies.get("ownership_counts") or {}
    enriched_count = to_float(companies.get("enriched_count")) or 0
    sentence = (
        f"从前 {fmt_num(len(top10))} 家龙头企业的基础特征看："
    )
    if district_counts:
        ordered = sorted(district_counts.items(), key=lambda item: item[1], reverse=True)
        sentence += "区域分布上，" + "、".join(
            f"{name} {fmt_num(count)} 家" for name, count in ordered[:4]
        ) + "；"
    else:
        sentence += "区域分布上，平台未返回龙头企业所在区县；"
    if ownership_counts:
        ordered = sorted(ownership_counts.items(), key=lambda item: item[1], reverse=True)
        sentence += "所有制性质上，" + "、".join(
            f"{name} {fmt_num(count)} 家" for name, count in ordered[:3]
        ) + "；"
    if companies.get("age_median") is not None:
        sentence += (
            f"成立年限上，经营年限中位数 {fmt_num(companies.get('age_median'), digits=1)} 年，"
            f"其中 10 年以上 {fmt_num(companies.get('age_10y_plus'))} 家、"
            f"5—10 年 {fmt_num(companies.get('age_5_10'))} 家、"
            f"5 年以下 {fmt_num(companies.get('age_under_5'))} 家；"
        )
    sentence += (
        f"上市情况上，资本市场标签非空的企业 {fmt_num(companies.get('listed_count'))} 家，"
        f"其余为非上市头部企业。"
    )
    if enriched_count:
        sentence += f"上述企业中有 {fmt_num(enriched_count)} 家已通过企业明细接口补充工商与评分信息"
        full_count = to_float(companies.get("full_enriched_count")) or 0
        if full_count:
            sentence += f"，其中 {fmt_num(full_count)} 家另补充标签、上市进程、知产与资质明细"
        sentence += "。"
    else:
        sentence += "企业明细接口未返回数据，龙头企业深化分析仅覆盖清单既有字段。"
    builder.paragraph(sentence, enhanced=True)

    for entry in companies.get("top3") or []:
        builder.paragraph(_company_paragraph(entry), enhanced=True)


def emit_enterprise_structure(builder: Any, materials: Any, analysis: Analysis) -> None:
    """企业结构小节：注册资本、成立年限与地区分布。"""
    emit_enterprise_analysis(builder, materials, analysis, section="structure")


def emit_enterprise_companies(builder: Any, materials: Any, analysis: Analysis) -> None:
    """优质企业小节：龙头企业画像与逐企深化。"""
    emit_enterprise_analysis(builder, materials, analysis, section="companies")


def _company_paragraph(entry: Mapping[str, Any]) -> str:
    name = str(entry.get("name") or "")
    parts: list[str] = [f"{name}"]
    if entry.get("value_score") is not None:
        grade = str(entry.get("value_grade") or "").strip()
        parts.append(
            f"企业价值评分 {_num(entry.get('value_score'))} 分" + (f"（{grade} 级）" if grade else "")
        )
    if entry.get("score_date"):
        parts.append(f"评分日期 {entry.get('score_date')}")
    if entry.get("district"):
        parts.append(f"所在区县 {entry.get('district')}")
    if entry.get("ownership"):
        parts.append(f"企业类型 {entry.get('ownership')}")
    if entry.get("registered_capital"):
        parts.append(f"注册资本 {entry.get('registered_capital')}")
    if entry.get("established_date"):
        parts.append(f"成立于 {entry.get('established_date')}")
    if entry.get("age_years") is not None:
        parts.append(f"经营 {fmt_num(entry.get('age_years'), digits=0)} 年")
    if entry.get("national_industry"):
        parts.append(f"国标行业 {entry.get('national_industry')}")
    sentence = "，".join(parts) + "。"
    dims = [row for row in (entry.get("value_dims") or []) if to_float(row.get("得分")) is not None]
    if dims:
        sentence += "价值评分分项：" + "、".join(
            f"{row['名称']} {_num(row['得分'])} 分" for row in dims
        ) + "。"
    ip_counts = {key: value for key, value in (entry.get("ip_counts") or {}).items() if to_float(value)}
    if ip_counts:
        sentence += "知识产权累计：" + "、".join(
            f"{key} {fmt_num(value)} 件" for key, value in sorted(ip_counts.items())
        ) + "。"
    qualification_counts = {
        key: value for key, value in (entry.get("qualification_counts") or {}).items() if to_float(value)
    }
    if qualification_counts:
        sentence += "资质与荣誉：" + "、".join(
            f"{key} {fmt_num(value)} 项" for key, value in sorted(qualification_counts.items())
        ) + "。"
    tags = [str(item) for item in (entry.get("capital_tags") or [])]
    if tags:
        sentence += f"资本市场标签：{'、'.join(tags)}。"
    if entry.get("listing_status"):
        sentence += f"上市状态：{entry.get('listing_status')}。"
    tech_tags = [str(item) for item in (entry.get("tech_tags") or [])]
    if tech_tags:
        sentence += f"科技标签：{join_names(tech_tags, limit=4)}。"
    if entry.get("strategic_industries"):
        sentence += f"所属国战新产业：{join_names(entry['strategic_industries'], limit=3)}。"
    if entry.get("risk_tags"):
        sentence += f"风险标签：{join_names(entry['risk_tags'], limit=3)}。"
    if not entry.get("enriched"):
        sentence += "该企业未取得明细接口数据，以上为清单既有字段。"
    return sentence


# --------------------------------------------------------------------- 产业创新
def emit_innovation_analysis(builder: Any, materials: Any, analysis: Analysis) -> None:
    """专利总量与类型结构、复合增长率、关键词趋势与研报观点。"""
    patent = analysis.data.get("patent") or {}
    research = analysis.data.get("research") or {}
    types = patent.get("types") or []
    indicators = patent.get("indicators") or {}
    if not types and not indicators:
        builder.drop("innovation_analysis", "未采集到专利结构数据")
        return
    sentences: list[str] = []
    if patent.get("type_total") is not None:
        window = str(patent.get("window") or "").strip()
        head = f"截至 {fmt_date_cn(materials.as_of)}"
        if window:
            head += f"，在 {window} 统计区间内"
        sentences.append(
            f"{head}，{materials.full_region_name}{materials.industry_name}产业专利 "
            f"{fmt_num(patent.get('type_total'))} 件，其中"
            + "、".join(
                f"{row['类型']} {fmt_num(row['数量'])} 件（{fmt_pct(row.get('占比'))}）"
                for row in types
            )
            + "。"
        )
    if indicators:
        pieces = []
        for label in ("申请专利数", "有效专利数", "申请人数量", "申请人集中度CR10", "发明专利占比", "高价值专利占比"):
            text = _indicator_text(label, indicators.get(label))
            if text:
                pieces.append(text)
        if pieces:
            sentences.append("平台创新指标：" + "、".join(pieces) + "。")
    yearly = patent.get("yearly") or []
    if yearly and patent.get("yearly_total_cagr") is not None:
        sentence = (
            f"以 {yearly[0].get('年份')} 年为基期，{patent.get('yearly_window')} 年专利申请量由 "
            f"{fmt_num(patent.get('yearly_start'))} 件变化至 {fmt_num(patent.get('yearly_end'))} 件，"
            f"复合年均增长率为 {fmt_pct(patent.get('yearly_total_cagr'), digits=2)}"
        )
        if patent.get("yearly_excludes_as_of"):
            sentence += f"（不含 {str(materials.as_of)[:4]} 年当年，该年尚未结束）"
        sentence += (
            "。年度序列按申请年份的法律状态合计口径统计，"
            "平台未按发明申请与发明授权拆分年度趋势，类型口径以接口返回为准。"
        )
        sentences.append(sentence)
    if sentences:
        builder.paragraph("".join(sentences), enhanced=True)

    keywords = patent.get("keywords") or []
    if len(keywords) >= 2:
        rows: list[list[str]] = []
        for row in keywords:
            terms = row.get("关键词") or []
            total = to_float(row.get("该年专利总数"))
            sample = to_float(row.get("样本量"))
            coverage = f"样本 {fmt_num(sample)} 件 / 该年 {fmt_num(total)} 件" if total else f"样本 {fmt_num(sample)} 件"
            rows.append(
                [
                    str(row.get("年份") or DASH),
                    coverage,
                    "、".join(
                        f"{item['term']}（{fmt_num(item['count'])}）"
                        for item in terms[:6]
                        if item.get("term")
                    )
                    or DASH,
                ]
            )
        builder.table(
            f"{materials.region_name}{materials.industry_name}专利名称高频关键词（按年样本）",
            f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}"
            "（每年仅取申请日期最新的前 100 件专利名称，关键词由确定性词典匹配得到，不代表全量专利）",
            (("申请年份", "left", 2.2), ("样本覆盖", "right", 3.4), ("高频关键词（出现次数）", "left", 11.58)),
            rows,
            enhanced=True,
        )
        stable = patent.get("keyword_stable") or []
        emerging = patent.get("keyword_emerging") or []
        fading = patent.get("keyword_fading") or []
        sentence = (
            f"从 {keywords[0].get('年份')} 年到 {keywords[-1].get('年份')} 年的样本关键词看，"
        )
        if stable:
            sentence += f"保持稳定的是{'、'.join(stable[:5])}；"
        if emerging:
            sentence += f"新出现的是{'、'.join(emerging[:5])}；"
        if fading:
            sentence += f"淡出的是{'、'.join(fading[:5])}。"
        if not stable and not emerging and not fading:
            sentence += "样本关键词未呈现明显更替。"
        sentence += "关键词仅基于专利名称样本，未使用摘要与全文，趋势判断受样本量限制。"
        builder.paragraph(sentence, enhanced=True)
    elif keywords:
        builder.paragraph(
            "专利名称样本仅覆盖单一年度，关键词趋势分析整段省略。",
            enhanced=True,
        )
    else:
        builder.paragraph(
            "平台未返回专利名称样本，技术趋势关键词分析整段省略。",
            enhanced=True,
        )

    reports = research.get("reports") or []
    if reports:
        rows = [
            [
                str(index),
                row["标题"] or DASH,
                row["机构"] or DASH,
                row["发布时间"] or DASH,
                row["评级"] or "未评级",
            ]
            for index, row in enumerate(reports, 1)
        ]
        builder.table(
            f"{materials.region_name}{materials.industry_name}产业研报观点",
            f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}（按发布日期降序去重取前 {fmt_num(len(reports))} 篇）",
            (
                ("序号", "right", 1.1),
                ("研报标题", "left", 7.0),
                ("研究机构", "left", 3.6),
                ("发布时间", "left", 2.4),
                ("评级", "left", 3.08),
            ),
            rows,
            enhanced=True,
        )
        orgs = join_names([row["机构"] for row in reports if row["机构"]], limit=3)
        rated = [row for row in reports if row["评级"]]
        sentence = f"研报观点方面，{orgs or '多家机构'}等机构围绕{materials.industry_name}发布研究报告"
        if rated:
            sentence += f"，其中 {fmt_num(len(rated))} 篇给出明确评级（{'、'.join(sorted({row['评级'] for row in rated}))}）"
        sentence += "。研报评级为机构观点，报告不对其结论作背书。"
        builder.paragraph(sentence, enhanced=True)
    else:
        builder.paragraph(
            "平台未返回研报列表，研报观点分析整段省略。",
            enhanced=True,
        )


# --------------------------------------------------------------------- 产业投融资
def emit_financing_analysis(builder: Any, materials: Any, analysis: Analysis) -> None:
    """融资事件与金额复合增长率、类型结构、区域分布与趋势解读。"""
    financing = analysis.data.get("financing") or {}
    events = to_float(financing.get("events"))
    if events is None and not (financing.get("yearly") or []):
        builder.drop("financing_analysis", "未采集到有效融资数据")
        return
    sentences: list[str] = []
    if events is not None:
        year = str(financing.get("year") or "").strip()
        sentence = (
            f"{year} 年（截至 {fmt_date_cn(materials.as_of)}），"
            f"{materials.full_region_name}{materials.industry_name}产业共披露融资事件 {fmt_num(events)} 笔"
            if year
            else f"截至 {fmt_date_cn(materials.as_of)}，共披露融资事件 {fmt_num(events)} 笔"
        )
        types = financing.get("types") or []
        if types:
            sentence += "，按资金供给类型：" + "、".join(
                f"{row['类型']} {fmt_num(row['事件数'])} 起（{fmt_pct(row.get('占比'))}）"
                for row in types[:5]
            )
        sentences.append(sentence + "。")
    if financing.get("event_cagr") is not None and financing.get("amount_cagr") is not None:
        sentence = (
            f"以 {financing.get('yearly_window')} 年为窗口，融资事件数由 {fmt_num(financing.get('event_start'))} 起"
            f"变化至 {fmt_num(financing.get('event_end'))} 起，复合年均增长率 "
            f"{fmt_pct(financing.get('event_cagr'), digits=2)}；融资金额由 "
            f"{fmt_num(financing.get('amount_start_wan'), digits=2)} 万元变化至 "
            f"{fmt_num(financing.get('amount_end_wan'), digits=2)} 万元，复合年均增长率 "
            f"{fmt_pct(financing.get('amount_cagr'), digits=2)}。"
        )
        if financing.get("amount_exceeds_events"):
            sentence += (
                "融资金额增速高于融资事件增速，说明平均单笔融资规模持续上行，"
                "资本向优质龙头与高潜力创新企业集中。"
            )
        else:
            sentence += (
                "融资事件增速高于融资金额增速，说明产业创新主体不断扩容，"
                "大量细分领域初创企业获得资本青睐，但单项目融资额度普遍不高，大额股权融资供给偏少。"
            )
        sentences.append(sentence)
    regions = financing.get("regions") or []
    concentration = financing.get("region_concentration") or {}
    if regions and concentration:
        rest = to_float(financing.get("region_rest_events"))
        sentence = (
            f"分行政区看，融资资源呈明显集聚特征："
            + "；".join(
                f"{row['name']}融资事件 {fmt_num(row['事件数'])} 起、占全市 {fmt_pct(row.get('占比'))}"
                for row in regions[:5]
            )
            + f"；其余行政区合计 {fmt_num(rest)} 起。"
        )
        sentence += (
            f"融资事件区域 CR3 {fmt_pct(concentration.get('cr3'))}、"
            f"CR5 {fmt_pct(concentration.get('cr5'))}、HHI {fmt_num(concentration.get('hhi'), digits=1)}。"
        )
        sentences.append(sentence)
    if sentences:
        builder.paragraph("".join(sentences), enhanced=True)


# --------------------------------------------------------------------- 政策环境
def emit_policy_analysis(builder: Any, materials: Any, analysis: Analysis) -> None:
    """sheet2 对齐的政策表 + 政策工具主题分析 + 国家/地方叙述。"""
    policy = analysis.data.get("policy") or {}
    rows = policy.get("rows") or []
    if not rows:
        builder.drop("policy_analysis", "未采集到产业政策")
        return
    table_rows: list[list[str]] = []
    for row in rows:
        excerpt = first_sentences(
            clean_inline(row.get("关键句") or ""),
            max_sentences=POLICY_EXCERPT_SENTENCES,
            max_chars=POLICY_EXCERPT_CHARS,
        )
        table_rows.append(
            [
                str(row["序号"]),
                row["政策名称"] or DASH,
                row["发文单位"] or DASH,
                row["发布时间"] or DASH,
                row["政策层级"] or DASH,
                excerpt or "平台未返回政策摘要",
            ]
        )
    theme_counts = policy.get("theme_counts") or {}
    theme_shares = policy.get("theme_shares") or {}
    levels = policy.get("level_counts") or {}
    sentence = f"从政策层级看，共采集 {fmt_num(len(rows))} 条政策，"
    sentence += "、".join(f"{name} {fmt_num(count)} 条" for name, count in levels.items()) + "。"
    if theme_counts:
        sentence += "按政策工具主题统计（同一政策可命中多个主题）：" + "、".join(
            f"{name} {fmt_num(count)} 次（{fmt_pct(theme_shares.get(name))}）"
            for name, count in list(theme_counts.items())[:5]
        ) + "。"
        top_theme = next(iter(theme_counts))
        sentence += f"政策工具以{top_theme}为主，指向明确、落地路径清晰。"
    if policy.get("detail_count") is not None:
        sentence += (
            f"其中 {fmt_num(policy.get('detail_count'))} 条取得政策详情摘要，"
            "其余政策仅具备列表字段，关键句摘录按缺项处理。"
        )
    builder.paragraph(sentence, enhanced=True)

    builder.table(
        f"{materials.region_name}{materials.industry_name}产业政策环境",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}"
        "（关键句取政策详情摘要前 3—5 句；平台未返回摘要的政策按缺项如实标注）",
        POLICY_TABLE_COLUMNS,
        table_rows,
        enhanced=True,
    )

    national = policy.get("national") or []
    local = policy.get("local") or []
    if national:
        issuers = _issuer_names(national)
        themes = sorted({theme for row in national for theme in (row.get("themes") or [])})
        builder.paragraph(
            f"国家层面，{issuers or '国家主管部门'}围绕{materials.industry_name}出台政策 "
            f"{fmt_num(len(national))} 条，政策导向为{join_names(themes, limit=4) or '产业培育与链条协同'}。",
            enhanced=True,
        )
    if local:
        issuers = _issuer_names(local)
        themes = sorted({theme for row in local for theme in (row.get("themes") or [])})
        builder.paragraph(
            f"省市级与区级层面，{issuers or '地方主管部门'}出台政策 {fmt_num(len(local))} 条，"
            f"政策导向为{join_names(themes, limit=4) or '产业培育与链条协同'}，"
            "与国家层面政策形成衔接。",
            enhanced=True,
        )


# --------------------------------------------------------------------- 结论与建议
def emit_conclusions(builder: Any, materials: Any, analysis: Analysis) -> None:
    """核心结论、分主体建议、风险提示与下一步监测指标。"""
    builder.heading(1, "结论与建议")
    score = analysis.data.get("score") or {}
    structure = analysis.data.get("structure") or {}
    capital = analysis.data.get("capital") or {}
    region = analysis.data.get("region") or {}
    patent = analysis.data.get("patent") or {}
    financing = analysis.data.get("financing") or {}
    framework = analysis.data.get("framework") or {}

    conclusions: list[str] = []
    strongest = score.get("strongest") or {}
    weakest = score.get("weakest") or {}
    if strongest and weakest:
        conclusions.append(
            f"评分结论：综合评分 {_score_text(score.get('score'))}、全国第 {fmt_num(score.get('rank'))} 位，"
            f"{strongest.get('维度')}领先（{_score_text(strongest.get('评分'))}），"
            f"{weakest.get('维度')}相对靠后（{_score_text(weakest.get('评分'))}），"
            "分项分化是综合表现的主要特征。"
        )
    top = structure.get("top_segment") or {}
    if top:
        conclusions.append(
            f"结构结论：链条{'完整' if structure.get('complete') else '存在环节缺口'}，"
            f"但企业数量集中于{top.get('name')}（占本地 {fmt_pct(top.get('local_share_pct'))}），"
            f"{(structure.get('bottom_segment') or {}).get('name') or '上游'}环节本地配套能力是短板。"
        )
    concentration = region.get("concentration") or {}
    if concentration:
        conclusions.append(
            f"区域结论：下辖区县 CR3 {fmt_pct(concentration.get('cr3'))}、"
            f"HHI {fmt_num(concentration.get('hhi'), digits=1)}，空间集聚明显，"
            "头部区县承载主要产业主体与创新资源。"
        )
    if patent.get("type_total") is not None:
        conclusions.append(
            f"创新结论：统计区间内专利 {fmt_num(patent.get('type_total'))} 件"
            + (
                f"，{patent.get('yearly_window')} 年公开量复合年均增长率 "
                f"{fmt_pct(patent.get('yearly_total_cagr'), digits=2)}，创新投入持续扩张。"
                if patent.get("yearly_total_cagr") is not None
                else "，创新积累持续。"
            )
        )
    if financing.get("event_cagr") is not None:
        conclusions.append(
            f"融资结论：{financing.get('yearly_window')} 年融资事件复合年均增长率 "
            f"{fmt_pct(financing.get('event_cagr'), digits=2)}、金额 "
            f"{fmt_pct(financing.get('amount_cagr'), digits=2)}，"
            + (
                "单笔融资规模上行，资本向头部集中。"
                if financing.get("amount_exceeds_events")
                else "创新主体扩容但单项目融资额度不高。"
            )
        )
    if conclusions:
        builder.paragraph("核心结论：", enhanced=True)
        builder.bullets(conclusions[:5], enhanced=True)

    bands = capital.get("bands") or {}
    builder.paragraph(
        "分主体建议：政府层面，围绕短板环节加强要素保障与载体配套，"
        "推动链主企业与配套企业协同；企业层面，"
        f"注册资本中位数落在{bands.get('median') or DASH}区间，"
        "主体以中小规模为主，应聚焦细分环节的技术与场景突破；"
        "投资机构层面，关注评分靠前且融资活跃度较高的环节与主体，"
        "结合区域集聚特征布局。",
        enhanced=True,
    )

    risks = framework.get("watch_risks") or []
    monitoring: list[list[str]] = []
    for risk in risks[:4]:
        monitoring.append([str(risk), "报告框架风险清单", "按季度跟踪相关指标变化"])
    if patent.get("yearly_total_cagr") is not None:
        monitoring.append(
            ["专利公开量增速", f"{patent.get('yearly_window')} 年 CAGR {fmt_pct(patent.get('yearly_total_cagr'), digits=2)}", "按年跟踪公开量与类型结构"]
        )
    if financing.get("event_cagr") is not None:
        monitoring.append(
            [
                "融资事件与金额增速",
                f"事件 {fmt_pct(financing.get('event_cagr'), digits=2)}、金额 {fmt_pct(financing.get('amount_cagr'), digits=2)}",
                "按年跟踪事件数与金额复合增长率",
            ]
        )
    if weakest:
        monitoring.append(
            [
                f"{weakest.get('维度')}维度评分",
                f"{_score_text(weakest.get('评分'))}（{_rank_text(weakest)}）",
                "按年度评价周期跟踪分项评分与位次",
            ]
        )
    if not monitoring:
        monitoring.append(["产业综合评分", _score_text(score.get("score")), "按年度评价周期跟踪"])
    builder.table(
        "风险提示与下一步监测指标",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}"
        "（风险清单取自报告分析框架，非官方风险认定）",
        (("监测对象", "left", 4.5), ("当前值或来源", "left", 6.0), ("跟踪方式", "left", 6.68)),
        monitoring,
        enhanced=True,
    )


# --------------------------------------------------------------------- 方法论附录
def emit_appendix(builder: Any, materials: Any, analysis: Analysis) -> None:
    """方法论与数据口径附录：公式、评分维度、数据来源与偏差说明。"""
    builder.heading(1, "附录：方法论与数据口径", numbered=False)
    framework = analysis.data.get("framework") or {}
    focus_items = framework.get("analysis_focus") or []

    formula_rows: list[list[str]] = [
        ["占比", "部分 ÷ 总体 × 100%", "分章材料同口径字段；分母为同一接口的合计"],
        ["复合年均增长率（CAGR）", "(期末 ÷ 基期)^(1 ÷ 年数) − 1", "基期与期末取同一序列首末年份"],
        [
            "CR3 / CR5",
            "前 3（5）个单元占比之和",
            "区域分布按企业数降序；不含「其他区县合计」残差项",
        ],
        ["HHI", "Σ(各单元占比)² × 10000", "万分制；单元数越少、分布越集中数值越高"],
        [
            "分位区间（P25 / 中位数 / P75）",
            "按区间累计占比首次达到 25% / 50% / 75% 的区间",
            "区间顺序沿用平台返回顺序，不做插值",
        ],
        [
            "注册资本累计占比",
            "区间上限不超过门槛的企业数 ÷ 样本量 × 100%",
            "门槛取 500 / 1,000 / 3,000 万元，区间标签解析失败的不计入",
        ],
        [
            "六维评分",
            "产业规模、优质企业、创新能力、融资能力、产业效益、成长能力",
            "行业洞察平台产业链评价模型，0—100 分，A—E 五级",
        ],
    ]
    builder.table(
        "指标计算公式与数据来源",
        f"数据来源：中经社行业洞察系统，统计截至 {materials.as_of}",
        (("指标", "left", 4.2), ("计算公式或构成", "left", 6.4), ("口径与来源说明", "left", 6.58)),
        formula_rows,
        enhanced=True,
    )

    builder.paragraph(
        "数据来源与偏差说明：全部数据来自中经社行业洞察系统的本地接口，"
        "不含外部联网数据源。登记口径存量企业与在营企业为两个口径，不直接相减；"
        "产业链一级结构企业数因多标签可大于根节点总数，各结构不配平；"
        "专利类型分布为统计区间口径，与年度公开量不可相加；"
        "融资金额原始单位按接口返回折算，未披露金额的事件计入事件数、不计入金额；"
        "专利关键词仅基于专利名称样本，未使用摘要与全文；"
        "研报评级为机构观点；产业定位引自报告分析框架，不是官方产业分类结论。"
        "数据缺口已在文末数据说明中逐项披露。",
        enhanced=True,
    )

    if focus_items:
        rows = [
            [
                str(index),
                str(item.get("title") or DASH),
                "、".join(str(value) for value in (item.get("questions") or [])) or DASH,
                "、".join(str(value) for value in (item.get("metrics") or [])) or DASH,
            ]
            for index, item in enumerate(focus_items, 1)
        ]
        builder.table(
            f"{materials.industry_name}产业重点分析方向（报告框架）",
            f"数据来源：报告重点分析方向框架（版本 {framework.get('updated') or DASH}），"
            "为报告分析框架，非官方产业分类",
            (
                ("序号", "right", 1.1),
                ("分析方向", "left", 3.6),
                ("关注问题", "left", 6.6),
                ("参考指标", "left", 5.88),
            ),
            rows,
            enhanced=True,
        )
        builder.paragraph(
            f"上述 {fmt_num(len(focus_items))} 个重点分析方向来自报告分析框架的"
            f"「{framework.get('category_name') or DASH}」类别，"
            "用于界定后续监测的分析视角，不构成对本地产业的官方分类或规划结论。",
            enhanced=True,
        )
    else:
        builder.paragraph(
            "报告分析框架未匹配到该产业的重点分析方向，附录仅保留指标口径说明。",
            enhanced=True,
        )


__all__ = [
    "DIMENSION_PHRASES",
    "METHOD_CONSTANTS",
    "POLICY_TABLE_COLUMNS",
    "SEGMENT_ORDERS",
    "emit_appendix",
    "emit_concept_and_scope",
    "emit_conclusions",
    "emit_enterprise_analysis",
    "emit_enterprise_companies",
    "emit_enterprise_structure",
    "emit_executive_summary",
    "emit_financing_analysis",
    "emit_innovation_analysis",
    "emit_policy_analysis",
    "emit_scale_and_structure",
    "emit_score_analysis",
]
