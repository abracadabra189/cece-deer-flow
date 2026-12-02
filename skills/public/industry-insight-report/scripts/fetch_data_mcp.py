"""S2 取数（本地 CECE MCP）：多体系解析产业 → industry/enterprise 工具取数 → raw_mcp/。

产业解析顺序：SELECTED（新华产业链）→ CSF → NSEI → GB → DE；取同层最匹配节点为主节点，
同层同关键词兄弟节点（如摩托车整车/零部件）并入企业/融资查询范围。

环境变量（可选）：MCP_HOST 指定主机（默认自动探测 127.0.0.1 / host.docker.internal）。
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import socket
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mcp_client import MCPClient, MCPError  # noqa: E402

HOST = os.environ.get("MCP_HOST", "")
if not HOST:
    def _probe(h):
        try:
            socket.create_connection((h, 18908), timeout=2).close()
            return True
        except OSError:
            return False

    HOST = next((h for h in ("127.0.0.1", "host.docker.internal") if _probe(h)), "127.0.0.1")
URL = "http://{h}:{p}/cece-mcp-servers/{n}/stream"
NER_URL = URL.format(h=HOST, p=18906, n="NER")
ENT_URL = URL.format(h=HOST, p=18907, n="enterprise")
IND_URL = URL.format(h=HOST, p=18908, n="industry")
TAL_URL = URL.format(h=HOST, p=18912, n="talent")
POL_URL = URL.format(h=HOST, p=18913, n="policy")
RES_URL = URL.format(h=HOST, p=18914, n="research")
SYSTEMS = ["SELECTED", "CSF", "NSEI", "GB", "DE"]


def resolve_industry(keyword: str):
    """跨体系解析产业关键词，返回 (primary_item, sibling_codes, system)。"""
    with MCPClient(NER_URL) as ner:
        for system in SYSTEMS:
            try:
                res = ner.call("search_industry_by_name", {"keyword": keyword, "industry_type": system})
            except MCPError:
                continue
            items = res.get("匹配列表") or (res.get("数据") or {}).get("匹配列表") or []
            if not items:
                continue

            def code_of(i):
                return i.get("产业编码") or i.get("产业代码")

            def rank(i):
                name = i.get("产业名称") or i.get("行业名称") or ""
                try:
                    level = int(i.get("级别") or 99)
                except ValueError:
                    level = 99
                exact = 0 if name == keyword else 1 if name.startswith(keyword) else 2
                return (level, exact)

            ordered = sorted(items, key=rank)
            primary = ordered[0]
            level = rank(primary)[0]
            itype = primary.get("产业体系") or primary.get("产业类型") or system
            siblings = [code_of(i) for i in ordered
                        if (i.get("产业体系") or i.get("产业类型")) == itype and rank(i)[0] == level
                        and keyword in (i.get("产业名称") or i.get("行业名称") or "")]
            codes = [c for c in siblings if c][:4] or [code_of(primary)]
            return primary, codes, system
    return None, [], None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--region-code", required=True)
    ap.add_argument("--industry-code", required=True)
    ap.add_argument("--industry-name", default="")
    ap.add_argument("--as-of", default="")
    a = ap.parse_args()
    rd = Path(a.run_dir)
    raw = rd / "raw_mcp"
    raw.mkdir(parents=True, exist_ok=True)
    meta = {"source": "mcp", "host": HOST, "fetched_at": dt.datetime.now().isoformat(),
            "region_code": a.region_code, "industry_code": a.industry_code,
            "industry_name": a.industry_name, "as_of": a.as_of, "limitations": []}

    def save(name, obj):
        (raw / f"{name}.json").write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")

    keyword = a.industry_name or a.industry_code
    code, itype, codes = a.industry_code, "SELECTED", [a.industry_code]
    if any("\u4e00" <= ch <= "\u9fff" for ch in keyword):
        primary, sibling_codes, system = resolve_industry(keyword)
        if primary:
            code = primary.get("产业编码") or primary.get("产业代码") or code
            itype = primary.get("产业体系") or primary.get("产业类型") or system or itype
            codes = [c for c in sibling_codes if c] or [code]
        save("ner_resolution", {"primary": primary, "codes": codes, "system": itype})
    region = a.region_code
    meta.update({"industry_code": code, "industry_type": itype, "industry_codes": codes})

    calls = {
        "evaluation": ("get_industry_evaluation", {"industry_code": code, "industry_type": itype, "region_code": region}),
        "portrait": ("get_industry_company_portrait", {"industry_code": code, "industry_type": itype, "region_code": region, "scale_months": 24}),
        "chain": ("get_industry_chain_tree", {"root_code": code, "industry_type": itype, "region_code": region}),
        "innovation": ("get_industry_innovation", {"industry_code": code, "industry_type": itype, "region_code": region}),
        "fin_overview": ("get_industry_financing_overview", {"industry_codes": codes, "industry_type": itype, "region_code": region}),
        "fin_trend": ("get_industry_financing_trend", {"industry_codes": codes, "industry_type": itype, "region_code": region}),
        "fin_events": ("get_industry_financing_events", {"industry_codes": codes, "industry_type": itype, "region_code": region,
                                                       "financing_type": "创投融资", "page": 1, "page_size": 50}),
        "fin_investors": ("get_industry_investors", {"industry_codes": codes, "industry_type": itype, "region_code": region,
                                                    "page": 1, "page_size": 50}),
        "industry_detail": ("get_industry_detail", {"industry_code": code, "industry_type": itype, "region_code": region}),
        "region_contrast": ("get_industry_score_region_contrast", {
            "industry_code": code, "industry_type": itype, "region_code": region,
            "contrast_type": "CITY_CONTRAST", "contrast_range": "IN_NATION", "top_n": 10}),
        "listed_fin": ("get_industry_listed_financial", {
            "industry_code": code, "industry_type": itype, "region_code": region}),
        "policy_list": ("get_industry_policy_list", {
            "industry_code": code, "industry_type": itype, "region_code": region,
            "page": 1, "page_size": 10}),
    }
    try:
        with MCPClient(IND_URL) as mc:
            for name, (tool, args) in calls.items():
                try:
                    save(name, mc.call(tool, args))
                except MCPError as e:
                    meta["limitations"].append({"dataset": name, "reason": str(e)[:200]})

            # 政策正文（前 5 条）
            policy_items = []
            pp = raw / "policy_list.json"
            if pp.exists():
                policy_items = (json.loads(pp.read_text(encoding="utf-8")).get("数据") or {}).get("政策列表") or []
            details = []
            for p in policy_items[:5]:
                pid = p.get("政策编号") or p.get("政策ID") or p.get("id")
                if pid in (None, ""):
                    continue
                try:
                    details.append({"policy_id": str(pid),
                                    "detail": mc.call("get_industry_policy_detail", {"policy_id": str(pid)})})
                except MCPError as e:
                    meta["limitations"].append({"dataset": "policy_detail", "reason": str(e)[:200]})
            if details:
                save("policy_details", details)

            # 专利名称样本：最近年 + 3 年前 + 5 年前（每年最多 100 件）
            year = int((a.as_of or dt.date.today().isoformat())[:4])
            for y in sorted({year, year - 3, year - 5}, reverse=True):
                try:
                    save(f"patents_{y}", mc.call("get_industry_patent_list", {
                        "industry_code": code, "industry_type": itype, "region_code": region,
                        "application_year": str(y), "sort_by": "申请日期", "sort_desc": True,
                        "page": 1, "page_size": 100}))
                except MCPError as e:
                    meta["limitations"].append({"dataset": f"patents_{y}", "reason": str(e)[:200]})
    except MCPError as e:
        meta["limitations"].append({"dataset": "industry_mcp", "reason": str(e)[:200]})

    try:
        with MCPClient(ENT_URL) as ec:
            top = ec.call("find_companies", {
                "industry_codes": codes, "industry_type": itype, "region_codes": [region],
                "sort_by": "综合评分", "sort_order": "降序", "page": 1, "page_size": 10})
            save("ent_top", top)
            data = (top.get("数据") or top) if isinstance(top, dict) else {}
            items = data.get("items") or data.get("企业列表") or data.get("列表") or []
            names = [it.get("companyName") or it.get("企业名称") for it in items[:10]]
            details = []
            for i, name in enumerate([n for n in names if n], 1):
                entry = {"rank": i, "name": name}
                try:
                    entry["ip"] = ec.call("get_enterprise_intellectual_property", {
                        "company_name": name, "types": ["专利", "商标", "软件著作权"], "top_n": 1, "page": 1})
                except MCPError as e:
                    entry["ip_error"] = str(e)[:200]
                if i <= 3:
                    try:
                        entry["qualification"] = ec.call("get_enterprise_qualification_honor", {"company_name": name})
                    except MCPError as e:
                        entry["qualification_error"] = str(e)[:200]
                details.append(entry)
            if details:
                save("ent_detail", details)
    except MCPError as e:
        meta["limitations"].append({"dataset": "ent_top", "reason": str(e)[:200]})

    # 明细增强：研报 / 人才（政策走 industry 政策库，含正文）
    for label, url, tool, args in [
        ("reports", RES_URL, "search_reports",
         {"keyword": keyword, "page": 1, "page_size": 5}),
        ("talent", TAL_URL, "get_talent_industry_links",
         {"industry_code": code, "industry_type": itype, "region_code": region}),
    ]:
        try:
            with MCPClient(url) as c:
                save(label, c.call(tool, args))
        except MCPError as e:
            meta["limitations"].append({"dataset": label, "reason": str(e)[:200]})

    if not (raw / "policy_list.json").exists():
        try:
            with MCPClient(POL_URL) as c:
                save("policies", c.call("policy_advance_search", {
                    "keyword": keyword, "region_code": [region], "page": 1, "page_size": 50}))
        except MCPError as e:
            meta["limitations"].append({"dataset": "policies", "reason": str(e)[:200]})

    (raw / "manifest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"mode": "mcp", "industry_code": code, "industry_type": itype,
                      "industry_codes": codes, "limitations": len(meta["limitations"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())