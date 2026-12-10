"""S2b 归一化（本地 CECE MCP）：raw_mcp/*.json → data/*.json（报告 schema）。

- 键名兼容：MCP 出参存在英文/中文两种键名（如 company_total / 企业总数），统一用 pick() 解析；
- 值本地化：占比（"23.2%" 或 0.232）、金额单位（万元/元）统一换算；来源标签改为中文；
- 平台不提供的展示点登记 limitation。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

SOURCE_LABELS = {
    "score": "CECE MCP·产业评分",
    "chain": "CECE MCP·产业链",
    "ent_trend": "CECE MCP·企业画像",
    "ent_capital": "CECE MCP·企业画像",
    "ent_age": "CECE MCP·企业画像",
    "ent_region": "CECE MCP·企业画像",
    "parks": "CECE MCP·园区载体",
    "patent_summary": "CECE MCP·创新能力",
    "fin_summary": "CECE MCP·融资总览",
    "fin_type": "CECE MCP·融资总览",
    "fin_region": "CECE MCP·融资总览",
    "fin_trend": "CECE MCP·融资趋势",
    "fin_events": "CECE MCP·融资事件",
    "fin_inst": "CECE MCP·投资机构",
    "ent_top": "CECE MCP·企业榜单",
    "industry_intro": "CECE MCP·产业简介",
    "research_reports": "CECE MCP·研报观点",
    "policies": "CECE MCP·政策文本",
    "ent_detail": "CECE MCP·企业详情",
    "talent": "CECE MCP·人才支撑",
    "benchmark": "CECE MCP·区域对标",
    "patent_keywords": "CECE MCP·专利文本",
    "policy_analysis": "CECE MCP·政策文本",
    "stats": "派生统计",
    "listed_fin": "CECE MCP·上市企业财务",
}


def pick(d, *keys, default=None):
    if isinstance(d, dict):
        for k in keys:
            v = d.get(k)
            if v is not None:
                return v
    return default


def pct(v):
    if v is None:
        return 0.0
    try:
        if isinstance(v, str) and v.strip().endswith("%"):
            return round(float(v.strip().rstrip("%")), 2)
        f = float(v)
        return round(f * 100, 2) if 0 < f <= 1 else round(f, 2)
    except (TypeError, ValueError):
        return 0.0


def data_of(doc):
    return doc.get("数据", doc) if isinstance(doc, dict) else doc


STOP_TERMS = {
    "一种", "方法", "装置", "系统", "设备", "技术", "及其", "用于", "基于", "新型", "包括", "通过",
    "实现", "提供", "具有", "进行", "以及", "相关", "结构", "组件", "模块", "控制", "检测", "车辆",
    "产业", "发明", "实用", "外观", "设计", "申请", "公开", "有限", "公司", "产品", "服务",
}
COMMON_TERMS = [
    "电动", "电池", "电机", "电控", "控制器", "制动", "刹车", "传动", "变速", "车架", "减震", "悬挂",
    "轮胎", "轮毂", "发动机", "排气", "消声", "催化", "燃油", "喷射", "点火", "充电", "换电", "氢能",
    "燃料电池", "轻量化", "铝合金", "碳纤维", "复合材料", "材料", "涂层", "薄膜", "陶瓷", "高分子",
    "传感器", "雷达", "摄像头", "激光", "光学", "芯片", "半导体", "集成电路", "电路", "器件", "模组",
    "算法", "模型", "数据", "训练", "推理", "识别", "导航", "定位", "通信", "网络", "互联网", "物联网",
    "软件", "硬件", "系统集成", "平台", "云", "边缘计算", "人工智能", "大模型", "多模态", "视觉",
    "语音", "机器人", "自动化", "智能制造", "数字孪生", "仿真", "测试", "试验", "工艺", "制造",
    "焊接", "涂装", "装配", "模具", "加工", "成型", "铸造", "锻造", "热处理", "表面处理", "质量",
    "可靠性", "耐久", "安全", "防盗", "环保", "节能", "减排", "低碳", "绿色", "回收", "循环", "噪声",
    "振动", "舒适", "智能", "网联", "自动驾驶", "辅助驾驶", "智能座舱", "车联网", "域控制", "线控",
    "功能安全", "OTA", "人机交互", "显示", "屏幕", "仪表", "灯具", "座椅", "油箱", "空调", "热管理",
    "电机控制", "电池管理", "储能", "光伏", "风电", "核电", "电网", "输配电", "变压器", "逆变器",
    "变流器", "功率", "封装", "晶圆", "光刻", "刻蚀", "沉积", "离子注入", "清洗", "良率", "制程",
    "零部件", "整机", "解决方案", "运维", "标准", "专利", "认证", "资质", "研发", "中试", "量产",
    "产业化", "示范", "试点", "出口", "出海", "国产化", "替代", "自主可控", "补短板", "强链",
    "延链", "集群", "园区", "基地", "实验室", "研究院", "创新", "孵化", "加速", "基金", "融资",
    "投资", "并购", "上市", "债券", "贷款", "租赁", "保险", "担保", "质押", "供应链", "产业链",
    "价值链", "生态", "场景", "应用", "市场", "客户", "订单", "产能", "产量", "销量", "营收",
    "利润", "成本", "价格", "毛利", "净利", "现金流", "资产", "负债", "周转", "库存", "份额",
    "竞争", "集中度", "壁垒", "风险", "周期", "政策", "补贴", "人才", "团队", "专家", "高校",
    "院所", "论文", "品牌", "渠道", "效率", "韧性", "可控", "类脑", "神经形态", "脉冲神经网络",
    "忆阻器", "脑机接口", "脑电", "神经信号", "神经元", "突触", "解码", "编码", "感知", "认知",
    "存算一体", "低功耗", "高能效", "可解释", "隐私", "数据集", "具身智能", "脑科学", "神经调控",
]
POLICY_KEYWORDS = {
    "技术创新": ["技术攻关", "关键技术", "创新", "研发", "首台套", "首批次", "首版次", "中试", "科技成果"],
    "资金支持": ["资金", "补助", "补贴", "奖励", "基金", "专项", "贴息", "融资", "贷款", "保险补偿"],
    "人才引育": ["人才", "团队", "专家", "院士", "博士后", "职称", "住房", "子女入学"],
    "场景应用": ["场景", "示范", "试点", "应用", "推广", "首用", "政府采购"],
    "标准认证": ["标准", "认证", "检测", "检验", "质量", "知识产权", "专利", "商标"],
    "产业空间": ["园区", "基地", "用地", "土地", "厂房", "载体", "集群", "集聚"],
    "数字绿色": ["数字化", "智能化", "工业互联网", "绿色", "低碳", "节能", "减排", "循环"],
    "开放合作": ["出口", "出海", "国际合作", "外资", "跨境", "贸易", "海外"],
}


def _split_terms(text: str, out: set):
    if not text:
        return
    for part in re.split(r"[与及和、/，,（）()\s]+", str(text)):
        part = re.sub(r"(层|产品|系统|技术|服务|装备|制造|应用|环节|方向)$", "", part.strip())
        if 2 <= len(part) <= 10 and part not in STOP_TERMS:
            out.add(part)


def extract_terms(titles, extra_terms=(), top_n=8):
    """确定性专利名称关键词：词典最长匹配，词典不足时回退 2–4 字高频词。"""
    terms = set(COMMON_TERMS)
    for t in extra_terms:
        _split_terms(t, terms)
    counts = {}
    for title in titles:
        work = str(title or "")
        for term in sorted(terms, key=len, reverse=True):
            if term and term in work:
                counts[term] = counts.get(term, 0) + 1
                work = work.replace(term, " ")
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    if not ranked:
        for title in titles:
            for n in (2, 3, 4):
                for i in range(len(title) - n + 1):
                    s = title[i:i + n]
                    if re.fullmatch(r"[\u4e00-\u9fff]+", s) and s not in STOP_TERMS:
                        counts[s] = counts.get(s, 0) + 1
        ranked = sorted(counts.items(), key=lambda kv: (-kv[1], -len(kv[0]), kv[0]))
    return [{"term": k, "count": v} for k, v in ranked[:top_n] if v > 0]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _cagr(v0, v1, years):
    if v0 and v1 and v0 > 0 and years > 0:
        return round(((v1 / v0) ** (1.0 / years) - 1) * 100, 2)
    return None


def _median_band(rows):
    cum = 0.0
    p25 = p50 = p75 = None
    for r in rows:
        cum += float(r.get("share") or 0)
        if p25 is None and cum >= 25:
            p25 = r.get("name")
        if p50 is None and cum >= 50:
            p50 = r.get("name")
        if p75 is None and cum >= 75:
            p75 = r.get("name")
    return p25, p50, p75


def _concentration(rows, key="count"):
    vals = sorted((float(r.get(key) or 0) for r in rows), reverse=True)
    total = sum(vals)
    if not total:
        return {}
    shares = [v / total for v in vals]
    return {"total": total, "regions": len(vals),
            "cr3": round(sum(shares[:3]) * 100, 2),
            "cr5": round(sum(shares[:5]) * 100, 2),
            "hhi": round(sum(s * s for s in shares) * 10000, 1),
            "top_share": round(shares[0] * 100, 2)}


def build_stats(out):
    rows = []

    def add(metric, value, **extra):
        if value is not None:
            rows.append({"metric": metric, "value": value, **extra})

    et = out.get("ent_trend", {}).get("rows", [])
    full = [r for r in et if str(r.get("period", "")).isdigit() and int(r["period"]) <= 2025]
    if len(full) >= 2:
        a, b = full[0], full[-1]
        yrs = int(b["period"]) - int(a["period"])
        add("ent_stock_cagr", _cagr(a.get("stock"), b.get("stock"), yrs),
            start_year=int(a["period"]), end_year=int(b["period"]),
            start_value=a.get("stock"), end_value=b.get("stock"), unit="%")
        nz = [r for r in full if (r.get("new_reg") or 0) > 0]
        if len(nz) >= 2:
            a2, b2 = nz[0], nz[-1]
            add("ent_new_cagr", _cagr(a2.get("new_reg"), b2.get("new_reg"),
                                      int(b2["period"]) - int(a2["period"])),
                start_year=int(a2["period"]), end_year=int(b2["period"]),
                start_value=a2.get("new_reg"), end_value=b2.get("new_reg"), unit="%")

    for ds, prefix in (("ent_capital", "capital"), ("ent_age", "age")):
        rr = out.get(ds, {}).get("rows", [])
        if not rr:
            continue
        p25, p50, p75 = _median_band(rr)
        add(f"{prefix}_p25", p25)
        add(f"{prefix}_median", p50)
        add(f"{prefix}_p75", p75)
        add(f"{prefix}_sample", sum(int(r.get("count") or 0) for r in rr), unit="家")
    cap = out.get("ent_capital", {}).get("rows", [])
    if cap:
        below500 = sum(int(r.get("count") or 0) for r in cap
                       if r.get("name") in ("100万元以下", "100万~500万元"))
        below1000 = sum(int(r.get("count") or 0) for r in cap
                        if r.get("name") in ("100万元以下", "100万~500万元", "500万~1000万元"))
        sample = sum(int(r.get("count") or 0) for r in cap)
        if sample:
            add("capital_below_500_share", round(100.0 * below500 / sample, 2), unit="%")
            add("capital_below_1000_share", round(100.0 * below1000 / sample, 2), unit="%")

    er = out.get("ent_region", {}).get("rows", [])
    # 区域集中度用完整区域清单（归一化时保留在 _ent_region_all）
    er_all = out.get("_ent_region_all") or er
    rc = _concentration(er_all, "total")
    if rc:
        add("region_cr3", rc["cr3"], unit="%")
        add("region_cr5", rc["cr5"], unit="%")
        add("region_hhi", rc["hhi"])
        add("region_top_share", rc["top_share"], unit="%")
        add("region_total", rc["regions"], unit="个")

    fr = out.get("_fin_region_all") or out.get("fin_region", {}).get("rows", [])
    frc = _concentration(fr, "count")
    if frc:
        add("fin_region_cr3", frc["cr3"], unit="%")
        add("fin_region_cr5", frc["cr5"], unit="%")
        add("fin_region_top_share", frc["top_share"], unit="%")

    ft = out.get("fin_trend", {}).get("rows", [])
    fy = [r for r in ft if 2016 <= int(r["year"]) <= 2025]
    if len(fy) >= 2:
        a, b = fy[0], fy[-1]
        yrs = int(b["year"]) - int(a["year"])
        add("fin_event_cagr", _cagr(a.get("count"), b.get("count"), yrs),
            start_year=a["year"], end_year=b["year"], start_value=a.get("count"), end_value=b.get("count"), unit="%")
        add("fin_amount_cagr", _cagr(a.get("amount_yi"), b.get("amount_yi"), yrs),
            start_year=a["year"], end_year=b["year"], start_value=a.get("amount_yi"), end_value=b.get("amount_yi"), unit="%")

    pt = out.get("patent_trend", {}).get("rows", [])
    if len(pt) >= 3 and int(pt[-1]["year"]) - int(pt[0]["year"]) >= 3:
        a, b = pt[0], pt[-1]
        yrs = int(b["year"]) - int(a["year"])
        add("patent_total_cagr", _cagr(a.get("total"), b.get("total"), yrs),
            start_year=a["year"], end_year=b["year"], start_value=a.get("total"), end_value=b.get("total"), unit="%")
        add("patent_fa_cagr", _cagr(a.get("fa"), b.get("fa"), yrs),
            start_year=a["year"], end_year=b["year"], start_value=a.get("fa"), end_value=b.get("fa"), unit="%")

    ps = out.get("patent_summary", {}).get("rows", [{}])[0]
    if ps.get("total"):
        add("patent_fa_share", round(100.0 * (ps.get("fa") or 0) / ps["total"], 2), unit="%")
        add("patent_fs_share", round(100.0 * (ps.get("fs") or 0) / ps["total"], 2), unit="%")

    # 临时变量不落盘
    out.pop("_ent_region_all", None)
    out.pop("_fin_region_all", None)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    a = ap.parse_args()
    rd = Path(a.run_dir)
    raw = rd / "raw_mcp"
    data_dir = rd / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    meta = json.loads((raw / "manifest.json").read_text(encoding="utf-8"))
    as_of, now = meta.get("as_of", ""), meta.get("fetched_at", "")
    out = {}

    def load(name):
        p = raw / f"{name}.json"
        if not p.exists():
            return None
        return data_of(json.loads(p.read_text(encoding="utf-8")))

    def put(name, rows):
        if rows:
            out[name] = {"dataset": name, "as_of": as_of, "source_cmd": SOURCE_LABELS.get(name, "CECE MCP"),
                         "fetched_at": now, "unit": "", "rows": rows}

    # score ← evaluation
    ev = load("evaluation") or {}
    dims_src = pick(ev, "评分维度明细", "score_dimensions", "评分维度", default=[]) or []
    overall = next((d for d in dims_src
                    if pick(d, "维度", "dimension", "name") == "综合"), None)
    if overall:
        grade = pick(overall, "等级", "grade", default="")
        put("score", [{
            "total": pick(overall, "评分", "分数", "score"),
            "year": int(str(pick(ev, "年份", "year", default=0)) or 0) or None,
            "grade": grade,
            "grade_index": {"A": 4, "B": 3, "C": 2, "D": 1, "E": 0}.get(grade, 4),
            "rank_national": [pick(overall, "全国排名", "rank_national"), pick(overall, "全国同业数", "national_total")],
            "rank_region": [pick(overall, "区域排名", "地区排名", "rank_region"),
                            pick(overall, "区域同业数", "地区同业数", "region_total")],
            "rank_national_label": "全国城市排名",
            "rank_region_label": f"{pick(ev, '区域名称', 'region_name', default='区域')}排名",
            "dims": [{"name": pick(d, "维度", "dimension", "name"),
                      "score": pick(d, "评分", "分数", "score"),
                      "grade": pick(d, "等级", "grade", default="")}
                     for d in dims_src if pick(d, "维度", "dimension", "name") != "综合"]}])

    # benchmark ← 同一产业不同区域评分对比
    rc = load("region_contrast") or {}
    contrast_rows = pick(rc, "对比结果", "rows", default=[]) or []
    DIM_KEYS = ["产业规模", "优质企业", "创新能力", "融资能力", "产业效益", "成长能力"]

    def _dim_val(x, d):
        return pick(x, f"{d}得分", d, f"{d}_score")

    if contrast_rows and overall:
        cur_name = pick(ev, "区域名称", "region_name", default="")
        cur_code = pick(rc, "参数回显", default={}) or {}
        cur_code = pick(cur_code, "region_code", default=meta.get("region_code", ""))
        cur_total = float(pick(overall, "评分", "score", default=0) or 0)

        def norm_region(x):
            return {"region": pick(x, "区域名称", "region_name", default=""),
                    "code": str(pick(x, "区域代码", "region_code", default="")),
                    "score": pick(x, "产业综合得分", "综合评分", "score"),
                    "grade": pick(x, "产业等级", "等级", "grade", default=""),
                    "rank": pick(x, "全国排名", "rank"),
                    "total_regions": pick(x, "全国排名分母", "total", default=len(contrast_rows)),
                    **{d: _dim_val(x, d) for d in DIM_KEYS}}

        curr = next((norm_region(x) for x in contrast_rows
                     if str(pick(x, "区域代码", "region_code", default="")) == str(cur_code)
                     or pick(x, "区域名称", "region_name", default="") == cur_name), None)
        if not curr:
            curr = {"region": cur_name, "code": str(cur_code), "score": cur_total,
                    "grade": pick(overall, "等级", "grade", default=""),
                    "rank": pick(overall, "全国排名", "rank"),
                    "total_regions": pick(overall, "全国同业数", "total", default=len(contrast_rows)),
                    **{d: next((pick(s, "评分", "score") for s in dims_src
                                if pick(s, "维度", "dimension", "name") == d), None) for d in DIM_KEYS}}
        curr["is_current"] = True
        peers = [norm_region(x) for x in contrast_rows
                 if norm_region(x)["region"] != curr["region"] and norm_region(x)["score"] is not None]
        peers.sort(key=lambda r: abs(float(r["score"]) - cur_total))
        peers = peers[:3]
        for r in peers:
            r["is_current"] = False
            for d in DIM_KEYS:
                try:
                    r[f"gap_{d}"] = round(float(r[d]) - float(curr[d]), 2)
                except (TypeError, ValueError):
                    r[f"gap_{d}"] = None
        if peers:
            put("benchmark", [curr] + peers)

    # chain ← chain tree
    tree = pick(load("chain") or {}, "产业树", "tree", "产业链树", default={}) or {}
    layers = pick(tree, "下级节点", "children", "子节点", default=[]) or []
    root_name = pick(tree, "产业名称", "industry_name", default="")
    root_count = pick(tree, "企业数量", "company_count")
    if layers:
        name_map = {1: "上游", 2: "中游", 3: "下游"}
        segs = [x for x in layers if pick(x, "链段序号", "chain_sequence", "链条序号") in (1, 2, 3)]
        if segs:
            blocks = []
            for layer in segs:
                seq = pick(layer, "链段序号", "chain_sequence", "链条序号")
                blocks.append({
                    "name": name_map.get(seq, pick(layer, "产业名称", "industry_name", default="")),
                    "count": pick(layer, "企业数量", "company_count"),
                    "root": pick(layer, "产业名称", "industry_name", default=""),
                    "mids": [{"name": pick(c, "产业名称", "industry_name", default=""),
                              "leaves": [pick(x, "产业名称", "industry_name", default="")
                                         for x in (pick(c, "下级节点", "children", "子节点", default=[]) or [])]}
                             for c in (pick(layer, "下级节点", "children", "子节点", default=[]) or [])]})
            put("chain", [{"mode": "value_chain", "blocks": blocks}])
        else:
            mids = [{"name": pick(x, "产业名称", "industry_name", default=""),
                     "count": pick(x, "企业数量", "company_count"),
                     "leaves": [pick(y, "产业名称", "industry_name", default="")
                                for y in (pick(x, "下级节点", "children", "子节点", default=[]) or [])]}
                    for x in layers]
            put("chain", [{"mode": "taxonomy", "root": root_name or tree.get("产业名称", ""),
                           "count": root_count,
                           "blocks": [{"name": "细分行业", "count": root_count,
                                       "root": root_name, "mids": mids}]}])
            meta.setdefault("limitations", []).append(
                {"dataset": "chain", "reason": "产业链树当前为全国口径的产业分类树（区域企业数未启用），仅用于结构展示"})

    # portrait
    pt = load("portrait") or {}
    total = pick(pt, "company_total", "企业总数")

    def bins(items, ref):
        rows = [{"name": pick(x, "name", "名称", default="未分类"),
                 "count": pick(x, "count", "数量", default=0),
                 "share": pct(pick(x, "ratio", "占比", default=0))} for x in items or []]
        if rows and ref:
            s = sum(r["count"] for r in rows)
            if 0 < s <= ref:
                for r in rows:
                    r["share"] = round(100.0 * r["count"] / ref, 2)
                if s < ref:
                    rows.append({"name": "其他/未分档", "count": ref - s,
                                 "share": round(100.0 * (ref - s) / ref, 2)})
        return rows

    put("ent_capital", bins(pick(pt, "capital_distribution", "注册资本分布", default=[]), total))
    put("ent_age", bins(pick(pt, "age_distribution", "经营年限分布", default=[]), total))

    stock = pick(pt, "scale_trend_stock", "规模趋势存量", default=[]) or []
    incr = pick(pt, "scale_trend_increment", "规模趋势增量", default=[]) or []
    inc_by = {}
    for i in incr:
        inc_by[str(pick(i, "month", "月份", default=""))] = sum(
            pick(x, "company_count", "企业数量", default=0) or 0
            for x in (pick(i, "规模明细", "scale_items", "规模项", default=[]) or []))
    trend = []
    for s in stock:
        m = str(pick(s, "month", "月份", default=""))
        trend.append({"period": m,
                      "stock": sum(pick(x, "company_count", "企业数量", default=0) or 0
                                   for x in (pick(s, "规模明细", "scale_items", "规模项", default=[]) or [])),
                      "new_reg": inc_by.get(m, 0),
                      "total_active": total})
    trend.sort(key=lambda r: r["period"])
    put("ent_trend", trend)

    regions_all = sorted([{"name": pick(x, "region_name", "区域名称", default=""),
                       "total": pick(x, "company_count", "企业数量", default=0),
                       "share": pick(x, "企业数量占比", "share"),
                       "score": pick(x, "综合评分", "score"),
                       "listed": None, "srme": None, "hightech": None}
                      for x in (pick(pt, "region_distribution", "企业区域分布", "区域分布", default=[]) or [])],
                     key=lambda r: -r["total"])
    put("ent_region", regions_all[:10])
    if regions_all:
        out["_ent_region_all"] = regions_all

    parks = []
    for i, x in enumerate((pick(pt, "park_distribution", "园区分布", default=[]) or [])[:10]):
        ptot = pick(x, "park_total_company_count", "园区企业总数", default=0) or 0
        ent = pick(x, "company_count", "入驻企业数", "企业数量", default=0) or 0
        parks.append({"rank": i + 1, "name": pick(x, "park_name", "园区名称", default=""),
                      "region": "", "level": pick(x, "park_class", "园区级别", default=""),
                      "park_total": ptot, "entered": ent,
                      "ratio": round(100.0 * ent / ptot, 2) if ptot else 0})
    put("parks", parks)

    # innovation → patent_summary / patent_trend
    inv = load("innovation") or {}
    types = {pick(x, "名称", "name", "类型"): int(pick(x, "数量", "count", default=0) or 0)
             for x in (pick(inv, "专利类型分布", "patent_type_distribution", default=[]) or [])}
    trend_rows = []
    for t in (pick(inv, "专利趋势", "patent_trend", default=[]) or []):
        parts = {pick(x, "类型", "名称", "name"): int(pick(x, "数量", "count", default=0) or 0)
                 for x in (pick(t, "类型分布", "types", default=[]) or [])}
        yr = pick(t, "年份", "year")
        if yr is None:
            continue
        trend_rows.append({"year": int(str(yr)), "total": sum(parts.values()),
                           "fa": parts.get("发明申请", 0), "sy": parts.get("实用新型", 0),
                           "wg": parts.get("外观设计", 0), "fs": parts.get("发明授权", 0)})
    trend_rows.sort(key=lambda r: r["year"])
    put("patent_trend", trend_rows)
    if types:
        total_p = sum(types.values())
        latest = trend_rows[-1] if trend_rows else {}
        year_new = latest.get("total")
        if year_new is None:
            raw_new = pick(inv, "专利新增", "patent_new")
            year_new = raw_new if isinstance(raw_new, (int, float)) and raw_new >= 0 else None
        put("patent_summary", [{"total": total_p,
                                "fa": types.get("发明申请", 0), "sy": types.get("实用新型", 0),
                                "wg": types.get("外观设计", 0), "fs": types.get("发明授权", 0),
                                "parts_complete": True,
                                "year_new": year_new,
                                "new_year": latest.get("year") or pick(inv, "年份", "year"),
                                "year_new_fa": latest.get("fa", 0),
                                "year_new_fs": latest.get("fs", 0),
                                "year_new_sy": latest.get("sy", 0)}])

    # 专利名称关键词（按年样本）
    extra_terms = [meta.get("industry_name", "")]
    for ch_row in out.get("chain", {}).get("rows", []):
        for b in ch_row.get("blocks", []):
            extra_terms.append(b.get("root", ""))
            for m in b.get("mids", []):
                extra_terms.append(m.get("name", ""))
                extra_terms.extend(m.get("leaves", []) or [])
    kw_rows = []
    for p in sorted(raw.glob("patents_*.json")):
        yr = p.stem.split("_", 1)[-1]
        d = load(f"patents_{yr}") or {}
        items = pick(d, "专利列表", "items", default=[]) or []
        titles = [pick(x, "专利名称", "title", default="") for x in items]
        titles = [t for t in titles if t]
        if titles:
            kw_rows.append({"period": str(yr), "sample_size": len(titles),
                            "terms": extract_terms(titles, extra_terms, top_n=8)})
    kw_rows.sort(key=lambda r: r["period"])
    put("patent_keywords", kw_rows)

    # 融资
    fo = load("fin_overview") or {}
    put("fin_type", [{"name": pick(x, "financing_type", "融资类型", default=""),
                      "count": pick(x, "event_count", "事件数", default=0),
                      "share": pct(pick(x, "share", "占比", default=0))}
                     for x in (pick(fo, "by_financing_type", "融资类型分布", "按融资类型", default=[]) or [])])
    def region_label(x):
        full = pick(x, "地区全称", "full_name", default="")
        if full:
            parts = [p for p in str(full).split("/") if p]
            if parts:
                return parts[-1]
        return pick(x, "region_name", "区域名称", default="")

    region_map = {}
    for x in (pick(fo, "by_region", "地区分布", "按区域", default=[]) or []):
        name = region_label(x)
        if not name:
            continue
        agg = region_map.setdefault(name, {"name": name, "count": 0, "amount_wan": 0.0})
        agg["count"] += int(pick(x, "event_count", "事件数", default=0) or 0)
        amt = float(pick(x, "amount", "金额", default=0) or 0)
        unit = str(pick(x, "unit", "单位", default="万元") or "万元")
        agg["amount_wan"] += amt / 1e4 if unit == "元" else amt * 1e4 if unit == "亿元" else amt
    fin_all = sorted(region_map.values(), key=lambda r: -r["count"])
    put("fin_region", fin_all[:10])
    if fin_all:
        out["_fin_region_all"] = fin_all

    ft = load("fin_trend") or {}
    rows = []
    for y in pick(ft, "yearly_trend", "历年趋势", "年度趋势", default=[]) or []:
        try:
            yr = int(pick(y, "year", "年份"))
        except (TypeError, ValueError):
            continue
        cnt = int(pick(y, "event_count", "事件数", default=0) or 0)
        amt = float(pick(y, "amount", "金额", default=0) or 0)
        if 2010 <= yr <= 2100 and (cnt > 0 or amt > 0):
            rows.append({"year": yr, "amount_yi": round(amt / 1e4, 2), "count": cnt})
    put("fin_trend", rows)
    if rows:
        total_count = sum(r["count"] for r in rows)
        total_amount = sum(r["amount_yi"] for r in rows)
        active = max(rows, key=lambda r: r["count"])
        top = max(rows, key=lambda r: r["amount_yi"])
        put("fin_summary", [{"count": total_count, "amount_yi": round(total_amount, 2),
                             "start_year": rows[0]["year"],
                             "active_year": active["year"], "active_count": active["count"],
                             "top_year": top["year"], "top_amount_yi": round(top["amount_yi"], 2)}])
    elif pick(fo, "event_count", "事件数") is not None:
        put("fin_summary", [{"count": pick(fo, "event_count", "事件数")}])

    fe = load("fin_events") or {}
    evrows = []
    for i, e in enumerate(pick(fe, "events", "融资事件列表", "事件列表", default=[]) or []):
        financiers = pick(e, "financiers", "融资方", default=[]) or []
        invs = pick(e, "investors", "投资方", default=[]) or []
        name = next((pick(f, "company", "企业", default="") for f in financiers if pick(f, "company", "企业")), "—")
        amt = float(pick(e, "amount", "金额", default=0) or 0)
        unit = str(pick(e, "amount_unit", "金额单位", default="万元") or "万元")
        amount_wan = amt / 1e4 if unit == "元" else amt * 1e4 if unit == "亿元" else amt
        evrows.append({"rank": i + 1, "name": name,
                       "amount_wan": amount_wan,
                       "round": pick(e, "sub_type", "子类型", "轮次", default="—") or "—",
                       "date": pick(e, "finance_date", "融资日期", default="—") or "—",
                       "investors": "、".join(pick(x, "company", "企业", default="") for x in invs[:4]) or "—"})
    evrows.sort(key=lambda r: -r["amount_wan"])
    evrows = evrows[:10]
    for i, r in enumerate(evrows, 1):
        r["rank"] = i
    put("fin_events", evrows)

    fi = load("fin_investors") or {}
    inst_rows = []
    for i, x in enumerate(pick(fi, "investors", "投资方", "投资机构", default=[]) or []):
        amt = float(pick(x, "invest_amount", "投资金额", default=0) or 0)
        unit = pick(x, "invest_amount_unit", "投资金额单位", "金额单位", default="元")
        yi = amt / 1e8 if unit == "元" else amt if unit == "亿元" else amt / 1e4
        inst_rows.append({"rank": i + 1, "name": pick(x, "investor_name", "投资方名称", "机构名称", default=""),
                          "stages": "、".join(pick(x, "stages", "投资阶段", "阶段", default=[]) or []) or "—",
                          "count": pick(x, "event_count", "事件数", default=0),
                          "amount_yi": round(yi, 2)})
    inst_rows.sort(key=lambda r: (-(r["count"] or 0), -r["amount_yi"]))
    inst_rows = inst_rows[:10]
    for i, r in enumerate(inst_rows, 1):
        r["rank"] = i
    put("fin_inst", inst_rows)

    # 上市企业财务（季度，作为产业效益的上市口径参照）
    lf = load("listed_fin") or {}
    lf_trend = pick(lf, "上市企业财务趋势", default={}) or {}
    lf_map = {}
    for k, v in (lf_trend.items() if isinstance(lf_trend, dict) else []):
        m = re.match(r"(.+?)-年份(\d{4})第([1-4])季度$", str(k))
        if not m:
            continue
        metric, yr, q = m.groups()
        period = f"{yr}Q{q}"
        if metric == "加总营业总收入":
            lf_map.setdefault(period, {})["revenue_yi"] = _num(v)
        elif metric == "平均销售毛利率":
            lf_map.setdefault(period, {})["gross_margin"] = _num(v)
        elif metric == "平均销售净利率":
            lf_map.setdefault(period, {})["net_margin"] = _num(v)
        elif metric == "净资产收益率_摊薄":
            lf_map.setdefault(period, {})["roe"] = _num(v)
        elif metric == "平均资产负债率":
            lf_map.setdefault(period, {})["debt_ratio"] = _num(v)
    lf_rows = [{"period": k, **v} for k, v in lf_map.items() if v.get("revenue_yi") is not None]
    lf_rows.sort(key=lambda r: (int(r["period"][:4]), int(r["period"][-1])))
    put("listed_fin", lf_rows[-8:])

    # 产业简介（明细）+ 统计范畴
    ind = load("industry_detail") or {}
    intro = pick(ind, "产业简介", "intro")
    if intro:
        ner = load("ner_resolution") or {}
        primary = pick(ner, "primary", default={}) or {}
        put("industry_intro", [{"intro": str(intro),
                                "chain_path": pick(ind, "产业链路径", "chain_path", default=""),
                                "company_total": pick(ind, "企业数量", "company_total"),
                                "code": pick(primary, "产业编码", "产业代码", default=meta.get("industry_code", "")),
                                "system": pick(primary, "产业体系", "产业类型", default=meta.get("industry_type", "")),
                                "path": pick(primary, "所属路径", default=pick(ind, "产业链路径", "chain_path", default="")),
                                "root": pick(primary, "根类目", default=""),
                                "level": pick(primary, "级别", default="")}])

    # 研报观点（明细，定性）
    rep = load("reports") or {}
    reports = []
    seen_report = {}
    for x in (pick(rep, "报告列表", "items", default=[]) or []):
        title = pick(x, "标题", "title", default="")
        if not title:
            continue
        org = pick(x, "发布机构", "publisher", default="") or "—"
        if title in seen_report:
            if org != "—" and seen_report[title]["org"] in ("", "—"):
                seen_report[title]["org"] = org
            continue
        row = {"title": title,
               "org": org,
               "date": str(pick(x, "发布时间", "publish_date", default="")),
               "rating": pick(x, "评级", "rating", default="—") or "—",
               "pages": pick(x, "页数", "pages")}
        seen_report[title] = row
        reports.append(row)
        if len(reports) >= 5:
            break
    put("research_reports", reports)

    # 政策环境（产业政策库 + 正文）
    new_pol = load("policy_list")
    legacy_pol = new_pol is None
    pol = new_pol or load("policies") or {}
    kw = str(meta.get("industry_name") or "").strip()
    policy_detail_rows = load("policy_details") or []
    detail_map = {}
    for d in policy_detail_rows:
        pid = str(pick(d, "policy_id", "id", default=""))
        dd = pick(d, "detail", default={}) or {}
        detail_map[pid] = data_of(dd) or {}
    raw_list = pick(pol, "政策列表", "items", default=[]) or []
    policies = []
    policy_meta = []
    seen_titles = set()
    for x in raw_list:
        title = pick(x, "政策标题", "标题", "title", default="")
        if not title:
            continue
        if legacy_pol and kw:
            tags_old = pick(x, "产业标签", "industry_tags", default=[]) or []
            if not (kw in title or any(kw in str(t) for t in tags_old)):
                continue
        tags_obj = pick(x, "政策标签", default={}) or {}
        themes = pick(tags_obj, "政策主题", default=None)
        if not isinstance(themes, list):
            themes = pick(x, "政策主题", "themes", default=[]) or []
        if not themes:
            themes = pick(x, "产业标签", "industry_tags", default=[]) or []
        core = re.search(r"《(.+?)》", title)
        key = core.group(1) if core else title
        if key in seen_titles:
            continue
        seen_titles.add(key)
        level = pick(x, "政策级别", "level", default="—") or "—"
        ptype = pick(x, "政策类型", "type", default="—") or "—"
        policy_meta.append({"level": level, "type": ptype, "themes": themes})
        if len(policies) >= 5:
            continue
        pid = str(pick(x, "政策编号", "政策ID", "id", default=""))
        detail = detail_map.get(pid, {})
        summary = str(pick(detail, "摘要", "summary", default="") or "")
        body = str(pick(detail, "正文", "content", default="") or "")
        policies.append({"id": pid, "title": title,
                         "dept": pick(x, "发布机构", "dept", default="") or "—",
                         "date": str(pick(x, "发布时间", "publish_date", default="")),
                         "level": level,
                         "type": ptype,
                         "summary": summary,
                         "themes": "、".join(str(t) for t in themes[:4]),
                         "text_len": len(body)})
    put("policies", policies)

    # 政策文本统计（级别/类型/主题/关键词）
    if policy_meta:
        pa = [{"dimension": "total", "name": "政策数", "count": len(policy_meta)}]
        for dim, key in (("level", "level"), ("type", "type")):
            for name, count in Counter(p.get(key) or "—" for p in policy_meta).most_common():
                pa.append({"dimension": dim, "name": name, "count": count})
        all_themes = []
        for p in policy_meta:
            all_themes.extend([str(t) for t in (p.get("themes") or []) if t])
        for name, count in Counter(all_themes).most_common(8):
            pa.append({"dimension": "theme", "name": name, "count": count})
        for group, words in POLICY_KEYWORDS.items():
            hits = 0
            for pid, detail in detail_map.items():
                text = str(pick(detail, "摘要", default="") or "") + str(pick(detail, "正文", default="") or "")
                hits += sum(text.count(w) for w in words)
            if hits:
                pa.append({"dimension": "keyword", "name": group, "count": hits})
        put("policy_analysis", pa)
    if raw_list and not policies:
        meta.setdefault("limitations", []).append(
            {"dataset": "policies", "reason": "产业政策库未返回可展示记录"})
    elif not raw_list:
        meta.setdefault("limitations", []).append(
            {"dataset": "policies", "reason": "产业政策库未返回记录"})

    # 企业详情（知产/资质）
    det = load("ent_detail") or []
    patent_map = {}
    detail_rows = []
    for e in det:
        name = pick(e, "name", "企业名称", default="")
        ip = pick(e, "ip", default={}) or {}
        ipd = pick(ip, "数据", default=ip) or {}
        counts = pick(ipd, "分类计数", "counts", default={}) or {}
        patent_map[name] = pick(counts, "专利", "patents")
        if "qualification" not in e:
            continue
        q = pick(e, "qualification", default={}) or {}
        qd = pick(q, "数据", default=q) or {}
        qcounts = {k: len(v) if isinstance(v, list) else (v or 0)
                   for k, v in qd.items() if isinstance(v, (list, int))}
        detail_rows.append({"rank": pick(e, "rank", default=len(detail_rows) + 1),
                            "name": name,
                            "patents": pick(counts, "专利", "patents"),
                            "inventions": pick(counts, "发明专利", default=0),
                            "utility": pick(counts, "实用新型", default=0),
                            "designs": pick(counts, "外观设计", default=0),
                            "trademarks": pick(counts, "商标", default=0),
                            "software": pick(counts, "软件著作权", default=0),
                            "tech_quals": qcounts.get("科技资质", 0),
                            "honors": qcounts.get("荣誉奖项", 0),
                            "standards": qcounts.get("标准制定", 0)})
    put("ent_detail", detail_rows)

    # 人才支撑（计数可用时）
    tal = load("talent") or {}
    if pick(tal, "总数", "total") is not None:
        put("talent", [{"total": pick(tal, "总数", "total"),
                        "high_level": pick(tal, "高层次人才数", "high_level"),
                        "rank": pick(tal, "区域排名", "rank")}])
    else:
        meta["limitations"].append({"dataset": "talent", "reason": "人才接口未返回计数（后端统计未就绪）"})

    # ent_top ← find_companies
    top = load("ent_top") or {}
    items = pick(top, "items", "企业列表", "列表", default=[]) or []
    rows = []
    for i, it in enumerate(items):
        si = pick(pick(it, "评分信息", "scoreInfo", default={}) or {}, "综合评分", "valueScore", "价值评分")
        if isinstance(si, dict):
            si = pick(si, "得分", "scoreValue", "分值")
        bi = pick(it, "工商信息", "basicInfo", default={}) or {}
        ri = pick(it, "地址信息", "regionInfo", "区域信息", default={}) or {}
        rows.append({"rank": i + 1, "name": pick(it, "企业名称", "companyName", default=""),
                     "district": f"{pick(ri, '市', 'cityName', default='')}/{pick(ri, '区县', 'districtName', default='')}".strip("/"),
                     "reg_cap": pick(bi, "注册资本", "registeredCapital", default="—"),
                     "patents": patent_map.get(pick(it, "企业名称", "companyName", default="")),
                     "score": float(si) if si not in (None, "") else None})
    put("ent_top", rows)

    for name in ["ent_structure", "patent_value", "patent_tech",
                 "patent_region", "patent_applicant", "fin_round"]:
        meta["limitations"].append({"dataset": name,
                                    "reason": "本地 CECE MCP 当前版本不提供该展示点（口径边界，非缺数）"})
    if not out.get("listed_fin"):
        meta["limitations"].append({"dataset": "fin_index",
                                    "reason": "上市企业财务接口未返回数据"})
    if kw_rows:
        meta["limitations"].append({"dataset": "patent_keywords",
                                    "reason": "技术关键词基于公开专利名称的年度前 100 件样本，未使用专利全文"})

    put("stats", build_stats(out))

    manifest = {"as_of": as_of, "sources": {k: v["source_cmd"] for k, v in out.items()},
                "limitations": [], "fetched_at": now, "source_mode": "mcp"}
    seen = set()
    for l in meta.get("limitations", []):
        k = (l.get("dataset"), l.get("reason"))
        if k not in seen:
            seen.add(k)
            manifest["limitations"].append(l)

    for name, doc in out.items():
        (data_dir / f"{name}.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    (data_dir / "data_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"datasets": sorted(out), "limitations": len(manifest["limitations"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())