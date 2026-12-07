"""Pure-function extraction, archival and read-only evidence viewer for region-industry reports."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RECORDS = "取数记录.json"
DATA = "报告数据.json"

QUALIFICATION_ORDER: tuple[str, ...] = (
    "A股上市",
    "新三板企业",
    "发债企业",
    "私募创投企业",
    "标准制定企业",
    "专精特新小巨人",
    "专精特新中小企业",
    "高新技术企业",
    "科技型中小企业",
    "制造业单项冠军",
    "企业技术中心",
)

# Normalize slight upstream naming variants into the canonical 11 labels
_QUAL_ALIASES: dict[str, str] = {
    "单项制造冠军": "制造业单项冠军",
    "专精特新“小巨人”": "专精特新小巨人",
    "专精特新\"小巨人\"": "专精特新小巨人",
    "专精特新小巨人企业": "专精特新小巨人",
    "A股上市公司": "A股上市",
}

MODULES: dict[str, tuple[str, ...]] = {
    "scope": (
        "search_region_by_name",
        "search_industry_by_name",
        "search_park_by_name",
        "search_enterprise_by_name",
        "get_region_tree",
    ),
    "basic": (
        "get_industry_detail",
        "get_industry_evaluation",
        "get_industry_company_portrait",
        "get_industry_innovation",
        "get_industry_listed_financial",
    ),
    "chain": (
        "get_industry_chain_tree",
        "get_industry_score_node_contrast",
    ),
    "comparison": ("get_industry_score_region_contrast",),
    "financing": (
        "get_industry_financing_overview",
        "get_industry_financing_trend",
        "get_industry_financing_events",
        "get_industry_investors",
    ),
    "policy": (
        "get_industry_policy_list",
        "get_industry_policy_detail",
        "policy_advance_search",
        "get_policy_detail",
    ),
    "companies": (
        "find_companies",
        "get_enterprise_basic",
        "get_enterprise_tags",
    ),
    "news": (
        "search_opinion_events",
        "get_enterprise_opinion",
    ),
    "external": (),
}

_EXCLUDED_POLICY_TYPES = {"申报通知", "公示公告"}
_EXCLUDED_POLICY_TITLE_KEYWORDS = ("公示", "名单公布", "会议通知", "申报通知", "征集通知", "拟入选")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def query_hash(tool: str, arguments: dict[str, Any]) -> str:
    identity = json.dumps(
        [tool, arguments], ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def unwrap(value: Any) -> dict[str, Any]:
    if isinstance(value, dict) and isinstance(value.get("content"), list):
        if value.get("isError"):
            raise ValueError("MCP 响应标记 isError")
        return unwrap(value["content"])
    if (
        isinstance(value, list)
        and value
        and all(isinstance(item, dict) and item.get("type") == "text" for item in value)
    ):
        if len(value) != 1:
            raise ValueError("多个文本块，请分别保存原始响应，避免错误拼接")
        return unwrap(json.loads(value[0]["text"]))
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象形式的 MCP 响应")
    return value


def module_for(tool: str) -> str:
    for module, names in MODULES.items():
        if any(tool == name or tool.endswith("_" + name) for name in names):
            return module
    raise ValueError(f"工具尚无固定映射：{tool}；请明确指定 module")


def first(row: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in row and row[name] is not None and row[name] != "":
            return row[name]
    return None


def _flatten_tags(tag_info: Any) -> list[str]:
    if not tag_info:
        return []
    if isinstance(tag_info, list):
        return [str(x) for x in tag_info if x]
    if isinstance(tag_info, dict):
        result: list[str] = []
        for v in tag_info.values():
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        lbl = first(item, "名称", "标签名称", "name", "label")
                        if lbl:
                            result.append(str(lbl))
                    elif item:
                        result.append(str(item))
            elif isinstance(v, str) and v.strip():
                result.append(v.strip())
        # Preserve order, deduplicate
        seen: set[str] = set()
        out: list[str] = []
        for t in result:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out
    return []


def _extract_score_num(raw: Any) -> float | None:
    if isinstance(raw, dict):
        raw = first(raw, "得分", "评分", "score")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.strip())
        except ValueError:
            return None
    return None


def extract_companies(payload: dict[str, Any]) -> dict[str, Any]:
    rows = payload.get("列表")
    if not isinstance(rows, list):
        raise ValueError("企业响应缺少 数据.列表，保留原始响应并核对 schema")
    companies: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("企业列表行需要对象")
        business = row.get("工商信息") or {}
        if not isinstance(business, dict):
            raise ValueError("工商信息需要对象")
        score_info = row.get("评分信息") if isinstance(row.get("评分信息"), dict) else {}
        addr_info = row.get("地址信息") if isinstance(row.get("地址信息"), dict) else {}
        tag_info = row.get("标签信息")
        quals = first(row, "资质标签", "企业资质", "荣誉资质", "资质荣誉")
        if quals is None and tag_info is not None:
            quals = _flatten_tags(tag_info)
        district = (
            first(row, "区县", "所在区")
            or first(addr_info, "区县", "区域名称", "区县名称", "行政区划", "城市")
            or first(business, "区县", "所在区", "地区")
        )
        est = first(business, "成立日期", "成立时间") or first(row, "成立日期")
        reg_cap = first(business, "注册资本", "注册资本万元") or first(row, "注册资本")
        value_score = _extract_score_num(first(score_info, "综合评分", "企业综合评分", "valueScore"))
        tech_score = _extract_score_num(first(score_info, "科创评分", "techScore"))
        companies.append(
            {
                "name": first(row, "企业名称", "公司名称"),
                "credit_code": first(row, "统一社会信用代码"),
                "district": district,
                "registered_capital": reg_cap,
                "established_date": est,
                "established_year": str(est)[:4] if est else None,
                "scale": first(business, "企业规模", "规模划型") or first(row, "企业规模"),
                "value_score": value_score,
                "tech_score": tech_score,
                "qualifications": quals if isinstance(quals, list) else ([quals] if quals else []),
                "business": {
                    k: business[k]
                    for k in ("注册资本", "实缴资本", "成立日期", "企业规模", "经营状态", "区县", "所在区")
                    if k in business
                },
            }
        )
    return {
        "total": payload.get("总数"),
        "page": payload.get("页码"),
        "has_more": payload.get("是否有下一页"),
        "filters": payload.get("生效筛选"),
        "companies": companies,
    }


def extract_policies(payload: dict[str, Any], *, filter_notices: bool = False) -> dict[str, Any]:
    rows = payload.get("政策列表")
    if not isinstance(rows, list):
        raise ValueError("政策响应缺少政策列表，保留原始响应并核对 schema")
    policies: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("政策列表行需要对象")
        title = first(row, "政策标题", "标题")
        pub_date = first(row, "发布时间", "发布日期")
        issuer = first(row, "发布机构", "publishDept")
        ptype = first(row, "政策类型")
        if filter_notices:
            if ptype in _EXCLUDED_POLICY_TYPES:
                continue
            if title and any(kw in str(title) for kw in _EXCLUDED_POLICY_TITLE_KEYWORDS):
                continue
        identity = (title, pub_date, issuer)
        dedup_key = json.dumps(identity, ensure_ascii=False, sort_keys=True)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        policies.append(
            {
                "policy_id": first(row, "政策编号", "政策ID", "policy_id", "id"),
                "title": title,
                "date": pub_date,
                "issuer": issuer,
                "url": first(row, "原文链接", "网址", "来源链接"),
                "document_number": first(row, "文号", "决定文书号"),
                "level": first(row, "政策级别", "等级"),
                "type": ptype,
                "region": first(row, "所属地区", "地区"),
                "tags": first(row, "政策标签", "labels"),
                "industries": first(row, "涉及产业", "产业信息"),
            }
        )
    return {
        "pagination": payload.get("分页"),
        "policies": policies,
        "note": "候选政策，相关性与核心内容需终审",
    }


def extract_tree(payload: dict[str, Any]) -> dict[str, Any]:
    root = payload.get("产业树")
    if not isinstance(root, dict):
        raise ValueError("产业树响应缺少 数据.产业树")
    nodes: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], list[str]]] = [(root, [])]
    while pending:
        node, parents = pending.pop()
        if not isinstance(node, dict):
            raise ValueError("产业树节点需要对象")
        name = node.get("节点名称")
        path = parents + [name]
        entry = {key: value for key, value in node.items() if key != "下级节点"}
        entry["path"] = path
        entry["path_length"] = len(path)
        entry["has_children"] = bool(node.get("下级节点"))
        nodes.append(entry)
        pending.extend((child, path) for child in reversed(node.get("下级节点") or []))
    return {key: value for key, value in payload.items() if key != "产业树"} | {
        "nodes": nodes,
        "tree": root,
    }


def extract_portrait(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize portrait response including canonical 11 qualification rows and park distribution."""
    raw_quals = payload.get("优质主体分布") or payload.get("企业资质分布") or payload.get("企业类型分布") or []
    qual_map: dict[str, int | None] = {}
    for item in raw_quals:
        if not isinstance(item, dict):
            continue
        raw_name = first(item, "名称", "类型", "标签")
        if not raw_name:
            continue
        canonical = _QUAL_ALIASES.get(str(raw_name).strip(), str(raw_name).strip())
        cnt = item.get("数量")
        if isinstance(cnt, (int, float)):
            qual_map[canonical] = int(cnt)

    # Company total: prefer explicit 企业总数, fallback to 全部企业 in 企业类型分布
    company_total = payload.get("企业总数")
    if company_total is None:
        for item in payload.get("企业类型分布") or []:
            if isinstance(item, dict) and first(item, "名称", "类型") == "全部企业":
                company_total = item.get("数量")
                break

    qual_rows = [
        {"name": qname, "count": qual_map.get(qname)}
        for qname in QUALIFICATION_ORDER
    ]
    return {
        "industry_code": payload.get("产业编码"),
        "industry_name": payload.get("产业名称"),
        "industry_type": payload.get("产业体系"),
        "region_code": payload.get("行政区划代码"),
        "region_name": payload.get("区域名称"),
        "company_total": int(company_total) if isinstance(company_total, (int, float)) else None,
        "quality_entities": qual_rows,
        "nature_distribution": payload.get("企业性质分布") or [],
        "age_distribution": payload.get("经营年限分布") or [],
        "capital_distribution": payload.get("注册资本分布") or [],
        "region_distribution": payload.get("企业区域分布") or [],
        "park_distribution": payload.get("园区分布") or [],
        "park_total": payload.get("园区总数"),
        "park_covered_companies": payload.get("园区覆盖企业数"),
        "scale_stock_trend": payload.get("规模趋势存量") or payload.get("规模趋势-存量") or [],
        "scale_increment_trend": payload.get("规模趋势增量") or payload.get("规模趋势-增量") or [],
        "coverage_note": payload.get("口径说明"),
    }


