"""Offline MCP import, bounded evidence views and validated weekly preparation.

Examples: report_data.py import batch manifest.json
          report_data.py view batch --module events --limit 5
          report_data.py prepare batch --output-dir statistics
Sources are resolved relative to the manifest. No network access is performed.
"""

from __future__ import annotations

import argparse
from datetime import date
from decimal import Decimal
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import tempfile

TOOLS = {
    "search_financing_companies": "financing",
    "get_enterprise_basic": "basic",
    "get_enterprise_product_service": "basic",
    "get_enterprise_tags": "basic",
    "get_enterprise_controller_beneficial": "graphy",
    "get_company_graphy": "graphy",
    "get_enterprise_shareholders": "shareholders",
    "get_enterprise_management": "management",
    "get_enterprise_financing_detail": "history",
    "get_person_basic": "person",
    "get_person_partner": "person",
    "get_person_enterprise_relations": "person",
    "find_companies": "peers",
    "get_query_competitive_Finance": "peers",
    "get_fund_detail_basic": "fund",
    "get_fund_detail_investment_list": "fund",
    "get_fund_detail_investor_list": "fund",
}
MODULES = (
    "events",
    "companies",
    "projects",
    "relations",
    "peers",
    "summary",
    "rankings",
    "queries",
    "issues",
    "basic",
    "graphy",
    "shareholders",
    "management",
    "history",
    "person",
    "fund",
)


def reject(value):
    raise ValueError(f"non-finite JSON value: {value}")


def loads(text):
    return json.loads(text, parse_float=Decimal, parse_constant=reject)


def dumps(value):
    # Decimal emits a JSON number, without a binary float round trip.
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError("non-finite decimal")
        return str(value)
    if isinstance(value, dict):
        return (
            "{"
            + ",".join(
                json.dumps(k, ensure_ascii=False) + ":" + dumps(v)
                for k, v in sorted(value.items())
            )
            + "}"
        )
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(dumps(v) for v in value) + "]"
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def read(path):
    return loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(dumps(value) + "\n", encoding="utf-8")
    temporary.replace(path)


def sha(value):
    return hashlib.sha256(dumps(value).encode("utf-8")).hexdigest()


def unwrap_envelope(value):
    for _ in range(12):
        if isinstance(value, str):
            value = loads(value)
        elif isinstance(value, dict) and value.get("type") == "tool":
            if value.get("status") == "error":
                raise ValueError("Harness tool failure")
            value = value["content"]
        elif isinstance(value, dict) and "状态码" not in value and "content" in value:
            if value.get("isError"):
                raise ValueError("MCP isError")
            value = value["content"]
        elif (
            isinstance(value, list)
            and len(value) == 1
            and isinstance(value[0], dict)
            and value[0].get("type") == "text"
        ):
            value = value[0]["text"]
        else:
            break
    return value


def unwrap(value):
    value = unwrap_envelope(value)
    if (
        not isinstance(value, dict)
        or value.get("状态码") not in ("查询成功", "查询无数据")
        or "数据" not in value
    ):
        raise ValueError("unknown response schema/status; expected 状态码 and 数据")
    data = value["数据"]
    if data is None and value["状态码"] == "查询无数据":
        return []
    if not isinstance(data, (dict, list)) or (isinstance(data, list) and data):
        raise ValueError("unknown 数据 schema")
    return data


def kind(tool):
    matches = [
        v
        for k, v in TOOLS.items()
        if tool == k or tool.endswith("_" + k) or tool.endswith("__" + k)
    ]
    if len(matches) != 1:
        raise ValueError("unknown tool: " + tool)
    return matches[0]


def rows(data):
    if data == []:
        return []
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("列表"), list)
        or any(not isinstance(r, dict) for r in data["列表"])
    ):
        raise ValueError("unknown list schema; expected 数据.列表")
    return data["列表"]


def money(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ValueError("boolean financing amount")
    if isinstance(value, str):
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value.strip()):
            return None
        value = Decimal(value.strip())
    if not isinstance(value, (int, Decimal)):
        raise ValueError("unknown financing amount type")
    value = Decimal(value)
    if (
        not value.is_finite()
        or value < 0
        or len(value.as_tuple().digits) > 100
        or abs(value.as_tuple().exponent) > 100
    ):
        raise ValueError("invalid financing amount")
    return str(value) if value else None


