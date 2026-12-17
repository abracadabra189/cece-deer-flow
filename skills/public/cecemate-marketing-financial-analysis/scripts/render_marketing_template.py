#!/usr/bin/env python3
"""Render the decision-first marketing template from reviewed field dictionaries."""
from __future__ import annotations

import argparse
import html
import json
import re
from pathlib import Path

UNKNOWN = "未知（原表未提供）"
RATING = {
    "A": {"badge": "A｜优先", "action": "建议首访，可推进立项", "title": "建议首访，可推进立项"},
    "B": {"badge": "B｜观察", "action": "建议首访，暂不立项", "title": "建议首访，暂不立项"},
    "C": {"badge": "C｜暂缓", "action": "暂缓营销，先补资料", "title": "暂缓营销，先补资料"},
    "D": {"badge": "D｜信息不足", "action": "信息过少，暂难判断", "title": "信息过少，暂难判断"},
}
DIMENSIONS = [
    ("data", "资料质量"),
    ("assets", "资产质量"),
    ("operations", "营运质量"),
    ("debt", "偿债能力"),
    ("profit", "盈利质量"),
    ("cashflow", "现金流"),
    ("customer", "客户与模式"),
    ("expansion", "扩张与现场"),
]
DIMENSION_NAMES = dict(DIMENSIONS)
DIMENSION_GUIDANCE = {
    "data": {"description": "排查主体、期间、版本、审计、附注、三表勾稽及单季／累计口径是否可靠。", "guidance": "决定报表能否支持营销判断；先解除口径疑点，再投入产品方案或内部立项沟通。"},
    "assets": {"description": "排查货币资金、应收、存货、预付、长期资产是否真实、受限、可变现，以及减值与关联占用。", "guidance": "影响资产类沟通切口和风险投入；有异常先核权属、库龄账龄与变现，不把余额直接转成融资需求。"},
    "operations": {"description": "排查收入与应收、采购生产交付、存货订单覆盖、账期及营运资金占用是否匹配。", "guidance": "决定从订单、结算还是营运管理切入；增长与回款冲突时，先核交易链再讨论周转安排。"},
    "debt": {"description": "排查有息债务、其他往来、权益安排、担保及表外义务的完整性、期限与到期衔接。", "guidance": "影响是否继续推进及内部风险协同；期限和义务不清时，不承诺额度、期限或融资方案。"},
    "profit": {"description": "排查利润是否来自持续经营，识别成本费用、资本化、减值、关联定价、非经常损益与补助影响。", "guidance": "决定增长故事是否值得跟进；改善不可持续时降低营销优先级，先补经营与扣非证据。"},
    "cashflow": {"description": "排查利润现金转化、经营／投资／筹资净额、必要投入、可支配资金和第一还款来源。", "guidance": "决定回款、现金管理与期限沟通的优先顺序；最新现金流缺失时先补件，不推定现金恶化。"},
    "customer": {"description": "排查客户集中、订单稳定、价格账期、付款方、专用资产和采购—生产—销售—回款闭环。", "guidance": "影响客户经营切口和沟通对象；客户变化证据不足时先做业务访谈，不预设产品需求。"},
    "expansion": {"description": "排查新项目、新业务、并购或资本开支的预算、资金来源、主营挤占、压力情景与现场事实。", "guidance": "影响项目类沟通是否继续；只有真实项目与时间表被确认后，才进入用途和资金安排讨论。"},
}
RISK_CONCLUSION = {"normal": "未见明显异常", "attention": "需要关注", "priority": "重点关注", "unknown": "暂无法判断"}
MATERIAL_STAGES = ["当场要", "后续补", "授权后查"]
MATERIAL_CHANNELS = {"industry_insight": "行业洞察", "user_upload": "用户上传", "hybrid": "行业洞察＋客户提供", "customer": "客户／企业提供", "authorized": "依法授权查询"}


def text(value):
    return UNKNOWN if value is None or value == "" else str(value)


def e(value):
    return html.escape(text(value), quote=True)


def comment(name, rule):
    return f'<!-- SLOT: {name} | 取值规则：{rule}；空值统一为{UNKNOWN}。 -->'


