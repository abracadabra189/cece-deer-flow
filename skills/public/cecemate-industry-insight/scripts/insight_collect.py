"""采集阶段：复用监测技能九阶段采集，并补充政策正文明细。

流程：
1. 口径解析（`region_collection.inspect_scope`）：地区与产业均唯一命中才继续；
   歧义或未命中时返回候选，由上层向用户澄清，不自行假设。
2. 全量采集（`region_collection.run_collection(..., dispatcher=LocalDispatcher)`）：
   本地/本省/全国画像、链树、节点对比、区域对比、对标地区、融资、政策、企业、舆情、
   自检与分章材料全部由监测技能产出，本技能不改其代码。
3. 政策明细补充：对入选政策调用 `get_industry_policy_detail`，供编辑阶段生成核心内容。
   明细缺失只登记问题，不影响其余章节。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from insight_paths import require_monitor

CHAPTER_FILES = ("ch01.json", "ch02.json", "ch03.json", "ch04.json", "ch05.json")
MISSING_FILE = "缺项.json"
POLICY_DETAILS_FILE = "policy_details.json"
RECEIPT_FILE = "collection_receipt.json"
DISPATCH_LOG_FILE = "dispatch_log.json"


def _monitor():
    modules = require_monitor()
    return modules


def read_json(path: Path) -> Any:
    return _monitor()["report_data"].read_json(path)


def write_json(path: Path, value: Any) -> None:
    _monitor()["report_data"].write_json(path, value)


def resolve_scope(dispatcher: Any, params: Mapping[str, Any]) -> dict[str, Any]:
    """口径解析：已给编码时直接通过，否则走四层漏斗并返回候选。"""
    region = str(params.get("region") or "").strip()
    industry = str(params.get("industry") or "").strip()
    region_code = str(params.get("region_code") or "").strip()
    industry_code = str(params.get("industry_code") or "").strip()
    if region_code and industry_code:
        return {
            "status": "resolved",
            "region": {"query": region, "status": "provided", "selected": {"code": region_code}},
            "industry": {
                "query": industry,
                "status": "provided",
                "selected": {"code": industry_code, "type": params.get("industry_type") or "SELECTED"},
            },
            "submit_args": {
                "region": region,
                "region_code": region_code,
                "industry": industry,
                "industry_code": industry_code,
                "industry_type": params.get("industry_type") or "SELECTED",
            },
        }
    collection = _monitor()["region_collection"]
    try:
        inspected = collection.inspect_scope(dispatcher, region, industry)
    except Exception as exc:  # noqa: BLE001 - 口径解析失败按失败处理，不猜口径
        return {"status": "failed", "error": f"口径解析失败：{exc}", "region": {}, "industry": {}}
    return inspected


def _extract_policy_detail(payload: Any) -> dict[str, Any]:
    """从政策详情响应里取出摘要、正文摘录与涉及产业。"""
    data = payload.get("数据") if isinstance(payload, Mapping) else None
    body = data if isinstance(data, Mapping) else (payload if isinstance(payload, Mapping) else {})

    def pick(*names: str) -> str:
        for name in names:
            value = body.get(name)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

    return {
        "title": pick("政策标题", "标题"),
        "abstract": pick("摘要", "政策摘要", "内容摘要"),
        "body_excerpt": pick("正文", "全文", "政策正文")[:600],
        "industries": body.get("涉及产业") or body.get("产业信息"),
        "level": pick("政策级别", "等级"),
        "type": pick("政策类型"),
    }


def enrich_policy_details(
    work_dir: Path,
    scope: Mapping[str, Any],
    dispatcher: Any,
    policies: list[Mapping[str, Any]],
    *,
    check_cancel: Callable[[], None] | None = None,
) -> dict[str, Any]:
    """为入选政策拉取详情，写入 `policy_details.json`；失败只登记问题。"""
    modules = _monitor()
    collection = modules["region_collection"]
    runner = collection.QueryRunner(work_dir, dict(scope), dispatcher, check_cancel or (lambda: None))
    details: dict[str, Any] = {}
    issues: list[dict[str, Any]] = []
    for policy in policies:
        policy_id = policy.get("policy_id")
        if policy_id in (None, ""):
            continue
        key = str(policy_id)
        response, error = runner.call(
            "get_industry_policy_detail", {"policy_id": key}, module="policy"
        )
        if error or not isinstance(response, Mapping):
            issues.append({"policy_id": key, "reason": error or "政策详情响应结构不可用"})
            continue
        details[key] = _extract_policy_detail(response)
    runner.finalize()
    payload = {"details": details, "issues": issues}
    write_json(work_dir / POLICY_DETAILS_FILE, payload)
    return payload


def load_policy_details(work_dir: Path) -> dict[str, Any]:
    path = work_dir / POLICY_DETAILS_FILE
    if not path.is_file():
        return {"details": {}, "issues": []}
    try:
        loaded = read_json(path)
    except (OSError, ValueError):  # pragma: no cover - 文件损坏时按缺失处理
        return {"details": {}, "issues": [{"policy_id": None, "reason": "政策明细文件不可读"}]}
    return {
        "details": dict(loaded.get("details") or {}),
        "issues": list(loaded.get("issues") or []),
    }


def collect(
    work_dir: Path,
    params: Mapping[str, Any],
    dispatcher: Any,
    *,
    check_cancel: Callable[[], None] | None = None,
    enrich_policies: bool = True,
) -> dict[str, Any]:
    """执行采集并返回回执；口径需澄清或失败时返回结构化状态，不抛异常。"""
    modules = _monitor()
    collection = modules["region_collection"]
    cancel = check_cancel or (lambda: None)
    work_dir.mkdir(parents=True, exist_ok=True)

    inspection = resolve_scope(dispatcher, params)
    if inspection["status"] not in ("resolved", "unique"):
        needs_clarification = inspection["status"] in ("ambiguous", "not_found")
        receipt = {
            "status": "needs_clarification" if needs_clarification else "failed",
            "scope": None,
            "inspection": inspection,
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": inspection.get("error")
            or ("口径未唯一命中，需要用户澄清" if needs_clarification else "口径解析失败"),
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt

    submit = dict(inspection.get("submit_args") or {})
    call_params: dict[str, Any] = {
        "region": submit.get("region") or params.get("region"),
        "industry": submit.get("industry") or params.get("industry"),
        "region_code": submit.get("region_code"),
        "industry_code": submit.get("industry_code"),
        "industry_type": submit.get("industry_type") or params.get("industry_type") or "SELECTED",
        "as_of": params.get("as_of"),
        "mode": params.get("mode") or "full",
    }
    if params.get("region_level"):
        call_params["region_level"] = params["region_level"]
    if params.get("benchmark_regions"):
        call_params["benchmark_regions"] = list(params["benchmark_regions"])

    try:
        result = collection.run_collection(
            work_dir, call_params, cancel, dispatcher=dispatcher
        )
    except collection.NeedsClarification as exc:
        receipt = {
            "status": "needs_clarification",
            "scope": None,
            "inspection": {"status": "ambiguous", "payload": exc.payload},
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": exc.payload.get("message"),
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt
    except Exception as exc:  # noqa: BLE001 - 采集失败转为结构化回执
        receipt = {
            "status": "failed",
            "scope": None,
            "inspection": inspection,
            "issues": list(getattr(dispatcher, "issues", []) or []),
            "error": f"{type(exc).__name__}: {exc}",
        }
        write_json(work_dir / RECEIPT_FILE, receipt)
        return receipt

    scope = result["scope"]
    checks = read_json(work_dir / MISSING_FILE)
    chapters = {
        name: read_json(work_dir / "分章材料" / name) for name in CHAPTER_FILES
    }
    policies = list(chapters["ch02.json"].get("national_policies") or []) + list(
        chapters["ch02.json"].get("local_policies") or []
    )
    policy_details = {"details": {}, "issues": []}
    if enrich_policies and policies:
        try:
            policy_details = enrich_policy_details(
                work_dir, scope, dispatcher, policies, check_cancel=cancel
            )
        except Exception as exc:  # noqa: BLE001 - 明细补充失败不影响主报告
            policy_details = {
                "details": {},
                "issues": [{"policy_id": None, "reason": f"政策明细补充失败：{exc}"}],
            }

    dispatch_summary = (
        dispatcher.summary() if hasattr(dispatcher, "summary") else {"issues": [], "calls": 0}
    )
    write_json(work_dir / DISPATCH_LOG_FILE, dispatch_summary)

    issues = list(dispatch_summary.get("issues") or []) + list(policy_details.get("issues") or [])
    receipt = {
        "status": "ok",
        "scope": scope,
        "materials": result["materials"],
        "summary": result["summary"],
        "checks": checks,
        "chapters": chapters,
        "policy_details": policy_details,
        "dispatch": dispatch_summary,
        "issues": issues,
        "error": None,
    }
    write_json(work_dir / RECEIPT_FILE, _receipt_for_disk(receipt))
    return receipt


def _receipt_for_disk(receipt: Mapping[str, Any]) -> dict[str, Any]:
    """回执落盘时去掉大体积章节材料，章节本身已在 分章材料/ 中。"""
    return {key: value for key, value in receipt.items() if key != "chapters"}