def event(row, evidence):
    required = (
        "融资方",
        "投资方",
        "融资轮次",
        "融资金额（万元）",
        "融资日期",
        "新华产业",
    )
    if any(k not in row for k in required):
        raise ValueError("financing row missing required Chinese fields")
    names, investors, industry = row["融资方"], row["投资方"], row["新华产业"]
    if (
        not isinstance(names, list)
        or len(names) != 1
        or not isinstance(names[0], str)
        or not names[0].strip()
    ):
        raise ValueError("融资方 must contain exactly one full company name")
    if investors is not None and (
        not isinstance(investors, list)
        or any(not isinstance(v, str) for v in investors)
    ):
        raise ValueError("投资方 must be a string list or null")
    if isinstance(industry, list) and all(isinstance(v, str) for v in industry):
        industry = " / ".join(industry)
    if industry is not None and not isinstance(industry, str):
        raise ValueError("新华产业 must be a string/list or null")
    date.fromisoformat(row["融资日期"])
    if not isinstance(row["融资轮次"], str) or not row["融资轮次"].strip():
        raise ValueError("invalid 融资轮次")
    municipality = row.get("所属市") in {"北京市", "上海市", "天津市", "重庆市"}
    event_id = row.get("事件ID", row.get("事件编号", row.get("event_id")))
    if event_id is not None and not isinstance(event_id, str):
        raise ValueError("source event ID must be a string or null")
    return dict(
        company_name=names[0],
        investors=investors,
        finance_round=row["融资轮次"],
        amount_wan=money(row["融资金额（万元）"]),
        event_date=row["融资日期"],
        industry_node=industry,
        city=(row.get("所属区") or row.get("所属市"))
        if municipality
        else row.get("所属市"),
        province=row.get("所属省"),
        prefecture=row.get("所属市"),
        district=row.get("所属区"),
        event_id=event_id,
        company_profile=row.get("企业简介"),
        registered_capital=row.get("注册资本"),
        established_date=row.get("成立日期"),
        reported_controller=row.get("实控人"),
        raw_industry_labels=row.get("新华产业"),
        primary_industry_node=row.get("主产业节点"),
        evidence_level="db",
        source_note=evidence,
        evidence=evidence,
    )


def financing_events(original_rows, evidence):
    if original_rows and not any("新华产业" in row for row in original_rows):
        raise ValueError("financing page missing entire 新华产业 field; verify schema")
    events = []
    for row in original_rows:
        if "新华产业" in row:
            events.append(event(row, evidence))
        else:
            mapped = event(dict(row, 新华产业=None), evidence)
            mapped["source_note"] += "; 本条未返回产业标签"
            events.append(mapped)
    return events


def validate_scope(scope):
    if not isinstance(scope, dict) or not all(
        k in scope for k in ("start_date", "end_date", "rounds")
    ):
        raise ValueError(
            "scope requires start_date/end_date/rounds and actual optional filters"
        )
    if date.fromisoformat(scope["start_date"]) > date.fromisoformat(scope["end_date"]):
        raise ValueError("reversed dates")
    if (
        not isinstance(scope["rounds"], list)
        or not scope["rounds"]
        or any(not isinstance(r, str) or not r for r in scope["rounds"])
    ):
        raise ValueError("scope.rounds must be a nonempty string list")


def validate_arguments(scope, args):
    for field, argument in (
        ("start_date", "start_date"),
        ("end_date", "end_date"),
        ("rounds", "finance_rounds"),
        ("region", "region"),
        ("industry_code", "industry_code"),
        ("industry_type", "industry_type"),
    ):
        if (
            field in scope
            and args.get(argument) != scope[field]
            and not (scope[field] in (None, "") and args.get(argument) in (None, ""))
        ):
            raise ValueError("financing arguments differ from scope: " + field)
    if args.get("amount_min") is not None or args.get("amount_max") is not None:
        raise ValueError("amount filters would discard undisclosed events")
    if scope.get("industry") and not scope.get("industry_code"):
        raise ValueError("industry restriction requires verified industry_code")