def extract_opinions(payload: dict[str, Any], *, company_name: str = "") -> list[dict[str, Any]]:
    rows = payload.get("舆情列表") or (payload.get("数据") or {}).get("舆情列表") or []
    if not isinstance(rows, list):
        return []
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        emotion = str(first(row, "情感倾向", "情绪类型") or "")
        importance = str(first(row, "情感重要度", "重要度") or "")
        # Zip rule: negative all kept; positive requires >= 二星; neutral >= 二星
        is_neg = "负" in emotion
        is_high = importance in ("二星", "三星")
        if not (is_neg or is_high):
            continue
        kept.append(
            {
                "company": company_name or first(payload, "企业名称") or "",
                "title": first(row, "标题", "舆情标题") or "",
                "summary": first(row, "摘要") or "",
                "date": first(row, "发布时间", "发布日期") or "",
                "event_type": first(row, "事件类型") or "",
                "emotion": emotion,
                "importance": importance,
                "source": first(row, "来源") or "",
                "url": first(row, "原文链接") or "",
            }
        )
    return kept


def extract(tool: str, result: dict[str, Any]) -> Any:
    code = result.get("状态码")
    if code and code not in {"查询成功", "查询无数据"}:
        raise ValueError(f"服务返回未确认的状态：{code}")
    payload = result.get("数据", result)
    if (payload == [] or payload is None) and code == "查询无数据":
        return {"empty": True, "response": result}
    if not isinstance(payload, dict):
        raise ValueError("响应数据结构改变，请核对原始文件")
    if tool.endswith("find_companies"):
        return extract_companies(payload)
    if tool.endswith("get_industry_policy_list") or tool.endswith("policy_advance_search"):
        return extract_policies(payload)
    if tool.endswith("get_industry_chain_tree"):
        return extract_tree(payload)
    return payload


