"""Prepare scoped Gateway batches and import their archived responses inside the sandbox."""

import argparse
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
import sys

from fetch_financing import exclusive_directory
import report_data as rd
from weekly_queue import (
    ALLOWED,
    controller_queries,
    next_queries,
    receipt_name,
    request,
)


def archived_states(work, data, queue, collect_receipt):
    """Process each dependency level together, including retries in the journal."""
    seen = set()
    plan = work / "gateway-plan.json"
    while queue:
        batch = []
        for query in queue:
            tool, args = query["tool"], query["arguments"]
            if tool not in ALLOWED:
                raise ValueError("unsupported weekly tool " + tool)
            key = rd.sha([tool, args])
            if key not in seen:
                seen.add(key)
                batch.append(query)
        queue.clear()
        states = rd.evidence_plan(data, batch, plan)
        while True:
            ready = []
            for state in states:
                if state["status"] not in ("missing", "retry"):
                    continue
                item = {k: state[k] for k in ("tool", "arguments", "attempt")}
                response = work / receipt_name(item)
                if not response.exists() and collect_receipt:
                    collect_receipt(item, response)
                if response.exists():
                    record = rd.read(response)
                    if any(record.get(k) != v for k, v in item.items()):
                        raise ValueError("gateway receipt does not match request")
                    ready.append(record)
            if not ready:
                break
            rd.evidence_plan(data, ready, plan)
            states = rd.evidence_plan(data, batch, plan)
        yield from zip(batch, states, strict=True)


def synchronize(work, funds=(), extra=(), *, collect_receipt=None, include_projects=True):
    data = work / "data"
    stats = work / "statistics"
    queue = list(rd.read(stats / "requests.json")) if include_projects else []
    scope = rd.read(data / "queries.json")["scope"]
    end = date.fromisoformat(scope["end_date"])
    queue.extend(
        request(
            "pevc_get_fund_detail_investment_list",
            fund_name=name,
            start_date=(end - timedelta(days=89)).isoformat(),
            end_date=end.isoformat(),
        )
        for name in funds
    )
    for item in extra:
        if (
            not isinstance(item, dict)
            or set(item) != {"tool", "arguments"}
            or not isinstance(item["arguments"], dict)
        ):
            raise ValueError("附加查询仅接受 tool 和 arguments")
        queue.append(item)
    controller_depth = {
        q["arguments"]["company_name"]: 0
        for q in queue
        if q["tool"] == "enterprise_get_company_graphy"
    }
    owner_links = {}
    pending, sources = [], {}
    related = {}
    counts = Counter()
    gaps = []
    coverage = []
    for query, state in archived_states(work, data, queue, collect_receipt):
        tool, args = query["tool"], query["arguments"]
        if state["status"] in ("missing", "retry"):
            pending.append({**query, "attempt": state["attempt"]})
        counts[state["status"]] += 1
        if state["status"] == "failed":
            gaps.append({"tool": tool, "arguments": args, "issue": state["issue"]})
        if state["status"] != "cached":
            continue
        value = rd.read(data / state["evidence"])
        followups = next_queries(query, value)
        if tool == "enterprise_get_enterprise_financing_detail" and isinstance(
            value, dict
        ):
            paging = value.get("分页") or {}
            if (
                not isinstance(paging, dict)
                or paging.get("页码") != args.get("page", 1)
                or not isinstance(paging.get("总页数"), int)
            ):
                coverage.append(
                    {"company": args["company_name"], "issue": "历史分页覆盖待核"}
                )
        if tool in (
            "enterprise_get_company_graphy",
            "enterprise_get_enterprise_controller_beneficial",
        ):
            pair = sources.setdefault(args["company_name"], {})
            pair[tool] = value
            if len(pair) == 2 and controller_depth.get(args["company_name"], 0) < 3:
                followups.extend(
                    controller_queries(
                        pair["enterprise_get_company_graphy"],
                        pair["enterprise_get_enterprise_controller_beneficial"],
                    )
                )
        if followups:
            queue.extend(followups)
            for child in followups:
                if child["tool"] == "enterprise_get_company_graphy":
                    company = child["arguments"]["company_name"]
                    controller_depth.setdefault(
                        company, controller_depth.get(args["company_name"], 0) + 1
                    )
                    owner_links.setdefault(args["company_name"], set()).add(company)
            related.setdefault(args["company_name"], set()).update(
                rd.sha([scope, q["tool"], q["arguments"]]) for q in followups
            )
    for company, pair in sources.items():
        graph = pair.get("enterprise_get_company_graphy") or {}
        details = pair.get("enterprise_get_enterprise_controller_beneficial") or {}
        if not controller_queries(graph, details):
            coverage.append(
                {
                    "company": company,
                    "issue": "无可交叉确认的控制主体或人物编号，控制链待核",
                }
            )
    for _ in range(3):
        for owner, children in owner_links.items():
            for child in children:
                related[owner].update(related.get(child, set()))
    rd.write(
        data / "related-evidence.json",
        {company: sorted(ids) for company, ids in related.items()},
    )
    rd.write(work / "gateway-plan.json", pending)
    rd.write(
        work / "collection-status.json",
        {"counts": counts, "failed": gaps, "coverage": coverage},
    )
    return {
        "status": "needs_gateway" if pending else "complete",
        "counts": dict(counts),
        "directory": work.name,
        "gaps": len(gaps),
        "coverage_notes": len(coverage),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--fund", action="append", default=[])
    parser.add_argument(
        "--requests", type=Path, help="optional additional scoped read requests"
    )
    parser.add_argument("--lookup", choices=("region", "industry", "enterprise"))
    parser.add_argument("--keyword")
    parser.add_argument(
        "--industry-type",
        type=str.upper,
        choices=("SELECTED", "CSF", "NSEI", "GB", "DE"),
        default="SELECTED",
    )
    args = parser.parse_args()
    work = args.directory
    with exclusive_directory(work):
        if args.lookup:
            if not args.keyword:
                parser.error("lookup requires --keyword")
            name = "entity_resolve_search_" + args.lookup + "_by_name"
            params = {
                "query" if args.lookup == "enterprise" else "keyword": args.keyword
            }
            if args.lookup == "industry":
                params["industry_type"] = args.industry_type
            item = request(name, **params)
            for attempt in range(1, 4):
                item["attempt"] = attempt
                path = work / receipt_name(item)
                if not path.exists():
                    rd.write(work / "gateway-plan.json", [item])
                    print(rd.dumps({"status": "needs_gateway", "directory": work.name}))
                    return
                record = rd.read(path)
                try:
                    value = rd.unwrap_envelope(record["result"])
                    if not isinstance(value, dict) or value.get("状态码") not in (
                        "查询成功",
                        "查询无数据",
                    ):
                        raise ValueError("解析服务未返回成功或无数据状态")
                except (KeyError, ValueError) as exc:
                    if attempt == 3:
                        raise ValueError(record.get("failure") or str(exc)) from exc
                    continue
                print(
                    rd.dumps(
                        {
                            "status": "resolved_candidates",
                            "evidence": str(path),
                            "preview": rd.dumps(value)[:1800],
                        }
                    )
                )
                return
        else:
            print(
                rd.dumps(
                    synchronize(
                        work, args.fund, rd.read(args.requests) if args.requests else []
                    )
                )
            )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as exc:
        sys.exit(str(exc))