def pagination(records):
    groups = {}
    for q in records:
        if q["kind"] != "financing":
            continue
        args = q["arguments"]
        group = sha({k: v for k, v in args.items() if k != "page"})
        groups.setdefault(group, []).append(q)
    progress, issues = [], []
    if not groups:
        issues.append({"reason": "financing not queried"})
    for group, queries in groups.items():
        pages = sorted(queries, key=lambda q: q["arguments"].get("page", 1))
        expected, terminal, seen = 1, False, set()
        page_status = []
        problem = None
        for q in pages:
            page = q["arguments"].get("page", 1)
            count = q.get("row_count")
            page_status.append(
                {
                    "page": page,
                    "status": q["status"],
                    "count": count,
                    "query_id": q["id"],
                }
            )
            if (
                type(page) is not int
                or page != expected
                or terminal
                or q["status"] != "complete"
            ):
                problem = "non-contiguous/failed page or page after terminal empty"
                break
            if count and q.get("rows_sha") in seen:
                problem = "repeated financing page"
                break
            seen.add(q.get("rows_sha"))
            terminal = count == 0
            expected += 1
        complete = terminal and problem is None
        progress.append(
            {
                "group": group,
                "pages": page_status,
                "complete": complete,
                "next_page": None if complete else expected,
            }
        )
        if not complete:
            issues.append(
                {"reason": problem or "terminal empty page missing", "group": group}
            )
    return progress, issues


def rebuild(directory, journal):
    modules = {m: [] for m in MODULES if m != "summary"}
    for q in journal["queries"]:
        modules["queries"].append(q)
        if q.get("issue"):
            modules["issues"].append({"query_id": q["id"], "reason": q["issue"]})
        if not q.get("extracted"):
            continue
        data = read(directory / q["extracted"])
        if q["kind"] == "financing":
            modules["events"].extend(data)
        else:
            entry = {
                "query_id": q["id"],
                "kind": q["kind"],
                "company_name": q["arguments"].get("company_name"),
                "evidence": q["snapshot"],
                "data": data,
            }
            modules[q["kind"] if q["kind"] in modules else "relations"].append(entry)
            if q["kind"] in (
                "graphy",
                "shareholders",
                "management",
                "history",
                "person",
                "fund",
            ):
                modules["relations"].append(entry)
            if q["kind"] != "peers":
                modules["companies"].append(entry)
            else:
                entry["status"] = "pending_verification"
    modules["projects"] = modules["companies"]
    peer_queries = [
        q for q in journal["queries"] if q["kind"] == "peers" and q.get("candidate_ids")
    ]
    for i, q in enumerate(peer_queries):
        for other in peer_queries[:i]:
            a, b = q["arguments"], other["arguments"]
            if (
                a.get("keyword") != b.get("keyword")
                and {k: v for k, v in a.items() if k != "keyword"}
                == {k: v for k, v in b.items() if k != "keyword"}
                and q["candidate_ids"] == other["candidate_ids"]
            ):
                modules["issues"].append(
                    {
                        "reason": "different keywords returned identical candidate IDs under same filters",
                        "query_ids": [other["id"], q["id"]],
                    }
                )
    progress, issues = pagination(journal["queries"])
    modules["issues"].extend(issues)
    events = modules["events"]
    ranked = sorted(
        (e for e in events if e["amount_wan"] is not None),
        key=lambda e: (-Decimal(e["amount_wan"]), e["company_name"]),
    )[:5]
    summary = {
        "scope": journal["scope"],
        "pagination": progress,
        "pagination_complete": bool(progress) and all(p["complete"] for p in progress),
        "event_count": len(events),
        "top5_candidates": ranked,
        "missing_fields": {
            k: sum(not e.get(k) for e in events)
            for k in ("amount_wan", "investors", "industry_node", "city")
        },
        "issue_count": len(modules["issues"]),
        "module_counts": {k: len(v) for k, v in modules.items()},
    }
    write(directory / "data.json", {"modules": modules, "summary": summary})
    return summary