def validate_fields(fields):
    risks = fields.get("risks", [])
    if not isinstance(risks, list):
        raise ValueError("risks必须为数组")
    ids = set()
    for risk in risks:
        ident = risk.get("id", "")
        if not re.fullmatch(r"[a-z][a-z0-9-]*", ident):
            raise ValueError(f"风险ID必须为小写英文短横线格式: {ident}")
        if ident in ids:
            raise ValueError(f"风险ID重复: {ident}")
        ids.add(ident)
        if risk.get("dimension") not in DIMENSION_NAMES:
            raise ValueError(f"风险八类归属无效: {ident}")
        kind = risk.get("kind")
        if kind not in ("identified", "pending"):
            raise ValueError(f"风险类型必须为identified/pending: {ident}")
        expected_levels = ("red", "yellow", "green") if kind == "identified" else ("gray",)
        if risk.get("level") not in expected_levels:
            raise ValueError(f"风险灯色与类型不匹配: {ident}")
        required = ("title", "fact", "verify") if kind == "identified" else ("title", "missing", "blockedJudgment", "unlock")
        for key in required:
            if not risk.get(key):
                raise ValueError(f"风险{ident}缺少{key}")
        if risk.get("conclusionStatus") not in RISK_CONCLUSION:
            raise ValueError(f"风险{ident}缺明确结论状态normal/attention/priority/unknown")
        for key in ("conclusion", "marketingImpact", "changeCondition"):
            if not risk.get(key):
                raise ValueError(f"风险{ident}缺{key}，模型须给出明确结论、展业影响和改变条件")
        if kind == "pending" and risk.get("conclusionStatus") != "unknown":
            raise ValueError(f"待判断风险{ident}只能为unknown")
        if kind == "identified" and risk.get("conclusionStatus") == "unknown":
            raise ValueError(f"已知风险{ident}须形成正常／关注／重点关注结论")
    for kind, label in [("identified", "已识别风险"), ("pending", "待判断风险")]:
        count = sum(r.get("kind") == kind and r.get("summary") is True for r in risks)
        if count > 5:
            raise ValueError(f"模块1{label}最多5条，当前{count}条")
    for item in fields.get("materials", []):
        if item.get("stage") not in MATERIAL_STAGES:
            raise ValueError("材料阶段仅允许当场要／后续补／授权后查")
    questions = fields.get("questions", {})
    for group, count in [("破冰", 3), ("深入", 4), ("验证", 3)]:
        if len(questions.get(group, [])) != count:
            raise ValueError(f"首访问题{group}必须为{count}项")
    return risks


def risk_link(risk, label="查看风险扫描"):
    ident = e(risk["id"])
    return f'<a href="#{ident}" data-go-module="risk" data-target="{ident}">{e(label)}</a>'


def summary_risk(risk):
    kind = risk["kind"]
    out = f'<article class="summary-risk {kind}"><div class="summary-risk-head"><span class="risk-dimension-name">{e(DIMENSION_NAMES[risk["dimension"]])}</span></div><h4>{e(risk.get("title"))}</h4>'
    if kind == "identified":
        out += f'<p><b>事实</b>{e(risk.get("fact"))}</p><p><b>要核什么：</b>{e(risk.get("verify"))}</p>'
    else:
        out += f'<p><b>缺什么：</b>{e(risk.get("missing"))}</p><p><b>卡住哪个判断：</b>{e(risk.get("blockedJudgment"))}</p><p><b>补到后能判断什么：</b>{e(risk.get("unlock"))}</p>'
    return out + risk_link(risk) + '</article>'


def render_summary_group(risks, kind, title):
    selected = [r for r in risks if r.get("kind") == kind and r.get("summary") is True][:5]
    out = f'<section class="risk-summary-card {kind}"><h3>{title}</h3>'
    if not selected:
        out += '<p class="empty-copy">当前没有可列示的摘要项，不为凑数补写。</p>'
    return out + "".join(summary_risk(r) for r in selected) + '</section>'


MATERIAL_COVERAGE = {"covered": "已取得", "partial": "部分取得", "missing": "未提供", "not_applicable": "不适用", "unknown": "待确认"}
MATERIAL_CATEGORIES = ["主体与治理", "经营与订单", "财务与税务", "资金与债务", "资产与担保", "关联方与交易", "项目与扩张", "法律与合规", "现场与互证"]
MATERIAL_PRIORITIES = {"high": "高", "medium": "中", "low": "低"}
LAYER_ICONS = {
    "decision": '<svg class="layer-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="3.5"/><path d="m14.5 9.5 5-5m-4.5 0H19v4.5"/></svg>',
    "financial": '<svg class="layer-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 19V5m0 14h16"/><path d="M8 15v-3m4 3V8m4 7v-6"/></svg>',
    "risk": '<svg class="layer-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3 7 3v5c0 4.3-2.8 7.5-7 9-4.2-1.5-7-4.7-7-9V6l7-3Z"/><path d="m8.5 11.5 2.3 2.3 4.7-5"/></svg>',
    "materials": '<svg class="layer-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V2.8h6V4M9 9h6m-6 4h6m-6 4h3"/></svg>',
}


