"""Collect weekly financing events and company evidence in one durable task workspace."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import hashlib
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
import tempfile
from time import monotonic, sleep
from typing import Any
from urllib.parse import urlsplit

import weekly_brief as wb

PAGE_SIZE = 50
MAX_RESPONSE_BYTES = 4 * 1024 * 1024

SERVICES = {
    "enterprise": (
        "get_enterprise_basic",
        "get_company_graphy",
        "get_enterprise_controller_beneficial",
        "get_enterprise_shareholders",
        "get_enterprise_management",
        "get_enterprise_financing_detail",
        "get_enterprise_tags",
    ),
    "pevc": (
        "search_financing_companies",
        "get_query_competitive_Finance",
        "get_fund_detail_investment_list",
    ),
    "park": (
        "get_person_enterprise_relations",
        "get_person_partner",
    ),
    "entity_resolve": (
        "search_region_by_name",
        "search_industry_by_name",
        "search_enterprise_by_name",
    ),
}
ALLOWED = {
    f"{server}_{name}": (server, name)
    for server, names in SERVICES.items()
    for name in names
}

TECH_SCOPE_LABELS = {
    "科技",
    "科技赛道",
    "科技领域",
    "硬科技",
    "纯科技",
    "纯科技赛道",
    "科技类",
    "科技项目",
    "全部科技赛道",
    "全科技赛道",
}
INDUSTRY_SYSTEMS = {"SELECTED", "CSF", "NSEI", "GB", "DE"}


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        dir=path.parent, delete=False, mode="w", encoding="utf-8"
    ) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(_dumps(value))
            stream.flush()
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
    tmp.replace(path)


def _sha(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def request(tool: str, **arguments: Any) -> dict[str, Any]:
    return {"tool": tool, "arguments": arguments}


def unwrap_envelope(result: Any) -> dict[str, Any]:
    """Extract the inner Chinese MCP JSON envelope from an MCP tool result."""
    if not isinstance(result, dict):
        raise ValueError("MCP 返回非对象")
    if result.get("isError"):
        raise ValueError("MCP 工具返回错误状态")
    if "状态码" in result:
        return result
    structured = result.get("structuredContent")
    if isinstance(structured, dict) and "状态码" in structured:
        return structured
    content = result.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and isinstance(block.get("text"), str):
                parsed = json.loads(block["text"])
                if isinstance(parsed, dict) and "状态码" in parsed:
                    return parsed
    raise ValueError("MCP 返回缺少有效状态码信封")


def unwrap_rows(result: Any) -> list[dict[str, Any]]:
    envelope = unwrap_envelope(result)
    status = envelope.get("状态码")
    if status == "查询无数据":
        return []
    if status != "查询成功":
        raise ValueError(f"融资查询状态异常：{status}")
    data = envelope.get("数据")
    if data == []:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("列表"), list):
        raise ValueError("融资返回缺少 数据.列表")
    rows = data["列表"]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError("融资列表条目格式异常")
    return rows


class McpSession:
    """Minimal Streamable HTTP JSON-RPC client for read-only CeCe MCP endpoints."""

    def __init__(self, url: str, *, timeout: int = 20):
        self.timeout = timeout
        self.url = urlsplit(url)
        if (
            self.url.scheme not in ("http", "https")
            or not self.url.hostname
            or self.url.username is not None
            or self.url.query
            or self.url.fragment
        ):
            raise ValueError("invalid operator-provided MCP endpoint")
        self.headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        self.request_id = 0
        self.initialized = False

    def _post(self, method: str, params: dict[str, Any] | None = None, *, notification: bool = False):
        message: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            self.request_id += 1
            message["id"] = self.request_id
        factory = HTTPSConnection if self.url.scheme == "https" else HTTPConnection
        conn = factory(self.url.hostname, self.url.port, timeout=self.timeout)
        try:
            conn.request(
                "POST",
                self.url.path or "/",
                _dumps(message).encode("utf-8"),
                headers=self.headers,
            )
            with conn.getresponse() as response:
                if 500 <= response.status <= 599 or response.status == 429:
                    raise OSError(f"MCP HTTP {response.status}")
                if response.status != (202 if notification else 200):
                    raise ValueError(f"MCP HTTP {response.status} during {method}")
                session_id = response.getheader("Mcp-Session-Id")
                if session_id:
                    self.headers["Mcp-Session-Id"] = session_id
                if notification:
                    return None
                payload = self._reply(response)
        finally:
            conn.close()
        if "error" in payload:
            raise ValueError(f"MCP rejected {method}")
        if not isinstance(payload.get("result"), dict):
            raise ValueError(f"missing MCP result for {method}")
        return payload["result"]

    def _reply(self, response) -> dict[str, Any]:
        content_type = response.headers.get_content_type()
        if content_type == "application/json":
            body = response.read(MAX_RESPONSE_BYTES + 1)
            if len(body) > MAX_RESPONSE_BYTES:
                raise ValueError("MCP response exceeds size limit")
            payload = json.loads(body.decode("utf-8"))
            if isinstance(payload, dict) and payload.get("id") == self.request_id:
                return payload
        elif content_type == "text/event-stream":
            remaining = MAX_RESPONSE_BYTES
            data_lines: list[bytes] = []
            deadline = monotonic() + self.timeout
            while remaining and monotonic() < deadline:
                line = response.readline(remaining + 1)
                if not line:
                    break
                remaining -= len(line)
                if remaining < 0:
                    raise ValueError("MCP response exceeds size limit")
                if line.startswith(b"data:"):
                    data_lines.append(line[5:].lstrip().rstrip(b"\r\n"))
                elif not line.strip() and data_lines:
                    payload = json.loads(b"\n".join(data_lines).decode("utf-8"))
                    if isinstance(payload, dict) and payload.get("id") == self.request_id:
                        return payload
                    data_lines.clear()
        raise ValueError("no matching MCP response")

    def call(self, tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not self.initialized:
            self._post(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "cecemate-weekly", "version": "2.0.0"},
                },
            )
            self._post("notifications/initialized", notification=True)
            self.initialized = True
        return self._post("tools/call", {"name": tool, "arguments": arguments})

    def close(self) -> None:
        self.initialized = False
        self.headers.pop("Mcp-Session-Id", None)


class WeeklyUpstreams:
    """Use only the operator's configured, unauthenticated read-only MCP tools."""

    def __init__(self):
        config = os.environ.get("WEEKLY_MCP_CONFIG")
        if not config:
            raise ValueError("WEEKLY_MCP_CONFIG is required for weekly collection")
        deployment = _read_json(Path(config))
        if deployment.get("mcpInterceptors"):
            raise ValueError("upstream MCP interceptors require Gateway-native dispatch")
        self.servers = deployment["mcpServers"]
        self.sessions: dict[str, McpSession] = {}
        self.last_enterprise = 0.0

    def call(self, item: dict[str, Any]) -> dict[str, Any]:
        server, tool = ALLOWED[item["tool"]]
        try:
            if server not in self.sessions:
                settings = self.servers.get(server, {})
                if (
                    not settings.get("enabled", True)
                    or settings.get("type") != "http"
                    or any(
                        settings.get(k)
                        for k in (
                            "headers",
                            "oauth",
                            "agent_auth",
                            "user_oauth",
                            "user_auth",
                            "headers_from_context",
                        )
                    )
                ):
                    raise ValueError(f"{server} requires an enabled unauthenticated HTTP MCP deployment")
                self.sessions[server] = McpSession(settings["url"], timeout=20)
            if server == "enterprise":
                sleep(max(0.0, self.last_enterprise + 1.0 - monotonic()))
                self.last_enterprise = monotonic()
            return self.sessions[server].call(tool, item["arguments"])
        except (ValueError, KeyError, OSError, HTTPException):
            session = self.sessions.pop(server, None)
            if session:
                session.close()
            raise

    def close(self) -> None:
        for session in self.sessions.values():
            session.close()


