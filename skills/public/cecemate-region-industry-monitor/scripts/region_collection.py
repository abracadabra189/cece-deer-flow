"""Nine-stage programmatic data collector for region-industry monitoring reports."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import re
import threading
from typing import Any, Callable

from region_brief import build_materials
from region_checks import run_checks
from region_client import UpstreamDispatcher
from report_data import (
    RECORDS,
    extract,
    extract_companies,
    extract_enterprise_tags_list,
    extract_financing_events,
    extract_investors,
    extract_opinions,
    extract_policies,
    extract_portrait,
    extract_region_from_address,
    extract_search_pages,
    extract_tree,
    format_region_fullname,
    module_for,
    query_hash,
    read_json,
    rebuild,
    select_core_segment_rows,
    unwrap,
    write_json,
)

MUNICIPALITY_CODES = {"110000", "120000", "310000", "500000"}
_CAPITAL_PRIORITY_TAGS = ("A股上市", "上市", "新三板", "发债", "私募", "创投", "小巨人", "单项冠军")


class NeedsClarification(Exception):
    """Raised when region or industry cannot be uniquely resolved under narrow auto-pass rules."""

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(payload.get("message") or "scope requires clarification")
        self.payload = payload


def _region_level_from_code(code: str, raw_level: str | None = None) -> str:
    if code in MUNICIPALITY_CODES:
        return "直辖市"
    if raw_level:
        if "省" in raw_level:
            return "省级"
        if "市" in raw_level:
            return "市级"
        if "区" in raw_level or "县" in raw_level:
            return "区县级"
    if code.endswith("0000"):
        return "省级"
    if code.endswith("00"):
        return "市级"
    return "区县级"


def contrast_params_for(region_code: str, region_level: str) -> tuple[str, str]:
    """Return Chinese (contrast_type, contrast_range) verified against 2026-12-07 MCP schema."""
    if region_code in MUNICIPALITY_CODES:
        return ("城市级", "全国")
    if region_level == "省级":
        return ("省级", "全国")
    if region_level == "市级":
        return ("城市级", "全国")
    return ("区县级", "全国")


def _extract_xhicc_root_from_code(code: str) -> str | None:
    if code.startswith("XHICC"):
        return code
    if code.startswith("xh_") and len(code) >= 9 and code[3:9].isdigit():
        return "XHICC" + code[3:9]
    return None


class QueryRunner:
    """Thread-safe, idempotent query executor backed by 取数记录.json and evidence/."""

    def __init__(
        self,
        work_dir: Path,
        scope: dict[str, Any],
        dispatcher: Any,
        check_cancel: Callable[[], None],
    ) -> None:
        self.work_dir = work_dir
        self.dispatcher = dispatcher
        self.check_cancel = check_cancel
        self._lock = threading.Lock()
        self.records_path = work_dir / RECORDS
        if self.records_path.exists():
            self.journal = read_json(self.records_path)
            self.journal["scope"] = scope
        else:
            self.journal = {"scope": scope, "queries": []}
        self._by_id: dict[str, dict[str, Any]] = {
            r["id"]: r for r in self.journal.get("queries", [])
        }

    def call(
        self,
        alias: str,
        arguments: dict[str, Any],
        *,
        module: str | None = None,
    ) -> tuple[dict[str, Any] | None, str | None]:
        """Execute or replay an allowlisted MCP tool; returns (unwrapped_response, error_msg)."""
        self.check_cancel()
        qid = query_hash(alias, arguments)
        with self._lock:
            existing = self._by_id.get(qid)
            if existing and existing.get("snapshot") and not existing.get("issue"):
                raw = read_json(self.work_dir / existing["snapshot"])
                return unwrap(raw), None

        mod = module or module_for(alias)
        record: dict[str, Any] = {
            "id": qid,
            "module": mod,
            "tool": alias,
            "arguments": arguments,
            "collected_at": datetime.now(timezone.utc).isoformat(),
            "source": None,
        }
        try:
            raw = self.dispatcher.call(alias, arguments)
            snap_rel = f"evidence/{qid}.raw.json"
            write_json(self.work_dir / snap_rel, raw)
            record["snapshot"] = snap_rel
            unwrapped = unwrap(raw)
            extracted = extract(alias, unwrapped)
            data_rel = f"evidence/{qid}.data.json"
            write_json(self.work_dir / data_rel, extracted)
            record["extracted"] = data_rel
            error = None
        except Exception as exc:
            unwrapped = None
            error = str(exc)
            record["issue"] = error

        with self._lock:
            self._by_id[qid] = record
            self.journal["queries"] = list(self._by_id.values())
            write_json(self.records_path, self.journal)
        return unwrapped, error

    def finalize(self) -> None:
        with self._lock:
            write_json(self.records_path, self.journal)
            rebuild(self.work_dir, self.journal)


def inspect_scope(dispatcher: Any, region: str, industry: str) -> dict[str, Any]:
    """Read-only four-tier scope resolver for LLM-driven disambiguation without hardcoded dictionaries."""
    region_kw = (region or "").strip()
    industry_kw = (industry or "").strip()

    # 1. Region inspection
    raw_reg = unwrap(dispatcher.call("search_region_by_name", {"keyword": region_kw}))
    tree = (raw_reg.get("数据") or {}).get("树") or []
    exact_reg = [n for n in tree if str(n.get("名称") or "").strip() == region_kw]
    region_result: dict[str, Any] = {"query": region_kw, "status": "not_found", "selected": None, "candidates": []}

    if len(exact_reg) == 1:
        chosen = exact_reg[0]
        rcode = str(chosen.get("代码") or "")
        region_result.update(
            status="unique",
            selected={
                "code": rcode,
                "name": str(chosen.get("名称") or region_kw),
                "level": _region_level_from_code(rcode, chosen.get("等级")),
            },
        )
    elif len(exact_reg) > 1:
        region_result.update(
            status="ambiguous",
            candidates=[
                {
                    "code": str(n.get("代码") or ""),
                    "name": str(n.get("名称") or ""),
                    "level": str(n.get("等级") or ""),
                    "path": str(n.get("全称") or n.get("名称") or ""),
                }
                for n in exact_reg[:5]
            ],
        )
    elif tree:
        region_result.update(
            status="ambiguous",
            candidates=[
                {
                    "code": str(n.get("代码") or ""),
                    "name": str(n.get("名称") or ""),
                    "level": str(n.get("等级") or ""),
                    "path": str(n.get("全称") or n.get("名称") or ""),
                }
                for n in tree[:5]
            ],
        )
    else:
        raw_park = unwrap(dispatcher.call("search_park_by_name", {"keyword": region_kw}))
        p_area = raw_park.get("所属区域") or (raw_park.get("数据") or {}).get("所属区域")
        if p_area:
            raw_reg2 = unwrap(dispatcher.call("search_region_by_name", {"keyword": str(p_area)}))
            tree2 = (raw_reg2.get("数据") or {}).get("树") or []
            if len(tree2) == 1:
                rcode = str(tree2[0].get("代码") or "")
                region_result.update(
                    status="unique",
                    selected={
                        "code": rcode,
                        "name": str(tree2[0].get("名称") or p_area),
                        "level": _region_level_from_code(rcode, tree2[0].get("等级")),
                        "park_name": region_kw,
                    },
                )

    # 2. Industry inspection (four-tier funnel: XHICC L1 root strictly supersedes xh_ child nodes)
    raw_ind = unwrap(
        dispatcher.call(
            "search_industry_by_name",
            {"keyword": industry_kw, "industry_type": "SELECTED"},
        )
    )
    matches = raw_ind.get("匹配列表") or (raw_ind.get("数据") or {}).get("匹配列表") or []
    selected = [m for m in matches if str(m.get("产业体系") or "").upper() == "SELECTED"]

    # Tier 1: XHICC level-1 root nodes (code == root_category, level == 1, startswith XHICC)
    all_xhicc_roots = [
        m
        for m in selected
        if str(m.get("产业编码") or "").startswith("XHICC")
        and str(m.get("产业编码") or "") == str(m.get("根类目") or "")
        and str(m.get("级别") or "") == "1"
    ]
    exact_xhicc_roots = [
        m for m in all_xhicc_roots if str(m.get("产业名称") or "").strip() == industry_kw
    ]

    industry_result: dict[str, Any] = {
        "query": industry_kw,
        "status": "not_found",
        "selected": None,
        "candidates": [],
    }

    if len(exact_xhicc_roots) == 1:
        chosen = exact_xhicc_roots[0]
        industry_result.update(
            status="unique",
            selected={
                "code": str(chosen["产业编码"]),
                "name": str(chosen["产业名称"]),
                "type": "SELECTED",
                "path": str(chosen.get("所属路径") or ""),
                "is_custom_chain": False,
            },
        )
    elif len(exact_xhicc_roots) > 1:
        # Tier 2: multiple distinct XHICC L1 roots
        industry_result.update(
            status="ambiguous",
            candidates=[
                {
                    "code": str(m.get("产业编码") or ""),
                    "name": str(m.get("产业名称") or ""),
                    "type": "SELECTED",
                    "level": "1",
                    "path": str(m.get("所属路径") or ""),
                    "is_root": True,
                    "label": f"{m.get('产业名称')}（{m.get('所属路径')}，一级主链）",
                }
                for m in exact_xhicc_roots[:5]
            ],
        )
    elif len(all_xhicc_roots) == 1:
        # Single L1 XHICC root returned (e.g. slight naming variation) -> unique
        chosen = all_xhicc_roots[0]
        industry_result.update(
            status="unique",
            selected={
                "code": str(chosen["产业编码"]),
                "name": str(chosen["产业名称"]),
                "type": "SELECTED",
                "path": str(chosen.get("所属路径") or ""),
                "is_custom_chain": False,
            },
        )
    elif len(all_xhicc_roots) > 1:
        industry_result.update(
            status="ambiguous",
            candidates=[
                {
                    "code": str(m.get("产业编码") or ""),
                    "name": str(m.get("产业名称") or ""),
                    "type": "SELECTED",
                    "level": "1",
                    "path": str(m.get("所属路径") or ""),
                    "is_root": True,
                    "label": f"{m.get('产业名称')}（{m.get('所属路径')}，一级主链）",
                }
                for m in all_xhicc_roots[:5]
            ],
        )
    else:
        # Tier 3: no XHICC L1 root -> check custom chain root (dz_) or deduplicated child nodes by root chain
        dz_roots = [
            m
            for m in selected
            if str(m.get("产业编码") or "").startswith("dz_")
            and str(m.get("产业名称") or "").strip() == industry_kw
        ]
        recovered = None
        if dz_roots:
            for m in selected:
                rec = _extract_xhicc_root_from_code(str(m.get("产业编码") or ""))
                if rec and str(m.get("产业名称") or "").strip() == industry_kw:
                    recovered = rec
                    break
        if recovered:
            industry_result.update(
                status="unique",
                selected={
                    "code": recovered,
                    "name": industry_kw,
                    "type": "SELECTED",
                    "path": industry_kw,
                    "is_custom_chain": False,
                },
            )
        elif len(dz_roots) == 1:
            chosen = dz_roots[0]
            industry_result.update(
                status="unique",
                selected={
                    "code": str(chosen["产业编码"]),
                    "name": str(chosen["产业名称"]),
                    "type": "SELECTED",
                    "path": str(chosen.get("所属路径") or ""),
                    "is_custom_chain": True,
                },
            )
        elif selected or matches:
            # Deduplicate child nodes by root chain so user chooses business scope, not duplicate internal codes
            seen_roots: set[str] = set()
            deduped: list[dict[str, Any]] = []
            for m in selected or matches:
                root_key = str(m.get("根类目") or m.get("所属路径") or m.get("产业编码") or "")
                if root_key in seen_roots:
                    continue
                seen_roots.add(root_key)
                deduped.append(
                    {
                        "code": str(m.get("产业编码") or ""),
                        "name": str(m.get("产业名称") or ""),
                        "type": str(m.get("产业体系") or "SELECTED"),
                        "level": str(m.get("级别") or ""),
                        "path": str(m.get("所属路径") or ""),
                        "is_root": False,
                        "label": f"{m.get('产业名称')}（{m.get('所属路径')}）",
                    }
                )
                if len(deduped) >= 5:
                    break
            industry_result.update(status="ambiguous", candidates=deduped)
        # Tier 4: empty -> status remains "not_found"

    overall = "unique" if (region_result["status"] == "unique" and industry_result["status"] == "unique") else (
        "not_found"
        if (region_result["status"] == "not_found" or industry_result["status"] == "not_found")
        else "ambiguous"
    )
    out: dict[str, Any] = {
        "status": overall,
        "region": region_result,
        "industry": industry_result,
    }
    if overall == "unique":
        rs = region_result["selected"]
        is_ = industry_result["selected"]
        out["submit_args"] = {
            "region": rs["name"],
            "region_code": rs["code"],
            "industry": is_["name"],
            "industry_code": is_["code"],
            "industry_type": is_["type"],
        }
    return out


def _province_code_of(region_code: str) -> str:
    rc = str(region_code or "").strip()
    return rc[:2] + "0000" if len(rc) == 6 and rc.isdigit() else ""


def resolve_scope(dispatcher: Any, params: dict[str, Any]) -> dict[str, Any]:
    """Narrow auto-pass disambiguation for region and industry."""
    as_of = params.get("as_of") or date.today().isoformat()
    region_kw = (params.get("region") or "").strip()
    industry_kw = (params.get("industry") or "").strip()
    region_code = (params.get("region_code") or "").strip()
    industry_code = (params.get("industry_code") or "").strip()
    industry_type = (params.get("industry_type") or "SELECTED").strip().upper()

    if region_code and industry_code:
        region_level = _region_level_from_code(region_code, params.get("region_level"))
        return {
            "region_name": region_kw,
            "full_region_name": format_region_fullname(region_kw, params.get("full_region_name"), region_code),
            "region_code": region_code,
            "province_code": _province_code_of(region_code),
            "region_level": region_level,
            "park_name": None,
            "industry_name": industry_kw,
            "industry_code": industry_code,
            "industry_type": industry_type,
            "is_custom_chain": industry_code.startswith("dz_"),
            "as_of": as_of,
            "drilldown_level": None,
            "parallel_nodes": [],
        }

    inspected = inspect_scope(dispatcher, region_kw, industry_kw)
    reg = inspected["region"]
    ind = inspected["industry"]

    if not region_code:
        if reg["status"] != "unique":
            raise NeedsClarification(
                {
                    "field": "region",
                    "message": f"地区「{region_kw}」需要确认，请从候选行政区中选择：",
                    "candidates": reg["candidates"],
                }
            )
        region_code = reg["selected"]["code"]
        region_name = reg["selected"]["name"]
        region_level = reg["selected"]["level"]
        park_name = reg["selected"].get("park_name")
    else:
        region_name = region_kw
        region_level = _region_level_from_code(region_code, params.get("region_level"))
        park_name = None

    if not industry_code:
        if ind["status"] != "unique":
            raise NeedsClarification(
                {
                    "field": "industry",
                    "message": f"产业「{industry_kw}」未唯一命中行业洞察新华产业链根节点，请从候选中选择目标产业口径：",
                    "candidates": ind["candidates"],
                }
            )
        industry_code = ind["selected"]["code"]
        industry_name = ind["selected"]["name"]
        industry_type = ind["selected"]["type"]
        is_custom_chain = bool(ind["selected"].get("is_custom_chain"))
    else:
        industry_name = industry_kw
        is_custom_chain = industry_code.startswith("dz_")

    return {
        "region_name": region_name,
        "full_region_name": format_region_fullname(region_name, None, region_code),
        "region_code": region_code,
        "province_code": _province_code_of(region_code),
        "region_level": region_level,
        "park_name": park_name,
        "industry_name": industry_name,
        "industry_code": industry_code,
        "industry_type": industry_type,
        "is_custom_chain": is_custom_chain,
        "as_of": as_of,
        "drilldown_level": None,
        "parallel_nodes": [],
    }


def _select_benchmark_peers(
    ranking_rows: list[dict[str, Any]],
    local_code: str,
    local_score: float | None,
    requested_names: list[str] | None = None,
    max_peers: int = 4,
) -> list[dict[str, Any]]:
    """Select 3-7 comparable peers (default top 4 closest by score, excluding self)."""
    others = [
        r for r in ranking_rows if str(r.get("区域代码") or "") != local_code
    ]
    if requested_names:
        picked = [
            r
            for r in others
            if any(
                req in str(r.get("区域名称") or "") or req in str(r.get("地区全称") or "")
                for req in requested_names
            )
        ]
        if picked:
            if len(picked) >= max_peers:
                return picked[:max_peers]
            picked_codes = {str(r.get("区域代码") or "") for r in picked}
            rem = [r for r in others if str(r.get("区域代码") or "") not in picked_codes]
            if isinstance(local_score, (int, float)):
                rem.sort(key=lambda r: abs(float(r.get("产业综合得分") or 0.0) - float(local_score)))
            return (picked + rem)[:max_peers]

    if isinstance(local_score, (int, float)):
        scored = sorted(
            others,
            key=lambda r: abs(float(r.get("产业综合得分") or 0.0) - float(local_score)),
        )
        return scored[:max_peers]
    return others[:max_peers]


def _pick_opinion_companies(companies: list[dict[str, Any]], limit: int = 6) -> list[dict[str, Any]]:
    """Zip Ch5(3) priority: listed / bond / PEVC / qualified enterprises first."""
    def score_company(c: dict[str, Any]) -> tuple[int, float]:
        quals = " ".join(c.get("qualifications") or [])
        prio = sum(1 for kw in _CAPITAL_PRIORITY_TAGS if kw in quals)
        vscore = float(c.get("value_score") or 0.0)
        return (prio, vscore)

    ranked = sorted(companies, key=score_company, reverse=True)
    return ranked[:limit]


def _dedup_opinions(items: list[dict[str, Any]], limit: int = 10, max_per_company: int = 2) -> list[dict[str, Any]]:
    """Mod 22: Deduplicate by title, sort by publish date descending (priority tie-break), max 2 per company, cap 8-10."""
    by_title: dict[str, dict[str, Any]] = {}
    for item in items:
        key = str(item.get("title") or "").strip()
        if not key:
            continue
        prev = by_title.get(key)
        if prev is None or str(item.get("date") or "") > str(prev.get("date") or ""):
            by_title[key] = item
    ordered = sorted(
        by_title.values(),
        key=lambda x: (
            str(x.get("date") or ""),
            int(x.get("priority_score") or 0),
        ),
        reverse=True,
    )
    selected: list[dict[str, Any]] = []
    company_counts: dict[str, int] = {}
    for item in ordered:
        comp = str(item.get("company") or "").strip()
        if comp:
            if company_counts.get(comp, 0) >= max_per_company:
                continue
            company_counts[comp] = company_counts.get(comp, 0) + 1
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def run_collection(
    work_dir: Path,
    params: dict[str, Any],
    check_cancel: Callable[[], None],
    *,
    dispatcher: Any | None = None,
) -> dict[str, Any]:
    """Execute full 9-stage region-industry collection into work_dir and return receipt."""
    check_cancel()
    disp = dispatcher or UpstreamDispatcher()
    scope = resolve_scope(disp, params)
    check_cancel()

    runner = QueryRunner(work_dir, scope, disp, check_cancel)
    rc = scope["region_code"]
    ic = scope["industry_code"]
    it = scope["industry_type"]
    as_of_date = date.fromisoformat(scope["as_of"])
    one_year_ago = (as_of_date - timedelta(days=365)).isoformat()
    two_years_ago = (as_of_date - timedelta(days=730)).isoformat()
    cur_year = str(as_of_date.year)
    start_trend_year = str(max(2016, as_of_date.year - 4))
    prov_code = scope.get("province_code") or _province_code_of(rc)

    # Stage 1 & 2: Basic + Chain Tree (parallel)
    stage1_tasks: dict[str, tuple[str, dict[str, Any], str]] = {
        "detail": ("get_industry_detail", {"industry_code": ic, "industry_type": it, "region_code": rc}, "basic"),
        "eval": ("get_industry_evaluation", {"industry_code": ic, "industry_type": it, "region_code": rc}, "basic"),
        "portrait_local": ("get_industry_company_portrait", {"industry_code": ic, "industry_type": it, "region_code": rc, "park_top_n": 10, "scale_years": 12}, "basic"),
        "portrait_nat": ("get_industry_company_portrait", {"industry_code": ic, "industry_type": it, "park_top_n": 10, "scale_years": 12}, "basic"),
        "innov_local": ("get_industry_innovation", {"industry_code": ic, "industry_type": it, "region_code": rc}, "basic"),
        "innov_nat": ("get_industry_innovation", {"industry_code": ic, "industry_type": it}, "basic"),
        "listed_fin": ("get_industry_listed_financial", {"industry_code": ic, "industry_type": it, "region_code": rc}, "basic"),
        "tree_local": ("get_industry_chain_tree", {"root_code": ic, "industry_type": it, "region_code": rc, "depth": 4}, "chain"),
        "tree_nat": ("get_industry_chain_tree", {"root_code": ic, "industry_type": it, "depth": 4}, "chain"),
        "node_contrast": ("get_industry_score_node_contrast", {"industry_code": ic, "industry_type": it, "region_code": rc, "contrast_range": "TREE", "top_n": 20}, "chain"),
    }
    # G4: Fetch provincial baseline when local region is sub-provincial (city / district)
    if prov_code and prov_code != rc:
        stage1_tasks["portrait_prov"] = (
            "get_industry_company_portrait",
            {"industry_code": ic, "industry_type": it, "region_code": prov_code, "park_top_n": 10, "scale_years": 12},
            "basic",
        )
        stage1_tasks["tree_prov"] = (
            "get_industry_chain_tree",
            {"root_code": ic, "industry_type": it, "region_code": prov_code, "depth": 4},
            "chain",
        )
    # 1209(3): For district-level reports, also fetch parent city portrait so Ch3(2) shows all districts in the city
    city_code: str | None = None
    if scope.get("region_level") in ("区县", "区县级") and len(rc) == 6:
        city_code = f"{rc[:2]}0000" if f"{rc[:2]}0000" in MUNICIPALITY_CODES else f"{rc[:4]}00"
        if city_code != prov_code and city_code != rc:
            stage1_tasks["portrait_city"] = (
                "get_industry_company_portrait",
                {"industry_code": ic, "industry_type": it, "region_code": city_code, "park_top_n": 10, "scale_years": 12},
                "basic",
            )

    # Stage 3, 4, 5, 6 independent calls can also run concurrently
    ctype, crange = contrast_params_for(rc, scope["region_level"])
    stage1_tasks["region_contrast"] = (
        "get_industry_score_region_contrast",
        {
            "industry_code": ic,
            "industry_type": it,
            "region_code": rc,
            "contrast_type": ctype,
            "contrast_range": crange,
            "top_n": 20,
        },
        "comparison",
    )
    if params.get("mode", "full") != "quick":
        stage1_tasks["fin_overview"] = (
            "get_industry_financing_overview",
            {"industry_codes": [ic], "industry_type": it, "region_code": rc, "year": cur_year},
            "financing",
        )
        stage1_tasks["fin_trend"] = (
            "get_industry_financing_trend",
            {
                "industry_codes": [ic],
                "industry_type": it,
                "region_code": rc,
                "year_range": {"start_year": start_trend_year, "end_year": cur_year},
                "financing_type": "创投融资",
            },
            "financing",
        )
        stage1_tasks["fin_events_vc"] = (
            "get_industry_financing_events",
            {
                "industry_codes": [ic],
                "industry_type": it,
                "region_code": rc,
                "financing_type": "创投融资",
                "date_range": {"start_date": f"{cur_year}-01-01", "end_date": scope["as_of"]},
                "sort_by": "融资日期",
                "sort_desc": True,
                "page": 1,
                "page_size": 10,
            },
            "financing",
        )
        stage1_tasks["investors"] = (
            "get_industry_investors",
            {
                "industry_code": ic,
                "industry_type": it,
                # Mod 16: National scope (no region_code), sorted by 2026 event count descending
                "date_range": {"start_date": f"{cur_year}-01-01", "end_date": scope["as_of"]},
                "sort_by": "投资事件数",
                "sort_order": "降序",
                "page": 1,
                "page_size": 10,
            },
            "financing",
        )
        stage1_tasks["policy_local"] = (
            "get_industry_policy_list",
            {
                "industry_code": ic,
                "industry_type": it,
                "region_code": rc,
                "date_range": {"startDate": two_years_ago, "endDate": scope["as_of"]},
                "page_size": 20,
            },
            "policy",
        )
        stage1_tasks["policy_nat"] = (
            "get_industry_policy_list",
            {
                "industry_code": ic,
                "industry_type": it,
                "levels": ["国家级"],
                "date_range": {"startDate": two_years_ago, "endDate": scope["as_of"]},
                "page_size": 20,
            },
            "policy",
        )
        stage1_tasks["companies"] = (
            "find_companies",
            {
                "region_codes": [rc],
                "industry_codes": [ic],
                "industry_type": it,
                "sort_by": "INDUSTRY_RELEVANCE_1",
                "sort_order": "DESC",
                "page": 1,
                "page_size": 50,
            },
            "companies",
        )

    results: dict[str, dict[str, Any] | None] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        future_map = {
            pool.submit(runner.call, alias, args, module=mod): key
            for key, (alias, args, mod) in stage1_tasks.items()
        }
        for fut in as_completed(future_map):
            check_cancel()
            key = future_map[fut]
            resp, _err = fut.result()
            results[key] = resp

    def data_of(key: str) -> dict[str, Any]:
        r = results.get(key)
        if not isinstance(r, dict):
            return {}
        d = r.get("数据")
        return d if isinstance(d, dict) else {}

    portrait_local = extract_portrait(data_of("portrait_local")) if data_of("portrait_local") else {}
    portrait_prov = (
        extract_portrait(data_of("portrait_prov"))
        if data_of("portrait_prov")
        else portrait_local
    )
    portrait_city = (
        extract_portrait(data_of("portrait_city"))
        if data_of("portrait_city")
        else (portrait_prov if (city_code and city_code == prov_code and portrait_prov) else {})
    )
    portrait_nat = extract_portrait(data_of("portrait_nat")) if data_of("portrait_nat") else {}
    evaluation = data_of("eval")
    tree_local = extract_tree(data_of("tree_local")) if data_of("tree_local").get("产业树") else {}
    tree_prov = (
        extract_tree(data_of("tree_prov"))
        if data_of("tree_prov").get("产业树")
        else tree_local
    )
    tree_nat = extract_tree(data_of("tree_nat")) if data_of("tree_nat").get("产业树") else {}

    # Root empty -> automatic drilldown up to L2 (path_length 2 -> 3), never sum parallel nodes
    if not portrait_local.get("company_total") and not evaluation.get("评分维度明细"):
        tree_nodes = tree_local.get("nodes") or []
        drill_found = False
        for target_plen, label in ((2, "L1"), (3, "L2")):
            candidates = [n for n in tree_nodes if n.get("path_length") == target_plen and n.get("产业编码")]
            parallel_results = []
            for node in candidates[:10]:
                sub_p, _ = runner.call(
                    "get_industry_company_portrait",
                    {"industry_code": node["产业编码"], "industry_type": it, "region_code": rc},
                    module="basic",
                )
                sub_data = (sub_p or {}).get("数据") if isinstance(sub_p, dict) else None
                if isinstance(sub_data, dict):
                    ep = extract_portrait(sub_data)
                    if ep.get("company_total"):
                        parallel_results.append(
                            {
                                "code": node["产业编码"],
                                "name": node.get("节点名称"),
                                "company_total": ep["company_total"],
                            }
                        )
            if parallel_results:
                scope["drilldown_level"] = label
                scope["parallel_nodes"] = parallel_results
                drill_found = True
                break
        if not drill_found:
            runner.finalize()
            raise ValueError(
                f"产业「{scope['industry_name']}」在「{scope['region_name']}」根节点及下钻至 L2 均无有效数据"
            )

    # Stage 7: Benchmark peer absolute-metric reruns + Mod 6 sub-region grades + Mod 20 5-region node contrast
    region_contrast = data_of("region_contrast")
    ranking_rows = region_contrast.get("对比结果") or []
    # Refine scope full_region_name from contrast results if present (G3)
    for row in ranking_rows:
        if str(row.get("区域代码") or "") == rc and row.get("地区全称"):
            scope["full_region_name"] = format_region_fullname(
                scope["region_name"], row.get("地区全称"), rc
            )
            break

    comp_dim = next((d for d in (evaluation.get("评分维度明细") or []) if d.get("维度") == "综合"), {})
    local_score = comp_dim.get("评分")
    selected_peers = _select_benchmark_peers(
        ranking_rows, rc, local_score, params.get("benchmark_regions"), max_peers=4
    )

    # Pre-compute G5 core segment & subnode codes for Mod 20 5-region node contrast
    core_segment_rows = select_core_segment_rows(tree_local.get("tree"), max_rows=20)
    core_node_codes: list[str] = []
    for row in core_segment_rows:
        ncode = str(row.get("node_code") or "")
        if ncode and ncode not in core_node_codes:
            core_node_codes.append(ncode)

    # Mod 6 + 1209(3): Sub-region codes (top 10) for fetching exact grade & 3-level fullname
    sub_dist_source = (
        (portrait_city.get("region_distribution") or [])
        if scope.get("region_level") in ("区县", "区县级") and portrait_city
        else (portrait_local.get("region_distribution") or [])
    )
    sub_reg_codes = [
        str(r.get("行政区划代码") or r.get("区域代码") or "")
        for r in sub_dist_source[:10]
        if isinstance(r, dict) and (r.get("行政区划代码") or r.get("区域代码"))
    ]
    sub_ctype = "城市级" if scope.get("region_level") == "省级" else "区县级"

    sub_region_contrast: list[dict[str, Any]] = []
    node_scores_by_region: dict[str, dict[str, dict[str, Any]]] = {}
    benchmark_peers: list[dict[str, Any]] = []

    if params.get("mode", "full") != "quick":
        peer_jobs: list[tuple[str, str, str, dict[str, Any], str]] = []
        if sub_reg_codes:
            peer_jobs.append(
                (
                    "_sub_regions",
                    "sub_contrast",
                    "get_industry_score_region_contrast",
                    {
                        "industry_code": ic,
                        "industry_type": it,
                        "contrast_type": sub_ctype,
                        "contrast_range": "全国",
                        "focus_region_codes": sub_reg_codes[:10],
                        "top_n": 10,
                    },
                    "comparison",
                )
            )

        # Mod 20: Local + 4 peer regions node contrast in batches of 10 focus_industry_codes
        all_node_target_codes = [rc] + [
            str(p.get("区域代码") or "") for p in selected_peers if p.get("区域代码")
        ]
        if core_node_codes:
            for target_rc in all_node_target_codes:
                for b_idx in range(0, len(core_node_codes), 10):
                    batch = core_node_codes[b_idx : b_idx + 10]
                    peer_jobs.append(
                        (
                            target_rc,
                            f"node_batch_{b_idx}",
                            "get_industry_score_node_contrast",
                            {
                                "industry_code": ic,
                                "industry_type": it,
                                "region_code": target_rc,
                                "contrast_range": "TREE",
                                "focus_industry_codes": batch,
                                "top_n": 10,
                            },
                            "comparison",
                        )
                    )

        for p in selected_peers:
            pcode = str(p.get("区域代码") or "")
            if not pcode:
                continue
            peer_jobs.append((pcode, "portrait", "get_industry_company_portrait", {"industry_code": ic, "industry_type": it, "region_code": pcode}, "comparison"))
            peer_jobs.append((pcode, "innov", "get_industry_innovation", {"industry_code": ic, "industry_type": it, "region_code": pcode}, "comparison"))
            peer_jobs.append((pcode, "policy", "get_industry_policy_list", {"industry_code": ic, "industry_type": it, "region_code": pcode, "date_range": {"startDate": two_years_ago, "endDate": scope["as_of"]}, "page_size": 20}, "comparison"))

        peer_raw: dict[str, dict[str, Any]] = {}
        if peer_jobs:
            with ThreadPoolExecutor(max_workers=4) as pool:
                fmap = {
                    pool.submit(runner.call, alias, args, module=mod): (pcode, kind)
                    for pcode, kind, alias, args, mod in peer_jobs
                }
                for fut in as_completed(fmap):
                    check_cancel()
                    pcode, kind = fmap[fut]
                    resp, _ = fut.result()
                    rdata = (resp or {}).get("数据") if isinstance(resp, dict) else {}
                    if kind == "sub_contrast" and isinstance(rdata, dict):
                        sub_region_contrast = rdata.get("对比结果") or []
                    elif kind.startswith("node_batch_") and isinstance(rdata, dict):
                        rmap = node_scores_by_region.setdefault(pcode, {})
                        for nrow in rdata.get("对比结果") or []:
                            if not isinstance(nrow, dict):
                                continue
                            nc = str(nrow.get("产业编码") or "")
                            if nc:
                                rmap[nc] = {
                                    "score": nrow.get("产业综合得分"),
                                    "grade": nrow.get("产业等级"),
                                }
                    else:
                        peer_raw.setdefault(pcode, {})[kind] = rdata

        for p in selected_peers:
            pcode = str(p.get("区域代码") or "")
            pr = peer_raw.get(pcode, {})
            pp = extract_portrait(pr["portrait"]) if isinstance(pr.get("portrait"), dict) and pr["portrait"] else {}
            qmap = {q["name"]: q.get("count") for q in (pp.get("quality_entities") or [])}
            pinnov = pr.get("innov") if isinstance(pr.get("innov"), dict) else {}
            ppol = pr.get("policy") if isinstance(pr.get("policy"), dict) else {}
            pol_total = (ppol.get("分页") or {}).get("总条数") or len(ppol.get("政策列表") or [])
            benchmark_peers.append(
                {
                    "region_code": pcode,
                    "region_name": format_region_fullname(p.get("区域名称"), p.get("地区全称"), pcode),
                    "short_name": p.get("区域名称") or p.get("地区全称"),
                    "score": p.get("产业综合得分"),
                    "grade": p.get("产业等级"),
                    "national_rank": p.get("全国排名"),
                    "company_total": pp.get("company_total"),
                    "pevc": qmap.get("私募创投企业"),
                    "high_tech": qmap.get("高新技术企业"),
                    "tech_sme": qmap.get("科技型中小企业"),
                    "specialized_sme": qmap.get("专精特新中小企业"),
                    "little_giant": qmap.get("专精特新小巨人"),
                    "a_share": qmap.get("A股上市"),
                    "tech_center": qmap.get("企业技术中心"),
                    "standard_setter": qmap.get("标准制定企业"),
                    "patent_total": pinnov.get("专利总量"),
                    "policy_count_2y": pol_total,
                }
            )

        benchmark_peers.sort(
            key=lambda x: float(x.get("score")) if isinstance(x.get("score"), (int, float)) else -1.0,
            reverse=True,
        )

    # Stage 8: Policies (Mod 21: filter notices, 5 national + 5 local, sorted by publish date desc within group)
    policies: list[dict[str, Any]] = []
    if data_of("policy_nat").get("政策列表"):
        nat_pols = extract_policies(data_of("policy_nat"), filter_notices=True)["policies"]
        nat_pols.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
        for p in nat_pols[:5]:
            policies.append({**p, "group": "national"})
    if data_of("policy_local").get("政策列表"):
        loc_pols = extract_policies(data_of("policy_local"), filter_notices=True)["policies"]
        loc_pols.sort(key=lambda x: str(x.get("date") or ""), reverse=True)
        seen_titles = {p.get("title") for p in policies}
        loc_added = 0
        for p in loc_pols:
            if p.get("title") not in seen_titles:
                policies.append({**p, "group": "local"})
                seen_titles.add(p.get("title"))
                loc_added += 1
            if loc_added >= 5:
                break

    # Stage 9: Companies & Opinions (Mod 11 & Mod 22: industry relevance sort; positive operating events only)
    companies_extracted = (
        extract_companies(data_of("companies"))
        if data_of("companies").get("列表")
        else {"total": None, "companies": []}
    )
    companies = companies_extracted.get("companies") or []
    sort_note = "按产业相关度（匹配度）降序"

    # Mod 15: Financing events (recent 10; VC first, supplement with other non-empty types if < 10)
    financing_events: list[dict[str, Any]] = []
    if params.get("mode", "full") != "quick":
        raw_events = extract_financing_events(data_of("fin_events_vc"), financing_type="创投融资")
        if len(raw_events) < 10:
            extra_types = [
                str(x.get("融资类型") or "").strip()
                for x in (data_of("fin_overview").get("融资类型分布") or [])
                if isinstance(x, dict)
                and str(x.get("融资类型") or "").strip()
                and str(x.get("融资类型") or "").strip() != "创投融资"
                and int(x.get("事件数") or 0) > 0
            ][:2]
            for ftype in extra_types:
                resp_ex, _ = runner.call(
                    "get_industry_financing_events",
                    {
                        "industry_codes": [ic],
                        "industry_type": it,
                        "region_code": rc,
                        "financing_type": ftype,
                        "date_range": {"start_date": f"{cur_year}-01-01", "end_date": scope["as_of"]},
                        "sort_by": "融资日期",
                        "sort_desc": True,
                        "page": 1,
                        "page_size": 10,
                    },
                    module="financing",
                )
                ex_data = (resp_ex or {}).get("数据") if isinstance(resp_ex, dict) else {}
                if isinstance(ex_data, dict):
                    raw_events.extend(extract_financing_events(ex_data, financing_type=ftype))
        raw_events.sort(
            key=lambda e: (
                str(e.get("date") or ""),
                float(e["amount_wan"]) if isinstance(e.get("amount_wan"), (int, float)) else -1.0,
            ),
            reverse=True,
        )
        financing_events = raw_events[:10]

    # Mod 16: Active investors (national scope, 2026 event count desc, top 10)
    active_investors = extract_investors(data_of("investors"))

    opinions: list[dict[str, Any]] = []
    if companies and params.get("mode", "full") != "quick":
        targets = _pick_opinion_companies(companies, limit=15)
        raw_ops: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=4) as pool:
            fmap = {
                pool.submit(
                    runner.call,
                    "search_opinion_events",
                    {
                        "company_name": c["name"],
                        "start_date": one_year_ago,
                        "end_date": scope["as_of"],
                        "event_type": ["公司经营"],
                        "emotion_direction": ["正面", "中性"],
                        "page_size": 20,
                    },
                    module="news",
                ): c["name"]
                for c in targets
                if c.get("name")
            }
            for fut in as_completed(fmap):
                check_cancel()
                cname = fmap[fut]
                resp, _ = fut.result()
                if isinstance(resp, dict):
                    raw_ops.extend(extract_opinions(resp, company_name=cname))
        opinions = _dedup_opinions(raw_ops, limit=12, max_per_company=2)

    # 1209(4): Enrich top-20 displayed companies with full tags (preserving 国家级/省级/市级 prefixes) & district/date
    display_companies = companies[:20]
    if display_companies and params.get("mode", "full") != "quick":
        enrich_tasks: list[tuple[int, str, str, dict[str, Any]]] = []
        for idx, c in enumerate(display_companies):
            cname = str(c.get("name") or "").strip()
            if not cname:
                continue
            cc_arg = {"credit_code": c["credit_code"]} if c.get("credit_code") else {}
            if not c.get("qualifications"):
                enrich_tasks.append((idx, "tags", "get_enterprise_tags", {"company_name": cname, **cc_arg}))
            if not c.get("district") or not c.get("established_date"):
                enrich_tasks.append((idx, "basic", "get_enterprise_basic", {"company_name": cname, **cc_arg}))
        if enrich_tasks:
            with ThreadPoolExecutor(max_workers=6) as pool:
                fmap_e = {
                    pool.submit(runner.call, alias, args, module="companies"): (idx, kind)
                    for idx, kind, alias, args in enrich_tasks
                }
                for fut in as_completed(fmap_e):
                    check_cancel()
                    idx, kind = fmap_e[fut]
                    resp, _ = fut.result()
                    rdata = (resp or {}).get("数据") if isinstance(resp, dict) else {}
                    if not isinstance(rdata, dict):
                        continue
                    if kind == "tags":
                        tags = extract_enterprise_tags_list(rdata)
                        if tags:
                            display_companies[idx]["qualifications"] = tags
                    elif kind == "basic":
                        if not display_companies[idx].get("district"):
                            prov_s = str(rdata.get("所属省") or "").strip()
                            city_s = str(rdata.get("所属市") or "").strip()
                            dist_s = str(rdata.get("所属区县") or "").strip()
                            if prov_s in ("北京市", "上海市", "天津市", "重庆市"):
                                loc_full = f"{prov_s}{dist_s}" if dist_s else prov_s
                            else:
                                loc_full = "".join(p for p in (prov_s, city_s, dist_s) if p)
                            if not loc_full:
                                loc_full = extract_region_from_address(
                                    rdata.get("注册地址") or rdata.get("企业地址") or rdata.get("经营地址")
                                ) or ""
                            if loc_full:
                                display_companies[idx]["district"] = loc_full
                        if not display_companies[idx].get("established_date") and rdata.get("成立日期"):
                            est_v = str(rdata["成立日期"])[:10]
                            display_companies[idx]["established_date"] = est_v
                            display_companies[idx]["established_year"] = est_v[:4]

    # District-level report fallback: if a company's district is empty or bare municipality name, fill local full name
    if scope.get("region_level") in ("区县", "区县级"):
        local_full = str(scope.get("full_region_name") or scope.get("region_name") or "")
        bare_munis = {"北京市", "上海市", "天津市", "重庆市"}
        for c in display_companies:
            d_val = str(c.get("district") or "").strip()
            if not d_val or d_val in bare_munis:
                c["district"] = local_full

    # v9.0 External Web Search (qwen-enhanced-search.search_pro) for Ch1 Overview & Ch6(1)(2)
    external_search: dict[str, Any] = {
        "enabled": False,
        "ch1_pages": [],
        "ch6_industry_pages": [],
        "ch6_region_pages": [],
    }
    search_avail = getattr(disp, "is_server_available", lambda _s: True)("qwen-enhanced-search")
    if search_avail and params.get("mode", "full") != "quick":
        ind_name = str(scope.get("industry_name") or "")
        reg_name = str(scope.get("full_region_name") or scope.get("region_name") or "")
        peer_names = [
            str(p.get("region_name") or p.get("short_name") or "")
            for p in benchmark_peers
            if str(p.get("region_code") or "") != rc
        ][:3]
        peer_q = " ".join(peer_names[:2]) if peer_names else "北京 上海 深圳"
        ext_queries: list[tuple[str, str, dict[str, Any]]] = [
            ("ch1_intro", "ch1", {"query": f"{ind_name} 产业定义 技术构成 产业链位置 发展历程 阶段", "timeRange": "NoLimit"}),
            ("ch1_scale", "ch1", {"query": f"{cur_year} 全球 中国 {ind_name} 市场规模 增长率 渗透率 预测 权威报告", "timeRange": "NoLimit"}),
            ("ch1_pattern", "ch1", {"query": f"{cur_year} 全球 {ind_name} 区域格局 亚太 欧美 中国 竞争格局 国产化率 产业集群", "timeRange": "NoLimit"}),
            ("ch6_ind", "ch6_ind", {"query": f"{cur_year} {ind_name} 展会 论坛 标准发布 技术突破 行业榜单 重大事件", "timeRange": "OneYear"}),
            ("ch6_reg_local", "ch6_reg", {"query": f"{reg_name} {ind_name} 行动计划 试点 园区 基地 签约 场景开放", "timeRange": "OneYear"}),
            ("ch6_reg_peer", "ch6_reg", {"query": f"{peer_q} {ind_name} 试点 基地 示范区 行动计划 重大项目", "timeRange": "OneYear"}),
            ("ch6_reg_nat", "ch6_reg", {"query": f"全国 {ind_name} 国家级基地 示范区 试点 跨区域协同 重大落地", "timeRange": "OneYear"}),
        ]
        ch1_pages: list[dict[str, Any]] = []
        ch6_ind_pages: list[dict[str, Any]] = []
        ch6_reg_pages: list[dict[str, Any]] = []
        any_ok = False
        with ThreadPoolExecutor(max_workers=4) as pool:
            fmap_s = {
                pool.submit(runner.call, "search_pro", qargs, module="external"): (qtag, bucket)
                for qtag, bucket, qargs in ext_queries
            }
            for fut in as_completed(fmap_s):
                check_cancel()
                qtag, bucket = fmap_s[fut]
                resp, err = fut.result()
                if err or not isinstance(resp, dict):
                    continue
                any_ok = True
                pages = extract_search_pages(resp, query_tag=qtag)
                if bucket == "ch1":
                    ch1_pages.extend(pages)
                elif bucket == "ch6_ind":
                    ch6_ind_pages.extend(pages)
                elif bucket == "ch6_reg":
                    ch6_reg_pages.extend(pages)

        # Stage-2 adaptive fallback (at most 2 extra queries when recall is thin)
        fallback_queries: list[tuple[str, str, dict[str, Any]]] = []
        if any_ok and len(ch1_pages) < 3:
            fallback_queries.append(
                ("ch1_scale_fb", "ch1", {"query": f"{ind_name} 市场规模 产业报告 全球 中国", "timeRange": "NoLimit"})
            )
        local_reg_hits = [p for p in ch6_reg_pages if p.get("query_tag") == "ch6_reg_local"]
        if any_ok and len(local_reg_hits) < 3:
            short_reg = str(scope.get("region_name") or reg_name)
            fallback_queries.append(
                ("ch6_reg_local_fb", "ch6_reg", {"query": f"{short_reg} {ind_name} 政策 园区 项目 签约", "timeRange": "OneYear"})
            )
        for qtag, bucket, qargs in fallback_queries[:2]:
            check_cancel()
            resp, err = runner.call("search_pro", qargs, module="external")
            if err or not isinstance(resp, dict):
                continue
            pages = extract_search_pages(resp, query_tag=qtag)
            if bucket == "ch1":
                ch1_pages.extend(pages)
            elif bucket == "ch6_reg":
                ch6_reg_pages.extend(pages)

        def _dedup_pages(
            plist: list[dict[str, Any]],
            cap: int,
            *,
            max_per_host: int = 3,
            exclude_urls: set[str] | None = None,
        ) -> list[dict[str, Any]]:
            seen_u: set[str] = set(exclude_urls or ())
            host_cnt: dict[str, int] = {}
            out_p: list[dict[str, Any]] = []
            for p in plist:
                u = p.get("url") or ""
                if not u or u in seen_u:
                    continue
                h = str(p.get("hostname") or "").strip().lower()
                if h and host_cnt.get(h, 0) >= max_per_host:
                    continue
                seen_u.add(u)
                if h:
                    host_cnt[h] = host_cnt.get(h, 0) + 1
                out_p.append(p)
                if len(out_p) >= cap:
                    break
            return out_p

        # Interleave ch1 sub-tags (intro/scale/pattern) so no single query crowds out the others
        ch1_by_tag: dict[str, list[dict[str, Any]]] = {}
        for p in ch1_pages:
            ch1_by_tag.setdefault(str(p.get("query_tag") or "ch1"), []).append(p)
        ch1_interleaved: list[dict[str, Any]] = []
        max_len_t = max((len(v) for v in ch1_by_tag.values()), default=0)
        for i_t in range(max_len_t):
            for tag_k in ("ch1_scale", "ch1_scale_fb", "ch1_pattern", "ch1_intro"):
                lst = ch1_by_tag.get(tag_k) or []
                if i_t < len(lst):
                    ch1_interleaved.append(lst[i_t])
        for tag_k, lst in ch1_by_tag.items():
            if tag_k not in ("ch1_scale", "ch1_scale_fb", "ch1_pattern", "ch1_intro"):
                ch1_interleaved.extend(lst)

        dedup_ch1 = _dedup_pages(ch1_interleaved, 8, max_per_host=2)
        dedup_ch6_ind = _dedup_pages(ch6_ind_pages, 10, max_per_host=2)
        ind_urls = {p["url"] for p in dedup_ch6_ind if p.get("url")}
        dedup_ch6_reg = _dedup_pages(ch6_reg_pages, 12, max_per_host=3, exclude_urls=ind_urls)

        external_search = {
            "enabled": any_ok,
            "ch1_pages": dedup_ch1,
            "ch6_industry_pages": dedup_ch6_ind,
            "ch6_region_pages": dedup_ch6_reg,
        }

    # Resolve parent city_name for district-level Ch3(2) city-wide horizontal comparison
    city_name = portrait_city.get("region_name") or ""
    if not city_name and city_code:
        # Derive parent city name from full_region_name (e.g. "上海市浦东新区" -> "上海市", "江苏省苏州市..." -> "苏州市")
        frn = str(scope.get("full_region_name") or "")
        rn = str(scope.get("region_name") or "")
        prefix = frn[: -len(rn)] if rn and frn.endswith(rn) else frn
        m_city = re.search(r"([^省自治区]+(?:市|自治州|地区|盟))$", prefix)
        if m_city:
            city_name = m_city.group(1)
        elif city_code in MUNICIPALITY_CODES:
            city_name = MUNICIPALITY_CODES[city_code]

    bundle = {
        "scope": {**scope, "city_code": city_code, "city_name": city_name},
        "detail": data_of("detail"),
        "evaluation": evaluation,
        "portrait_local": portrait_local,
        "portrait_city": portrait_city,
        "portrait_provincial": portrait_prov,
        "portrait_national": portrait_nat,
        "innovation_local": data_of("innov_local"),
        "innovation_national": data_of("innov_nat"),
        "listed_financial": data_of("listed_fin"),
        "tree_local": tree_local,
        "tree_provincial": tree_prov,
        "tree_national": tree_nat,
        "node_contrast": data_of("node_contrast"),
        "node_scores_by_region": node_scores_by_region,
        "region_contrast": region_contrast,
        "sub_region_contrast": sub_region_contrast,
        "benchmark_peers": benchmark_peers,
        "financing_overview": data_of("fin_overview"),
        "financing_trend": data_of("fin_trend"),
        "financing_events": financing_events,
        "investors": data_of("investors"),
        "active_investors": active_investors,
        "policies": policies[:10],
        "companies": display_companies,
        "companies_meta": {"total": companies_extracted.get("total")},
        "companies_sort_note": sort_note,
        "opinions": opinions,
        "external_search": external_search,
    }

    runner.finalize()
    checks = run_checks(bundle)
    materials = build_materials(work_dir, bundle, checks)

    return {
        "scope": scope,
        "materials": materials,
        "summary": {
            "company_total": portrait_local.get("company_total"),
            "score": comp_dim.get("评分"),
            "grade": comp_dim.get("等级"),
            "national_rank": comp_dim.get("全国排名"),
            "national_denom": comp_dim.get("全国同业数"),
            "deleted_sections": checks["deleted_sections"],
            "anomaly_count": len(checks["anomalies"]),
        },
    }