def validate_material_catalog(fields):
    catalog = fields.get("materialCatalog", [])
    if not isinstance(catalog, list) or not catalog:
        raise ValueError("必须提供客户经理尽调全量材料目录materialCatalog")
    ids = set()
    for item in catalog:
        if item.get("category") not in MATERIAL_CATEGORIES or item.get("stage") not in MATERIAL_STAGES:
            raise ValueError("材料目录的类别或获取阶段无效")
        if item.get("coverage") not in MATERIAL_COVERAGE:
            raise ValueError("材料覆盖状态仅允许已取得／部分取得／未提供／不适用／待确认")
        for key in ("id", "material", "materialType", "purpose", "owner", "timing", "lookFor", "acquisitionChannel", "sourceLabel", "remainingGap", "priority", "priorityReason"):
            if not item.get(key):
                raise ValueError(f"材料目录缺{key}")
        if item.get("acquisitionChannel") not in MATERIAL_CHANNELS:
            raise ValueError(f"材料获取渠道无效: {item['id']}")
        if item.get("priority") not in MATERIAL_PRIORITIES:
            raise ValueError(f"材料优先级仅允许high/medium/low: {item['id']}")
        if item["priority"] == "high" and not item.get("evidence") and not any(token in item.get("analysisBasis", "") + item.get("priorityReason", "") for token in ["增加", "增长", "回落", "流入", "空白", "缺失", "尾差", "异常", "净额", "余额"]):
            raise ValueError(f"高优先级材料须绑定本户异常事实或关键缺口: {item['id']}")
        if item.get("coverage") in ("covered", "partial") and not item.get("evidence"):
            raise ValueError(f"已取得或部分取得材料须记录实际证据: {item['id']}")
        if item.get("coverage") == "missing" and item.get("acquisitionChannel") == "industry_insight":
            raise ValueError(f"行业洞察材料未查成功时须区分未查询／无数据／调用失败: {item['id']}")
        if item.get("acquisitionChannel") == "industry_insight" and not item.get("sourceLabel", "").startswith("行业洞察·"):
            raise ValueError(f"行业洞察来源须标明具体工具: {item['id']}")
        if item.get("acquisitionChannel") == "user_upload" and not item.get("sourceLabel", "").startswith("用户上传·"):
            raise ValueError(f"用户上传来源须标明实际文件: {item['id']}")
        if item["id"] in ids:
            raise ValueError("材料ID重复")
        ids.add(item["id"])
        if item.get("coverage") == "not_applicable" and not item.get("applicability"):
            raise ValueError("不适用材料必须写适用性依据")
    return catalog


def render_material_card(item, number, flat=False):
    priority = item["priority"]
    is_open = not flat and priority in ("high", "medium")
    applicability = f'；适用性：{item.get("applicability")}' if item.get("applicability") else ""
    return f'<details class="material-task-card {priority}' + (" flat" if flat else "") + f'" data-material-coverage="{e(item["coverage"])}" data-material-priority="{priority}" data-material-id="{e(item["id"])}"' + (" open" if is_open else "") + f'><summary><span class="material-card-number">{number:02d}</span><span class="material-card-title"><b>{e(item["material"])}</b></span></summary><div class="material-card-body"><dl><div><dt>用途</dt><dd>{e(item["purpose"])}</dd></div><div><dt>需要补充</dt><dd>{e(item["remainingGap"])}{applicability}</dd></div><div><dt>获取对象</dt><dd>{e(item["owner"])}</dd></div></dl></div></details>'


def render_materials(fields):
    catalog = validate_material_catalog(fields)
    outstanding = sorted([item for item in catalog if item["coverage"] not in ("covered", "not_applicable")], key=lambda item: (("high", "medium", "low").index(item["priority"]), catalog.index(item)))
    acquired = [item for item in catalog if item["coverage"] == "covered"]
    out = comment("materialCatalog", "财务科目核查清单：outstanding与covered双Tab；待补按high/medium/low顺序编号，高组展开、中低组收起；已取得平铺不按优先级")
    out += f'<section class="decision-layer material-plan" id="materials-section"><div class="layer-heading"><span class="layer-icon-wrap">{LAYER_ICONS["materials"]}</span><div><h3>财务科目核查清单</h3></div></div><div class="table-tools"><button data-copy="#materials-section">复制</button><button data-export-questions="#materials-section">导出</button></div><div class="material-tabs" role="tablist" aria-label="财务科目核查清单"><button role="tab" id="material-tab-outstanding" aria-controls="material-panel-outstanding" aria-selected="true" data-material-filter="outstanding" class="active">未取得/部分取得 {len(outstanding)}</button><button role="tab" id="material-tab-covered" aria-controls="material-panel-covered" aria-selected="false" data-material-filter="covered">已取得 {len(acquired)}</button></div><div class="material-panel" id="material-panel-outstanding" role="tabpanel" aria-labelledby="material-tab-outstanding" data-material-panel="outstanding">'
    for priority in ("high", "medium", "low"):
        rows = [item for item in outstanding if item["priority"] == priority]
        priority_description = {"high":"已有财务异常或关键缺口，需优先验证", "medium":"当前结论依据不足，需补足证据", "low":"常规提醒或后续补全"}[priority]
        out += f'<details class="material-priority-group {priority}" data-priority-group="{priority}"' + (" open" if priority == "high" else "") + f'><summary class="material-priority-heading"><h4>{MATERIAL_PRIORITIES[priority]}优先级</h4><span>{len(rows)}项</span><p>{priority_description}</p></summary><div class="material-card-list">'
        for item in rows:
            out += render_material_card(item, outstanding.index(item) + 1)
        out += '</div></details>'
    out += '</div><div class="material-panel" id="material-panel-covered" role="tabpanel" aria-labelledby="material-tab-covered" data-material-panel="covered" hidden><div class="material-card-list acquired-list">'
    for item in acquired:
        out += render_material_card(item, len(outstanding) + acquired.index(item) + 1, flat=True)
    if not acquired:
        out += '<p class="empty-copy">当前无完全取得材料。</p>'
    return out + '</div></div></section>'


