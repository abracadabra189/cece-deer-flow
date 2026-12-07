"""Collect a complete weekly report dataset in one durable task workspace."""

from decimal import Decimal
from http.client import HTTPException
import os
from pathlib import Path
from time import monotonic, sleep
from typing import Any

import report_data as rd
from collect_evidence import synchronize
from fetch_financing import PevcSession, collect
from weekly_queue import ALLOWED, receipt_name, request


class WeeklyUpstreams:
    """Use only the operator's configured, unauthenticated read-only MCP tools."""

    def __init__(self):
        config = os.environ.get("WEEKLY_MCP_CONFIG")
        if not config:
            raise ValueError("WEEKLY_MCP_CONFIG is required for weekly collection")
        deployment = rd.read(Path(config))
        if deployment.get("mcpInterceptors"):
            raise ValueError("upstream MCP interceptors require Gateway-native dispatch")
        self.servers = deployment["mcpServers"]
        self.sessions = {}
        self.last_enterprise = 0

    def call(self, item):
        server, tool = ALLOWED[item["tool"]]
        try:
            if server not in self.sessions:
                settings = self.servers.get(server, {})
                if (
                    not settings.get("enabled", True)
                    or settings.get("type") != "http"
                    or any(settings.get(k) for k in (
                        "headers", "oauth", "agent_auth", "user_oauth", "user_auth", "headers_from_context"
                    ))
                ):
                    raise ValueError(f"{server} requires an enabled unauthenticated HTTP MCP deployment")
                self.sessions[server] = PevcSession(settings["url"], timeout=20)
            if server == "enterprise":
                sleep(max(0, self.last_enterprise + 1 - monotonic()))
                self.last_enterprise = monotonic()
            return self.sessions[server].call(tool, item["arguments"])
        except (ValueError, KeyError, OSError, HTTPException):
            session = self.sessions.pop(server, None)
            if session:
                session.close()
            raise

    def close(self):
        for session in self.sessions.values():
            session.close()


def region_nodes(nodes, parent=""):
    for node in nodes:
        name = node.get("名称") or node.get("区域名称")
        code = node.get("代码") or node.get("区域代码")
        if not isinstance(name, str) or not name:
            raise ValueError("地区解析结果缺少名称")
        path = parent + name
        children = node.get("子节点") or node.get("子级") or node.get("children") or []
        yield name, code, path, not children
        yield from region_nodes(children, path)


TECH_SCOPE_LABELS = {"科技", "科技赛道", "科技领域", "全部科技赛道", "全科技赛道"}
INDUSTRY_SYSTEMS = {"SELECTED", "CSF", "NSEI", "GB", "DE"}


def industry_candidates(envelope, keyword, industry_type):
    if not isinstance(envelope, dict) or envelope.get("状态码") not in ("查询成功", "查询无数据"):
        raise ValueError("产业解析服务未返回成功或无数据状态")
    if envelope["状态码"] == "查询无数据":
        return []
    candidates = {}
    for row in envelope["匹配列表"]:
        kind = row.get("industryType", row.get("产业体系", industry_type))
        if kind != industry_type:
            continue
        name = row.get("产业名称") or row.get("name")
        code = row.get("产业编码") or row.get("code")
        if not isinstance(name, str) or not name or not isinstance(code, str) or not code:
            raise ValueError("产业解析结果缺少名称或编码")
        path = row.get("所属路径") or name
        candidates.setdefault(code, {"name": name, "code": code, "industry_type": kind,
                                     "path": path, "level": row.get("级别")})
    items = list(candidates.values())
    return [item for item in items if keyword in (item["name"], item["path"])] or items


def resolve_scope(industry: str, industry_type: str = "SELECTED") -> dict[str, Any]:
    """Preview industry options before submitting weekly collection. Use the returned code and system to submit a chosen industry."""
    keyword = industry.strip()
    industry_type = industry_type.strip().upper()
    if not keyword or industry_type not in INDUSTRY_SYSTEMS:
        raise ValueError("请填写产业名称，并使用支持的产业体系")
    if keyword in TECH_SCOPE_LABELS:
        return {"status": "all_industries", "scope": "按原版周报全产业取数，再依据原始产业节点分类"}
    client = WeeklyUpstreams()
    try:
        raw = client.call(request("entity_resolve_search_industry_by_name", keyword=keyword, industry_type=industry_type))
        candidates = industry_candidates(rd.unwrap_envelope(raw), keyword, industry_type)
    finally:
        client.close()
    return {"status": "resolved" if len(candidates) == 1 else "needs_confirmation",
            "keyword": keyword, "candidates": candidates[:10]}


