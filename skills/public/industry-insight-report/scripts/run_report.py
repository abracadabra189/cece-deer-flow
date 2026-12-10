"""产业洞察报告单报告流水线编排（S0–S5）。退出码 0=ok / 1=门禁失败 / 2=数据全缺。

制品统一由 cecemate-format 渲染：本技能只产出数据、分析与规范 content.json，
最终 MD/HTML/DOCX/PDF 与 artifact_check.json 都来自
`cecemate-format/scripts/render.py content.json --out DIR --formats md,html,docx,pdf`。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
import llm_client  # noqa: E402

P = lambda *a: str(Path(*a))  # noqa: E731


def fmt(v):
    if v is None:
        return "—"
    f = float(v)
    return f"{int(round(f)):,}" if abs(f - round(f)) < 1e-9 else f"{f:,.2f}"


def p2(v):
    if v is None:
        return "—"
    return f"{float(v):.2f}"


def dash(v):
    return "—" if v is None else fmt(v)


def cn_date(iso):
    y, m, d = iso.split("-")
    return f"{y} 年 {int(m)} 月 {int(d)} 日"


class Run:
    def __init__(self, rd: Path):
        self.rd = rd
        rd.mkdir(parents=True, exist_ok=True)
        pf = rd / "progress.json"
        self.progress = json.loads(pf.read_text(encoding="utf-8")) if pf.exists() else {}

    def done(self, stage):
        return self.progress.get(stage, {}).get("status") == "passed"

    def mark(self, stage, status, **extra):
        self.progress[stage] = {"status": status, "at": dt.datetime.now().isoformat(), **extra}
        (self.rd / "progress.json").write_text(json.dumps(self.progress, ensure_ascii=False, indent=2), encoding="utf-8")

    def py(self, script, *args):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        return subprocess.run([sys.executable, P(HERE, script), *map(str, args)],
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env)


def load_data(rd):
    data = {}
    for p in sorted((rd / "data").glob("*.json")):
        if p.name != "data_manifest.json":
            d = json.loads(p.read_text(encoding="utf-8"))
            data[d["dataset"]] = d
    manifest = json.loads((rd / "data" / "data_manifest.json").read_text(encoding="utf-8"))
    return data, manifest


# ---------------------------------------------------------------- S0 spec

NAV = ["产业评分", "产业图谱", "企业画像", "产业创新", "产业发展"]
DATA_ORDER = ["score", "chain", "ent_trend", "ent_structure", "ent_capital", "ent_age",
              "ent_region", "ent_top", "patent_summary", "patent_trend", "patent_value",
              "patent_tech", "patent_region", "patent_applicant", "fin_summary", "fin_index",
              "fin_trend", "fin_type", "fin_round", "fin_region", "fin_events", "fin_inst",
              "parks", "parks_ratio"]


def s0_spec(args, rd: Path, run: Run):
    if run.done("S0"):
        return json.loads((rd / "spec.json").read_text(encoding="utf-8"))
    fx_meta = None
    if args.fixture:
        fx_meta = json.loads(Path(args.fixture).read_text(encoding="utf-8"))["meta"]
    region = fx_meta["region"] if fx_meta else {"adcode": args.region_code, "name": args.region_name or args.region_code}
    industry = fx_meta["industry"] if fx_meta else {"code": args.industry_code, "name": args.industry_name or args.industry_code, "category": ""}
    as_of = args.as_of or (fx_meta or {}).get("as_of") or dt.date.today().isoformat()
    today = dt.date.today()
    spec = {
        "task_id": f"{industry['code']}-{region['adcode']}-{as_of}",
        "region_code": region["adcode"], "region_name": region["name"],
        "industry_code": industry["code"], "industry_name": industry["name"],
        "category": industry.get("category", ""),
        "as_of": as_of, "as_of_cn": cn_date(as_of),
        "generated_cn": f"{today.year} 年 {today.month} 月 {today.day} 日",
        "generated_iso": today.isoformat(),
        "report_no": f"{industry['code']}-{region['adcode']}-{as_of}",
        "doc_title": f"{region['name']}{industry['name']}产业洞察报告",
        "nav": NAV, "data_order": DATA_ORDER,
        "options": {"public_web": args.public_web},
        "title": "产业洞察报告",
    }
    (rd / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    run.mark("S0", "passed")
    return spec


def artifact_basename(spec) -> str:
    title = spec.get("doc_title") or f"{spec['region_name']}{spec['industry_name']}产业洞察报告"
    return re.sub(r'[\\/:*?"<>|\s]+', "", title)


# ---------------------------------------------------------------- S1 framework

def s1_framework(spec, rd: Path, run: Run):
    if run.done("S1"):
        return json.loads((rd / "framework.json").read_text(encoding="utf-8"))
    reg = json.loads((SKILL / "references" / "frameworks" / "registry.json").read_text(encoding="utf-8"))
    focus_reg = json.loads((SKILL / "references" / "frameworks" / "industry_focus.json").read_text(encoding="utf-8"))
    name = spec["industry_name"]
    nodes = focus_reg.get("nodes", {})
    node = nodes.get(spec["industry_code"])
    if not node:
        candidates = [dict(v, code=k) for k, v in nodes.items()
                      if name and (v["name"] in name or name in v["name"])]
        node = max(candidates, key=lambda n: len(n["name"])) if candidates else None
    focus_id = node.get("category") if node else None
    if not focus_id:
        for c in focus_reg["categories"].values():
            if any(item["title"] in name for item in c["analysis_focus"]):
                focus_id = next(k for k, v in focus_reg["categories"].items() if v is c)
                break
    cat = next((c for c in reg["categories"] if c["id"] == (focus_id or spec.get("category"))), None)
    assumed = False
    if not cat:
        cat = next((c for c in reg["categories"] if any(k in name for k in c["keywords"])), None)
    if not cat:
        cat = next(c for c in reg["categories"] if c["id"] == "future_industry")
        assumed = True
    focus = focus_reg["categories"].get(focus_id or cat["id"]) or {}
    positioning = (focus_reg.get("positioning") or {}).get(focus_id or cat["id"], {})
    focus_items = list(focus.get("analysis_focus", []))
    special = focus_reg.get("node_focus", {}).get((node or {}).get("name", ""), [])
    if special:
        focus_items = [{"title": "产业专属关注", "questions": special, "metrics": [], "charts": []}] + focus_items
    combo = next(c for c in reg["combination_rules"] if c["id"] == cat["default_combo"])
    ch = {
        "一": ["scorecard6"], "二": ["value_chain"], "三": ["porter_diamond", "scorecard6"],
        "四": ["four_chains", "patent_value"], "五": ["four_chains", "lifecycle"],
    }
    if combo["id"] == "future_industry_composite":
        ch["四"] += ["gartner"]
        ch["五"] += ["mckinsey_arenas"]
    if combo["id"] == "demand_side_composite":
        ch["五"] = ["lifecycle", "swot"]
    fw = {"category": cat["id"], "category_name": cat["name"], "combo": combo["id"],
          "assumed": assumed, "members": combo["members"], "merged_logic": combo["merged_logic"],
          "chapters": [{"id": k, "frameworks": v,
                        "reasoning_chain": [f for fid in v for f in
                                            next(x["reasoning_chain"] for x in reg["frameworks"] if x["id"] == fid)][:6]}
                       for k, v in ch.items()],
          "node": {"code": (node or {}).get("code", spec["industry_code"]), "name": (node or {}).get("name", name)},
          "focus": {"category": focus_id or cat["id"],
                    "category_name": focus.get("name", cat["name"]),
                    "positioning": positioning,
                    "analysis_focus": focus_items,
                    "watch_risks": focus.get("watch_risks", [])},
          "downgrades": []}
    (rd / "framework.json").write_text(json.dumps(fw, ensure_ascii=False, indent=2), encoding="utf-8")
    run.mark("S1", "passed")
    return fw


# ---------------------------------------------------------------- S3 文稿

def _top(rows, key, n=3):
    def val(r):
        v = r.get(key)
        try:
            return float(str(v).replace(",", "").replace("%", "")) if v is not None else float("-inf")
        except (TypeError, ValueError):
            return float("-inf")
    return sorted(rows, key=val, reverse=True)[:n]


def stat(data, name):
    rows = data.get("stats", {}).get("rows", [])
    return next((r for r in rows if r.get("metric") == name), {})


DIM_ORDER = ["产业规模", "优质企业", "创新能力", "融资能力", "产业效益", "成长能力"]


def fact_paras(ds, data, spec):
    rows = data.get(ds, {}).get("rows", [])
    if not rows:
        return []
    R, I = spec["region_name"], spec["industry_name"]
    if ds == "score":
        r = rows[0]
        dims = sorted(r["dims"], key=lambda d: -d["score"])[:3]
        return [f"在 {r['year']} 年度产业综合评估中，{R}{I}的综合评分为 [[b:{p2(r['total'])} 分]]，"
                f"位于全国城市排名[[b:第 {r['rank_national'][0]} 名]]，{r['rank_region_label']}[[b:第 {r['rank_region'][0]} 名]]。"
                f"分项表现上，{R}{I}在{'、'.join(d['name'] for d in dims)}维度表现突出。"]
    if ds == "ent_trend":
        if len(rows) >= 2 and rows[-2].get("stock"):
            a, b = rows[-2], rows[-1]
            g = 100.0 * (b["stock"] - a["stock"]) / a["stock"]
            lab_b = b.get("period") or str(b.get("year"))
            lab_a = a.get("period") or str(a.get("year"))
            cmp_lab = "同比" if str(lab_b).isdigit() and len(str(lab_b)) == 4 else f"较 {lab_a} 年末"
            active = b.get("total_active")
            basis = f"；在营企业 [[b:{fmt(active)} 家]]（与规模序列口径不同）" if active and active != b["stock"] else ""
            st = stat(data, "ent_stock_cagr")
            sn = stat(data, "ent_new_cagr")
            cagr_txt = ""
            if st.get("value") is not None:
                cagr_txt = (f" {st.get('start_year')}—{st.get('end_year')} 年存量企业复合年均增长率（CAGR）为 [[b:{p2(st['value'])}%]]")
                if sn.get("value") is not None:
                    cagr_txt += f"，新注册企业 CAGR 为 [[b:{p2(sn['value'])}%]]"
                cagr_txt += "。"
            return [f"截至 {spec['as_of_cn']}，{R}{I}规模序列存量企业 [[b:{fmt(b['stock'])} 家]]（{lab_b} 口径，登记口径）{basis}，"
                    f"{cmp_lab}增长 [[b:{p2(g)}%]]。其中，当期（{lab_b}）新注册企业 [[b:{fmt(b['new_reg'])} 家]]。{cagr_txt}"]
        b = rows[-1]
        lab_b = b.get("period") or str(b.get("year"))
        return [f"截至 {spec['as_of_cn']}，{R}{I}规模序列存量企业 [[b:{fmt(b['stock'])} 家]]（{lab_b} 口径）；"
                f"上期可比基数缺失，增速不予计算（数据限制）。"]
    if ds == "ent_structure":
        r = rows[0]
        parts = [f"截至 {spec['as_of_cn']}，{R}{I}存量企业 [[b:{fmt(r['total'])} 家]]"]
        if r.get("listed") is not None:
            parts.append(f"上市企业 [[b:{fmt(r['listed'])} 家]]，占比 [[b:{p2(r['listed_share'])}%]]")
        if r.get("srme") is not None:
            parts.append(f"专精特新企业 [[b:{fmt(r['srme'])} 家]]，占比 [[b:{p2(r['srme_share'])}%]]")
        if r.get("hightech") is not None:
            parts.append(f"高新技术企业 [[b:{fmt(r['hightech'])} 家]]，占比 [[b:{p2(r['hightech_share'])}%]]")
        return ["。其中，".join(parts) + "。"]
    if ds in ("ent_capital", "ent_age"):
        lab = "注册资本在" if ds == "ent_capital" else "经营年限在"
        metric = "注册资本" if ds == "ent_capital" else "经营年限"
        prefix = "capital" if ds == "ent_capital" else "age"
        t = _top(rows, "count")
        least = min(rows, key=lambda r: r.get("count") or 0)
        base = (f"从{metric}分布看（样本 {fmt(sum(r.get('count') or 0 for r in rows))} 家），{R}{I}{lab}[[b:{t[0]['name']}]]的企业最多，有 [[b:{fmt(t[0]['count'])} 家]]，占比 [[b:{p2(t[0]['share'])}%]]；"
                f"其次是{lab}[[b:{t[1]['name']}]]的企业，有 [[b:{fmt(t[1]['count'])} 家]]，占比 [[b:{p2(t[1]['share'])}%]]；"
                f"{lab}[[b:{least['name']}]]的企业最少，有 [[b:{fmt(least['count'])} 家]]，"
                f"占比 [[b:{p2(least['share'])}%]]。")
        p25, p50, p75 = (stat(data, f"{prefix}_p25").get("value"),
                         stat(data, f"{prefix}_median").get("value"),
                         stat(data, f"{prefix}_p75").get("value"))
        if p50:
            base += f"按累计占比定位，中位数落在[[b:{p50}]]区间，P25 为 [[b:{p25 or '—'}]]、P75 为 [[b:{p75 or '—'}]]。"
        if ds == "ent_capital":
            b500 = stat(data, "capital_below_500_share").get("value")
            b1000 = stat(data, "capital_below_1000_share").get("value")
            if b500 is not None:
                base += f"注册资本 500 万元以下企业合计占 [[b:{p2(b500)}%]]"
                if b1000 is not None:
                    base += f"，1,000 万元以下合计占 [[b:{p2(b1000)}%]]"
                base += "，整体以中小资本企业为主体。"
        return [base]
    if ds == "ent_region":
        t = _top(rows, "total")
        base = (f"截至 {spec['as_of_cn']}，{R}{I}上榜区域企业合计 [[b:{fmt(sum(r['total'] for r in rows))} 家（前 {len(rows)} 区域合计）]]，"
                f"企业数量排名前三的区域依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"企业数量分别为 [[b:{'、'.join(fmt(r['total']) for r in t)}]] 家。")
        cr3 = stat(data, "region_cr3").get("value")
        hhi = stat(data, "region_hhi").get("value")
        if cr3 is not None:
            base += f"按全部区域计，CR3 为 [[b:{p2(cr3)}%]]"
            if hhi is not None:
                base += f"，HHI 为 [[b:{fmt(hhi)}]]"
            base += "，区域集聚程度据此判断。"
        return [base]
    if ds == "patent_summary":
        r = rows[0]
        fa_share = stat(data, "patent_fa_share").get("value")
        fs_share = stat(data, "patent_fs_share").get("value")
        share_txt = ""
        if fa_share is not None:
            share_txt = f"发明申请占 [[b:{p2(fa_share)}%]]"
            if fs_share is not None:
                share_txt += f"、发明授权占 [[b:{p2(fs_share)}%]]"
            share_txt += "，"
        head = (f"截至 {spec['as_of_cn']}，{R}{I}累计公开专利 [[b:{fmt(r['total'])} 件]]，其中发明申请 [[b:{fmt(r['fa'])} 件]]、"
                f"发明授权 [[b:{fmt(r['fs'])} 件]]、实用新型 [[b:{fmt(r['sy'])} 件]]、外观设计 [[b:{fmt(r['wg'])} 件]]；{share_txt}"
                f"专利结构以{'发明申请' if (fa_share or 0) >= 30 else '实用新型与外观设计'}为主。")
        st = stat(data, "patent_total_cagr")
        if st.get("value") is not None:
            head += f"{st.get('start_year')}—{st.get('end_year')} 年公开专利总量 CAGR 为 [[b:{p2(st['value'])}%]]。"
        if r.get("year_new") is None:
            return [head + "当年新增公开量数据缺失，新增趋势暂不判断（数据限制）。"]
        return [head + f"在 {r.get('new_year') or spec['as_of'][:4]} 年公开的专利共 [[b:{fmt(r['year_new'])} 件]]，"
                       f"其中发明申请 [[b:{fmt(r['year_new_fa'])} 件]]、实用新型 [[b:{fmt(r['year_new_sy'])} 件]]。"]
    if ds == "patent_value":
        r = rows[0]
        top = max(r["dist"], key=lambda d: d["count"])
        td = r["top_dim"]
        return [f"截至 {spec['as_of_cn']}，{R}{I}相关专利总计 [[b:{fmt(sum(d['count'] for d in r['dist']))} 件]]，"
                f"综合价值评分为 [[b:{top['score']} 分]]的专利数量最多，为 [[b:{fmt(top['count'])} 件]]，占比 [[b:{p2(top['share'])}%]]。"
                f"分项维度上，{'；'.join(f'{k}评分为 [[b:{v[0]} 分]]的专利数量最多，为 [[b:{fmt(v[1])} 件]]，占比 [[b:{p2(v[2])}%]]' for k, v in td.items())}。"]
    if ds in ("patent_tech", "patent_applicant"):
        t = _top(rows, "count" if ds == "patent_tech" else "total")
        key = "count" if ds == "patent_tech" else "total"
        lab = "关键技术" if ds == "patent_tech" else "申请人"
        return [f"截至 {spec['as_of_cn']}，{R}{I}专利数量排名前三的{lab}依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"专利数量分别为 [[b:{'、'.join(fmt(r[key]) for r in t)}]] 件。"]
    if ds == "patent_region":
        t = _top(rows, "total")
        return [f"截至 {spec['as_of_cn']}，{R}{I}专利数量排名前三的区域依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"专利数量分别为 [[b:{'、'.join(fmt(r['total']) for r in t)}]] 件。"]
    if ds == "fin_summary":
        r = rows[0]
        s = f"自 {r.get('start_year') or ''} 年以来，{R}{I}累计发生各类融资 [[b:{fmt(r['count'])} 次]]"
        if r.get("amount_yi") is not None:
            s += f"，总融资金额达 [[b:{p2(r['amount_yi'])} 亿元]]"
        s += "。"
        fc = stat(data, "fin_event_cagr")
        fa = stat(data, "fin_amount_cagr")
        if fc.get("value") is not None:
            s += f"{fc.get('start_year')}—{fc.get('end_year')} 年融资事件数 CAGR 为 [[b:{p2(fc['value'])}%]]"
            if fa.get("value") is not None:
                s += f"，融资金额 CAGR 为 [[b:{p2(fa['value'])}%]]"
            s += "；"
            if fa.get("value") is not None and fa["value"] > fc["value"]:
                s += "金额增速高于事件增速，平均单笔融资规模上行，资本向头部与高潜力项目集中。"
            else:
                s += "事件增速不低于金额增速，融资主体扩容较快，但大额股权融资供给相对有限。"
        if r.get("active_year") is not None:
            s += f"其中，融资最活跃年度是 [[b:{r['active_year']} 年]]，发生融资 [[b:{fmt(r['active_count'])} 次]]；"
        if r.get("top_year") is not None:
            s += f"融资规模最高的年度是 [[b:{r['top_year']} 年]]，融资金额为 [[b:{p2(r['top_amount_yi'])} 亿元]]。"
        return [s]
    if ds == "fin_type":
        t = _top(rows, "amount_wan" if "amount_wan" in rows[0] else "count")
        r0 = (data.get("fin_summary", {}).get("rows") or [{}])[0]
        head = ""
        if r0.get("last_year_count") is not None:
            head = f"近一年，{R}{I}发生融资 [[b:{fmt(r0['last_year_count'])} 次]]"
            if r0.get("last_year_amount_yi") is not None:
                head += f"，融资金额达 [[b:{p2(r0['last_year_amount_yi'])} 亿元]]"
            head += "。"
        if t[0].get("amount_wan") is not None:
            tail = (f"其中，通过[[b:{t[0]['name']}]]方式获得的融资金额最大，为 [[b:{p2(t[0]['amount_wan'] / 1e4)} 亿元]]，"
                    f"占比 [[b:{p2(t[0]['share'])}%]]。")
        else:
            tail = f"其中，[[b:{t[0]['name']}]]事件数最多，为 [[b:{fmt(t[0]['count'])} 次]]，占融资类型合计的 [[b:{p2(t[0]['share'])}%]]。"
        return [head + tail]
    if ds == "fin_round":
        t = _top(rows, "count")
        return [f"报告期内，{R}{I}创投融资事件按轮次统计，排名前三的依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"分别发生 [[b:{'、'.join(fmt(r['count']) for r in t)}]] 次。"]
    if ds == "fin_region":
        t = _top(rows, "count")
        base = (f"报告期内，{R}{I}融资事件按区域统计，排名前三的依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"分别发生 [[b:{'、'.join(fmt(r['count']) for r in t)}]] 次。")
        cr3 = stat(data, "fin_region_cr3").get("value")
        if cr3 is not None:
            base += f"按全部区域计，融资事件 CR3 为 [[b:{p2(cr3)}%]]，融资资源区域集中度较高。"
        return [base]
    if ds == "fin_events":
        t = _top(rows, "amount_wan")
        return [f"报告期内，{R}{I}中获得创投融资金额排名前三的企业依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"分别获得了 [[b:{'、'.join(p2(r['amount_wan']) for r in t)}]] 万元的融资。"]
    if ds == "fin_inst":
        tc, ta = _top(rows, "count")[0], _top(rows, "amount_yi")[0]
        return [f"{R}{I}过往资金方中，[[b:{tc['name']}]]参与事件次数最多，为 [[b:{fmt(tc['count'])} 次]]；"
                f"[[b:{ta['name']}]]涉及金额最大，为 [[b:{p2(ta['amount_yi'])} 亿元]]。"]
    if ds == "fin_index":
        r = rows[-1]
        return [f"{r['year']} 年，{R}{I}在营收方面，总营收水平指数为 [[b:{p2(r['revenue_index'])} 点]]；"
                f"在资产规模方面，总资产水平指数为 [[b:{p2(r['asset_index'])} 点]]。"]
    if ds == "parks":
        t, tr = _top(rows, "entered"), _top(rows, "ratio")
        return [f"从入驻企业数量来看，排名前三的园区依次为[[b:{'、'.join(r['name'] for r in t)}]]，"
                f"企业数分别为 [[b:{'、'.join(fmt(r['entered']) for r in t)}]] 家；从入驻占比来看，排名前三的园区依次为"
                f"[[b:{'、'.join(r['name'] for r in tr)}]]，占比分别为 [[b:{'、'.join(p2(r['ratio']) for r in tr)}%]]。"]
    return []


def analysis_para(ds, data, spec):
    rows = data.get(ds, {}).get("rows", [])
    if not rows:
        return f"{spec['region_name']}{spec['industry_name']}该维度数据暂缺，本节仅陈述数据限制。"
    if ds in ("ent_capital", "ent_age"):
        prefix = "capital" if ds == "ent_capital" else "age"
        med = stat(data, f"{prefix}_median").get("value")
        if ds == "ent_capital":
            b500 = stat(data, "capital_below_500_share").get("value")
            txt = f"注册资本中位数落在{med or '—'}区间"
            if b500 is not None:
                txt += f"，500 万元以下企业占 {p2(b500)}%"
            txt += "，企业以中小资本为主体，进入门槛相对较低，但单个主体的规模化研发与产能投入能力有限；" \
                   "若后续高端化与国际化加速，资本结构有待向更高区间迁移。"
            return txt
        return (f"经营年限中位数落在{med or '—'}区间，存量企业以成熟主体为主，"
                "供应链、客户与资质积累相对稳定；新设企业占比不高，产业进入更多体现为存量企业的增资扩产与业务转型。")
    if ds == "ent_region":
        top_n = _top(rows, "total")[0]
        top_s = _top(rows, "score")[0] if any(r.get("score") is not None for r in rows) else None
        txt = f"{top_n['name']}以 {fmt(top_n['total'])} 家居首，是产业主要承载区"
        if top_s and top_s.get("name") != top_n.get("name"):
            txt += (f"；但综合评分最高的是{top_s['name']}（{p2(top_s.get('score'))} 分），"
                    f"高于{top_n['name']}的 {p2(top_n.get('score'))} 分，规模集聚与质量优势并不完全重合")
        txt += "。下一阶段应关注核心承载区的产业质量提升，以及高评分区域的总部、研发与配套功能外溢。"
        return txt
    key = {"ent_region": "total", "patent_tech": "count", "patent_applicant": "total", "patent_region": "total",
           "fin_region": "count", "fin_inst": "count",
           "parks": "entered", "parks_ratio": "ratio"}.get(ds)
    if ds == "ent_top":
        t = _top(rows, "score")
        hi, lo = t[0], min(rows, key=lambda r: r.get("score") if r.get("score") is not None else 1e9)
        return (f"企业评分居首的是 {hi['name']}（{p2(hi.get('score'))} 分），"
                f"上榜企业中评分最低为 {lo['name']}（{p2(lo.get('score'))} 分）；"
                f"头部企业与尾部企业差距明显，反映产业内企业质量分层（描述性对照，非因果结论）。")
    if key:
        t = _top(rows, key)[0]
        if t.get(key) is None:
            return ("结构分布数据存在空值，本节仅陈述已核验的记录（描述性观察，非因果结论）。")
        share = t.get("share")
        share_txt = f"、占样本 {p2(share)}%" if share is not None else ""
        return (f"结构上，{t['name']} 以 {fmt(t[key])} 居首{share_txt}（描述性分布，非因果推断）；"
                f"若该集中度在后续年度持续上升，则提示资源与政策要素向其倾斜的趋势值得跟踪。")
    if ds == "ent_trend":
        if len(rows) >= 2 and rows[-2].get("stock"):
            a, b = rows[-2], rows[-1]
            g = 100.0 * (b["stock"] - a["stock"]) / a["stock"]
            return (f"规模序列存量企业同比增速 {p2(g)}% 且新注册 {fmt(b['new_reg'])} 家，进入者仍在增加（描述性判断）；"
                    f"若增速主要由新注册贡献，则产业仍处扩张期，载体与资本承接能力是下一阶段的约束条件。")
        return ("存量企业规模序列缺少可比基数，增速暂不计算（数据限制）；"
                "现有存量与新注册记录仅作规模参照，不构成趋势判断。")
    return ("上述指标的组合形态与本章框架的预期一致（描述性对照，非因果结论）；"
            "若后续年度数据延续当前方向，可据此更新评分与排名预期。")


CHART_PLAN = [
    ("3.1", "c_trend", "bar_grouped", "ent_trend", "企业变化趋势"),
    ("3.2", "c_struct", "pyramid", "ent_structure", "企业结构"),
    ("3.3", "c_capital", "donut", "ent_capital", "企业注册资本分布（样本）", "注册资本"),
    ("3.4", "c_age", "donut", "ent_age", "企业经营年限分布（样本）", "经营年限"),
    ("3.5", "c_region", "hbar", "ent_region", "企业区域分布 前 10", None, "total"),
    ("4.1", "c_ptrend", "bar_stacked", "patent_trend", "专利公开趋势"),
    ("4.2", "c_pval", "donut", "patent_value", "专利价值综合评估分布", "专利价值分布"),
    ("4.2", "c_pbub", "bubble_grid", "patent_value", "专利价值分项维度评估分布"),
    ("5.1", "c_index", "line_index", "fin_index", "营收水平指数"),
    ("5.2", "c_ftrend", "dual_bar_line", "fin_trend", "融资趋势"),
    ("5.2", "c_fround", "donut", "fin_round", "创投融资轮次分布", "融资轮次"),
    ("5.2", "c_fregion", "hbar", "fin_region", "融资事件区域分布", None, "count"),
]
TABLE_PLAN = [
    ("3.5", "ent_region", "区域企业数量 前 10", ["区域", "企业总数（在营）", "区域占比", "区域综合评分"],
     lambda r: [str(r["name"]), fmt(r["total"]), (f"{p2(r.get('share'))}%" if r.get("share") is not None else "—"), p2(r.get("score"))], ["", "num", "num", "num"]),
    ("3.6", "ent_top", "企业评分 前 10", ["排名", "企业名称", "所属地区", "注册资本", "授权专利数", "企业评分"],
     lambda r: [fmt(r["rank"]), r["name"], r["district"], r["reg_cap"], fmt(r.get("patents")), p2(r.get("score"))], ["num", "", "", "num", "num", "num"]),
    ("4.3", "patent_tech", "专利关键技术 前 10", ["序号", "关键技术", "专利数量"],
     lambda r: [fmt(r["rank"]), r["name"], fmt(r["count"])], ["num", "", "num"]),
    ("4.4", "patent_region", "区域专利数量 前 10", ["序号", "区域", "专利总数", "发明申请", "发明授权", "实用新型"],
     lambda r: [fmt(r["rank"]), r["name"], fmt(r["total"]), fmt(r["fa"]), fmt(r["fs"]), fmt(r["sy"])], ["num", "", "num", "num", "num", "num"]),
    ("4.5", "patent_applicant", "申请人专利数量 前 10", ["序号", "申请人", "专利总数", "发明申请", "发明授权", "实用新型"],
     lambda r: [fmt(r["rank"]), r["name"], fmt(r["total"]), fmt(r["fa"]), fmt(r["fs"]), fmt(r["sy"])], ["num", "", "num", "num", "num", "num"]),
    ("5.2", "fin_events", "创投融资金额 前 10 事件", ["序号", "融资企业", "融资金额", "融资轮次", "融资日期", "投资机构"],
     lambda r: [fmt(r["rank"]), r["name"], f"{p2(r['amount_wan'])} 万元", r["round"], r["date"], r["investors"]], ["num", "", "num", "", "", ""]),
    ("5.2", "fin_inst", "主要资金方（事件次数前 10）", ["序号", "机构", "事件次数", "投资金额"],
     lambda r: [fmt(r["rank"]), r["name"], fmt(r["count"]), f"{p2(r['amount_yi'])} 亿元"], ["num", "", "num", "num"]),
    ("5.3", "parks", "主要载体（入驻企业数前 10）", ["序号", "园区名称", "园区级别", "园区企业总数", "入驻企业数", "占比"],
     lambda r: [fmt(r["rank"]), r["name"], r["level"], fmt(r["park_total"]), fmt(r["entered"]), f"{p2(r['ratio'])}%"], ["num", "", "", "num", "num", "num"]),
]


def s3_blocks(spec, data, manifest, rd: Path, run: Run, use_llm: bool):
    blocks, R, I = [], spec["region_name"], spec["industry_name"]
    has = lambda ds: bool(data.get(ds, {}).get("rows"))  # noqa: E731
    try:
        fw = json.loads((rd / "framework.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        fw = {}

    def scope(ds):
        return {"t": "scope", "as_of": spec["as_of"], "source": manifest.get("sources", {}).get(ds, "行业洞察")}

    def chapter(no, title, items):
        start = len(blocks)
        blocks.append({"t": "h1", "text": f"{no}、{title}" if no not in ("摘要", "附录") else title})
        for it in items:
            it()
        if len(blocks) == start + 1:  # 整章无可用数据，不生成空章节
            blocks.pop()

    # 执行摘要
    finds = []
    sc = data.get("score", {}).get("rows", [{}])[0]
    if sc:
        finds.append(f"{R}{I} {sc.get('year')} 年度综合评分 {p2(sc.get('total', 0))} 分，全国城市排名第 {sc.get('rank_national', [0])[0]} 名。")
        dims = sorted(sc.get("dims", []), key=lambda d: -(d.get("score") or 0))
        if dims:
            hi = "、".join(d["name"] for d in dims[:2])
            lo = dims[-1]["name"]
            finds.append(f"分项看，{hi}相对突出，{lo}相对偏弱，呈现“{hi}较强、{lo}待提升”的结构。")
    et = data.get("ent_trend", {}).get("rows", [])
    if len(et) >= 2 and et[-2].get("stock"):
        g = 100.0 * (et[-1]["stock"] - et[-2]["stock"]) / et[-2]["stock"]
        active = et[-1].get("total_active")
        basis = f"（登记口径；在营企业 {fmt(active)} 家）" if active and active != et[-1]["stock"] else ""
        finds.append(f"规模序列存量企业 {fmt(et[-1]['stock'])} 家{basis}，较上年末增长 {p2(g)}%。")
    elif et:
        finds.append(f"规模序列存量企业 {fmt(et[-1]['stock'])} 家。")
    ps = data.get("patent_summary", {}).get("rows", [{}])[0]
    if ps:
        finds.append(f"相关专利累计 {fmt(ps.get('total', 0))} 件，创新产出持续积累。")
    fs = data.get("fin_summary", {}).get("rows", [{}])[0]
    if fs:
        if fs.get("amount_yi") is not None:
            finds.append(f"累计融资 {fmt(fs.get('count', 0))} 次、金额 {p2(fs.get('amount_yi'))} 亿元，资金链活跃度较高。")
        else:
            finds.append(f"累计融资 {fmt(fs.get('count', 0))} 次。")
    er = data.get("ent_region", {}).get("rows", [])
    if er:
        share = er[0].get("share")
        label = "区域集中度较高" if share is not None and float(share) >= 20 else "区域分布相对分散"
        finds.append(f"企业空间集聚于{er[0]['name']}（{fmt(er[0]['total'])} 家），{label}。")
    st = stat(data, "ent_stock_cagr")
    cm = stat(data, "capital_median")
    cr3 = stat(data, "region_cr3")
    bits = []
    if st.get("value") is not None:
        bits.append(f"{st.get('start_year')}—{st.get('end_year')} 年存量企业 CAGR 为 {p2(st['value'])}%")
    if cm.get("value"):
        bits.append(f"注册资本中位数落在{cm['value']}")
    if cr3.get("value") is not None:
        bits.append(f"区域 CR3 为 {p2(cr3['value'])}%")
    if bits:
        finds.append("从结构与趋势看，" + "，".join(bits) + "。")
    blocks.append({"t": "h1", "text": "执行摘要"})
    if use_llm:
        try:
            txt = llm_client.complete("你是产业分析师。", (SKILL / "references" / "prompts.md").read_text(encoding="utf-8")
                                      + "\n\nP4 输入关键发现：\n" + "\n".join(finds) + f"\n主题：{R}{I}")
            blocks.append({"t": "para", "text": txt.strip()})
        except Exception:
            blocks.append({"t": "para", "text": "；".join(f.rstrip("。") for f in finds) + "。"})
    else:
        blocks.append({"t": "para", "text": "；".join(f.rstrip("。") for f in finds) + "。"})
    blocks.append({"t": "para", "text": f"数据范围：截至 {spec['as_of_cn']}，来源为本地 CECE MCP 产业数据服务；口径与限制见方法论章。"})

    # 一 产业评分
    def ch1():
        if not has("score"):
            return
        blocks.append({"t": "h2", "text": "1.1 综合评分"})
        blocks.extend([{"t": "para", "text": t} for t in fact_paras("score", data, spec)])
        blocks.append({"t": "chart", "chart_id": "c_score", "type": "score_bar", "dataset": "score",
                       "title": f"{R}{I}综合评分"})
        blocks.append(scope("score"))
        blocks.append({"t": "para", "text": analysis_para("score", data, spec)})
        blocks.append({"t": "h2", "text": "1.2 分项维度"})
        blocks.append({"t": "chart", "chart_id": "c_radar", "type": "radar", "dataset": "score",
                       "title": f"{R}{I}六维评分"})
        blocks.append(scope("score"))
        dims = sorted(data["score"]["rows"][0].get("dims", []), key=lambda d: -(d.get("score") or 0))
        if dims:
            blocks.append({"t": "para", "text":
                           f"评价体系包含{'、'.join(d['name'] for d in dims)}六个分项。"
                           f"本期[[b:{dims[0]['name']}]]得分最高（[[b:{p2(dims[0]['score'])} 分]]），"
                           f"[[b:{dims[-1]['name']}]]得分最低（[[b:{p2(dims[-1]['score'])} 分]]），"
                           f"分项之间差距明显，呈现“{dims[0]['name']}较强、{dims[-1]['name']}待提升”的结构。"})
        if has("benchmark"):
            bm = data["benchmark"]["rows"]
            cur = next((r for r in bm if r.get("is_current")), bm[0])
            peers = [r for r in bm if not r.get("is_current")]
            blocks.append({"t": "h2", "text": "1.3 区域对标"})
            blocks.append({"t": "para", "text":
                           f"按同一评分体系、同一对比层级（全国排名分母一致）选取[[b:{'、'.join(r['region'] for r in peers)}]]作为对标区域。"
                           f"{R}综合评分 [[b:{p2(cur.get('score'))} 分]]，全国排名第 [[b:{cur.get('rank')}]] 位"
                           f"（共 {fmt(cur.get('total_regions'))} 个区域）；"
                           f"对标区域综合评分分别为 [[b:{'、'.join(p2(r.get('score')) for r in peers)} 分]]。"})
            headers = ["区域", "综合评分", "全国排名"] + DIM_ORDER
            rows = [[("★ " if r.get("is_current") else "") + str(r.get("region", "")),
                     p2(r.get("score")), fmt(r.get("rank"))] +
                    [p2(r.get(d)) for d in DIM_ORDER]
                    for r in [cur] + peers]
            blocks.append({"t": "table", "title": f"{R}{I}区域六维评分对标", "headers": headers,
                           "rows": rows, "aligns": ["", "num", "num"] + ["num"] * len(DIM_ORDER),
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('benchmark', 'CECE MCP·区域对标')}"})
            blocks.append({"t": "chart", "chart_id": "c_bench", "type": "bar_grouped", "dataset": "benchmark",
                           "title": f"{R}{I}区域六维评分对标"})
            blocks.append(scope("benchmark"))
            if peers and dims:
                p0 = peers[0]
                hi, lo = dims[0], dims[-1]
                blocks.append({"t": "para", "text":
                               f"与[[b:{p0['region']}]]相比，{R}在[[b:{hi['name']}]]上的得分为 [[b:{p2(cur.get(hi['name']))} 分]]"
                               f"（对标 {p2(p0.get(hi['name']))} 分），在[[b:{lo['name']}]]上的得分为 "
                               f"[[b:{p2(cur.get(lo['name']))} 分]]（对标 {p2(p0.get(lo['name']))} 分）；"
                               f"优势维度集中在{hi['name']}，短板维度集中在{lo['name']}，对标差距为后续补强提供方向。"})
    chapter("一", "产业评分", [ch1])

    # 二 产业图谱
    def ch2():
        sec = 1
        if has("industry_intro"):
            r = data["industry_intro"]["rows"][0]
            intro = str(r.get("intro", ""))
            pos = (fw.get("focus") or {}).get("positioning") or {}
            blocks.append({"t": "h2", "text": f"2.{sec} 产业概念与范畴"})
            sec += 1
            blocks.append({"t": "para", "text": f"{I}产业概念：{intro}", "qual": True})
            stat_bits = []
            if r.get("system"):
                stat_bits.append(f"归入 {r['system']} 产业体系，产业编码 {r.get('code', '—')}")
            if r.get("path"):
                stat_bits.append(f"所属路径为“{r['path']}”")
            if stat_bits:
                blocks.append({"t": "para", "text": "统计范畴：" + "，".join(stat_bits) +
                               "；本报告采用宽口径，覆盖产业链上下游相关环节，具体以国家统计分类和地方产业认定为准。",
                               "qual": True})
            if pos.get("tier"):
                blocks.append({"t": "para", "text":
                               f"战略定位：按本报告产业分类框架，{I}归入“{(fw.get('focus') or {}).get('category_name', '')}”，"
                               f"定位为{pos['tier']}。{pos.get('value', '')}"
                               f"分类依据为{pos.get('basis', '本报告产业分类框架')}；具体认定以国家/地方产业分类为准。",
                               "qual": True})
            blocks.append(scope("industry_intro"))
        if has("chain"):
            ch = data.get("chain", {}).get("rows", [{}])[0]
            blocks.append({"t": "h2", "text": f"2.{sec} 产业规模与结构"})
            et = data.get("ent_trend", {}).get("rows", [])
            if et:
                b = et[-1]
                active = b.get("total_active")
                st = stat(data, "ent_stock_cagr")
                size = f"截至 {spec['as_of_cn']}，{R}{I}登记口径存量企业 [[b:{fmt(b.get('stock'))} 家]]"
                if active:
                    size += f"、在营企业 [[b:{fmt(active)} 家]]"
                if st.get("value") is not None:
                    size += (f"；{st.get('start_year')}—{st.get('end_year')} 年存量企业 CAGR 为 "
                             f"[[b:{p2(st['value'])}%]]")
                size += "。"
                blocks.append({"t": "para", "text": size})
            if ch.get("mode") == "taxonomy":
                mids = (ch.get("blocks") or [{}])[0].get("mids", [])
                names = "、".join(m.get("name", "") for m in mids if m.get("name"))
                blocks.append({"t": "para", "text": f"{I}产业可进一步拆分为{names}等 {len(mids)} 个细分方向（产业分类树口径）。"})
            else:
                descs = "。".join(f"{b['name']}主要为{b['root']}，包含{'、'.join(m['name'] for m in b['mids'])}等组成部分"
                                  for b in ch.get("blocks", []))
                blocks.append({"t": "para", "text": f"{I}产业链条结构为：{descs}。"})
            blocks.append({"t": "chart", "chart_id": "c_chain", "type": "tree", "dataset": "chain",
                           "title": f"{R}{I}产业细分图谱" if ch.get("mode") == "taxonomy" else f"{R}{I}产业图谱"})
            blocks.append(scope("chain"))
            if ch.get("mode") == "taxonomy":
                blocks.append({"t": "para", "text": "细分方向覆盖整车与出行场景，结构完整度较高（描述性观察）；"
                                                    "各细分方向的企业规模数据暂未按区域拆分，暂不做份额判断。"})
            elif any(b.get("count") is not None for b in ch.get("blocks", [])):
                blocks.append({"t": "para", "text": "链条环节完整、下游应用环节企业聚集度最高（描述性观察）；"
                                                    "若中游系统集成环节企业占比提升，则提示价值链位置上行。"})
            else:
                blocks.append({"t": "para", "text": "链条上中下游环节完整；区域企业数未按环节拆分，暂不做环节体量判断（数据限制）。"})
    chapter("二", "产业图谱", [ch2])

    # 三 企业画像
    def ch3():
        secs = [("企业趋势", "ent_trend"), ("企业结构", "ent_structure"), ("注册资本", "ent_capital"),
                ("经营年限", "ent_age"), ("区域分布", "ent_region"), ("龙头企业", "ent_top")]
        sec = 1
        for name, ds in secs:
            if not has(ds):
                continue
            blocks.append({"t": "h2", "text": f"3.{sec} {name}"})
            sec += 1
            blocks.extend([{"t": "para", "text": t} for t in fact_paras(ds, data, spec)])
            for sno, cid, ctype, cds, ctitle, *rest in CHART_PLAN:
                if cds == ds and sno.startswith("3") and has(cds):
                    b = {"t": "chart", "chart_id": cid, "type": ctype, "dataset": cds, "title": f"{R}{I}{ctitle}"}
                    if ctype == "donut":
                        b.update(center_label=rest[0] if rest else "", center_value=f"{fmt(sum(r.get('count', 0) for r in data[ds]['rows']))}家")
                    if ctype == "hbar":
                        b["value_key"] = rest[1] if len(rest) > 1 else "total"
                    blocks.append(b)
                    blocks.append(scope(ds))
            for sno, tds, ttitle, headers, rowfn, aligns in TABLE_PLAN:
                if tds == ds and sno.startswith("3") and has(tds):
                    rows = data.get(ds, {}).get("rows", [])
                    blocks.append({"t": "table", "title": f"{R}{I}{ttitle}", "headers": headers,
                                   "rows": [rowfn(r) for r in rows], "aligns": aligns,
                                   "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get(ds, '行业洞察')}"})
            blocks.append({"t": "para", "text": analysis_para(ds, data, spec)})
            if ds == "ent_top":
                dist = Counter((r.get("district") or "—").split("/")[-1] for r in data[ds]["rows"])
                top_d = dist.most_common(1)[0] if dist else ("—", 0)
                blocks.append({"t": "para", "text":
                               f"从空间分布看，前 {len(data[ds]['rows'])} 强企业分布于 {len(dist)} 个区县，"
                               f"其中{top_d[0]}集聚 {top_d[1]} 家，为核心承载区；"
                               f"其余企业分布在{'、'.join(k for k, _ in dist.most_common()[1:4])}等区域，"
                               f"呈现“核心区引领、多点配套”的空间格局。"})
        if has("ent_detail"):
            blocks.append({"t": "h2", "text": f"3.{sec} 龙头企业深化"})
            headers = ["排名", "企业", "授权专利", "发明专利", "实用新型", "外观设计", "商标", "软件著作权", "科技资质", "荣誉", "标准"]
            rows = [[fmt(r.get("rank")), r.get("name", ""), fmt(r.get("patents")), fmt(r.get("inventions")),
                     fmt(r.get("utility")), fmt(r.get("designs")), fmt(r.get("trademarks")), fmt(r.get("software")),
                     fmt(r.get("tech_quals")), fmt(r.get("honors")), fmt(r.get("standards"))]
                    for r in data["ent_detail"]["rows"]]
            blocks.append({"t": "table", "title": f"{R}{I}龙头企业知识产权与资质",
                           "headers": headers, "rows": rows,
                           "aligns": ["num", "", "num", "num", "num", "num", "num", "num", "num", "num", "num"],
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('ent_detail', 'CECE MCP·企业详情')}"})
            top_map = {r.get("name"): r for r in data.get("ent_top", {}).get("rows", [])}
            for r in data["ent_detail"]["rows"]:
                t = top_map.get(r.get("name"), {})
                blocks.append({"t": "para", "text":
                               f"{r.get('name')}：综合评分 [[b:{p2(t.get('score'))} 分]]，"
                               f"注册资本 {t.get('reg_cap') or '—'}，位于{t.get('district') or '—'}；"
                               f"累计授权专利 [[b:{fmt(r.get('patents'))} 件]]（其中发明专利 [[b:{fmt(r.get('inventions'))} 件]]），"
                               f"科技资质 [[b:{fmt(r.get('tech_quals'))} 项]]、荣誉 [[b:{fmt(r.get('honors'))} 项]]、"
                               f"参与标准 [[b:{fmt(r.get('standards'))} 项]]，创新与资质储备居产业前列。"})
            blocks.append({"t": "para", "text": "龙头企业知产与资质储备用于观察创新持续性与资质壁垒（描述性对照，非因果结论）。"})
    chapter("三", "企业画像", [ch3])

    # 四 产业创新
    def ch4():
        secs = [("专利公开趋势", "patent_summary", "patent_trend"), ("专利价值", "patent_value", None),
                ("关键技术", "patent_tech", None), ("区域专利", "patent_region", None),
                ("专利申请人", "patent_applicant", None)]
        sec = 1
        for name, ds, chart_ds in secs:
            available = has(ds) or bool(chart_ds and has(chart_ds))
            if not available:
                continue
            blocks.append({"t": "h2", "text": f"4.{sec} {name}"})
            sec += 1
            blocks.extend([{"t": "para", "text": t} for t in fact_paras(ds, data, spec)])
            for sno, cid, ctype, cds, ctitle, *rest in CHART_PLAN:
                if cds == (chart_ds or ds) and sno.startswith("4") and has(cds):
                    b = {"t": "chart", "chart_id": cid, "type": ctype, "dataset": cds, "title": f"{R}{I}{ctitle}"}
                    if ctype == "donut":
                        dist = data.get("patent_value", {}).get("rows", [{}])[0].get("dist", [])
                        b.update(center_label=rest[0] if rest else "", center_value=f"{fmt(sum(d['count'] for d in dist))}件")
                    blocks.append(b)
                    blocks.append(scope(cds))
            for sno, tds, ttitle, headers, rowfn, aligns in TABLE_PLAN:
                if tds == ds and sno.startswith("4") and has(tds):
                    rows = data.get(ds, {}).get("rows", [])
                    blocks.append({"t": "table", "title": f"{R}{I}{ttitle}", "headers": headers,
                                   "rows": [rowfn(r) for r in rows], "aligns": aligns,
                                   "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get(ds, '行业洞察')}"})
            blocks.append({"t": "para", "text": analysis_para(ds, data, spec)})
        if has("patent_keywords"):
            kw = data["patent_keywords"]["rows"]
            blocks.append({"t": "h2", "text": f"4.{sec} 技术关键词"})
            sec += 1
            first, last = kw[0], kw[-1]
            f_terms = "、".join(t["term"] for t in first.get("terms", [])[:5])
            l_terms = "、".join(t["term"] for t in last.get("terms", [])[:5])
            f_top = {t["term"] for t in first.get("terms", [])[:3]}
            l_top = {t["term"] for t in last.get("terms", [])[:3]}
            if f_top and f_top == l_top:
                trend_txt = (f"头部关键词保持稳定（{'、'.join(sorted(f_top))}），"
                             f"变化主要体现在第二梯队技术词，说明创新仍围绕主导产品与关键部件展开")
            elif f_top & l_top:
                trend_txt = (f"核心关键词[[b:{'、'.join(sorted(f_top & l_top))}]]保持稳定，"
                             f"第二梯队由[[b:{'、'.join(sorted(f_top - l_top))}]]向[[b:{'、'.join(sorted(l_top - f_top))}]]扩展")
            else:
                trend_txt = "高频词组合由早期结构向近期结构迁移，反映技术关注点随产业化阶段调整"
            blocks.append({"t": "para", "text":
                           f"基于公开专利名称的年度样本（每年最多 100 件），{first['period']} 年高频词为[[b:{f_terms}]]，"
                           f"{last['period']} 年高频词为[[b:{l_terms}]]；{trend_txt}"
                           f"（描述性文本分析，不代表全量专利）。"})
            rows = [[r["period"], fmt(r.get("sample_size")),
                     "、".join(f"{t['term']}（{t['count']}）" for t in r.get("terms", []))]
                    for r in kw]
            blocks.append({"t": "table", "title": f"{R}{I}专利名称高频关键词", "headers": ["年份", "样本量", "高频关键词（出现次数）"],
                           "rows": rows, "aligns": ["num", "num", ""],
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('patent_keywords', 'CECE MCP·专利文本')}"})
        if has("research_reports"):
            blocks.append({"t": "h2", "text": f"4.{sec} 研报观点"})
            rows = [[r.get("title", ""), r.get("org", ""), r.get("date", ""), r.get("rating", "—")]
                    for r in data["research_reports"]["rows"]]
            blocks.append({"t": "table", "title": f"{R}{I}近期研报观点", "headers": ["报告标题", "发布机构", "发布时间", "评级"],
                           "rows": rows, "aligns": ["", "", "", ""], "qual": True,
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('research_reports', 'CECE MCP·研报观点')}"})
    chapter("四", "产业创新", [ch4])

    # 五 产业发展
    def ch5():
        sec = 1
        if has("listed_fin"):
            lf = data["listed_fin"]["rows"]
            last = lf[-1]
            blocks.append({"t": "h2", "text": f"5.{sec} 上市企业财务"})
            sec += 1
            blocks.append({"t": "para", "text":
                           f"以上市企业口径观察产业效益：{last['period']} 营业总收入 [[b:{p2(last.get('revenue_yi'))} 亿元]]，"
                           f"销售毛利率 [[b:{p2(last.get('gross_margin'))}%]]、销售净利率 [[b:{p2(last.get('net_margin'))}%]]，"
                           f"净资产收益率 [[b:{p2(last.get('roe'))}%]]、资产负债率 [[b:{p2(last.get('debt_ratio'))}%]]。"
                           f"该口径仅覆盖上市企业，不代表全产业规上口径。"})
            rows = [[r["period"], p2(r.get("revenue_yi")), p2(r.get("gross_margin")),
                     p2(r.get("net_margin")), p2(r.get("roe")), p2(r.get("debt_ratio"))] for r in lf]
            blocks.append({"t": "table", "title": f"{R}{I}上市企业财务趋势",
                           "headers": ["季度", "营业总收入（亿元）", "毛利率（%）", "净利率（%）", "ROE（%）", "资产负债率（%）"],
                           "rows": rows, "aligns": ["", "num", "num", "num", "num", "num"],
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('listed_fin', 'CECE MCP·上市企业财务')}"})
        if has("fin_index"):
            blocks.append({"t": "h2", "text": f"5.{sec} 产业财务"})
            sec += 1
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_index", data, spec)])
            blocks.append({"t": "chart", "chart_id": "c_index", "type": "line_index", "dataset": "fin_index",
                           "title": f"{R}{I}营收/资产水平指数"})
            blocks.append(scope("fin_index"))
            blocks.append({"t": "para", "text": analysis_para("fin_index", data, spec)})
        if any(has(ds) for ds in ("fin_summary", "fin_trend", "fin_type", "fin_region",
                                  "fin_events", "fin_inst", "fin_round")):
            blocks.append({"t": "h2", "text": f"5.{sec} 产业投融资"})
            sec += 1
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_summary", data, spec)])
            if has("fin_trend"):
                blocks.append({"t": "chart", "chart_id": "c_ftrend", "type": "dual_bar_line", "dataset": "fin_trend",
                               "title": f"{R}{I}融资趋势"})
                blocks.append(scope("fin_trend"))
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_type", data, spec)])
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_round", data, spec)])
            if has("fin_round"):
                blocks.append({"t": "chart", "chart_id": "c_fround", "type": "donut", "dataset": "fin_round",
                               "title": f"{R}{I}创投融资轮次分布", "center_label": "融资轮次",
                               "center_value": f"{fmt(sum(r['count'] for r in data.get('fin_round', {}).get('rows', [])))}次"})
                blocks.append(scope("fin_round"))
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_region", data, spec)])
            if has("fin_region"):
                blocks.append({"t": "chart", "chart_id": "c_fregion", "type": "hbar", "dataset": "fin_region",
                               "title": f"{R}{I}融资事件区域分布", "value_key": "count"})
                blocks.append(scope("fin_region"))
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_events", data, spec)])
            for sno, tds, ttitle, headers, rowfn, aligns in TABLE_PLAN:
                if sno.startswith("5.2") and tds in ("fin_events", "fin_inst") and has(tds):
                    rows = data.get(tds, {}).get("rows", [])
                    blocks.append({"t": "table", "title": f"{R}{I}{ttitle}", "headers": headers,
                                   "rows": [rowfn(r) for r in rows], "aligns": aligns,
                                   "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get(tds, '行业洞察')}"})
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("fin_inst", data, spec)])
        if has("parks"):
            blocks.append({"t": "h2", "text": f"5.{sec} 产业载体"})
            sec += 1
            blocks.extend([{"t": "para", "text": t} for t in fact_paras("parks", data, spec)])
            for sno, tds, ttitle, headers, rowfn, aligns in TABLE_PLAN:
                if tds == "parks":
                    rows = data.get(tds, {}).get("rows", [])
                    blocks.append({"t": "table", "title": f"{R}{I}{ttitle}", "headers": headers,
                                   "rows": [rowfn(r) for r in rows], "aligns": aligns,
                                   "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get(tds, '行业洞察')}"})
            blocks.append({"t": "para", "text": analysis_para("parks", data, spec)})
        if has("policies"):
            blocks.append({"t": "h2", "text": f"5.{sec} 政策文本分析"})
            sec += 1
            pols = data["policies"]["rows"]
            pa = data.get("policy_analysis", {}).get("rows", [])
            def names(dim):
                return [r for r in pa if r.get("dimension") == dim]
            levels, types, themes, kws = names("level"), names("type"), names("theme"), names("keyword")
            total = next((r["count"] for r in pa if r.get("dimension") == "total"), len(pols))
            txt = f"本期纳入 {total} 项与{R}{I}直接相关的政策。"
            if levels:
                txt += "层级上，" + "、".join(f"{r['name']}{r['count']}项" for r in levels) + "；"
            if types:
                txt += "类型上，" + "、".join(f"{r['name']}{r['count']}项" for r in types) + "；"
            if themes:
                txt += "主题集中于" + "、".join(f"{r['name']}" for r in themes[:4]) + "；"
            if kws:
                txt += "文本高频政策工具为" + "、".join(f"{r['name']}" for r in kws[:4]) + "（基于前5项正文）。"
            blocks.append({"t": "para", "text": txt, "qual": True})
            rows = []
            for i, p in enumerate(pols, 1):
                summary = (p.get("summary") or "").strip()
                if len(summary) > 110:
                    summary = summary[:109] + "…"
                rows.append([fmt(i), p.get("title", ""), p.get("dept", ""), p.get("date", ""),
                             p.get("level", "—"), p.get("type", "—"), summary or p.get("themes", "—")])
            blocks.append({"t": "table", "title": f"{R}{I}相关政策文本要点（前 5 项）",
                           "headers": ["序号", "政策名称", "发布机构", "发布时间", "层级", "类型", "政策主旨"],
                           "rows": rows, "aligns": ["num", "", "", "", "", "", ""], "qual": True,
                           "note": f"截至：{spec['as_of']}　数据来源：{manifest.get('sources', {}).get('policies', 'CECE MCP·政策文本')}"})
        if has("talent"):
            blocks.append({"t": "h2", "text": f"5.{sec} 人才支撑"})
            t = data["talent"]["rows"][0]
            blocks.append({"t": "para", "qual": True,
                           "text": (f"{R}{I}产业人才总量 [[b:{fmt(t.get('total'))} 人]]，高层次人才 "
                                    f"[[b:{fmt(t.get('high_level'))} 人]]，区域排名 [[b:{t.get('rank') or '—'}]]。")})
    chapter("五", "产业发展", [ch5])

    # 六 方法论
    def ch6():
        fw = json.loads((rd / "framework.json").read_text(encoding="utf-8"))
        focus = fw.get("focus") or {}
        if focus.get("analysis_focus"):
            blocks.append({"t": "h3", "text": f"6.1 重点分析方向（{focus.get('category_name', '')}）"})
            for i, item in enumerate(focus["analysis_focus"], 1):
                qs = "；".join(item.get("questions", [])[:3])
                charts = "/".join(item.get("charts", []))
                blocks.append({"t": "para", "text": f"({i}) {item.get('title', '')}：{qs}。建议图表：{charts}。"})
            if focus.get("watch_risks"):
                blocks.append({"t": "para", "text": "重点跟踪风险：" + "、".join(focus["watch_risks"]) + "。"})
        blocks.append({"t": "h3", "text": "6.2 模型与数据口径"})
        blocks.append({"t": "para", "text": "产业综合评分模型从产业规模、优质企业、创新能力、融资能力、产业效益、成长能力六个维度构建，满分 100 分；"
                                            "企业价值评分从企业规模、成长潜力、运营效能、创新实力、资质认定、风险管理六个维度构建，分值区间 0-100 分；"
                                            "专利价值评分从技术稳定性、技术先进性、保护范围三个维度构建，满分 10 分。"})
        lim = manifest.get("limitations", [])
        if lim:
            items = "；".join(f"{l.get('dataset', '')}：{l.get('reason', '')}" for l in lim)
            blocks.append({"t": "para", "text": f"数据限制与口径说明：{items}。"})
        else:
            blocks.append({"t": "para", "text": "数据限制与口径说明：本次运行无缺失数据集。"})
        blocks.append({"t": "para", "text": "分析框架：采用组合框架（见 framework.json），事实与推断分句陈述；推断均标注为描述性/条件式。"})
    chapter("六", "方法论与数据口径", [ch6])

    # 七 结论
    def ch7():
        er = data.get("ent_region", {}).get("rows", [])
        ch = data.get("chain", {}).get("rows", [{}])[0]
        if ch.get("mode") == "taxonomy":
            chain_txt = "产业结构覆盖整车与出行细分方向"
        elif ch and any(b.get("count") is not None for b in ch.get("blocks", [])):
            chain_txt = "链条下游应用环节承载主要企业体量"
        else:
            chain_txt = "产业链上中下游环节完整"
        sc = data.get("score", {}).get("rows", [{}])[0]
        et = data.get("ent_trend", {}).get("rows", [])
        ps = data.get("patent_summary", {}).get("rows", [{}])[0]
        fs = data.get("fin_summary", {}).get("rows", [{}])[0]
        blocks.append({"t": "h2", "text": "7.1 核心结论"})
        if sc:
            dims = sorted(sc.get("dims", []), key=lambda d: -(d.get("score") or 0))
            txt = (f"{R}{I}综合评分 [[b:{p2(sc.get('total'))} 分]]，全国排名第 [[b:{(sc.get('rank_national') or [0])[0]}]] 位；"
                   f"分项上，{dims[0]['name'] if dims else '—'}较强、{dims[-1]['name'] if dims else '—'}相对偏弱。")
            if has("benchmark"):
                bm = data["benchmark"]["rows"]
                peers = [r for r in bm if not r.get("is_current")]
                txt += f"与{'、'.join(r['region'] for r in peers)}等对标区域相比，优势与短板维度清晰，补强方向明确。"
            blocks.append({"t": "para", "text": txt})
        if et:
            b = et[-1]
            st = stat(data, "ent_stock_cagr")
            cr3 = stat(data, "region_cr3")
            txt = (f"企业规模持续扩张，{b.get('period')} 登记口径存量 [[b:{fmt(b.get('stock'))} 家]]"
                   f"、在营 [[b:{fmt(b.get('total_active'))} 家]]")
            if st.get("value") is not None:
                txt += f"，{st.get('start_year')}—{st.get('end_year')} 年 CAGR 为 [[b:{p2(st['value'])}%]]"
            if er:
                txt += f"；空间上以{er[0]['name']}为核心承载区"
            if cr3.get("value") is not None:
                txt += f"，区域 CR3 为 [[b:{p2(cr3['value'])}%]]"
            txt += f"；{chain_txt}。"
            blocks.append({"t": "para", "text": txt})
        innov = []
        if ps.get("total"):
            st = stat(data, "patent_total_cagr")
            innov.append(f"累计公开专利 [[b:{fmt(ps['total'])} 件]]")
            if st.get("value") is not None:
                innov.append(f"{st.get('start_year')}—{st.get('end_year')} 年 CAGR 为 [[b:{p2(st['value'])}%]]")
        if has("patent_keywords"):
            latest = data["patent_keywords"]["rows"][-1]
            terms = "、".join(t["term"] for t in latest.get("terms", [])[:3])
            if terms:
                innov.append(f"{latest['period']} 年专利高频词集中在{terms}")
        fin = []
        if fs.get("count"):
            fin.append(f"累计融资 [[b:{fmt(fs['count'])} 次]]")
            fc = stat(data, "fin_event_cagr")
            if fc.get("value") is not None:
                fin.append(f"{fc.get('start_year')}—{fc.get('end_year')} 年事件 CAGR 为 [[b:{p2(fc['value'])}%]]")
        if innov or fin:
            txt = "；".join(x for x in ("创新端" + "，".join(innov) if innov else "",
                                       "资本端" + "，".join(fin) if fin else "") if x) + "。"
            blocks.append({"t": "para", "text": txt})
        blocks.append({"t": "h2", "text": "7.2 建议"})
        short_dim = "创新能力"
        if sc:
            sd = sorted(sc.get("dims", []), key=lambda d: (d.get("score") or 0))
            if sd:
                short_dim = sd[0]["name"]
        blocks.append({"t": "para", "text":
                       f"政府侧：围绕{short_dim}短板实施强链补链，优先支持产业链关键环节与公共技术平台；"
                       "以场景开放、首台套应用和公共平台建设降低企业创新成本，并保持政策工具的连续性与可预期性。"})
        blocks.append({"t": "para", "text":
                       f"企业侧：龙头企业应强化研发投入与高价值专利布局，提升产业链协同、系统集成和海外市场能力；"
                       "中小企业宜围绕细分环节做专做精，通过配套协同进入龙头供应链，降低单点技术依赖。"})
        blocks.append({"t": "para", "text":
                       f"投资侧：关注具备技术壁垒和订单验证的成长期项目，避免仅按产能扩张估值；"
                       f"结合{er[0]['name'] if er else '核心承载区'}的集聚特征布局，同时关注融资区域集中度较高带来的项目筛选难度。"})
        risks = (fw.get("focus") or {}).get("watch_risks") or []
        blocks.append({"t": "h2", "text": "7.3 风险提示"})
        risk_txt = "重点跟踪风险：" + ("、".join(risks) if risks else "技术路线、需求周期、政策与资金环境变化") + "。"
        risk_txt += "本报告结论以已校验数据为限，样本口径、数据可得性与统计时点差异可能影响跨区域、跨年度可比性。"
        blocks.append({"t": "para", "text": risk_txt})
    chapter("七", "结论与建议", [ch7])

    # 附录
    def chap():
        blocks.append({"t": "h2", "text": "附录 A 指标定义与口径"})
        blocks.append({"t": "para", "text":
                       "企业口径：存量企业为登记在册企业数，在营企业为经营状态正常的登记企业；新注册为当年登记设立企业数。"
                       "注册资本、经营年限分布为产业内企业样本分布，占比＝该区间企业数÷样本企业数。"})
        blocks.append({"t": "para", "text":
                       "统计指标：占比＝分项数量÷合计数量×100%；复合年均增长率（CAGR）＝（期末值÷期初值）^（1÷年数）－1；"
                       "CR3/CR5 为前 3/5 位区域数量占全部区域合计的比重；HHI＝Σ（区域份额）²×10000。"})
        blocks.append({"t": "para", "text":
                       "评分口径：产业综合评分由产业规模、优质企业、创新能力、融资能力、产业效益、成长能力六个维度构成，满分 100 分；"
                       "区域对标采用同一产业、同一评价体系下的城市/区域得分，按综合得分接近度选取对标对象。"})
        blocks.append({"t": "para", "text":
                       "偏差说明：登记口径与在营口径、上市企业口径与全产业规上口径、专利名称样本与专利全量之间可能存在差异；"
                       "跨区域、跨年度比较应在同一口径内进行，文本分析结论仅作方向性参考。"})
    chapter("附录", "附录", [chap])
    return blocks


def content_seq(rd: Path) -> int:
    """规范内容里的图/表总数：渲染器可能给图表题注编号，L3 按此豁免这些序号。"""
    doc = json.loads((rd / "artifact" / "content.json").read_text(encoding="utf-8"))
    return sum(1 for b in doc.get("blocks", []) if b.get("type") in ("figure", "table"))


def render_artifacts(run: Run, rd: Path, formats: str, renderer: str, report: str = "",
                     skip_check: bool = False):
    args = ["--run-dir", rd, "--out", rd, "--formats", formats]
    if renderer:
        args += ["--cecemate-render", renderer]
    if report:
        args += ["--report", report]
    if skip_check:
        args.append("--skip-check")
    return run.py("render_artifacts.py", *args)


def review_document(blocks, rd: Path):
    """确认文档与表格：图表 SVG 齐全、表格完整（空章节已跳过）。"""
    issues = []
    charts_p = rd / "charts" / "charts.json"
    charts = json.loads(charts_p.read_text(encoding="utf-8")) if charts_p.exists() else {}
    for b in blocks:
        if b["t"] == "chart":
            cid = b["chart_id"]
            if cid not in charts:
                issues.append(f"chart spec missing: {cid}")
                continue
            svg = rd / "charts" / f"{cid}.svg"
            if not svg.exists() or svg.stat().st_size < 100:
                issues.append(f"chart svg missing/empty: {cid}")
        elif b["t"] == "table":
            if not b.get("headers"):
                issues.append(f"table headers missing: {b.get('title', '')}")
            if not b.get("rows"):
                issues.append(f"table rows empty: {b.get('title', '')}")
            elif b.get("headers"):
                for r in b["rows"]:
                    if len(r) != len(b["headers"]):
                        issues.append(f"table row width mismatch: {b.get('title', '')}")
                        break
    return {"passed": not issues, "charts": len(charts),
            "tables": sum(1 for b in blocks if b["t"] == "table"),
            "issues": issues}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--industry-code", required=True)
    ap.add_argument("--region-code", required=True)
    ap.add_argument("--industry-name", default="")
    ap.add_argument("--region-name", default="")
    ap.add_argument("--as-of", default="")
    ap.add_argument("--out", default="")
    ap.add_argument("--fixture", default="")
    ap.add_argument("--public-web", default="false")
    ap.add_argument("--cecemate-render", default="")
    a = ap.parse_args()
    rd = Path(a.out) if a.out else Path("runs") / f"{a.industry_code}-{a.region_code}"
    run = Run(rd)
    spec = s0_spec(a, rd, run)
    rd = Path(a.out) if a.out else Path("runs") / spec["task_id"]
    run = Run(rd)
    (rd / "spec.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    fw = s1_framework(spec, rd, run)
    base = artifact_basename(spec)
    md_path = rd / f"{base}.md"

    # S2（唯一取数方式：本地 CECE MCP；离线用 --fixture）
    if not run.done("S2"):
        if a.fixture:
            r = run.py("load_fixture.py", "--run-dir", rd, "--fixture", a.fixture)
        else:
            r = run.py("fetch_data_mcp.py", "--run-dir", rd, "--region-code", spec["region_code"],
                       "--industry-code", spec["industry_code"], "--industry-name", spec["industry_name"],
                       "--as-of", spec["as_of"])
            if r.returncode == 0:
                r = run.py("normalize_mcp.py", "--run-dir", rd)
        if r.returncode != 0:
            run.mark("S2", "failed", detail=(r.stderr or r.stdout)[-500:])
            print((r.stderr or r.stdout), file=sys.stderr)
            return 2
        run.mark("S2", "passed")
    data, manifest = load_data(rd)
    if not data:
        run.mark("S2", "failed", detail="no datasets")
        return 2

    # S3（文稿 + 图表 SVG + 文档/表格确认；不再产出任何制品）
    use_llm = llm_client.configured()
    if not run.done("S3"):
        blocks = s3_blocks(spec, data, manifest, rd, run, use_llm)
        (rd / "blocks.json").write_text(json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
        r = run.py("render_charts.py", "--run-dir", rd)
        if r.returncode != 0:
            run.mark("S3", "failed", detail=r.stderr[-400:])
            print(r.stderr, file=sys.stderr)
            return 1
        review = review_document(blocks, rd)
        (rd / "review.json").write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
        if not review["passed"]:
            run.mark("S3", "failed", detail=review["issues"][:3])
            print(json.dumps(review, ensure_ascii=False), file=sys.stderr)
            return 1
        run.mark("S3", "passed", charts=review["charts"], tables=review["tables"])

    # S4（内容归一：blocks/charts/manifest → 规范 content.json + figures + 校验豁免）
    def build_content():
        res = run.py("build_content.py", "--run-dir", rd)
        if res.returncode != 0:
            run.mark("S4", "failed", detail=(res.stderr or res.stdout)[-400:])
            print(res.stderr or res.stdout, file=sys.stderr)
        return res

    if not run.done("S4"):
        r = build_content()
        if r.returncode != 0:
            return 1
        summary = json.loads(r.stdout)
        run.mark("S4", "passed", blocks=summary["blocks"], figures=summary["figures"],
                 tables=summary["tables"])

    # S3.5（对 cecemate 渲染出的规范 MD 做三层校验；失败自动修复 1 次：去掉分析段）
    if not run.done("S3.5"):
        r = render_artifacts(run, rd, "md", a.cecemate_render, P(rd, "artifact", "md_gate.json"),
                             skip_check=True)
        if r.returncode != 0:
            run.mark("S3.5", "failed", detail=(r.stderr or r.stdout)[-400:])
            print("规范 MD 渲染失败（cecemate-format 需支持 --formats md）：\n"
                  + (r.stderr or r.stdout), file=sys.stderr)
            return 1

        def validate():
            return run.py("validate_data.py", "--data-dir", P(rd, "data"), "--md", P(md_path),
                          "--out", P(rd, "validation_report.json"), "--max-seq", content_seq(rd),
                          "--exempt", P(rd, "artifact", "exemptions.json"))

        r = validate()
        if r.returncode != 0:
            blocks = json.loads((rd / "blocks.json").read_text(encoding="utf-8"))
            blocks = [b for b in blocks if not (b["t"] == "para" and b.get("text", "").startswith(("结构上", "上述指标", "存量企业同比", "链条")))]
            (rd / "blocks.json").write_text(json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
            if build_content().returncode != 0:
                return 1
            r = render_artifacts(run, rd, "md", a.cecemate_render, P(rd, "artifact", "md_gate.json"),
                                 skip_check=True)
            if r.returncode != 0:
                run.mark("S3.5", "failed", detail=(r.stderr or r.stdout)[-400:])
                print(r.stderr or r.stdout, file=sys.stderr)
                return 1
            r = validate()
        if r.returncode != 0:
            run.mark("S3.5", "failed")
            print(r.stdout + r.stderr, file=sys.stderr)
            return 1
        run.mark("S3.5", "passed", md=md_path.name)

    # S5（cecemate-format 渲染四件套 + artifact_check.json 门禁）
    status = "passed"
    gate = {}
    if not run.done("S5"):
        r = render_artifacts(run, rd, "md,html,docx,pdf", a.cecemate_render)
        gate_path = rd / "artifact_gate.json"
        if gate_path.exists():
            gate = json.loads(gate_path.read_text(encoding="utf-8"))
        if r.returncode == 3:
            status = "degraded"
        elif r.returncode != 0:
            run.mark("S5", "failed", detail=(r.stderr or r.stdout)[-400:])
            print((r.stderr or r.stdout) + json.dumps(gate, ensure_ascii=False)[:2000], file=sys.stderr)
            return 1
        run.mark("S5", status, artifacts=[Path(f["path"]).name for f in gate.get("formats", {}).values()
                                          if f.get("produced")],
                 limitations=gate.get("limitations", []))
    else:
        status = run.progress.get("S5", {}).get("status", "passed")
    artifacts = [f"{base}.{ext}" for ext in ("md", "html", "docx", "pdf")
                 if (rd / f"{base}.{ext}").exists()]
    print(json.dumps({"run_dir": str(rd), "status": status, "artifacts": artifacts,
                      "limitations": gate.get("limitations", [])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