def render_auxiliary(fields):
    out = '<details class="auxiliary-section" id="visit-assistant"><summary>沟通辅助</summary><div class="auxiliary-body">'
    out += comment("visitSteps", "谈什么／核什么／定什么各一句，仅作材料计划后的沟通辅助") + '<h3>拜访三步</h3><div class="decision-steps">'
    for label, key in [("谈什么", "talk"), ("核什么", "verify"), ("定什么", "decide")]:
        out += f'<div class="decision-step"><b>{label}</b>{e(fields.get("visitSteps", {}).get(key))}</div>'
    out += '</div>'
    directions = fields.get("directions", [])
    out += comment("directions", "首列仅填实际变动或事件；空数组仅触发固定单行，不转成未知") + '<h3>沟通方向</h3><div class="table-wrap"><table><thead><tr><th>看到什么</th><th>首访问什么</th><th>客户确认后才谈什么</th><th>要带什么材料</th></tr></thead><tbody>'
    if directions:
        for item in directions[:3]:
            out += '<tr>' + ''.join(f'<td>{e(item.get(key))}</td>' for key in ["change", "ask", "afterConfirm", "materials"]) + '</tr>'
    else:
        out += '<tr><td colspan="4">暂未识别明确需求信号，首访以结算和现金管理切入</td></tr>'
    out += '</tbody></table></div>'
    out += comment("questions", "破冰3／深入4／验证3；每问仅问句＋听什么＋复选备注") + '<section id="visit-questions"><h3>问题清单</h3><div class="table-tools"><button data-copy="#visit-questions">复制</button><button data-export-questions="#visit-questions">导出</button></div>'
    for group in ["破冰", "深入", "验证"]:
        out += f'<div class="question-group"><h4>{group}</h4>'
        for item in fields["questions"][group]:
            out += f'<div class="visit-question"><p>{e(item.get("question"))}<span class="question-listen">听什么：{e(item.get("listen"))}</span></p><label class="question-note"><input type="checkbox">已问<textarea aria-label="访谈备注" placeholder="备注"></textarea></label></div>'
        out += '</div>'
    return out + '</section></div></details>'


def render_financial_overview(fields):
    dimensions = validate_financial_analysis(fields)
    out = f'<section class="decision-layer financial-overview" id="financial-overview"><div class="layer-heading"><span class="layer-icon-wrap">{LAYER_ICONS["financial"]}</span><div><h3>财务分析概览</h3><p>四个维度的营销前结论汇总；详细指标与待核信息在财务分析页展开。</p></div></div><div class="overview-grid">'
    for dimension in dimensions:
        ident = dimension["id"]
        out += f'<article class="overview-card"><div class="overview-card-head"><h4>{e(dimension["title"])}</h4><a href="#financial-{ident}" data-go-module="analysis" data-target="financial-{ident}">查看分析</a></div><p>{e(dimension["judgment"])}</p></article>'
    return out + '</div></section>'


def risk_overview_tag(status):
    label, css = {"priority": ("重点关注", "priority"), "attention": ("需要关注", "attention")}[status]
    return f'<span class="risk-count-tag {css}">{label}</span>'


def render_risk_overview(risks, scans):
    validate_scans(scans)
    out = f'<section class="decision-layer risk-overview" id="risk-overview"><div class="layer-heading"><span class="layer-icon-wrap">{LAYER_ICONS["risk"]}</span><div><h3>财务风险概览</h3><p>八维扫描与造假排查共用同一数据包；异常点表示需核线索，待判断不等于没有风险。</p></div></div>'
    for source in ("map", "fraud"):
        is_map = source == "map"
        title = "八维扫描" if is_map else "造假排查"
        if is_map:
            entries = sorted(
                [r for r in risks if r["kind"] == "identified" and r.get("conclusionStatus") in ("priority", "attention")],
                key=lambda r: (not bool(r.get("summary")), risks.index(r)),
            )
            pending = sorted(
                [r for r in risks if r["kind"] == "pending"],
                key=lambda r: (not bool(r.get("summary")), risks.index(r)),
            )
        else:
            entries = [item for group in scans.values() for item in group["scans"] if item["status"] == "attention"]
            pending = [item for group in scans.values() for item in group["scans"] if item["status"] == "unknown"]
        out += f'<section class="risk-overview-source {"risk-map-overview" if is_map else "fraud-overview"}"><div class="risk-source-heading"><h4>{title}</h4><span>{len(entries)}项异常点</span></div><div class="risk-overview-groups">'
        out += f'<section><h4>异常点<span>{len(entries)}项摘要</span></h4>'
        for item in entries:
            status = item["conclusionStatus"] if is_map else "attention"
            link = risk_link(item) if is_map else f'<a href="#{e(item["id"])}" data-go-module="risk" data-risk-tab-target="fraud" data-target="{e(item["id"])}">查看造假排查</a>'
            out += f'<article class="risk-overview-item"><div class="risk-overview-title">{risk_overview_tag(status)}<h5>{e(item["title"])}</h5></div><p>{e(item["conclusion"])}</p>{link}</article>'
        if not entries:
            out += '<p class="empty-copy">当前没有可列示的异常点摘要。</p>'
        out += f'</section><section><h4>待判断<span>{len(pending)}项摘要</span></h4>'
        for item in pending:
            ident = e(item["id"])
            if is_map:
                missing = item["missing"]
                link = risk_link(item)
            else:
                missing = item["materials"]
                link = f'<a href="#{ident}" data-go-module="risk" data-risk-tab-target="fraud" data-target="{ident}">查看造假排查</a>'
            out += f'<article class="risk-overview-item pending"><div><h5>{e(item["title"])}</h5><p><b>缺材料：</b>{e(missing)}</p>{link}</div></article>'
        if not pending:
            out += '<p class="empty-copy">当前没有可列示的待判断风险摘要。</p>'
        out += '</section></div></section>'
    return out + '</section>'