def resolve(work, kind, keyword, industry_type, save):
    args = {"keyword": keyword}
    if kind == "industry":
        args["industry_type"] = industry_type
    query = request(f"entity_resolve_search_{kind}_by_name", **args)
    for attempt in range(1, 4):
        item = {**query, "attempt": attempt}
        path = work / receipt_name(item)
        if not path.exists():
            save(item, path)
        record = rd.read(path)
        try:
            if "failure" in record:
                raise ValueError(record["failure"])
            envelope = rd.unwrap_envelope(record["result"])
            if not isinstance(envelope, dict) or envelope.get("状态码") not in ("查询成功", "查询无数据"):
                raise ValueError("解析服务未返回成功或无数据状态")
            if envelope["状态码"] == "查询无数据":
                candidates = []
            elif kind == "industry":
                candidates = [(row["name"], row["code"], row["path"], True)
                              for row in industry_candidates(envelope, keyword, industry_type)]
            else:
                candidates = list(region_nodes(envelope["数据"]["树"]))
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            if attempt == 3:
                raise ValueError(f"{kind} 范围解析失败（{keyword}）：{exc}") from exc
            continue
        break
    exact = [row for row in candidates if keyword in (row[0], row[2])]
    partial = [row for row in candidates if keyword in row[0]]
    choices = exact or partial or [row for row in candidates if row[3]]
    # Two equal labels in distinct administrative areas or industry branches
    # remain ambiguous even when the keyword exactly matches the label.
    choices = list(dict.fromkeys(choices))
    if len(choices) != 1:
        options = "、".join(f"{r[2]}（{r[1]}）" for r in choices[:10]) or "无匹配"
        raise ValueError(f"{kind} 范围「{keyword}」需要确认：{options}。请明确地区全称或产业编码后重新提交。")
    return choices[0][:2]


def evidence_summary(work, projects, mode, status):
    data = work / "data"
    journal = rd.read(data / "queries.json")
    links = rd.read(data / "related-evidence.json")
    entries = {q["id"]: rd.evidence_excerpt(data, q) for q in journal["queries"] if q["kind"] != "financing"}
    return {
        "mode": mode,
        "evidence_directory": "data",
        "counts": status["counts"],
        "failed": status["failed"],
        "coverage": status["coverage"],
        "projects": [
            {**project, "evidence": [
                item for key, item in entries.items()
                if item["arguments"].get("company_name") == project["company_name"]
                or key in links.get(project["company_name"], [])
            ]}
            for project in projects
        ],
        "funds": [entries[q["id"]] for q in journal["queries"] if q["kind"] == "fund"],
    }


def run_collection(work: Path, params: dict, check_cancel) -> dict:
    """Caller holds the task lock. Every completed upstream read survives restart."""
    check_cancel()
    work.mkdir(parents=True, exist_ok=True)
    mode = params.get("mode", "standard")
    if mode not in ("standard", "full", "quick"):
        raise ValueError("mode must be standard, full or quick")
    scope = {k: params[k] for k in ("start_date", "end_date", "rounds")}
    rd.validate_scope(scope)
    client = WeeklyUpstreams()

    def save(item, path):
        check_cancel()
        try:
            record = {**item, "result": client.call(item)}
        except (KeyError, ValueError, OSError, HTTPException) as exc:
            record = {**item, "failure": str(exc)}
        rd.write(path, record)

    def finance(args):
        check_cancel()
        return client.call(request("pevc_search_financing_companies", **args))

    try:
        if params.get("region") and params["region"] != "全国":
            scope["region"], _ = resolve(work, "region", params["region"], None, save)
        if params.get("industry_code"):
            scope["industry_code"] = params["industry_code"]
            scope["industry_type"] = params.get("industry_type") or "SELECTED"
        elif params.get("industry") and params["industry"] not in TECH_SCOPE_LABELS:
            scope["industry_type"] = params.get("industry_type") or "SELECTED"
            scope["industry"], scope["industry_code"] = resolve(
                work, "industry", params["industry"], scope["industry_type"], save
            )
        if params.get("angel_threshold_wan") is not None:
            scope["angel_threshold_wan"] = Decimal(str(params["angel_threshold_wan"]))
        financing = collect(work, scope, finance)
        check_cancel()
        stats = work / "statistics"
        if not (stats / "brief.json").exists():
            rd.create_brief(stats, params.get("project_limit", 5))
        projects = rd.read(stats / "brief.json")["projects"]
        collected = synchronize(
            work, params.get("funds", []), collect_receipt=save, include_projects=mode != "quick"
        )
        check_cancel()
        status = rd.read(work / "collection-status.json")
        rd.write(stats / "evidence-summary.json", evidence_summary(work, projects, mode, status))
        return {
            "status": "complete",
            "mode": mode,
            "event_count": financing["event_count"],
            "company_count": financing["company_count"],
            "project_count": len(projects),
            "gaps": collected["gaps"],
            "coverage_notes": collected["coverage_notes"],
            "materials": {
                "statistics_directory": "statistics",
                "summary": "statistics/summary.json",
                "brief": "statistics/brief.json",
                "editorial_template": "statistics/editorial.template.json",
                "evidence_summary": "statistics/evidence-summary.json",
                "collection_status": "collection-status.json",
            },
        }
    finally:
        client.close()