def import_results(directory, manifest, base):
    scope = manifest["scope"]
    validate_scope(scope)
    path = directory / "queries.json"
    journal = read(path) if path.exists() else {"scope": scope, "queries": []}
    if journal["scope"] != scope:
        raise ValueError("different scope requires a different directory")
    existing = {q["id"]: q for q in journal["queries"]}
    if not isinstance(manifest["queries"], list):
        raise ValueError("queries must be a list")
    for item in manifest["queries"]:
        tool, args = item["tool"], item["arguments"]
        if not isinstance(args, dict):
            raise ValueError("arguments must be actual tool argument object")
        query_id = sha([scope, tool, args])
        if query_id in existing and existing[query_id]["status"] == "complete":
            continue
        previous = existing.get(query_id, {})
        attempt = previous.get("attempt", 0) + 1
        q = dict(
            id=query_id,
            tool=tool,
            arguments=args,
            scope_sha=sha(scope),
            kind="unknown",
            status="failed",
            attempt=attempt,
            attempts=previous.get("attempts", []),
        )
        try:
            q["kind"] = kind(tool)
        except ValueError:
            pass  # Archive unsupported tool responses before reporting schema failure.
        try:
            if item.get("failure"):
                raise ValueError("tool failure: " + str(item["failure"]))
            if ("source" in item) == ("result" in item):
                raise ValueError("exactly one source or result required")
            snapshot = f"evidence/{query_id}.{attempt}.raw.json"
            q["snapshot"] = snapshot
            if "source" in item:
                source = Path(item["source"])
                source = source if source.is_absolute() else base / source
                original = source.read_bytes()
                target = directory / snapshot
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(original)
                raw = loads(original.decode("utf-8-sig"))
                q["source"] = str(source)
            else:
                raw = item["result"]
                write(directory / snapshot, raw)
            q["source_sha"] = hashlib.sha256(
                (directory / snapshot).read_bytes()
            ).hexdigest()
            q["kind"] = kind(tool)
            data = unwrap(raw)
            if q["kind"] == "financing":
                validate_arguments(scope, args)
                page = args.get("page", 1)
                if type(page) is not int or page < 1:
                    raise ValueError("page must be a positive integer")
                original_rows = rows(data)
                q.update(row_count=len(original_rows), rows_sha=sha(original_rows))
                data = financing_events(original_rows, snapshot)
            elif q["kind"] == "peers" and tool.endswith("find_companies"):
                candidates = rows(data)
                q["candidate_ids"] = sorted(
                    str(
                        r.get("统一社会信用代码")
                        or r.get("企业名称")
                        or r.get("公司名称")
                        or ""
                    )
                    for r in candidates
                )
                q["issue"] = (
                    "peer candidates pending business verification; inspect effective filters and original rows"
                )
            q["extracted"] = f"evidence/{query_id}.{attempt}.data.json"
            write(directory / q["extracted"], data)
            q["status"] = "complete"
            q["empty"] = data in ([], {}) or (
                isinstance(data, dict) and (data.get("总数") == 0 or data.get("列表") == [])
            )
        except (ValueError, TypeError, KeyError, OSError) as exc:
            q["issue"] = str(exc)
        q["attempts"].append(
            {
                k: q[k]
                for k in ("attempt", "status", "snapshot", "source_sha", "issue")
                if k in q
            }
        )
        existing[query_id] = q
    journal["queries"] = list(existing.values())
    summary = rebuild(directory, journal)
    # The journal commits the batch. A restart before this write replays the
    # archived receipts and regenerates every derived module.
    write(path, journal)
    return {
        "directory": str(directory),
        "queries": len(existing),
        "issues": summary["issue_count"],
        "pagination_complete": summary["pagination_complete"],
    }


def compact(value):
    """Deterministic, bounded previews; raw evidence always remains unchanged."""
    if isinstance(value, str):
        return value if len(value) <= 180 else value[:180] + f"… [{len(value)} chars]"
    if isinstance(value, list):
        scalar = all(not isinstance(item, (dict, list)) for item in value)
        return {
            "count": len(value),
            "items": [compact(item) for item in value[:8]] if scalar else [],
            "read": "use --evidence and --pointer for full evidence",
        }
    if isinstance(value, dict):
        return {
            k: (
                {"type": "object", "fields": list(v)[:24], "field_count": len(v)}
                if isinstance(v, dict)
                else compact(v)
            )
            for k, v in list(sorted(value.items()))[:24]
        }
    return value


def preview(row):
    if not isinstance(row, dict):
        return compact(row)
    result = compact(row)
    if isinstance(row.get("data"), dict):
        fields = (
            "企业名称",
            "公司名称",
            "统一社会信用代码",
            "成立日期",
            "注册资本",
            "经营状态",
            "企业简介",
            "总数",
            "生效筛选",
            "实际控制人",
            "股东",
            "高管",
            "列表",
        )
        result["data"] = {
            k: compact(row["data"][k]) for k in fields if k in row["data"]
        }
        result["available_fields"] = list(row["data"])[:40]
    return result