def render(fields):
    risks = validate_fields(fields)
    rating = fields.get("rating") if fields.get("rating") in RATING else "D"
    branch = RATING[rating]
    reason = fields.get("decisionReason") or {}
    if reason.get("decision"):
        decision = text(reason.get("decision"))
    elif rating == "D":
        decision = "现有资料不足以支持经营、偿债、现金流和营销优先级判断，先按全量清单补齐基础资料，再确定是否投入。"
    else:
        risk_a = reason.get("riskA") or next((r["title"] for r in risks if r["kind"] == "identified" and r.get("summary") is True), UNKNOWN)
        judgment = reason.get("judgment") or next((r["title"] for r in risks if r["kind"] == "pending" and r.get("summary") is True), "关键经营判断")
        missing = reason.get("missingMaterial") or next((r["missing"] for r in risks if r["kind"] == "pending" and r.get("summary") is True), UNKNOWN)
        decision = f'因已识别{text(risk_a)}、且{text(judgment)}因缺{text(missing)}待定，{branch["action"]}。'
    out = comment("rating", "A优先／B观察／C暂缓／D信息不足；D仅表示资料过少难判断，不是否决或信用评级；缺失按D")
    out += f'<section class="decision-layer decision-primary" id="decision-conclusion"><div class="layer-heading"><span class="layer-icon-wrap">{LAYER_ICONS["decision"]}</span><div><h3>结论</h3><p>先决定是否投入，再决定如何推进。</p></div></div><div class="decision-top"><span class="badge {rating}">{e(branch["badge"])}</span><h3>{e(branch["title"])}</h3></div>'
    out += comment("decisionReason", "riskA＋judgment＋missingMaterial为本户变量；D可直接提供decision；动作取评级分支") + f'<p class="decision-sentence">{e(decision)}</p></section>'
    out += '<p class="evidence-tags">事实 原表实际数据与期间；判断 仅作营销沟通方向；待核 须由客户资料和后续核查确认。</p>'
    out += render_financial_overview(fields)
    out += render_risk_overview(risks, fields["fraudScans"])
    out += render_materials(fields)
    out += render_auxiliary(fields)
    return out


FINANCIAL_DIMENSIONS = [
    ("solvency", "偿债能力"),
    ("profitability", "盈利能力"),
    ("operations", "营运能力"),
    ("cashflow", "现金流状况"),
]
FINANCIAL_METRIC_TYPES = {"amount", "ratio", "multiple", "days", "text"}
FINANCIAL_PERIODS = {"annual", "quarter", "cumulative", "instant", "duration"}


def validate_financial_analysis(fields):
    """Check customer-specific reviewed analysis; never derive judgments in the template."""
    dimensions = fields.get("financialAnalysis", [])
    if not isinstance(dimensions, list) or [x.get("id") for x in dimensions] != [x[0] for x in FINANCIAL_DIMENSIONS]:
        raise ValueError("financialAnalysis必须按偿债能力、盈利能力、营运能力、现金流状况四维提供")
    for dimension in dimensions:
        for key in ("title", "scope", "judgment", "verify", "source"):
            if not dimension.get(key):
                raise ValueError(f"四维分析{dimension.get('id')}缺少{key}")
        rows = dimension.get("rows", [])
        if not rows and dimension["id"] != "solvency":
            raise ValueError(f"四维分析{dimension['id']}必须有实际数据或明确缺口")
        for row in rows:
            if not row.get("name") or row.get("periodType") not in FINANCIAL_PERIODS or row.get("valueType") not in FINANCIAL_METRIC_TYPES:
                raise ValueError("四维分析指标须包含名称、期间类型和值类型")
            if row.get("valueType") != "text" and not isinstance(row.get("values"), dict):
                raise ValueError("数值型指标values必须为期间到数值的对象")
        if dimension["id"] == "solvency":
            if [x.get("id") for x in dimension.get("sections", [])] != ["short_term", "long_term"]:
                raise ValueError("偿债能力必须分短期与长期")
            for section in dimension["sections"]:
                if not section.get("title") or not section.get("judgment") or not section.get("rows"):
                    raise ValueError("偿债短期／长期均须有标题、判断和数据")
    return dimensions