def rebuild(directory: Path, journal: dict[str, Any]) -> None:
    modules: dict[str, list[dict[str, Any]]] = {name: [] for name in MODULES}
    for record in journal["queries"]:
        if record.get("extracted"):
            modules[record["module"]].append(
                {
                    "query_id": record["id"],
                    "tool": record["tool"],
                    "arguments": record["arguments"],
                    "source": record.get("source"),
                    "data": read_json(directory / record["extracted"]),
                }
            )
    write_json(
        directory / DATA,
        {
            "scope": journal["scope"],
            "modules": modules,
            "issues": [record for record in journal["queries"] if record.get("issue")],
            "note": "记录已执行查询及其覆盖，供分章材料与渲染器使用",
        },
    )


def import_results(directory: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    scope = manifest["scope"]
    required = (
        "region_name",
        "region_code",
        "industry_name",
        "industry_code",
        "industry_type",
        "as_of",
    )
    if any(not scope.get(key) for key in required):
        raise ValueError("scope 缺少已核验的地区、产业、体系或截至日")
    datetime.strptime(scope["as_of"], "%Y-%m-%d")
    records_path = directory / RECORDS
    journal = (
        read_json(records_path)
        if records_path.exists()
        else {"scope": scope, "queries": []}
    )
    if journal["scope"] != scope:
        raise ValueError("报告目录的任务范围不一致，请使用独立目录")
    existing = {record["id"]: record for record in journal["queries"]}
    for item in manifest["queries"]:
        tool = item["tool"]
        arguments = item["arguments"]
        if not isinstance(arguments, dict):
            raise ValueError("arguments 必须保存实际调用参数对象")
        qid = query_hash(tool, arguments)
        if qid in existing and existing[qid].get("extracted"):
            continue
        module = item.get("module") or module_for(tool)
        if module not in MODULES:
            raise ValueError("未知业务模块")
        record: dict[str, Any] = {
            "id": qid,
            "module": module,
            "tool": tool,
            "arguments": arguments,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "source": item.get("source"),
        }
        try:
            if item.get("failure"):
                raise ValueError(item["failure"])
            raw = (
                read_json(Path(item["source"])) if "source" in item else item["result"]
            )
            write_json(directory / "evidence" / (qid + ".raw.json"), raw)
            record["snapshot"] = "evidence/" + qid + ".raw.json"
            extracted = extract(tool, unwrap(raw))
            record["extracted"] = "evidence/" + qid + ".data.json"
            write_json(directory / record["extracted"], extracted)
        except (OSError, ValueError, KeyError, TypeError) as error:
            record["issue"] = str(error)
        existing[qid] = record
        journal["queries"] = list(existing.values())
        write_json(records_path, journal)
    rebuild(directory, journal)
    return {
        "directory": str(directory),
        "queries": len(journal["queries"]),
        "issues": [
            {"tool": record["tool"], "reason": record["issue"]}
            for record in journal["queries"]
            if record.get("issue")
        ],
    }


def view_evidence(
    directory: Path,
    *,
    module: str | None = None,
    company: str | None = None,
    evidence_id: str | None = None,
) -> Any:
    """Read-only lookup for inspecting specific fields during editorial writing."""
    if evidence_id:
        path = directory / "evidence" / f"{evidence_id}.data.json"
        if not path.is_file():
            raise FileNotFoundError(f"evidence not found: {evidence_id}")
        return read_json(path)
    data = read_json(directory / DATA)
    if module:
        entries = data.get("modules", {}).get(module, [])
        if company and module == "companies":
            matched = []
            for entry in entries:
                for row in entry.get("data", {}).get("companies", []):
                    if row.get("name") == company:
                        matched.append(row)
            return matched
        return entries
    return {
        "scope": data.get("scope"),
        "module_counts": {k: len(v) for k, v in data.get("modules", {}).items()},
        "issue_count": len(data.get("issues", [])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p_view = sub.add_parser("view", help="Read-only inspection of archived report data")
    p_view.add_argument("directory", type=Path)
    p_view.add_argument("--module", default=None)
    p_view.add_argument("--company", default=None)
    p_view.add_argument("--evidence", default=None)

    p_imp = sub.add_parser("import", help="Import manifest into report directory")
    p_imp.add_argument("directory", type=Path)
    p_imp.add_argument("manifest", type=Path)

    args, rest = parser.parse_known_args()
    try:
        if args.cmd == "view":
            result = view_evidence(
                args.directory,
                module=args.module,
                company=args.company,
                evidence_id=args.evidence,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.cmd == "import":
            result = import_results(args.directory, read_json(args.manifest))
            print(json.dumps(result, ensure_ascii=False))
            if result["issues"]:
                parser.exit(1)
            return
        # Legacy positional compatibility: report_data.py <directory> <manifest>
        if len(rest) == 2:
            result = import_results(Path(rest[0]), read_json(Path(rest[1])))
            print(json.dumps(result, ensure_ascii=False))
            if result["issues"]:
                parser.exit(1)
            return
        parser.print_help()
        parser.exit(2)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"失败：{error}\n")


if __name__ == "__main__":
    main()