def statistics_view(args):
    directory = args.statistics_dir
    source = read(directory / "raw/input.json")
    journal = read(args.directory / "queries.json")
    if source.get("scope") != journal["scope"]:
        raise ValueError("statistics scope does not match imported query scope")
    if args.module == "node_review":
        from weekly_brief import node_review

        rankings = read(directory / "rankings.json")
        brief = directory / "brief.json"
        projects = read(brief)["projects"] if brief.is_file() else rankings["featured_projects"]
        items = node_review(read(directory / "events.json"), source["events"], projects)
        if args.company:
            items = [item for item in items if item["company_name"] == args.company]
        return {"total": len(items), "items": items[args.offset:args.offset + args.limit]}
    if args.module == "summary":
        summary = read(directory / "summary.json")
        result = {
            key: value
            for key, value in summary.items()
            if not isinstance(value, (dict, list))
        }
        for key in (
            "round_counts",
            "angel_counts",
            "exclusion_counts",
            "field_coverage",
        ):
            result[key] = summary.get(key, {})
        for key in ("industry_chains", "regional_distribution", "data_notes"):
            values = summary.get(key, [])
            result[key] = [
                preview(v) for v in values[args.offset : args.offset + args.limit]
            ]
            result[key + "_total"] = len(values)
        investors = sorted(
            summary.get("investor_counts", {}).items(),
            key=lambda item: (-item[1], item[0]),
        )
        result["investor_frequency"] = [
            {"name": name, "event_count": count}
            for name, count in investors[args.offset : args.offset + args.limit]
        ]
        result["investor_count"] = len(investors)
        rankings = read(directory / "rankings.json")
        result["top_projects"] = [preview(row) for row in rankings["top_projects"][:3]]
        featured = rankings.get("featured_projects")
        if featured is None:
            featured_by_company = {}
            for row in rankings["top_projects"]:
                featured_by_company.setdefault(row["company_name"], row)
            featured = list(featured_by_company.values())
        result["featured_projects"] = [preview(row) for row in featured[:5]]
        result["sector_signals"] = [
            preview(row) for row in summary.get("sector_signals", [])[:3]
        ]
        result["insight_metrics"] = summary.get("insight_metrics", {})
        result["amount_alerts"] = summary.get("amount_alerts", [])[:10]
        result["industry_nodes"] = [
            preview(row) for row in rankings["industry_nodes"][:10]
        ]
        result["statistics_directory"] = str(directory)
        return result
    if args.module == "rankings":
        return {
            key: [
                preview(value)
                for value in values[args.offset : args.offset + args.limit]
            ]
            for key, values in read(directory / "rankings.json").items()
        }
    if args.module != "events":
        raise ValueError("statistics view supports summary, events or rankings")
    values = read(directory / "events.json")
    if args.company:
        values = [
            value for value in values if value.get("company_name") == args.company
        ]
    return {
        "module": "events",
        "total": len(values),
        "offset": args.offset,
        "limit": args.limit,
        "items": [
            preview(value) for value in values[args.offset : args.offset + args.limit]
        ],
    }


def evidence_excerpt(directory, q):
    item = {"tool": q["tool"], "arguments": q["arguments"], "status": q["status"]}
    if q.get("extracted"):
        data = read(directory / q["extracted"])
        item["evidence"] = q["extracted"]
        if q.get("empty"):
            item["empty"] = True
        if isinstance(data, dict) and isinstance(data.get("列表"), list):
            item["count"] = len(data["列表"])
            data = data["列表"][:3]
        excerpt = dumps(data)
        item["excerpt"] = excerpt[:700] + ("…" if len(excerpt) > 700 else "")
    if q.get("issue"):
        item["issue"] = q["issue"]
    return item