# ---------------- Four-tier industry & region disambiguation ----------------

def region_nodes(nodes, parent: str = ""):
    for node in nodes:
        name = node.get("名称") or node.get("区域名称")
        code = node.get("代码") or node.get("区域代码")
        if not isinstance(name, str) or not name:
            raise ValueError("地区解析结果缺少名称")
        path = parent + name
        children = node.get("子节点") or node.get("子级") or node.get("children") or []
        yield name, code, path, not children
        yield from region_nodes(children, path)


def _is_l1_root(item: dict[str, Any]) -> bool:
    code = str(item.get("code") or "")
    root = str(item.get("root_code") or "")
    level = str(item.get("level") or "")
    if item.get("industry_type") == "SELECTED":
        return code.startswith("XHICC") and (level == "1" or (bool(root) and code == root))
    return level == "1" and (not root or code == root)


def industry_candidates(envelope: dict[str, Any], keyword: str, industry_type: str) -> list[dict[str, Any]]:
    if not isinstance(envelope, dict) or envelope.get("状态码") not in ("查询成功", "查询无数据"):
        raise ValueError("产业解析服务未返回成功或无数据状态")
    if envelope["状态码"] == "查询无数据":
        return []
    candidates: dict[str, dict[str, Any]] = {}
    for row in envelope.get("匹配列表") or []:
        kind = row.get("industryType", row.get("产业体系", industry_type))
        if kind != industry_type:
            continue
        name = row.get("产业名称") or row.get("name")
        code = row.get("产业编码") or row.get("code")
        if not isinstance(name, str) or not name or not isinstance(code, str) or not code:
            raise ValueError("产业解析结果缺少名称或编码")
        path = row.get("所属路径") or name
        root_code = row.get("根类目") or row.get("rootCode") or ""
        candidates.setdefault(
            code,
            {
                "name": name,
                "code": code,
                "industry_type": kind,
                "path": path,
                "level": row.get("级别"),
                "root_code": root_code,
            },
        )
    items = list(candidates.values())
    if not items:
        return []
    exact = [item for item in items if keyword in (item["name"], item["path"])]
    pool = exact or items
    # Tier 1 / Tier 2: L1 roots strictly supersede same-named deeper child nodes.
    l1_roots = [item for item in pool if _is_l1_root(item)]
    if l1_roots:
        return l1_roots
    # Tier 3: child-only deduplicated by root_code (when present), shallowest first, top 5.
    by_root: dict[str, dict[str, Any]] = {}
    for item in sorted(
        pool,
        key=lambda x: (
            int(str(x.get("level") or "99")) if str(x.get("level") or "").isdigit() else 99,
            len(x["path"]),
            x["code"],
        ),
    ):
        root_key = item.get("root_code") or item["code"]
        by_root.setdefault(root_key, item)
    return list(by_root.values())[:5]


