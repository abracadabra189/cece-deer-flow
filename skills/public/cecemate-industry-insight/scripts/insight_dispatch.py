"""本地 MCP 调度器：实现监测技能 `UpstreamDispatcher` 的 `.call(alias, arguments)` 契约。

与监测技能自带的 `region_client.UpstreamDispatcher`（读取 `REGION_MCP_CONFIG`）
不同，本调度器直接复用 `industry-insight-report/scripts/mcp_client.py` 的
`MCPClient`，并按《全量工具说明-2026-12-08》的六服务拓扑路由：

| 服务 | 端口 | 承载别名 |
| --- | --- | --- |
| NER | 18906 | search_region_by_name / search_industry_by_name / search_park_by_name / search_enterprise_by_name 等解析工具 |
| enterprise | 18907 | find_companies / get_enterprise_basic / get_enterprise_tags / get_enterprise_score / get_enterprise_listing_process / get_enterprise_intellectual_property / get_enterprise_qualification_honor |
| industry | 18908 | 全部 get_industry_*（评分、画像、链树、对标、融资、政策、上市财务、专利样本与类型趋势、研报列表） |
| entity | 18909 | 园区 / 科技人才 / 工商人物（内部端口 18916，外网经 18909 映射） |
| finance | 18910 | 产业基金与基金明细（可选） |
| knowledge | 18914 | search_reports / policy_advance_search / get_policy_detail / search_opinion_events / get_opinion_analysis（research+policy+news 合并服务） |

可选服务缺失时抛出 `ServiceUnavailable`，由监测采集器记为取数问题（issue），
不会让整份报告崩溃。补充分析用的可选接口（专利样本、研报、龙头企业明细、
节点—区域矩阵）同样只登记问题，对应分析整段省略。
"""

from __future__ import annotations

import os
import socket
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from insight_paths import SkillDependencyError, load_mcp_client

SERVICE_PORTS: dict[str, int] = {
    "NER": 18906,
    "enterprise": 18907,
    "industry": 18908,
    "entity": 18909,
    "finance": 18910,
    "knowledge": 18914,
}
URL_TEMPLATE = "http://{host}:{port}/cece-mcp-servers/{name}/stream"
# 远程 CECE MCP 主机；`--mcp-host` 与环境变量 `MCP_HOST` 可覆盖。
DEFAULT_HOST = "172.25.18.172"
HOST_CANDIDATES: tuple[str, ...] = (DEFAULT_HOST, "127.0.0.1", "host.docker.internal")
# 主机探测用端口：任一可连即认为该主机可用。
PROBE_PORTS: tuple[int, ...] = (SERVICE_PORTS["NER"], SERVICE_PORTS["industry"])


class DispatcherError(RuntimeError):
    """别名不在白名单、路由全部失败或返回结构不可用。"""


class ServiceUnavailable(DispatcherError):
    """目标服务不可达或未启动。"""


@dataclass(frozen=True)
class Route:
    """单个调用路由：服务键 + 上游工具名 + 可选入参适配与出参校验。"""

    service: str
    tool: str
    adapter: Callable[[Mapping[str, Any], Mapping[str, Any]], dict[str, Any]] | None = None
    validator: Callable[[Any], None] | None = None


def _policy_list_fallback(
    arguments: Mapping[str, Any], context: Mapping[str, Any]
) -> dict[str, Any]:
    """`get_industry_policy_list` 落到 knowledge 服务时改用 `policy_advance_search` 入参。

    只发送 `policy_advance_search` 声明过的键（keyword / level / region_code 数组 /
    industry_code / industry_type / page / page_size），避免 `additionalProperties:
    false` 触发上游校验失败；注意该工具的级别参数名是 `level`，不是 `levels`。
    """
    adapted: dict[str, Any] = {
        "keyword": str(context.get("industry_name") or arguments.get("industry_code") or ""),
        "page": 1,
        "page_size": int(arguments.get("page_size") or 20),
    }
    industry_code = str(arguments.get("industry_code") or "").strip()
    if industry_code:
        adapted["industry_code"] = industry_code
        adapted["industry_type"] = str(arguments.get("industry_type") or "SELECTED")
    region_code = arguments.get("region_code")
    if region_code:
        adapted["region_code"] = [region_code] if isinstance(region_code, str) else list(region_code)
    levels = arguments.get("levels")
    if levels:
        adapted["level"] = list(levels)
    return adapted


