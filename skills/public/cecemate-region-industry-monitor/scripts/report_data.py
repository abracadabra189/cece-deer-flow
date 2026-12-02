"""从现有 MCP 响应整理区域产业报告数据，不发起网络请求。"""

import argparse
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

RECORDS = "取数记录.json"
DATA = "报告数据.json"
MODULES = {
    "basic": (
        "get_industry_detail",
        "get_industry_evaluation",
        "get_industry_company_portrait",
        "get_industry_innovation",
        "get_industry_listed_financial",
    ),
    "chain": ("get_industry_chain_tree", "get_industry_score_node_contrast"),
    "comparison": ("get_industry_score_region_contrast",),
    "financing": (
        "get_industry_financing_overview",
        "get_industry_financing_trend",
        "get_industry_financing_events",
        "get_industry_investors",
    ),
    "policy": (
        "get_industry_policy_list",
        "policy_advance_search",
        "get_policy_detail",
    ),
    "companies": ("find_companies", "get_enterprise_basic", "get_enterprise_tags"),
    "news": (
        "search_opinion_events",
        "get_enterprise_opinion",
        "get_industry_research_report_list",
        "get_industry_research_report_detail",
        "search_reports",
        "get_report_detail",
        "get_enterprise_research_report",
    ),
    "external": (),
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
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


def unwrap(value):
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


def module_for(tool):
    for module, names in MODULES.items():
        if any(tool == name or tool.endswith("_" + name) for name in names):
            return module
    raise ValueError(f"工具尚无固定映射：{tool}；请明确指定 module")


def first(row, *names):
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


def extract_companies(payload):
    rows = payload.get("列表")
    if not isinstance(rows, list):
        raise ValueError("企业响应缺少 数据.列表，保留原始响应并核对 schema")
    companies = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("企业列表行需要对象")
        business = row.get("工商信息") or {}
        if not isinstance(business, dict):
            raise ValueError("工商信息需要对象")
        companies.append(
            {
                "name": first(row, "企业名称", "公司名称"),
                "credit_code": first(row, "统一社会信用代码"),
                "district": first(row, "区县", "所在区")
                or first(business, "区县", "所在区", "地区"),
                "registered_capital": first(business, "注册资本")
                or first(row, "注册资本"),
                "established_date": first(business, "成立日期")
                or first(row, "成立日期"),
                "qualifications": first(
                    row, "资质标签", "企业资质", "荣誉资质", "资质荣誉"
                ),
                "business": business,
            }
        )
    return {
        "total": payload.get("总数"),
        "page": payload.get("页码"),
        "has_more": payload.get("是否有下一页"),
        "filters": payload.get("生效筛选"),
        "companies": companies,
    }


def extract_policies(payload):
    rows = payload.get("政策列表")
    if not isinstance(rows, list):
        raise ValueError("政策响应缺少政策列表，保留原始响应并核对 schema")
    policies = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("政策列表行需要对象")
        identity = (
            first(row, "政策标题", "标题"),
            first(row, "发布时间", "发布日期"),
            first(row, "发布机构", "publishDept"),
        )
        dedup_key = json.dumps(identity, ensure_ascii=False, sort_keys=True)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        policies.append(
            {
                "title": identity[0],
                "date": identity[1],
                "issuer": identity[2],
                "url": first(row, "原文链接", "网址", "来源链接"),
                "document_number": first(row, "文号", "决定文书号"),
                "level": first(row, "政策级别", "等级"),
                "type": first(row, "政策类型"),
                "tags": first(row, "政策标签", "labels"),
                "industries": first(row, "涉及产业", "产业信息"),
            }
        )
    return {
        "pagination": payload.get("分页"),
        "policies": policies,
        "note": "候选政策，相关性与正文尚需核验",
    }


def extract_tree(payload):
    root = payload.get("产业树")
    if not isinstance(root, dict):
        raise ValueError("产业树响应缺少 数据.产业树")
    nodes = []
    pending = [(root, [])]
    while pending:
        node, parents = pending.pop()
        if not isinstance(node, dict):
            raise ValueError("产业树节点需要对象")
        path = parents + [node.get("节点名称")]
        nodes.append(
            {key: value for key, value in node.items() if key != "下级节点"}
            | {"path": path}
        )
        pending.extend((child, path) for child in reversed(node.get("下级节点") or []))
    return {key: value for key, value in payload.items() if key != "产业树"} | {
        "nodes": nodes
    }


def extract(tool, result):
    code = result.get("状态码")
    if code and code not in {"查询成功", "查询无数据"}:
        raise ValueError(f"服务返回未确认的状态：{code}")
    payload = result.get("数据", result)
    if payload == [] and code == "查询无数据":
        return {"empty": True, "response": result}
    if not isinstance(payload, dict):
        raise ValueError("响应数据结构改变，请核对原始文件")
    if tool.endswith("find_companies"):
        return extract_companies(payload)
    if tool.endswith("get_industry_policy_list") or tool.endswith(
        "policy_advance_search"
    ):
        return extract_policies(payload)
    if tool.endswith("get_industry_chain_tree"):
        return extract_tree(payload)
    # 汇总响应已经是统计指标，完整保存字段、单位及说明，不再让模型抄写。
    return payload


def rebuild(directory, journal):
    modules = {name: [] for name in MODULES}
    for record in journal["queries"]:
        if record.get("extracted"):
            modules[record["module"]].append(
                {
                    "query_id": record["id"],
                    "tool": record["tool"],
                    "arguments": record["arguments"],
                    "source": record["source"],
                    "data": read_json(directory / record["extracted"]),
                }
            )
    write_json(
        directory / DATA,
        {
            "scope": journal["scope"],
            "modules": modules,
            "issues": [record for record in journal["queries"] if record.get("issue")],
            "note": "记录已执行查询及其覆盖，未自动判定完整报告已取数完成",
        },
    )


def import_results(directory, manifest):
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
        identity = json.dumps(
            [tool, arguments], ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        query_id = hashlib.sha256(identity.encode()).hexdigest()
        if query_id in existing and existing[query_id].get("extracted"):
            continue
        module = item.get("module") or module_for(tool)
        if module not in MODULES:
            raise ValueError("未知业务模块")
        record = {
            "id": query_id,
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
            write_json(directory / "evidence" / (query_id + ".raw.json"), raw)
            record["snapshot"] = "evidence/" + query_id + ".raw.json"
            extracted = extract(tool, unwrap(raw))
            record["extracted"] = "evidence/" + query_id + ".data.json"
            write_json(directory / record["extracted"], extracted)
        except (OSError, ValueError, KeyError, TypeError) as error:
            record["issue"] = str(error)
        existing[query_id] = record
        journal["queries"] = list(existing.values())
        # 日志为恢复依据，报告数据是可重建视图。中断后重复导入会修复视图。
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()
    try:
        result = import_results(args.directory, read_json(args.manifest))
        print(json.dumps(result, ensure_ascii=False))
        if result["issues"]:
            parser.exit(1)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"整理失败：{error}\n")


if __name__ == "__main__":
    main()