def financial_rows(rows):
    periods = []
    for row in rows:
        for period in row.get("values", {}):
            if period not in periods:
                periods.append(period)
    period_text = "；".join(periods)
    out = '<div class="table-wrap"><table class="financial-dimension-table"><thead><tr><th>指标／科目</th><th>期间</th><th>结果</th><th>解读与边界</th></tr></thead><tbody>'
    for row in rows:
        value_type = row["valueType"]
        if value_type == "text":
            result = text(row.get("text"))
        else:
            values = row.get("values", {})
            parts = []
            for period, value in values.items():
                if value is None:
                    formatted = "不可计算"
                elif value_type == "ratio" and row.get("display", "percent") == "percent":
                    formatted = f"{float(value) * 100:.2f}%"
                elif value_type == "amount":
                    formatted = f"{float(value):,.2f}亿元"
                elif value_type == "days":
                    formatted = f"{float(value):,.2f}天"
                else:
                    formatted = f"{float(value):,.2f}倍"
                parts.append(f"{e(period)}：{formatted}")
            result = "；".join(parts) if parts else "不可计算"
        out += f'<tr><td>{e(row.get("name"))}</td><td>{e(row.get("periodLabel") or period_text)}</td><td>{e(result)}</td><td>{e(row.get("note"))}</td></tr>'
    return out + '</tbody></table></div>'


def render_financial_analysis(fields):
    dimensions = validate_financial_analysis(fields)
    out = comment("financialAnalysis", "财务分析直接展示四个维度；各卡默认展开，呈现实际指标、结论与还需核实信息，不推定融资需求")
    out += '<section class="financial-analysis" id="financial-dimensions">'
    for index, dimension in enumerate(dimensions):
        ident = dimension["id"]
        panel_id = f"financial-{ident}-detail"
        out += f'<details class="financial-dimension-card" id="financial-{ident}" open><summary class="financial-dimension-summary"><span class="dimension-number">0{index + 1}</span><span class="financial-dimension-summary-main"><span class="financial-dimension-title">{e(dimension["title"])}</span><span class="financial-conclusion"><b>结论</b>{e(dimension["judgment"])}</span></span><span class="financial-expand-label">相关指标及解读＋还需核实信息</span></summary><div class="financial-dimension-detail" id="{panel_id}"><p class="financial-scope">{e(dimension["scope"])}</p><h5>相关指标及解读</h5>'
        if ident == "solvency":
            for section in dimension["sections"]:
                out += f'<section class="solvency-section" id="financial-{section["id"]}"><h5>{e(section["title"])}</h5><p class="financial-judgment"><b>判断：</b>{e(section["judgment"])}</p>{financial_rows(section["rows"])}</section>'
        else:
            out += financial_rows(dimension["rows"])
        out += f'<section class="financial-verify-block"><h5>还需核实信息</h5><p>{e(dimension["verify"])}</p></section><p class="financial-source">来源：{e(dimension["source"])}</p></div></details>'
    return out + '</section>'


def validate_scans(scans):
    expected = {"revenue": 6, "profit": 5, "debt": 5}
    ids = set()
    for chain, count in expected.items():
        items = scans.get(chain, {}).get("scans", [])
        if len(items) != count:
            raise ValueError(f"{chain}扫描项必须为{count}项")
        for item in items:
            if item.get("id") in ids:
                raise ValueError("扫描项ID重复")
            ids.add(item.get("id"))
            if item.get("status") not in ("attention", "unknown", "clear"):
                raise ValueError("扫描结论仅允许attention/unknown/clear")
            for key in ("title", "scan", "conclusion", "evidence", "alternative", "materials"):
                if not item.get(key):
                    raise ValueError(f"扫描项{item.get('id')}缺少{key}")
            if item.get("status") == "unknown" and "无法判断" not in item.get("conclusion", ""):
                raise ValueError("资料不足的扫描项必须明确写无法判断")
    return ids


def scan_card(item, chain):
    status = item["status"]
    ident = e(item["id"])
    expanded = "true" if status == "attention" else "false"
    conclusion_tag = {"attention": '<span class="risk-count-tag attention">需要关注</span>', "unknown": '<span class="risk-count-tag unknown">无法判断</span>', "clear": '<span class="risk-count-tag clear">未见异常信号</span>'}[status]
    out = f'<article class="fraud-scan-card {status}" id="{ident}" data-scan-status="{status}"><h4 class="scan-accordion-heading"><button type="button" class="scan-accordion-trigger" data-scan-toggle aria-expanded="{expanded}" aria-controls="{ident}-panel" id="{ident}-trigger"><span class="scan-title">{e(item["title"])}</span>{conclusion_tag}<span class="scan-chain">{e({"revenue":"营收端","profit":"利润端","debt":"负债端"}[chain])}</span><span class="scan-chevron" aria-hidden="true">⌄</span></button></h4><div class="scan-accordion-panel" id="{ident}-panel" role="region" aria-labelledby="{ident}-trigger"' + ('' if status == 'attention' else ' hidden') + f'><div class="scan-method"><b>扫描项</b><p>{e(item["scan"])}</p></div><div class="scan-conclusion"><b>结论</b><p>{e(item["conclusion"])}</p></div><div class="scan-evidence"><p><b>事实</b>{e(item["evidence"])}</p><p><b>替代解释：</b>{e(item["alternative"])}</p><p><b>需补材料：</b>{e(item["materials"])}</p></div></div></article>'
    return out