def _require_policy_list(payload: Any) -> None:
    """兜底政策结果必须包含政策列表，否则按失败处理。"""
    data = payload.get("数据") if isinstance(payload, dict) else None
    rows = (data or payload or {}).get("政策列表") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("policy 兜底返回缺少政策列表")


def _research_report_fallback(
    arguments: Mapping[str, Any], context: Mapping[str, Any]
) -> dict[str, Any]:
    """`search_reports` 落到 industry 服务时改用研报列表入参。

    只保留 `get_industry_research_report_list` 声明过的键，避免 `additionalProperties:
    false` 触发上游校验失败；`keyword` 缺省时用上下文里的产业名称。
    """
    del context
    adapted: dict[str, Any] = {
        "industry_code": str(arguments.get("industry_code") or ""),
        "industry_type": str(arguments.get("industry_type") or "SELECTED"),
        "page": int(arguments.get("page") or 1),
        "page_size": int(arguments.get("page_size") or 5),
    }
    keyword = str(arguments.get("keyword") or "").strip()
    if keyword:
        adapted["keyword"] = keyword
    return adapted


def _require_report_list(payload: Any) -> None:
    """研报结果必须包含报告列表（两种上游键名都接受）。"""
    if not isinstance(payload, dict):
        raise ValueError("研报返回结构不可用")
    data = payload.get("数据") if isinstance(payload.get("数据"), dict) else payload
    rows = data.get("报告列表")
    if not isinstance(rows, list):
        rows = data.get("研报列表")
    if not isinstance(rows, list):
        raise ValueError("研报返回缺少报告列表")


def _normalize_company_payload(payload: Any) -> Any:
    """把当前 find_companies 的扁平企业行补成监测技能期望的嵌套结构。

    当前 enterprise MCP 直接返回企业名称、注册资本、成立日期、企业规模和
    价值/科创评分；监测技能的 ``extract_companies`` 仍读取 ``工商信息``、
    ``评分信息`` 与 ``地址信息``。这里只做字段重排，不新增事实。
    """
    if not isinstance(payload, dict):
        return payload
    data = payload.get("数据")
    if not isinstance(data, dict):
        return payload
    rows = data.get("列表")
    if not isinstance(rows, list):
        return payload
    for row in rows:
        if not isinstance(row, dict):
            continue
        business = row.get("工商信息")
        if not isinstance(business, dict):
            row["工商信息"] = {
                key: row.get(key)
                for key in ("注册资本", "实缴资本", "成立日期", "企业规模", "经营状态",
                            "企业性质", "企业类型")
                if row.get(key) is not None
            }
        score_info = row.get("评分信息")
        if not isinstance(score_info, dict):
            row["评分信息"] = {
                "综合评分": row.get("价值评分"),
                "科创评分": row.get("科创评分"),
            }
        address_info = row.get("地址信息")
        if not isinstance(address_info, dict):
            row["地址信息"] = {
                key: row.get(key)
                for key in ("经营地址", "注册地址")
                if row.get(key) is not None
            }
    return payload