def region_candidates(envelope: dict[str, Any], keyword: str) -> list[dict[str, Any]]:
    if not isinstance(envelope, dict) or envelope.get("状态码") not in ("查询成功", "查询无数据"):
        raise ValueError("地区解析服务未返回成功或无数据状态")
    if envelope["状态码"] == "查询无数据":
        return []
    nodes = list(region_nodes(envelope["数据"]["树"]))
    exact = [row for row in nodes if keyword in (row[0], row[2])]
    partial = [row for row in nodes if keyword in row[0]]
    choices = list(dict.fromkeys(exact or partial or [row for row in nodes if row[3]]))
    return [{"name": name, "code": code, "path": path} for name, code, path, _ in choices[:5]]


def _format_industry_result(keyword: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    if not candidates:
        return {
            "status": "not_found",
            "keyword": keyword,
            "candidates": [],
            "hint": "未找到匹配产业节点；请换更标准或上位的产业名称重试（最多 2 次），仍无匹配时先用 ask_clarification 询问用户是否改为 14 类科技赛道或全产业取数。",
        }
    if len(candidates) == 1:
        item = candidates[0]
        return {
            "status": "resolved",
            "keyword": keyword,
            "name": item["name"],
            "code": item["code"],
            "industry_type": item["industry_type"],
            "path": item["path"],
            "candidates": candidates,
        }
    return {
        "status": "needs_confirmation",
        "keyword": keyword,
        "candidates": candidates,
        "options": [
            f"{item['name']}（{item['path']}）" if item["path"] != item["name"] else item["name"]
            for item in candidates
        ],
        "hint": "请用 ask_clarification 向用户展示中文 options 供选择，不要要求用户输入编码。",
    }


def _format_region_result(keyword: str, candidates: list[dict[str, Any]]) -> dict[str, Any]:
    if not candidates:
        return {
            "status": "not_found",
            "keyword": keyword,
            "candidates": [],
            "hint": "未找到匹配地区；请换标准行政区划名称重试，或用 ask_clarification 向用户确认。",
        }
    if len(candidates) == 1:
        item = candidates[0]
        return {
            "status": "resolved",
            "keyword": keyword,
            "name": item["name"],
            "code": item["code"],
            "path": item["path"],
            "candidates": candidates,
        }
    return {
        "status": "needs_confirmation",
        "keyword": keyword,
        "candidates": candidates,
        "options": [item["path"] for item in candidates],
        "hint": "请用 ask_clarification 向用户展示中文 options 供选择。",
    }


def _split_region_inputs(region: str | None, regions: list[str] | None) -> list[str]:
    raw_items: list[str] = []
    if regions:
        raw_items.extend(str(r) for r in regions)
    if region:
        raw_items.append(str(region))
    out: list[str] = []
    for item in raw_items:
        for part in re.split(r"[、,，/]+", item):
            cleaned = part.strip()
            if cleaned and cleaned not in out:
                out.append(cleaned)
    return out


def resolve_scope(
    industry: str | None = None,
    region: str | None = None,
    regions: list[str] | None = None,
    industry_type: str = "SELECTED",
) -> dict[str, Any]:
    """Resolve industry and/or one or multiple regions before submitting weekly collection.

    Always call this before weekly_submit_collection when the user specifies a concrete
    single industry or one/multiple non-nationwide regions (e.g. regions=["上海市", "北京市"]).
    For broad tech requests (硬科技/科技赛道), returns tech_14_chains indicating tech_only=True.
    """
    ind_kw = (industry or "").strip()
    reg_list = _split_region_inputs(region, regions)
    industry_type = (industry_type or "SELECTED").strip().upper()
    if not ind_kw and not reg_list:
        raise ValueError("请至少填写 industry、region 或 regions 之一")
    if industry_type not in INDUSTRY_SYSTEMS:
        raise ValueError("请使用支持的产业体系（SELECTED/CSF/NSEI/GB/DE）")
    if len(reg_list) > 10:
        raise ValueError("单次最多支持 10 个地区")

    ind_result: dict[str, Any] | None = None
    reg_result: dict[str, Any] | None = None

    if ind_kw in TECH_SCOPE_LABELS:
        ind_result = {
            "status": "tech_14_chains",
            "keyword": ind_kw,
            "tech_only": True,
            "scope": "按原版周报 14 类科技产业链口径取数：省略 industry_code，提交时传 tech_only=True。",
        }
    if reg_list == ["全国"]:
        reg_result = {
            "status": "all_regions",
            "keyword": "全国",
            "scope": "全国范围，提交时省略 region/regions 参数。",
        }
    else:
        reg_list = [r for r in reg_list if r != "全国"]

    need_ind = bool(ind_kw) and ind_result is None
    need_reg = bool(reg_list) and reg_result is None
    if need_ind or need_reg:
        client = WeeklyUpstreams()
        try:
            if need_ind:
                raw = client.call(
                    request(
                        "entity_resolve_search_industry_by_name",
                        keyword=ind_kw,
                        industry_type=industry_type,
                    )
                )
                ind_result = _format_industry_result(
                    ind_kw, industry_candidates(unwrap_envelope(raw), ind_kw, industry_type)
                )
            if need_reg:
                if len(reg_list) == 1:
                    rkw = reg_list[0]
                    raw_reg = client.call(request("entity_resolve_search_region_by_name", keyword=rkw))
                    reg_result = _format_region_result(
                        rkw, region_candidates(unwrap_envelope(raw_reg), rkw)
                    )
                else:
                    per_region = []
                    resolved_names = []
                    for rkw in reg_list:
                        raw_reg = client.call(request("entity_resolve_search_region_by_name", keyword=rkw))
                        item_res = _format_region_result(
                            rkw, region_candidates(unwrap_envelope(raw_reg), rkw)
                        )
                        per_region.append(item_res)
                        if item_res["status"] == "resolved":
                            resolved_names.append(item_res["name"])
                    sub_statuses = {item["status"] for item in per_region}
                    if "not_found" in sub_statuses:
                        multi_status = "not_found"
                    elif "needs_confirmation" in sub_statuses:
                        multi_status = "needs_confirmation"
                    else:
                        multi_status = "resolved"
                    reg_result = {
                        "status": multi_status,
                        "regions": per_region,
                        "resolved_regions": list(dict.fromkeys(resolved_names)),
                        "hint": (
                            "全部地区已唯一匹配，请将 resolved_regions 传入 weekly_submit_collection(regions=...)。"
                            if multi_status == "resolved"
                            else "部分地区需要确认或未命中，请查看 regions 明细并用 ask_clarification 向用户确认。"
                        ),
                    }
        finally:
            client.close()

    if ind_result is not None and reg_result is None:
        return ind_result
    if reg_result is not None and ind_result is None:
        return reg_result
    statuses = {ind_result["status"], reg_result["status"]}
    if "not_found" in statuses:
        overall = "not_found"
    elif "needs_confirmation" in statuses:
        overall = "needs_confirmation"
    else:
        overall = "resolved"
    return {"status": overall, "industry": ind_result, "region": reg_result}


# ---------------- Durable collection helpers ----------------

def _cached_call(
    cache_dir: Path,
    item: dict[str, Any],
    client: WeeklyUpstreams,
    check_cancel,
    *,
    retries: int = 3,
) -> tuple[dict[str, Any] | None, str | None]:
    """Call an upstream MCP tool with durable on-disk caching and bounded retries."""
    key = _sha([item["tool"], item["arguments"]])
    path = cache_dir / f"{key}.json"
    if path.is_file():
        saved = _read_json(path)
        if saved.get("status") in ("ok", "empty"):
            return saved.get("data"), None
        if saved.get("attempts", 0) >= retries:
            return None, saved.get("issue") or "upstream call failed"
    last_issue = "upstream call failed"
    for attempt in range(1, retries + 1):
        check_cancel()
        try:
            raw = client.call(item)
            envelope = unwrap_envelope(raw)
            status = envelope.get("状态码")
            if status == "查询无数据":
                _write_json(path, {"tool": item["tool"], "arguments": item["arguments"], "status": "empty", "data": None, "attempts": attempt})
                return None, None
            if status == "查询成功":
                data = envelope.get("数据")
                if data is None and "匹配列表" in envelope:
                    data = envelope
                _write_json(path, {"tool": item["tool"], "arguments": item["arguments"], "status": "ok", "data": data, "attempts": attempt})
                return data, None
            last_issue = f"状态码异常：{status}"
        except (ValueError, KeyError, OSError, HTTPException, json.JSONDecodeError) as exc:
            last_issue = str(exc)
    _write_json(path, {"tool": item["tool"], "arguments": item["arguments"], "status": "failed", "issue": last_issue, "attempts": retries})
    return None, last_issue


def _resolve_in_worker(
    cache_dir: Path, kind: str, keyword: str, industry_type: str | None, client: WeeklyUpstreams, check_cancel
) -> tuple[str, str]:
    args: dict[str, Any] = {"keyword": keyword}
    if kind == "industry":
        args["industry_type"] = industry_type
    data, issue = _cached_call(
        cache_dir, request(f"entity_resolve_search_{kind}_by_name", **args), client, check_cancel
    )
    if issue:
        raise ValueError(f"{kind} 范围解析失败（{keyword}）：{issue}")
    envelope = data if isinstance(data, dict) and "状态码" in data else (
        {"状态码": "查询无数据"} if data is None else {"状态码": "查询成功", "数据": data}
    )
    if kind == "industry":
        choices = industry_candidates(envelope, keyword, industry_type or "SELECTED")
    else:
        choices = region_candidates(envelope, keyword)
    if len(choices) != 1:
        options = "、".join(f"{r['path']}（{r['code']}）" for r in choices[:5]) or "无匹配"
        raise ValueError(f"{kind} 范围「{keyword}」需要确认：{options}。请先调用 weekly_resolve_scope 确认后再提交。")
    return choices[0]["name"], str(choices[0]["code"])


def _fetch_single_region_pages(
    pages_dir: Path,
    base_args: dict[str, Any],
    client: WeeklyUpstreams,
    check_cancel,
    *,
    prefix: str = "",
) -> list[dict[str, Any]]:
    raw_rows: list[dict[str, Any]] = []
    seen_page_hashes: set[str] = set()
    page = 1
    while True:
        check_cancel()
        page_path = pages_dir / f"{prefix}{page}.json"
        if page_path.is_file():
            response = _read_json(page_path)
        else:
            last_exc: Exception | None = None
            response = None
            for attempt in range(4):
                check_cancel()
                try:
                    response = client.call(request("pevc_search_financing_companies", **base_args, page=page))
                    break
                except (OSError, HTTPException, ValueError) as exc:
                    last_exc = exc
                    if attempt < 3:
                        sleep(float(2**attempt))
            if response is None:
                raise ValueError(f"PEVC page {page} unavailable: {last_exc}")
            _write_json(page_path, response)
        rows = unwrap_rows(response)
        if not rows:
            break
        fp = _sha(rows)
        if fp in seen_page_hashes:
            raise ValueError("融资翻页返回重复页，请稍后重试")
        seen_page_hashes.add(fp)
        wb.validate_raw_financing_page(rows)
        raw_rows.extend(rows)
        page += 1
    return raw_rows


def _fetch_financing_pages(
    work: Path, scope: dict[str, Any], client: WeeklyUpstreams, check_cancel
) -> list[dict[str, Any]]:
    pages_dir = work / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    common_args = {
        "start_date": scope["start_date"],
        "end_date": scope["end_date"],
        "finance_rounds": scope["rounds"],
        "page_size": PAGE_SIZE,
        **{k: scope[k] for k in ("industry_code", "industry_type") if scope.get(k)},
    }
    multi_regions = scope.get("regions")
    if isinstance(multi_regions, list) and multi_regions:
        combined: list[dict[str, Any]] = []
        for rname in multi_regions:
            rhash = _sha(rname)[:8]
            combined.extend(
                _fetch_single_region_pages(
                    pages_dir,
                    {**common_args, "region": rname},
                    client,
                    check_cancel,
                    prefix=f"{rhash}_p",
                )
            )
        return combined
    single_args = {**common_args, **({"region": scope["region"]} if scope.get("region") else {})}
    return _fetch_single_region_pages(pages_dir, single_args, client, check_cancel)


def _extract_controller_targets(graph: Any, details: Any) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ([(person_name, person_no), ...], [corporate_controller_name, ...])."""
    if not isinstance(graph, dict):
        return [], []
    people_names, company_names = set(), set()
    if isinstance(details, dict):
        controllers = details.get("实际控制人") or []
        for member in controllers if isinstance(controllers, list) else [controllers]:
            if not isinstance(member, dict):
                continue
            name = member.get("姓名") or member.get("名称") or member.get("控制人名称")
            kind = member.get("类型") or member.get("控制人类型")
            if not isinstance(name, str) or not name.strip():
                continue
            if kind in ("自然人", "个人", "人物"):
                people_names.add(name.strip())
            elif kind in ("企业", "公司", "法人", "企业法人", "法人主体"):
                company_names.add(name.strip())
    persons: list[tuple[str, str]] = []
    corps: list[str] = []
    seen_p: set[str] = set()
    seen_c: set[str] = set()
    for relation in graph.get("关系列表") or []:
        if not isinstance(relation, dict) or relation.get("关系名称") != "实际控制人":
            continue
        for node in relation.get("关联对象") or []:
            if not isinstance(node, dict):
                continue
            name = str(node.get("名称") or "").strip()
            number = node.get("编号") or node.get("id")
            node_type = str(node.get("类型") or "")
            if not name:
                continue
            is_corp = name in company_names or node_type in ("企业", "公司", "法人", "企业法人", "法人主体")
            if is_corp and name not in people_names:
                if name not in seen_c:
                    seen_c.add(name)
                    corps.append(name)
            elif number and str(number).strip():
                pno = str(number).strip()
                if pno not in seen_p:
                    seen_p.add(pno)
                    persons.append((name, pno))
    return persons, corps


def _collect_company_bundle(
    cache_dir: Path,
    company_name: str,
    client: WeeklyUpstreams,
    check_cancel,
) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    """Run five-step company verification. Returns (bundle, failed_calls, degraded_reason)."""
    failed: list[dict[str, Any]] = []

    def fetch(tool: str, **kwargs: Any):
        data, issue = _cached_call(cache_dir, request(tool, **kwargs), client, check_cancel)
        if issue:
            failed.append({"company": company_name, "tool": tool, "issue": issue})
        return data, issue

    basic, basic_err = fetch("enterprise_get_enterprise_basic", company_name=company_name)
    graphy, graphy_err = fetch("enterprise_get_company_graphy", company_name=company_name, depth=3)
    controller_detail, _ = fetch("enterprise_get_enterprise_controller_beneficial", company_name=company_name)
    shareholders, _ = fetch("enterprise_get_enterprise_shareholders", company_name=company_name)
    management, _ = fetch("enterprise_get_enterprise_management", company_name=company_name)

    # Financing history (paginate up to 5 pages safely).
    financing_pages: list[Any] = []
    fin_p1, _ = fetch("enterprise_get_enterprise_financing_detail", company_name=company_name, types=["创投融资"], page=1)
    if fin_p1 is not None:
        financing_pages.append(fin_p1)
        paging = fin_p1.get("分页") if isinstance(fin_p1, dict) else None
        if isinstance(paging, dict) and isinstance(paging.get("总页数"), int):
            for p in range(2, min(paging["总页数"], 5) + 1):
                fin_px, _ = fetch("enterprise_get_enterprise_financing_detail", company_name=company_name, types=["创投融资"], page=p)
                if fin_px is not None:
                    financing_pages.append(fin_px)

    competitive, _ = fetch("pevc_get_query_competitive_Finance", company_name=company_name, page_size=4)

    # Controller penetration via graphy -> person_no (or corporate controller up to depth 2).
    person_relations: dict[str, Any] = {}
    person_partners: dict[str, Any] = {}
    corporate_chains: list[dict[str, Any]] = []
    persons, corps = _extract_controller_targets(graphy, controller_detail)
    visited_corps = {company_name}
    for depth in range(2):
        next_corps: list[str] = []
        for corp in corps:
            if corp in visited_corps:
                continue
            visited_corps.add(corp)
            c_graph, _ = fetch("enterprise_get_company_graphy", company_name=corp, depth=3)
            c_ctrl, _ = fetch("enterprise_get_enterprise_controller_beneficial", company_name=corp)
            corporate_chains.append({"company_name": corp, "graphy": c_graph, "controller_detail": c_ctrl})
            sub_persons, sub_corps = _extract_controller_targets(c_graph, c_ctrl)
            persons.extend(sub_persons)
            next_corps.extend(sub_corps)
        corps = next_corps
        if not corps:
            break

    seen_pno: set[str] = set()
    for pname, pno in persons:
        if pno in seen_pno:
            continue
        seen_pno.add(pno)
        rel_data, _ = fetch(
            "park_get_person_enterprise_relations",
            person_no=pno,
            relation_types=["HOLDER", "CONTROLLER", "OFFICE"],
        )
        partner_data, _ = fetch("park_get_person_partner", person_no=pno)
        person_relations[pno] = {"name": pname, "person_no": pno, "data": rel_data}
        person_partners[pno] = {"name": pname, "person_no": pno, "data": partner_data}

    degraded_reason = None
    if graphy_err:
        degraded_reason = "图谱取数失败，实控人待核"
    elif basic_err and not shareholders and not management:
        degraded_reason = "企业工商与详情接口不可用，仅保留融资信息"

    bundle = {
        "company_name": company_name,
        "basic": basic,
        "graphy": graphy,
        "controller_detail": controller_detail,
        "shareholders": shareholders,
        "management": management,
        "financing_pages": financing_pages,
        "competitive": competitive,
        "person_relations": person_relations,
        "person_partners": person_partners,
        "corporate_chains": corporate_chains,
        "failed": failed,
        "degraded_reason": degraded_reason,
    }
    return bundle, failed, degraded_reason


def run_collection(work: Path, params: dict[str, Any], check_cancel) -> dict[str, Any]:
    """Caller holds the task lock. Every completed upstream read survives restart."""
    check_cancel()
    work.mkdir(parents=True, exist_ok=True)
    mode = params.get("mode", "standard")
    if mode not in ("standard", "full", "quick"):
        raise ValueError("mode must be standard, full or quick")
    scope: dict[str, Any] = {k: params[k] for k in ("start_date", "end_date", "rounds")}
    if date.fromisoformat(scope["start_date"]) > date.fromisoformat(scope["end_date"]):
        raise ValueError("reversed dates")
    if params.get("angel_threshold_wan") is not None:
        scope["angel_threshold_wan"] = str(Decimal(str(params["angel_threshold_wan"])))
    if params.get("tech_only"):
        scope["tech_only"] = True

    cache_dir = work / "data" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    client = WeeklyUpstreams()
    try:
        raw_regions = _split_region_inputs(params.get("region"), params.get("regions"))
        raw_regions = [r for r in raw_regions if r != "全国"]
        if len(raw_regions) == 1:
            scope["region"], _ = _resolve_in_worker(cache_dir, "region", raw_regions[0], None, client, check_cancel)
        elif len(raw_regions) > 1:
            resolved_regions = []
            for rkw in raw_regions:
                rname, _ = _resolve_in_worker(cache_dir, "region", rkw, None, client, check_cancel)
                if rname not in resolved_regions:
                    resolved_regions.append(rname)
            scope["regions"] = resolved_regions
        if params.get("industry_code"):
            scope["industry_code"] = params["industry_code"]
            scope["industry_type"] = params.get("industry_type") or "SELECTED"
            if params.get("industry") and params["industry"] not in TECH_SCOPE_LABELS:
                scope["industry"] = params["industry"]
        elif params.get("industry") in TECH_SCOPE_LABELS:
            scope["tech_only"] = True
        elif params.get("industry"):
            scope["industry_type"] = params.get("industry_type") or "SELECTED"
            scope["industry"], scope["industry_code"] = _resolve_in_worker(
                cache_dir, "industry", params["industry"], scope["industry_type"], client, check_cancel
            )

        raw_rows = _fetch_financing_pages(work, scope, client, check_cancel)
        check_cancel()

        normalized = wb.process_financing(raw_rows, scope)
        project_limit = int(params.get("project_limit", 5))
        candidate_pool = wb.rank_candidate_pool(
            normalized["events"],
            normalized["rankings"],
            normalized["raw_events"],
            Decimal(str(scope.get("angel_threshold_wan", 10000))),
        )

        selected_projects: list[dict[str, Any]] = []
        degraded_fallbacks: list[dict[str, Any]] = []
        company_bundles: dict[str, dict[str, Any]] = {}
        all_failed: list[dict[str, Any]] = []
        substituted_notes: list[str] = []

        if mode != "quick":
            for cand in candidate_pool:
                if len(selected_projects) >= project_limit:
                    break
                check_cancel()
                bundle, failed, degraded_reason = _collect_company_bundle(
                    cache_dir, cand["company_name"], client, check_cancel
                )
                all_failed.extend(failed)
                company_bundles[cand["company_name"]] = bundle
                if degraded_reason:
                    substituted_notes.append(
                        f"{cand['company_name']}（{degraded_reason}），已尝试顺延替补次优候选。"
                    )
                    degraded_fallbacks.append({**cand, "degraded_reason": degraded_reason})
                else:
                    selected_projects.append(cand)
            # If verified candidates are fewer than limit, backfill with degraded candidates so we don't drop all.
            if len(selected_projects) < project_limit:
                for cand in degraded_fallbacks:
                    if len(selected_projects) >= project_limit:
                        break
                    selected_projects.append(cand)
        else:
            selected_projects = candidate_pool[:project_limit]

        # Optional fund lookback (Path C).
        fund_bundles: list[dict[str, Any]] = []
        end = date.fromisoformat(scope["end_date"])
        for fund_name in params.get("funds") or []:
            check_cancel()
            fdata, fissue = _cached_call(
                cache_dir,
                request(
                    "pevc_get_fund_detail_investment_list",
                    fund_name=fund_name,
                    start_date=(end - timedelta(days=89)).isoformat(),
                    end_date=end.isoformat(),
                ),
                client,
                check_cancel,
            )
            if fissue:
                all_failed.append({"fund": fund_name, "tool": "pevc_get_fund_detail_investment_list", "issue": fissue})
            fund_bundles.append({"fund_name": fund_name, "data": fdata, "issue": fissue})

        stats = work / "statistics"
        stats.mkdir(parents=True, exist_ok=True)
        artifacts = wb.build_report_artifacts(
            normalized=normalized,
            selected_projects=selected_projects,
            project_limit=project_limit,
            company_bundles=company_bundles,
            fund_bundles=fund_bundles,
            failed_calls=all_failed,
            substituted_notes=substituted_notes,
            mode=mode,
        )
        _write_json(stats / "report-data.json", artifacts["report_data"])
        _write_json(stats / "editorial-input.json", artifacts["editorial_input"])
        _write_json(stats / "editorial.template.json", artifacts["editorial_template"])
        _write_json(stats / "summary.json", artifacts["report_data"]["summary"])
        _write_json(
            work / "collection-status.json",
            {
                "mode": mode,
                "failed": all_failed,
                "substituted": substituted_notes,
                "selected_projects": [p["company_name"] for p in selected_projects],
            },
        )
        return {
            "status": "complete",
            "mode": mode,
            "event_count": artifacts["report_data"]["summary"]["event_count"],
            "company_count": artifacts["report_data"]["summary"]["company_count"],
            "project_count": len(selected_projects),
            "gaps": len(all_failed),
            "coverage_notes": len(substituted_notes),
            "materials": {
                "editorial_input": "statistics/editorial-input.json",
                "editorial_template": "statistics/editorial.template.json",
                "statistics_directory": "statistics",
                "summary": "statistics/summary.json",
                "collection_status": "collection-status.json",
            },
        }
    finally:
        client.close()