def render_fraud_scans(scans):
    out = '<section id="fraud-review" data-fraud-review data-risk-panel="fraud" role="tabpanel" aria-labelledby="risk-tab-fraud" hidden><div class="fraud-heading"><div><h2>造假排查</h2><p>按营收、利润、负债三端逐项扫描；有异常信号不等于造假，缺材料明确显示无法判断。</p></div><button type="button" class="workpaper-toggle" data-expand-target="fraud-workpaper" data-expand-label="展开" data-collapse-label="收起" aria-expanded="false">展开</button></div><div class="scan-filter" role="group" aria-label="扫描结论筛选"><button data-scan-filter="all" class="active">全部扫描项</button><button data-scan-filter="attention">有异常信号</button><button data-scan-filter="unknown">无法判断</button></div>'
    for chain in ["revenue", "profit", "debt"]:
        group = scans[chain]
        out += f'<section class="fraud-chain-block" id="fraud-chain-{chain}"><h3>{e(group["title"])}</h3><p class="note">{e(group["purpose"])}</p><div class="fraud-scan-list">'
        out += ''.join(scan_card(item, chain) for item in group["scans"])
        out += '</div></section>'
    return out + '</section>'


def fraud_workpaper(source, scans):
    """Retain reviewed three-chain evidence in a collapsed workpaper."""
    # Discard only the legacy summary before the preserved three-chain review section.
    risk_start = source.find('<div id="risk-signals"')
    fraud_start = source.find('<section id="fraud-review"')
    if risk_start >= 0 and fraud_start > risk_start:
        source = source[risk_start:fraud_start] + source[fraud_start:]
        source = source.replace('id="risk-signals"', 'id="legacy-risk-signals"', 1)
    out = re.sub(r'\b(?:FR|EA)-\d+(?:/\d+)*\b', '', source)
    out = re.sub(r'<div class="callout risk">.*?</div>', '', out, flags=re.S)
    start = out.find('<section id="fraud-review"')
    summary_end = out.find('<h3>营收端｜', start)
    if start < 0 or summary_end < 0:
        raise ValueError("缺少营收／利润／负债三链底稿")
    details = out[summary_end:]
    details = re.sub(r'(?:<b>)?事实[／/]计算(?:</b>)?', '数据与计算', details)
    details = details.replace('进入完整风险核查', '查看风险扫描')
    if details.rstrip().endswith('</section>'):
        details = details.rstrip()[:-len('</section>')]
    return render_fraud_scans(scans) + '<div id="fraud-workpaper" hidden><h3>原始三链底稿</h3>' + details + '</div>'


def risk_entry(risk):
    kind, level = risk["kind"], risk["level"]
    ident = e(risk["id"])
    conclusion_status = risk["conclusionStatus"]
    is_alert = kind == "identified" and conclusion_status in ("priority", "attention")
    expanded = "true" if is_alert else "false"
    out = f'<article class="risk-entry risk-accordion {kind}" id="{ident}" data-risk-kind="{kind}" data-risk-level="{level}" data-conclusion-status="{conclusion_status}"><h4 class="risk-accordion-heading"><button type="button" class="risk-accordion-trigger" data-risk-toggle aria-expanded="{expanded}" aria-controls="{ident}-panel" id="{ident}-trigger"><span class="risk-entry-title">{e(risk.get("title"))}</span><span class="risk-chevron" aria-hidden="true">⌄</span></button></h4><div class="risk-accordion-panel" id="{ident}-panel" role="region" aria-labelledby="{ident}-trigger"' + ('' if is_alert else ' hidden') + '>'
    out += f'<div class="model-conclusion {conclusion_status}"><b>判断</b><p>{e(risk.get("conclusion"))}</p></div><div class="risk-guidance"><p><b>对当前展业的影响：</b>{e(risk.get("marketingImpact"))}</p><p><b>什么证据能改变结论：</b>{e(risk.get("changeCondition"))}</p></div>'
    if kind == "identified":
        out += f'<p><b>事实</b>{e(risk.get("fact"))}</p><p><b>要核什么：</b>{e(risk.get("verify"))}</p>'
    else:
        out += f'<p><b>缺什么材料：</b>{e(risk.get("missing"))}</p><p><b>哪个判断做不了：</b>{e(risk.get("blockedJudgment"))}</p><p><b>补到后能判断什么：</b>{e(risk.get("unlock"))}</p>'
    out += '<p class="risk-source">方法来源：' + e('；'.join(risk.get('sourceRefs', []))) + '</p>'
    return out + '</div></article>'


def dimension_status(risks, dimension):
    entries = [r for r in risks if r.get("dimension") == dimension]
    counts = {status: sum(r.get("conclusionStatus") == status for r in entries) for status in ("priority", "attention", "unknown", "normal")}
    parts = [f'<span class="risk-count-tag {status}">{label}<b>{counts[status]}</b></span>' for status, label in (("priority", "重点关注"), ("attention", "需要关注"), ("unknown", "无法判断")) if counts[status]]
    if not parts and counts["normal"]:
        return '<span class="risk-count-tag clear">未见异常</span>', False
    return " · ".join(parts) if parts else "无异常", counts["priority"] + counts["attention"] > 0