def _build_routes() -> dict[str, tuple[Route, ...]]:
    industry_tools = (
        "get_industry_detail",
        "get_industry_evaluation",
        "get_industry_company_portrait",
        "get_industry_innovation",
        "get_industry_listed_financial",
        "get_industry_chain_tree",
        "get_industry_score_region_contrast",
        "get_industry_score_node_contrast",
        "get_industry_financing_overview",
        "get_industry_financing_trend",
        "get_industry_financing_events",
        "get_industry_investors",
        "get_industry_policy_detail",
        # 补充分析用的可选接口：专利样本、专利类型趋势、研报列表。
        "get_industry_patent_list",
        "get_industry_patent_type_trend",
        "get_industry_research_report_list",
    )
    ner_tools = (
        "search_region_by_name",
        "search_industry_by_name",
        "search_park_by_name",
        "search_enterprise_by_name",
        "search_person_by_name",
        "search_organization_by_name",
        "search_fund_by_name",
        "search_group_by_name",
        "search_dictionary_query",
    )
    enterprise_tools = (
        "find_companies",
        "get_enterprise_basic",
        "get_enterprise_tags",
        # 龙头企业深化用的可选接口：评分、上市进程、知产、资质荣誉。
        "get_enterprise_score",
        "get_enterprise_listing_process",
        "get_enterprise_intellectual_property",
        "get_enterprise_qualification_honor",
    )
    # 园区 / 科技人才 / 工商人物统一走 entity（内部 18916，外网 18909）。
    entity_tools = (
        "find_park",
        "find_development_zone",
        "get_park_region_overview",
        "get_park_detail",
        "get_park_company_profile",
        "get_park_industry_distribution",
        "get_talent_basic",
        "get_talent_career",
        "get_talent_research",
        "find_talents",
        "get_talent_industry_links",
        "get_talent_person_link",
        "get_person_enterprise_relations",
        "get_person_basic",
        "get_person_partner",
    )
    finance_tools = (
        "search_financing_companies",
        "get_industryFund_list",
        "search_industryFund_investmen_list",
        "get_industryFund_exit_list",
        "get_fund_detail_basic",
        "get_fund_detail_investor_list",
        "get_fund_detail_investment_list",
        "get_fund_detail_exit_list",
        "get_query_competitive_Finance",
    )
    # research + policy + news 合并为 knowledge 服务。
    knowledge_tools = (
        "search_reports",
        "get_report_detail",
        "search_report_graphs",
        "policy_advance_search",
        "get_policy_detail",
        "search_opinion_events",
        "get_opinion_analysis",
    )
    routes: dict[str, tuple[Route, ...]] = {}
    for tool in ner_tools:
        routes[tool] = (Route("NER", tool),)
    for tool in enterprise_tools:
        routes[tool] = (Route("enterprise", tool),)
    for tool in industry_tools:
        routes[tool] = (Route("industry", tool),)
    for tool in entity_tools:
        routes[tool] = (Route("entity", tool),)
    for tool in finance_tools:
        routes[tool] = (Route("finance", tool),)
    for tool in knowledge_tools:
        routes[tool] = (Route("knowledge", tool),)
    routes["get_industry_policy_list"] = (
        Route("industry", "get_industry_policy_list"),
        Route(
            "knowledge",
            "policy_advance_search",
            adapter=_policy_list_fallback,
            validator=_require_policy_list,
        ),
    )
    # 研报主路由在 knowledge；knowledge 不可用时回退到 industry 的产业研报列表。
    routes["search_reports"] = (
        Route("knowledge", "search_reports"),
        Route(
            "industry",
            "get_industry_research_report_list",
            adapter=_research_report_fallback,
            validator=_require_report_list,
        ),
    )
    return routes


ALIAS_ROUTES: dict[str, tuple[Route, ...]] = _build_routes()


def service_url(service: str, host: str) -> str:
    port = SERVICE_PORTS.get(service)
    if port is None:
        raise DispatcherError(f"未知服务：{service}")
    return URL_TEMPLATE.format(host=host, port=port, name=service)


def probe_port(host: str, port: int, *, timeout: float = 2.0) -> bool:
    try:
        socket.create_connection((host, port), timeout=timeout).close()
    except OSError:
        return False
    return True


def detect_host(preferred: str | None = None) -> str:
    """解析服务主机：显式参数 > `MCP_HOST` > 自动探测（远程主机优先）。"""
    if preferred:
        return preferred
    env_host = os.environ.get("MCP_HOST", "").strip()
    if env_host:
        return env_host
    for host in HOST_CANDIDATES:
        if any(probe_port(host, port) for port in PROBE_PORTS):
            return host
    return HOST_CANDIDATES[0]