def view(args):
    if args.module == "project_evidence":
        if not args.company:
            raise ValueError("项目证据摘要需要 --company 工商全称")
        journal = read(args.directory / "queries.json")
        links = args.directory / "related-evidence.json"
        related = set(read(links).get(args.company, [])) if links.exists() else set()
        items = []
        for q in journal["queries"]:
            if q["arguments"].get("company_name") != args.company and q["id"] not in related:
                continue
            items.append(evidence_excerpt(args.directory, q))
        return {"company_name": args.company, "total": len(items), "items": items[args.offset:args.offset + args.limit]}
    if args.statistics_dir:
        if args.evidence:
            raise ValueError("choose statistics view or evidence view")
        return statistics_view(args)
    if args.evidence:
        path = (args.directory / args.evidence).resolve()
        root = (args.directory / "evidence").resolve()
        if not path.is_relative_to(root):
            raise ValueError("evidence path must stay inside evidence/")
        value = read(path)
        if args.pointer:
            if not args.pointer.startswith("/"):
                raise ValueError("pointer must be a JSON Pointer starting with /")
            for part in args.pointer[1:].split("/"):
                part = part.replace("~1", "/").replace("~0", "~")
                value = value[int(part)] if isinstance(value, list) else value[part]
        if isinstance(value, str):
            return {
                "unit": "characters",
                "total": len(value),
                "offset": args.offset,
                "limit": args.limit,
                "items": [value[args.offset : args.offset + args.limit]],
            }
        if isinstance(value, dict):
            values = [{"field": k, "value": v} for k, v in value.items()]
        else:
            values = value if isinstance(value, list) else [value]
    else:
        stored = read(args.directory / "data.json")
        if args.module == "summary":
            summary = stored["summary"]
            summary["top5_candidates"] = [
                preview(r) for r in summary["top5_candidates"]
            ]
            # Pages have their own bounded CLI through queries; summary gives totals/next page.
            summary["pagination"] = [
                {k: v for k, v in p.items() if k != "pages"}
                | {"imported_pages": len(p["pages"]), "recent_pages": p["pages"][-5:]}
                for p in summary["pagination"][:10]
            ]
            return summary
        values = stored["modules"][args.module]
        if args.company:
            values = [
                v
                for v in values
                if v.get("company_name") == args.company
                or v.get("arguments", {}).get("company_name") == args.company
            ]
    return {
        "module": args.module,
        "total": len(values),
        "offset": args.offset,
        "limit": args.limit,
        "items": [preview(v) for v in values[args.offset : args.offset + args.limit]],
    }