def render_risk(source, risks, scans):
    out = '<section class="risk-map" id="risk-map" data-risk-panel="map" role="tabpanel" aria-labelledby="risk-tab-map"><div class="section-heading"><h3>八维扫描</h3></div><div class="scan-filter risk-dimension-filter" role="group" aria-label="八维扫描状态筛选"><button data-risk-filter="all" class="active">全部扫描项</button><button data-risk-filter="attention">有异常信号</button><button data-risk-filter="unknown">无法判断</button></div><div id="risk-signals"></div><div class="risk-map-grid">'
    for dimension, title in DIMENSIONS:
        guide = DIMENSION_GUIDANCE[dimension]
        status, open_dimension = dimension_status(risks, dimension)
        has_unknown = any(r.get("dimension") == dimension and r.get("conclusionStatus") == "unknown" for r in risks)
        evidence_status = "attention" if open_dimension else ("unknown" if has_unknown else "normal")
        entries = sorted([r for r in risks if r.get("dimension") == dimension], key=lambda r: (("priority", "attention", "normal", "unknown").index(r["conclusionStatus"]), risks.index(r)))
        out += f'<details class="risk-dimension" id="dimension-{dimension}" data-risk-dimension="{dimension}" data-risk-filter-status="{evidence_status}"' + (" open" if open_dimension else "") + f'><summary class="risk-dimension-summary"><h4>{title}</h4><span class="risk-dimension-status">{status}</span><span class="risk-dimension-chevron" aria-hidden="true">⌄</span></summary><div class="risk-dimension-body"><div class="dimension-guide"><p><b>排查什么：</b>{e(guide["description"])}</p><p><b>对展业的指引：</b>{e(guide["guidance"])}</p></div>'
        if entries:
            out += ''.join(risk_entry(r) for r in entries)
        else:
            out += '<p class="empty-copy">本期未发现需展示的风险结论。</p>'
        out += '</div></details>'
    return out + '</div></section>' + fraud_workpaper(source, scans)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='Report content with reviewed chart and fraud payloads')
    parser.add_argument('--fields', required=True, help='Template field JSON')
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    content = json.loads(Path(args.input).read_text(encoding='utf-8'))
    fields = json.loads(Path(args.fields).read_text(encoding='utf-8'))
    risks = validate_fields(fields)
    scans = fields.get('fraudScans')
    if not isinstance(scans, dict):
        raise ValueError("必须提供fraudScans，逐项显示扫描项、结论与无法判断")
    validate_scans(scans)
    rating = fields.get('rating') if fields.get('rating') in RATING else 'B'
    branch = RATING[rating]
    enterprise = re.sub(r'（\d{6}[^）]*）$', '', text(fields.get('enterprise'))).strip()
    content['REPORT_TITLE'] = f'{enterprise}对公营销财务初筛报告'
    content['REPORT_META'] = f'数据期间：{text(fields.get("dataPeriod"))} · 口径：{text(fields.get("scope"))} · 审计状态：{text(fields.get("auditStatus"))}'
    content['GLOBAL_NOTICE'] = '本报告只用于营销前筛客户、找沟通切口和列待核问题；不构成授信意见。'
    label, status = branch['badge'].split('｜')
    content['CLASSIFICATION_BADGE'] = f'<section class="rating-card rating-{rating}" aria-label="营销分级：{e(branch["badge"])}；{e(branch["action"])}"><div class="rating-card-top"><span>营销分级</span><span class="rating-dot" aria-hidden="true"></span></div><div class="rating-card-main"><strong class="rating-letter">{e(label)}</strong><span class="rating-status">{e(status)}</span></div><p>{e(branch["action"])}</p></section>'
    content['CLASSIFICATION_ACTION'] = branch['action']
    content['ACTION_CONTENT'] = render(fields)
    content['RISK_CONTENT'] = render_risk(content['RISK_CONTENT'], risks, scans)
    content['TREND_CONTENT'] = render_financial_analysis(fields)
    source = text(fields.get('sourceFile'))
    validate_material_catalog(fields)
    data_mode = str(fields.get('dataMode') or '')
    source_prefix = '公开数据口径《' if data_mode in ('public_only', 'limited_no_financials') else '用户上传《'
    content['DATA_SCOPE'] = '<div class="report-notes"><section><h3>数据与口径</h3><p>' + source_prefix + e(source) + '》，按原表实际期间、人民币／合并口径；行业洞察公开数据作为核验与补充，缺失不补零。</p></section><section><h3>用途</h3><p>仅用于营销前筛选客户、寻找沟通切口、识别待核问题及安排补件。</p></section><section><h3>边界</h3><p>不构成授信或造假结论；交易、融资需求、担保、诉讼及表外义务须另行核实。</p></section><section><h3>分级</h3><p>A优先：可首访并推进立项；B观察：可首访，暂不立项；C暂缓：先补资料；D信息不足：补充资料后判断。仅为营销优先级，不是信用评级。</p></section></div>'
    content['template_fields'] = fields
    Path(args.output).write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps({'status': 'rendered', 'rating': rating, 'risks': len(risks), 'output': args.output}, ensure_ascii=False))


if __name__ == '__main__':
    main()