class _Session:
    """单个服务的会话包装：初始化一次，之后复用。"""

    def __init__(self, client: Any, service: str) -> None:
        self.client = client
        self.service = service
        initializer = getattr(client, "initialize", None)
        if callable(initializer):
            initializer()

    def call(self, tool: str, arguments: Mapping[str, Any]) -> Any:
        return self.client.call(tool, dict(arguments))

    def close(self) -> None:
        closer = getattr(self.client, "close", None)
        if callable(closer):
            closer()


def _default_client_factory(service: str, url: str, timeout: float) -> Any:
    module = load_mcp_client()
    client_class = getattr(module, "MCPClient", None)
    if client_class is None:  # pragma: no cover - 兄弟脚本结构变化
        raise SkillDependencyError("industry-insight-report 的 mcp_client.py 未提供 MCPClient")
    return client_class(url, timeout=timeout)


class LocalDispatcher:
    """线程安全的本地 MCP 调度器（监测采集器通过 `dispatcher=` 注入）。"""

    def __init__(
        self,
        *,
        host: str | None = None,
        timeout: float = 60.0,
        client_factory: Callable[[str, str, float], Any] | None = None,
        context: Mapping[str, Any] | None = None,
        availability: Callable[[str, int], bool] | None = None,
    ) -> None:
        self.host = detect_host(host)
        self.timeout = timeout
        self.context: dict[str, Any] = dict(context or {})
        self._client_factory = client_factory or _default_client_factory
        self._availability = availability or (lambda host, port: probe_port(host, port))
        self._local = threading.local()
        self._lock = threading.Lock()
        self._available: dict[str, bool] = {}
        self._all_sessions: list[_Session] = []
        self.calls: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []
        self.fallbacks: list[dict[str, Any]] = []

    # ------------------------------------------------------------------ 状态
    def set_context(self, **values: Any) -> None:
        """补充兜底路由需要的上下文（如 industry_name）。"""
        self.context.update({key: value for key, value in values.items() if value})

    def _record(self, entry: dict[str, Any]) -> None:
        with self._lock:
            self.calls.append(entry)

    def _record_issue(self, alias: str, route: Route, reason: str) -> None:
        with self._lock:
            self.issues.append(
                {
                    "alias": alias,
                    "service": route.service,
                    "tool": route.tool,
                    "reason": reason,
                    "at": datetime.now(timezone.utc).isoformat(),
                }
            )

    def _record_fallback(self, alias: str, failed: Route, used: Route) -> None:
        with self._lock:
            self.fallbacks.append(
                {
                    "alias": alias,
                    "from": {"service": failed.service, "tool": failed.tool},
                    "to": {"service": used.service, "tool": used.tool},
                }
            )

    # ------------------------------------------------------------------ 会话
    def _is_available(self, service: str) -> bool:
        with self._lock:
            cached = self._available.get(service)
        if cached is None:
            cached = self._availability(self.host, SERVICE_PORTS[service])
            with self._lock:
                self._available[service] = cached
        return cached

    def _session(self, service: str) -> _Session:
        sessions: dict[str, _Session] = getattr(self._local, "sessions", None) or {}
        self._local.sessions = sessions
        session = sessions.get(service)
        if session is not None:
            return session
        if not self._is_available(service):
            raise ServiceUnavailable(
                f"本地服务不可用：{service}（{service_url(service, self.host)}）"
            )
        client = self._client_factory(service, service_url(service, self.host), self.timeout)
        session = _Session(client, service)
        sessions[service] = session
        with self._lock:
            self._all_sessions.append(session)
        return session

    def _drop_session(self, service: str) -> None:
        sessions: dict[str, _Session] = getattr(self._local, "sessions", {}) or {}
        session = sessions.pop(service, None)
        if session is not None:
            try:
                session.close()
            except Exception:  # pragma: no cover - 关闭失败不影响取数
                pass

    # ------------------------------------------------------------------ 调用
    def call(self, alias: str, arguments: Mapping[str, Any], *, retries: int = 1) -> Any:
        """执行白名单别名；主路由失败时按顺序回退，全部失败抛 `DispatcherError`。"""
        routes = ALIAS_ROUTES.get(alias)
        if not routes:
            raise DispatcherError(f"工具不在白名单：{alias}")
        last_error: Exception | None = None
        for index, route in enumerate(routes):
            payload = (
                route.adapter(arguments, self.context) if route.adapter else dict(arguments)
            )
            for attempt in range(retries + 1):
                try:
                    result = self._session(route.service).call(route.tool, payload)
                    if alias == "find_companies":
                        result = _normalize_company_payload(result)
                    if route.validator is not None:
                        route.validator(result)
                    self._record(
                        {
                            "alias": alias,
                            "service": route.service,
                            "tool": route.tool,
                            "arguments": payload,
                            "attempt": attempt,
                            "ok": True,
                        }
                    )
                    if index:
                        self._record_fallback(alias, routes[index - 1], route)
                    return result
                except ServiceUnavailable as exc:
                    last_error = exc
                    self._record_issue(alias, route, str(exc))
                    break
                except Exception as exc:  # noqa: BLE001 - 上游错误统一降级为问题记录
                    last_error = exc
                    self._drop_session(route.service)
                    if attempt < retries:
                        continue
                    self._record_issue(alias, route, f"{type(exc).__name__}: {exc}")
            # 继续尝试下一条路由
        raise DispatcherError(f"调用失败：{alias}（{last_error}）")

    def close(self) -> None:
        with self._lock:
            sessions = list(self._all_sessions)
            self._all_sessions.clear()
        for session in sessions:
            try:
                session.close()
            except Exception:  # pragma: no cover
                pass

    def summary(self) -> dict[str, Any]:
        with self._lock:
            services = sorted({entry["service"] for entry in self.calls})
            return {
                "host": self.host,
                "calls": len(self.calls),
                "services_used": services,
                "issues": list(self.issues),
                "fallbacks": list(self.fallbacks),
            }


