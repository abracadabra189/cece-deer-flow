"""Two-stage parallel MCP collector and entity scope resolver for enterprise profiles."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from pathlib import Path
import re
from time import monotonic
from typing import Any, Callable

from profile_brief import (
    REDLINE_RISK_TYPES,
    build_editorial_artifacts,
    build_profile_data,
    clean_str,
    is_success_envelope,
)
from profile_client import UpstreamDispatcher

VALID_DEPTHS = ("standard", "quick")
WARNING_OPINION_TYPES = ["违法违规", "信用预警", "财务预警", "经营预警", "管理预警"]
RISK_DETAIL_LIMIT = 10


class NeedsClarification(Exception):
    """Raised when an enterprise scope cannot be resolved uniquely without user selection."""

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(payload.get("message") or "needs clarification")
        self.payload = payload


def _normalize_name(name: str) -> str:
    return re.sub(r"[\s（）()]+", "", clean_str(name)).lower()


def inspect_scope(dispatcher: Any, company_name: str) -> dict[str, Any]:
    """Resolve enterprise short name or full name via entity_resolve.search_enterprise_by_name."""
    query = clean_str(company_name)
    if not query:
        return {"status": "not_found", "query": "", "message": "请提供企业名称或简称。"}

    res = dispatcher.call("search_enterprise_by_name", {"query": query})
    if not isinstance(res, dict) or res.get("状态码") != "查询成功":
        return {
            "status": "not_found",
            "query": query,
            "message": f"未检索到与「{query}」匹配的企业主体，请核对名称或更换更标准的简称。",
        }

    candidates: list[dict[str, str]] = []
    seen_codes: set[str] = set()

    def _add_candidate(cname: Any, ccode: Any) -> None:
        n = clean_str(cname)
        c = clean_str(ccode)
        if not n:
            return
        key = c or n
        if key in seen_codes:
            return
        seen_codes.add(key)
        candidates.append({"company_name": n, "credit_code": c})

    _add_candidate(res.get("企业名称"), res.get("企业统一社会信用代码"))
    for item in res.get("其他候选企业列表") or []:
        if isinstance(item, dict):
            _add_candidate(item.get("企业名称"), item.get("企业统一社会信用代码"))

    if not candidates:
        return {
            "status": "not_found",
            "query": query,
            "message": f"未检索到与「{query}」匹配的企业主体。",
        }

    norm_q = _normalize_name(query)
    # Exact match by full name or credit code -> unique immediately
    for cand in candidates:
        if _normalize_name(cand["company_name"]) == norm_q or (
            cand["credit_code"] and cand["credit_code"].lower() == norm_q
        ):
            return {
                "status": "unique",
                "query": query,
                "submit_args": {
                    "company_name": cand["company_name"],
                    "credit_code": cand["credit_code"],
                },
                "candidates": candidates[:6],
            }

    if len(candidates) == 1:
        return {
            "status": "unique",
            "query": query,
            "submit_args": {
                "company_name": candidates[0]["company_name"],
                "credit_code": candidates[0]["credit_code"],
            },
            "candidates": candidates,
        }

    # Reorder candidates slightly to highlight primary match + main joint-stock/group entities
    # without hiding the upstream top match
    options = [
        f"{c['company_name']}（统一社会信用代码：{c['credit_code']}）"
        if c["credit_code"]
        else c["company_name"]
        for c in candidates[:6]
    ]
    return {
        "status": "ambiguous",
        "query": query,
        "message": f"检索到多个与「{query}」相关的企业主体，请点选目标企业：",
        "candidates": candidates[:6],
        "options": options,
    }


def _safe_call(
    dispatcher: Any,
    alias: str,
    arguments: dict[str, Any],
    records: list[dict[str, Any]],
    *,
    timeout: float | None = None,
    retries: int | None = None,
) -> Any:
    t0 = monotonic()
    try:
        kwargs: dict[str, Any] = {}
        if timeout is not None:
            kwargs["timeout"] = timeout
        if retries is not None:
            kwargs["retries"] = retries
        data = dispatcher.call(alias, arguments, **kwargs)
        ok = is_success_envelope(data)
        status = data.get("状态码") if isinstance(data, dict) else "non_json"
        records.append(
            {
                "tool": alias,
                "ok": ok,
                "status": status,
                "elapsed_s": round(monotonic() - t0, 2),
            }
        )
        return data
    except Exception as exc:  # noqa: BLE001
        records.append(
            {
                "tool": alias,
                "ok": False,
                "status": "error",
                "error": f"{type(exc).__name__}: {exc}",
                "elapsed_s": round(monotonic() - t0, 2),
            }
        )
        return {"状态码": "调用失败", "错误": str(exc)}


def _is_listed_or_bonded(raw: dict[str, Any]) -> bool:
    listing = raw.get("listing")
    if is_success_envelope(listing):
        st = (listing.get("数据") or {}).get("上市状态") or {}
        if st.get("是否上市") or clean_str(st.get("当前阶段")):
            return True
    tags = raw.get("tags")
    if is_success_envelope(tags):
        cap = (tags.get("数据") or {}).get("资本市场标签") or []
        if cap:
            return True
    cr = raw.get("credit_rating")
    if is_success_envelope(cr):
        if (cr.get("数据") or {}).get("债券主体评级"):
            return True
    return False


def _pick_person_candidate(
    candidates: list[dict[str, Any]], company_name: str
) -> dict[str, Any] | None:
    if not candidates:
        return None
    short_key = re.sub(r"(股份)?有限公司|有限责任公司|集团", "", company_name).strip()
    for item in candidates:
        blob = json.dumps(item, ensure_ascii=False)
        if company_name in blob or (len(short_key) >= 2 and short_key in blob):
            return item
    if len(candidates) == 1:
        return candidates[0]
    return None


def run_collection(
    work_dir: Path,
    params: dict[str, Any],
    check_cancel: Callable[[], None],
    *,
    dispatcher: Any | None = None,
) -> dict[str, Any]:
    """Execute full two-stage parallel collection and build deterministic brief artifacts."""
    disp = dispatcher or UpstreamDispatcher()
    company_name = clean_str(params["company_name"])
    credit_code = clean_str(params.get("credit_code") or "")
    depth = params.get("depth") or "standard"
    if depth not in VALID_DEPTHS:
        depth = "standard"
    as_of = params["as_of"]
    collected_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    records: list[dict[str, Any]] = []

    # Verify/resolve scope if credit_code is missing
    if not credit_code:
        scope_check = inspect_scope(disp, company_name)
        if scope_check["status"] == "unique":
            company_name = scope_check["submit_args"]["company_name"]
            credit_code = scope_check["submit_args"]["credit_code"]
        elif scope_check["status"] == "ambiguous":
            raise NeedsClarification(scope_check)
        else:
            raise NeedsClarification(scope_check)

    check_cancel()
    cc_arg = {"credit_code": credit_code} if credit_code else {}

    # Stage 1: parallel core calls
    stage1_jobs: list[tuple[str, str, dict[str, Any]]] = [
        ("basic", "get_enterprise_basic", {"company_name": company_name, **cc_arg}),
        ("tags", "get_enterprise_tags", {"company_name": company_name, **cc_arg}),
        ("score", "get_enterprise_score", {"company_name": company_name, **cc_arg}),
        (
            "controller",
            "get_enterprise_controller_beneficial",
            {"company_name": company_name, **cc_arg, "include_beneficial": True},
        ),
        # NOTE: intentionally omit 'enrich' for dev172 + test224 dual compatibility
        (
            "shareholders",
            "get_enterprise_shareholders",
            {"company_name": company_name, **cc_arg},
        ),
        (
            "change_history",
            "get_enterprise_change_history",
            {"company_name": company_name, **cc_arg},
        ),
        (
            "change_history_legal",
            "get_enterprise_change_history",
            {
                "company_name": company_name,
                **cc_arg,
                "change_types": ["法定代表人", "负责人"],
            },
        ),
        (
            "risk_all",
            "get_enterprise_risk",
            {
                "company_name": company_name,
                "risk_group": "ALL",
                "detail_limit": RISK_DETAIL_LIMIT,
            },
        ),
        (
            "ip",
            "get_enterprise_intellectual_property",
            {"company_name": company_name, **cc_arg, "top_n": 5},
        ),
        (
            "financing_stats",
            "get_enterprise_financing_stats",
            {"company_name": company_name, **cc_arg},
        ),
        (
            "listing",
            "get_enterprise_listing_process",
            {"company_name": company_name, **cc_arg},
        ),
        (
            "opinion_enterprise",
            "get_enterprise_opinion",
            {"company_name": company_name},
        ),
        (
            "opinion_warning",
            "search_opinion_events",
            {
                "company_name": company_name,
                **cc_arg,
                "event_type": WARNING_OPINION_TYPES,
                "page_size": 10,
            },
        ),
    ]
    if credit_code:
        stage1_jobs.append(
            (
                "find_company",
                "find_companies",
                {"credit_codes": [credit_code], "page_size": 2},
            )
        )
    else:
        stage1_jobs.append(
            (
                "find_company",
                "find_companies",
                {"keyword": company_name, "page_size": 2},
            )
        )

    if depth == "standard":
        stage1_jobs.extend(
            [
                (
                    "products",
                    "get_enterprise_product_service",
                    {"company_name": company_name, **cc_arg, "top_n": 10},
                ),
                (
                    "finance",
                    "get_enterprise_finance_report",
                    {"company_name": company_name, **cc_arg},
                ),
                (
                    "supply_chain",
                    "get_enterprise_supply_chain",
                    {"company_name": company_name, **cc_arg, "top_n": 5},
                ),
                (
                    "tender",
                    "get_query_winTenderer_tenderee",
                    {"company_name": company_name, **cc_arg, "page_size": 5},
                ),
                (
                    "financing_detail",
                    "get_enterprise_financing_detail",
                    {"company_name": company_name, **cc_arg, "page_size": 10},
                ),
                (
                    "competitive_finance",
                    "get_query_competitive_Finance",
                    {"company_name": company_name, "page_size": 5},
                ),
                (
                    "credit_rating",
                    "get_enterprise_credit_rating",
                    {"company_name": company_name, **cc_arg},
                ),
                (
                    "outbound_investment",
                    "get_enterprise_outbound_investment",
                    {"company_name": company_name, **cc_arg, "page_size": 10},
                ),
                (
                    "branch",
                    "get_enterprise_branch",
                    {"company_name": company_name, **cc_arg, "top_n": 10},
                ),
                ("group", "search_group_by_name", {"keyword": company_name}),
                (
                    "recruitment",
                    "get_enterprise_recruitment",
                    {
                        "company_name": company_name,
                        **cc_arg,
                        "page_size": 5,
                        "include_stats": True,
                    },
                ),
                (
                    "honors",
                    "get_enterprise_qualification_honor",
                    {"company_name": company_name, **cc_arg},
                ),
            ]
        )

    raw: dict[str, Any] = {
        "risk_detail_limit": RISK_DETAIL_LIMIT,
        "risk_drills": {},
        "persons": [],
    }

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {}
        for key, alias, args in stage1_jobs:
            # Fail fast on ALL-risk timeout so Stage 2 can fall back to fast per-redline queries
            call_kwargs = {"timeout": 25.0, "retries": 1} if key == "risk_all" else {}
            futs[pool.submit(_safe_call, disp, alias, args, records, **call_kwargs)] = (
                key
            )
        for fut, key in futs.items():
            check_cancel()
            raw[key] = fut.result()

    check_cancel()

    # Stage 2: conditional fallbacks, selective risk drill-down, key persons & listed extras
    stage2_jobs: list[tuple[str, str, dict[str, Any]]] = []

    # 2a. Shareholder fallback when get_enterprise_shareholders fails (e.g. params invalid)
    if not is_success_envelope(raw.get("shareholders")):
        stage2_jobs.append(
            (
                "graphy_shareholders",
                "get_company_graphy",
                {
                    "company_name": company_name,
                    **cc_arg,
                    "depth": 1,
                    "limit": 30,
                    "relation_types": ["SHAREHOLDER"],
                },
            )
        )

    # 2b. Selective risk drill-down (先扫后钻) + timeout fallback on heavy-risk companies
    risk_all = raw.get("risk_all")
    if is_success_envelope(risk_all):
        details = (risk_all.get("数据") or {}).get("明细") or {}
        for cat in REDLINE_RISK_TYPES:
            rows = details.get(cat) or []
            if len(rows) >= RISK_DETAIL_LIMIT:
                stage2_jobs.append(
                    (
                        f"risk_drill::{cat}",
                        "get_enterprise_risk",
                        {
                            "company_name": company_name,
                            "risk_types": [cat],
                            "detail_limit": 50,
                        },
                    )
                )
    else:
        # Fallback if ALL timed out (observed on heavy-risk entities in test224)
        for cat in REDLINE_RISK_TYPES:
            stage2_jobs.append(
                (
                    f"risk_drill::{cat}",
                    "get_enterprise_risk",
                    {
                        "company_name": company_name,
                        "risk_types": [cat],
                        "detail_limit": 10,
                    },
                )
            )

    # 2c. Listed / bond-issuer conditional extras (standard only)
    if depth == "standard" and _is_listed_or_bonded(raw):
        stage2_jobs.extend(
            [
                (
                    "announcements",
                    "get_enterprise_announcement",
                    {"company_name": company_name},
                ),
                (
                    "research_reports",
                    "get_enterprise_research_report",
                    {"company_name": company_name},
                ),
                (
                    "credit_line",
                    "get_enterprise_credit_line",
                    {"company_name": company_name, **cc_arg, "page_size": 5},
                ),
                (
                    "bond_holders",
                    "get_enterprise_bondHolder",
                    {"company_name": company_name, "page_size": 5},
                ),
            ]
        )

    # 2d. Identify up to 2 unique key persons (actual controller + legal rep)
    key_person_targets: list[tuple[str, str]] = []
    seen_pnames: set[str] = set()
    ctrl_data = (
        (raw.get("controller") or {}).get("数据")
        if is_success_envelope(raw.get("controller"))
        else {}
    )
    ac_name = clean_str(((ctrl_data or {}).get("实际控制人") or {}).get("姓名"))
    ac_type = clean_str(((ctrl_data or {}).get("实际控制人") or {}).get("类型"))
    basic_data = (
        (raw.get("basic") or {}).get("数据")
        if is_success_envelope(raw.get("basic"))
        else {}
    )
    lr_name = clean_str((basic_data or {}).get("法人"))

    if ac_name and ("自然人" in ac_type or len(ac_name) <= 4):
        seen_pnames.add(ac_name)
        role_lbl = "实际控制人兼法定代表人" if ac_name == lr_name else "实际控制人"
        key_person_targets.append((ac_name, role_lbl))
    if lr_name and lr_name not in seen_pnames and len(lr_name) <= 4:
        seen_pnames.add(lr_name)
        key_person_targets.append((lr_name, "法定代表人"))

    for idx, (pname, _) in enumerate(key_person_targets):
        stage2_jobs.append(
            (
                f"person_search::{idx}",
                "search_person_by_name",
                {"keyword": pname, "page_size": 20},
            )
        )

    person_search_results: dict[int, Any] = {}
    if stage2_jobs:
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {
                pool.submit(_safe_call, disp, alias, args, records): key
                for key, alias, args in stage2_jobs
            }
            for fut, key in futs.items():
                check_cancel()
                val = fut.result()
                if key.startswith("risk_drill::"):
                    raw["risk_drills"][key.split("::", 1)[1]] = val
                elif key.startswith("person_search::"):
                    person_search_results[int(key.split("::", 1)[1])] = val
                else:
                    raw[key] = val

    # Stage 2e: fetch person_basic + person_enterprise_relations for uniquely matched key persons
    person_detail_jobs: list[tuple[str, str, dict[str, Any]]] = []
    person_entries: list[dict[str, Any]] = []
    for idx, (pname, role_lbl) in enumerate(key_person_targets):
        p_res = person_search_results.get(idx)
        cands = (
            ((p_res.get("数据") or {}).get("匹配列表") or [])
            if is_success_envelope(p_res)
            else []
        )
        picked = _pick_person_candidate(cands, company_name)
        pno = clean_str(picked.get("编号")) if isinstance(picked, dict) else ""
        entry = {
            "name": pname,
            "role": role_lbl,
            "person_no": pno,
            "search_pick": picked or {},
            "basic": None,
            "relations": None,
        }
        person_entries.append(entry)
        if pno:
            person_detail_jobs.append(
                (f"pbasic::{idx}", "get_person_basic", {"person_no": pno})
            )
            person_detail_jobs.append(
                (
                    f"prel::{idx}",
                    "get_person_enterprise_relations",
                    {"person_no": pno, "page_size": 20},
                )
            )

    if person_detail_jobs:
        with ThreadPoolExecutor(max_workers=4) as pool:
            futs = {
                pool.submit(_safe_call, disp, alias, args, records): key
                for key, alias, args in person_detail_jobs
            }
            for fut, key in futs.items():
                check_cancel()
                kind, idx_s = key.split("::", 1)
                idx = int(idx_s)
                if kind == "pbasic":
                    person_entries[idx]["basic"] = fut.result()
                else:
                    person_entries[idx]["relations"] = fut.result()
    raw["persons"] = person_entries

    check_cancel()

    # Build deterministic structured profile and compact editorial artifacts
    scope = {
        "company_name": company_name,
        "credit_code": credit_code,
        "depth": depth,
        "as_of": as_of,
        "collected_at": collected_at,
    }
    profile_data = build_profile_data(raw, scope=scope)
    editorial_input, editorial_template = build_editorial_artifacts(profile_data)

    work_dir.mkdir(parents=True, exist_ok=True)
    (work_dir / "profile_data.json").write_text(
        json.dumps(profile_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work_dir / "editorial_input.json").write_text(
        json.dumps(editorial_input, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work_dir / "editorial.template.json").write_text(
        json.dumps(editorial_template, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (work_dir / "取数记录.json").write_text(
        json.dumps({"scope": scope, "calls": records}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    ok_calls = sum(1 for r in records if r["ok"])
    return {
        "scope": profile_data["scope"],
        "materials": {
            "editorial_input": "editorial_input.json",
            "editorial_template": "editorial.template.json",
            "profile_data": "profile_data.json",
            "fetch_log": "取数记录.json",
        },
        "summary": {
            "total_calls": len(records),
            "success_calls": ok_calls,
            "redline_hit_count": profile_data["risk"]["redline_hit_count"],
            "negative_opinion_count": profile_data["opinions"]["negative_count"],
            "shareholders_mode": profile_data["ownership"]["shareholders_mode"],
            "value_score": profile_data["score"].get("value_score"),
            "tech_score": profile_data["score"].get("tech_score"),
        },
    }