def prepare(directory, output):
    stored = read(directory / "data.json")
    if not stored["summary"]["pagination_complete"]:
        raise ValueError(
            "financing pagination incomplete; import contiguous pages through terminal empty page"
        )
    journal = read(directory / "queries.json")
    if any(
        q["status"] != "complete" and q["kind"] == "financing"
        for q in journal["queries"]
    ):
        raise ValueError("financing query failed")
    scope = journal["scope"]
    events = []
    for row in stored["modules"]["events"]:
        mapped = {k: v for k, v in row.items() if k != "evidence"}
        mapped["amount_wan"] = (
            Decimal(row["amount_wan"]) if row["amount_wan"] is not None else None
        )
        events.append(mapped)
    payload = {
        "pagination_complete": True,
        "amount_unit": "万元",
        "events": events,
        "start_date": scope["start_date"],
        "end_date": scope["end_date"],
        "rounds": scope["rounds"],
        "scope": scope,
    }
    spec = importlib.util.spec_from_file_location(
        "weekly_prepare_data", Path(__file__).with_name("prepare_data.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with tempfile.TemporaryDirectory(prefix="weekly-prepare-") as temporary:
        source = Path(temporary) / "input.json"
        write(source, payload)
        return module.main([str(source), "--output-dir", str(output)])


def create_brief(statistics, limit):
    from weekly_brief import editorial_skeleton, metric_facts, node_review, project_candidates

    summary = read(statistics / "summary.json")
    events = read(statistics / "events.json")
    raw = read(statistics / "raw/input.json")
    if read(statistics / "progress.json")["status"] != "complete" or len(events) != summary["event_count"]:
        raise ValueError("融资统计尚未完成")
    projects = project_candidates(events, read(statistics / "rankings.json"), raw["events"],
                                  Decimal(summary.get("angel_threshold_wan", 10000)), limit)
    brief = {
        "projects": projects, "project_limit": limit, "scope": raw.get("scope"),
        "node_review": node_review(events, raw["events"], projects),
        "metrics": metric_facts(events, summary),
    }
    template = statistics / "editorial.template.json"
    write(template, editorial_skeleton(projects))
    requests = []
    for project in projects:
        for tool, options in (
            ("enterprise_get_enterprise_basic", {}),
            ("enterprise_get_company_graphy", {"depth": 3}),
            ("enterprise_get_enterprise_controller_beneficial", {}),
            ("enterprise_get_enterprise_shareholders", {}),
            ("enterprise_get_enterprise_management", {}),
            ("enterprise_get_enterprise_financing_detail", {"types": ["创投融资"], "page": 1}),
            ("pevc_get_query_competitive_Finance", {"page_size": 4}),
        ):
            requests.append({"tool": tool, "arguments": {"company_name": project["company_name"], **options}})
    write(statistics / "requests.json", requests)
    write(statistics / "brief.json", brief)
    return {"brief": str(statistics / "brief.json"), "editorial_template": str(template),
            "evidence_requests": str(statistics / "requests.json"),
            "projects": len(projects), "node_reviews": len(brief["node_review"])}


def evidence_plan(directory, requests, batch_path):
    """Use the import journal as the cache for planned Gateway MCP calls."""
    journal = read(directory / "queries.json")
    if not isinstance(requests, list):
        raise ValueError("evidence 请求须为含 tool 和 arguments 的数组")
    existing = {q["id"]: q for q in journal["queries"]}
    planned, records, seen = [], [], set()
    for item in requests:
        tool, args = item["tool"], item["arguments"]
        if kind(tool) == "financing" or not isinstance(args, dict):
            raise ValueError("evidence 仅用于企业核验，请传真实工具参数")
        key = sha([journal["scope"], tool, args])
        if key in seen:
            continue
        seen.add(key)
        cached = existing.get(key, {})
        next_attempt = cached.get("attempt", 0) + 1
        if cached.get("status") == "complete":
            records.append({"tool": tool, "arguments": args, "evidence": cached["extracted"],
                            "status": "empty" if cached.get("empty") else "cached"})
        elif cached.get("attempt", 0) >= 3:
            records.append({"tool": tool, "arguments": args, "status": "failed", "issue": cached["issue"]})
        elif any(k in item for k in ("source", "result", "failure")) and item.get("attempt", 1) == next_attempt:
            planned.append(item)
        else:
            if item.get("attempt", 1) > next_attempt:
                raise ValueError("evidence 批次的 attempt 超前，请复用本次查询清单")
            record = {"tool": tool, "arguments": args, "attempt": next_attempt,
                      "status": "retry" if cached else "missing"}
            if cached:
                record["issue"] = cached["issue"]
            records.append(record)
    if planned:
        import_results(directory, {"scope": journal["scope"], "queries": planned}, batch_path.parent)
        return evidence_plan(directory, [{"tool": i["tool"], "arguments": i["arguments"]} for i in requests], batch_path)
    return records


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    imp = commands.add_parser("import", help="archive MCP evidence and validate pages")
    imp.add_argument("directory", type=Path)
    imp.add_argument("manifest", type=Path)
    vi = commands.add_parser(
        "view", help="bounded previews or local JSON Pointer evidence"
    )
    vi.add_argument("directory", type=Path)
    vi.add_argument("--module", choices=(*MODULES, "node_review", "project_evidence"), default="summary")
    vi.add_argument("--company")
    vi.add_argument("--offset", type=int, default=0)
    vi.add_argument("--limit", type=int, default=10)
    vi.add_argument("--evidence")
    vi.add_argument("--pointer", default="")
    vi.add_argument("--statistics-dir", type=Path)
    prep = commands.add_parser(
        "prepare", help="call existing statistics script after complete financing pages"
    )
    prep.add_argument("directory", type=Path)
    prep.add_argument("--output-dir", required=True, type=Path)
    brief = commands.add_parser("brief", help="generate a shortlist, bounded node review and editorial template")
    brief.add_argument("directory", type=Path, help="completed statistics directory")
    brief.add_argument("--project-limit", type=int, default=5)
    evidence = commands.add_parser("evidence", help="check or record a batch against the report's MCP evidence cache")
    evidence.add_argument("directory", type=Path, help="imported data directory")
    evidence.add_argument("batch", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command in ("brief", "evidence", "import"):
            from fetch_financing import exclusive_directory

            with exclusive_directory(args.directory):
                if args.command == "brief":
                    result = create_brief(args.directory, args.project_limit)
                elif args.command == "evidence":
                    result = evidence_plan(args.directory, read(args.batch), args.batch)
                else:
                    result = import_results(args.directory, read(args.manifest), args.manifest.resolve().parent)
            print(dumps(result))
            return int(args.command == "import" and bool(result["issues"]))
        if args.command == "prepare":
            return prepare(args.directory, args.output_dir)
        if args.offset < 0 or not 1 <= args.limit <= 100:
            raise ValueError("offset must be >=0; limit must be 1..100")
        print(dumps(view(args)))
        return 0
    except (ValueError, TypeError, KeyError, OSError, IndexError) as exc:
        print("error: " + str(exc)[:500], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