class FixtureDispatcher:
    """离线夹具调度器：按别名与入参匹配返回固定响应，用于测试与离线演练。

    夹具结构::

        {
          "responses": {
            "get_industry_company_portrait": [
              {"when": {"region_code": "310000"}, "response": {...}},
              {"when": {}, "response": {...}}
            ],
            "search_opinion_events": {"error": "news 服务未启动"}
          }
        }

    `when` 是入参子集匹配；`response` 直接作为返回值，`error` 抛 `DispatcherError`。
    """

    def __init__(self, spec: Mapping[str, Any]) -> None:
        self.spec = dict(spec or {})
        self._responses = dict(self.spec.get("responses") or {})
        self._lock = threading.Lock()
        self.calls: list[dict[str, Any]] = []
        self.issues: list[dict[str, Any]] = []

    def _match(self, alias: str, arguments: Mapping[str, Any]) -> Any:
        entry = self._responses.get(alias)
        if entry is None:
            raise DispatcherError(f"夹具未提供别名：{alias}")
        candidates: Sequence[Any]
        candidates = entry if isinstance(entry, list) else [entry]
        for candidate in candidates:
            if not isinstance(candidate, Mapping):
                return candidate
            when = candidate.get("when") or {}
            if all(arguments.get(key) == value for key, value in when.items()):
                return candidate
        raise DispatcherError(f"夹具未匹配入参：{alias} {dict(arguments)}")

    def call(self, alias: str, arguments: Mapping[str, Any], *, retries: int = 1) -> Any:
        del retries
        candidate = self._match(alias, arguments)
        with self._lock:
            self.calls.append({"alias": alias, "arguments": dict(arguments)})
        if isinstance(candidate, Mapping) and candidate.get("error"):
            reason = str(candidate["error"])
            with self._lock:
                self.issues.append({"alias": alias, "reason": reason})
            raise DispatcherError(reason)
        return candidate.get("response") if isinstance(candidate, Mapping) else candidate

    def set_context(self, **values: Any) -> None:
        del values

    def close(self) -> None:
        return None

    def summary(self) -> dict[str, Any]:
        with self._lock:
            return {
                "host": "fixture",
                "calls": len(self.calls),
                "services_used": [],
                "issues": list(self.issues),
                "fallbacks": [],
            }
