"""Dual-source programmatic collector (14 MCP tools + uploaded/pasted 3-statement parser)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from typing import Any, Callable

from marketing_brief import build_materials
from marketing_client import HydcClient, UpstreamDispatcher

RECORDS_FILE = "取数记录.json"

# Canonical Chinese financial line-item -> normalize_financials standard field mapping
LINE_ITEM_MAP: dict[str, str] = {
    # Balance sheet (instant)
    "货币资金": "cash",
    "受限货币资金": "restricted_cash",
    "应收票据及应收账款": "accounts_receivable_combined",
    "应收账款": "accounts_receivable",
    "应收款项融资": "receivables_financing",
    "预付款项": "prepayments",
    "预付账款": "prepayments",
    "其他应收款": "other_receivables",
    "其他应收款(含利息和股利)": "other_receivables",
    "存货": "inventory",
    "流动资产合计": "current_assets",
    "流动资产": "current_assets",
    "固定资产": "fixed_assets",
    "固定资产合计": "fixed_assets",
    "在建工程": "construction_in_progress",
    "在建工程合计": "construction_in_progress",
    "商誉": "goodwill",
    "资产总计": "total_assets",
    "总资产": "total_assets",
    "短期借款": "short_term_borrowings",
    "应付票据": "notes_payable",
    "应付账款": "accounts_payable",
    "合同负债": "contract_liabilities",
    "预收款项": "advances_from_customers",
    "其他应付款": "other_payables",
    "其他应付款(含利息和股利)": "other_payables",
    "一年内到期的非流动负债": "current_portion_long_term_debt",
    "一年内到期非流动负债": "current_portion_long_term_debt",
    "流动负债合计": "current_liabilities",
    "流动负债": "current_liabilities",
    "长期借款": "long_term_borrowings",
    "应付债券": "bonds_payable",
    "租赁负债": "lease_liabilities",
    "负债合计": "total_liabilities",
    "总负债": "total_liabilities",
    "所有者权益合计": "total_equity",
    "所有者权益(或股东权益)合计": "total_equity",
    "股东权益合计": "total_equity",
    "净资产": "total_equity",
    "归属于母公司所有者权益合计": "total_equity",
    "归属母公司股东权益合计": "total_equity",
    "资本公积": "capital_reserve",
    # Income statement (duration)
    "营业总收入": "revenue",
    "营业收入": "revenue",
    "营业成本": "operating_cost",
    "税金及附加": "taxes_surcharges",
    "营业税金及附加": "taxes_surcharges",
    "销售费用": "selling_expense",
    "管理费用": "admin_expense",
    "研发费用": "rd_expense",
    "财务费用": "finance_expense",
    "利息费用": "interest_expense",
    "利息收入": "interest_income",
    "其他收益": "other_income_government_grant_mainly",
    "投资收益": "investment_income",
    "投资净收益": "investment_income",
    "公允价值变动收益": "fair_value_change",
    "公允价值变动净收益": "fair_value_change",
    "以摊余成本计量的金融资产终止确认收益": "financial_asset_derecognition_income",
    "信用减值损失": "credit_impairment_loss",
    "资产减值损失": "asset_impairment_loss",
    "资产处置收益": "asset_disposal_income",
    "营业利润": "operating_profit",
    "营业外收入": "non_operating_income",
    "营业外支出": "non_operating_expense",
    "利润总额": "profit_before_tax",
    "所得税费用": "income_tax",
    "净利润": "net_profit",
    "归属于母公司所有者的净利润": "parent_net_profit",
    "归母净利润": "parent_net_profit",
    "少数股东损益": "minority_interest_profit",
    "扣非净利润": "non_recurring_net_gains",
    # Cash flow statement (duration)
    "销售商品、提供劳务收到的现金": "cash_received_from_sales",
    "销售商品提供劳务收到的现金": "cash_received_from_sales",
    "收到的税费返还": "tax_refunds_received",
    "收到其他与经营活动有关的现金": "other_operating_cash_received",
    "经营活动现金流入小计": "operating_cash_inflow",
    "购买商品、接受劳务支付的现金": "cash_paid_for_goods",
    "购买商品接受劳务支付的现金": "cash_paid_for_goods",
    "支付给职工以及为职工支付的现金": "employee_cash_paid",
    "支付的各项税费": "taxes_cash_paid",
    "支付其他与经营活动有关的现金": "other_operating_cash_paid",
    "经营活动现金流出小计": "operating_cash_outflow",
    "经营活动产生的现金流量净额": "operating_cash_flow",
    "经营现金流净额": "operating_cash_flow",
    "收回投资收到的现金": "investment_recovered",
    "取得投资收益收到的现金": "investment_income_received",
    "处置固定资产、无形资产和其他长期资产收回的现金净额": "asset_disposal_cash_received",
    "处置子公司及其他营业单位收到的现金净额": "subsidiary_disposal_cash_received",
    "收到其他与投资活动有关的现金": "other_investing_cash_received",
    "购建固定资产、无形资产和其他长期资产支付的现金": "capital_expenditure",
    "资本开支": "capital_expenditure",
    "投资支付的现金": "investment_cash_paid",
    "取得子公司及其他营业单位支付的现金净额": "subsidiary_acquisition_cash_paid",
    "支付其他与投资活动有关的现金": "other_investing_cash_paid",
    "投资活动现金流入小计": "investing_cash_inflow",
    "投资活动现金流出小计": "investing_cash_outflow",
    "投资活动产生的现金流量净额": "investing_cash_flow",
    "取得借款收到的现金": "borrowings_received",
    "发行债券收到的现金": "bonds_issued",
    "吸收投资收到的现金": "equity_investment_received",
    "收到其他与筹资活动有关的现金": "other_financing_cash_received",
    "筹资活动现金流入小计": "financing_cash_inflow",
    "偿还债务支付的现金": "debt_repaid",
    "分配股利、利润或偿付利息支付的现金": "dividends_interest_paid",
    "支付其他与筹资活动有关的现金": "other_financing_cash_paid",
    "筹资活动现金流出小计": "financing_cash_outflow",
    "筹资活动产生的现金流量净额": "financing_cash_flow",
    "汇率变动对现金及现金等价物的影响": "exchange_rate_effect",
    "现金及现金等价物净增加额": "net_cash_increase",
    "期末现金及现金等价物余额": "ending_cash_equivalents",
    "期初现金及现金等价物余额": "beginning_cash_equivalents",
}

INSTANT_FIELD_SET = {
    "total_assets", "total_liabilities", "total_equity", "current_assets",
    "current_liabilities", "cash", "restricted_cash", "cash_equivalents",
    "inventory", "accounts_receivable", "other_receivables", "other_payables",
    "advances_from_customers", "short_term_borrowings",
    "current_portion_long_term_debt", "long_term_borrowings", "bonds_payable",
    "accounts_receivable_combined", "receivables_financing", "prepayments",
    "construction_in_progress", "goodwill", "lease_liabilities", "capital_reserve",
    "equity_instruments", "notes_payable", "accounts_payable", "contract_liabilities", "fixed_assets",
}


class NeedsClarification(Exception):
    """Raised when the target enterprise cannot be uniquely resolved."""

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(payload.get("message") or "needs clarification")
        self.payload = payload


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as stream:
            tmp = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def query_hash(tool: str, arguments: dict[str, Any]) -> str:
    identity = json.dumps([tool, arguments], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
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
            raise ValueError("多个文本块响应")
        return unwrap(json.loads(value[0]["text"]))
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象形式的 MCP 响应")
    return value


def _extract_enterprise_candidates(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize search_enterprise_by_name results across live dev172 & fallback shapes.

    Live dev172 shape:
      {
        "状态码": "查询成功",
        "企业名称": "东方财富信息股份有限公司",
        "企业统一社会信用代码": "913100007714584745",
        "其他候选企业列表": [
          {"企业名称": "...", "企业统一社会信用代码": "..."}
        ]
      }
    """
    rows: list[tuple[dict[str, Any], bool]] = []
    data = envelope.get("数据") if isinstance(envelope.get("数据"), dict) else envelope

    # 1. Live dev172 top-level primary match
    if isinstance(data, dict) and (data.get("企业名称") or data.get("名称")):
        rows.append((data, True))

    # 2. Nested primary match shapes
    for key in ("匹配企业", "最优匹配", "企业信息"):
        item = data.get(key) if isinstance(data, dict) else None
        if isinstance(item, dict) and (item.get("企业名称") or item.get("名称")):
            rows.append((item, True))

    # 3. Live dev172 & fallback candidate lists
    for key in ("其他候选企业列表", "候选企业", "匹配列表", "列表", "结果"):
        items = data.get(key) if isinstance(data, dict) else None
        if isinstance(items, list):
            for it in items:
                if isinstance(it, dict) and (it.get("企业名称") or it.get("名称")):
                    rows.append((it, False))

    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for r, is_primary in rows:
        name = str(r.get("企业名称") or r.get("名称") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        credit_code = str(
            r.get("企业统一社会信用代码") or r.get("统一社会信用代码") or r.get("信用代码") or ""
        ).strip()
        status = str(r.get("经营状态") or r.get("状态") or "").strip()
        parts: list[str] = []
        if is_primary:
            parts.append("推荐")
        if status:
            parts.append(status)
        label = f"{name}（{'｜'.join(parts)}）" if parts else name
        out.append(
            {
                "name": name,
                "credit_code": credit_code,
                "status": status,
                "is_primary": is_primary,
                "label": label,
            }
        )
    return out[:6]


def _clean_search_variants(raw_query: str) -> list[str]:
    """Generate cleaned query variants (strip parens/stock codes/generic suffixes) for fallback recall."""
    kw = raw_query.strip()
    variants = [kw]
    no_paren = re.sub(r"[（(][^）)]*[）)]", "", kw).strip()
    if no_paren and no_paren not in variants:
        variants.append(no_paren)
    stripped = re.sub(r"(?:股份有限公司|有限责任公司|集团有限公司|有限公司|集团|股份|公司)$", "", no_paren or kw).strip()
    if len(stripped) >= 2 and stripped not in variants:
        variants.append(stripped)
    return variants


def inspect_scope(dispatcher: Any, company_name: str) -> dict[str, Any]:
    """Resolve enterprise short/full name via entity_resolve.search_enterprise_by_name(query=...)."""
    kw = (company_name or "").strip()
    if not kw:
        raise ValueError("company_name 不能为空")

    candidates: list[dict[str, Any]] = []
    last_error: str | None = None
    for variant in _clean_search_variants(kw):
        try:
            raw = unwrap(dispatcher.call("search_enterprise_by_name", {"query": variant}))
            candidates = _extract_enterprise_candidates(raw)
            if candidates:
                break
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)

    # Fallback: direct exact lookup via get_enterprise_basic if NER returned empty
    if not candidates:
        try:
            basic_raw = unwrap(dispatcher.call("get_enterprise_basic", {"company_name": kw}))
            bdata = basic_raw.get("数据") if isinstance(basic_raw.get("数据"), dict) else basic_raw
            bname = str(bdata.get("企业名称") or "").strip() if isinstance(bdata, dict) else ""
            if bname:
                bcode = str(bdata.get("统一社会信用代码") or "").strip()
                bstatus = str(bdata.get("经营状态") or "").strip()
                candidates = [
                    {
                        "name": bname,
                        "credit_code": bcode,
                        "status": bstatus,
                        "is_primary": True,
                        "label": f"{bname}（{bstatus}）" if bstatus else bname,
                    }
                ]
        except Exception:  # noqa: BLE001
            pass

    if not candidates:
        if last_error:
            return {
                "status": "error",
                "query": kw,
                "error": last_error,
                "candidates": [],
            }
        return {
            "status": "not_found",
            "query": kw,
            "candidates": [],
            "hint": "行业洞察暂未检索到该企业。请勿要求用户手输18位统一社会信用代码；若用户已上传三表，可提供“直接仅按上传三表分析”选项，否则请提示用户换一个企业简称/品牌名或上传财务三表。",
        }

    exact = [c for c in candidates if c["name"] == kw]
    if len(exact) == 1:
        chosen = exact[0]
        return {
            "status": "unique",
            "query": kw,
            "selected": chosen,
            "submit_args": {
                "company_name": chosen["name"],
                **({"credit_code": chosen["credit_code"]} if chosen.get("credit_code") else {}),
            },
        }
    if len(candidates) == 1:
        chosen = candidates[0]
        return {
            "status": "unique",
            "query": kw,
            "selected": chosen,
            "submit_args": {
                "company_name": chosen["name"],
                **({"credit_code": chosen["credit_code"]} if chosen.get("credit_code") else {}),
            },
        }
    return {
        "status": "ambiguous",
        "query": kw,
        "candidates": candidates,
        "options": [c["label"] for c in candidates],
        "hint": "命中多家候选企业（首项为推荐主匹配），请调用 ask_clarification 展示中文 options 供用户点选，禁止让用户手动输入全称或统一社会信用代码。",
    }


def _clean_line_label(raw: str) -> str:
    text = str(raw or "").strip()
    text = re.sub(r"^[一二三四五六七八九十\d]+[、.．)）\s]+", "", text)
    text = re.sub(r"^(?:其中|减|加)[：:\s]*", "", text)
    text = re.sub(r"[（(][^）)]*[）)]$", "", text).strip()
    return text


def _normalize_period_header(raw: str, *, is_instant: bool = False) -> tuple[str, str] | None:
    """Parse common Chinese financial report column headers into (period, period_type)."""
    text = str(raw or "").strip()
    if not text:
        return None
    # Exact ISO date e.g. 2025-12-31
    m_date = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m_date:
        yr, mo, dy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        if is_instant:
            return f"{yr:04d}-{mo:02d}-{dy:02d}", "instant"
        if mo == 12:
            return f"{yr:04d}", "annual"
        q_map = {3: 1, 6: 2, 9: 3}
        if mo in q_map:
            return f"{yr:04d}Q1-Q{q_map[mo]}", "cumulative"
        return f"{yr:04d}-{mo:02d}-{dy:02d}", "cumulative"
    # Cumulative Q1-Q3 / Q1-3累计 / H1累计 / Q1累计
    m_cum = re.search(r"(\d{4})\s*年?\s*Q1[-~—]Q?([2-4])", text, re.I)
    if m_cum:
        q_end = m_cum.group(2)
        end_md = {"2": "06-30", "3": "09-30", "4": "12-31"}[q_end]
        return (f"{m_cum.group(1)}-{end_md}", "instant") if is_instant else (f"{m_cum.group(1)}Q1-Q{q_end}", "cumulative")
    m_h1 = re.search(r"(\d{4})\s*年?\s*H1(?:累计)?", text, re.I)
    if m_h1:
        yr = m_h1.group(1)
        return (f"{yr}-06-30", "instant") if is_instant else (f"{yr}Q1-Q2", "cumulative")
    m_q1c = re.search(r"(\d{4})\s*年?\s*Q1累计", text, re.I)
    if m_q1c:
        yr = m_q1c.group(1)
        return (f"{yr}-03-31", "instant") if is_instant else (f"{yr}Q1", "cumulative")
    # Single quarter e.g. 2026Q3 / 2026三季报 / 2026中报 / 2026一季报
    m_q = re.search(r"(\d{4})\s*年?\s*(?:Q([1-4])|(一季报|中报|半年报|三季报|年报))", text, re.I)
    if m_q:
        yr = m_q.group(1)
        qnum = m_q.group(2)
        cn = m_q.group(3)
        if cn == "年报":
            return (f"{yr}-12-31", "instant") if is_instant else (yr, "annual")
        if cn in ("中报", "半年报"):
            return (f"{yr}-06-30", "instant") if is_instant else (f"{yr}Q1-Q2", "cumulative")
        if cn == "三季报":
            return (f"{yr}-09-30", "instant") if is_instant else (f"{yr}Q1-Q3", "cumulative")
        if cn == "一季报":
            return (f"{yr}-03-31", "instant") if is_instant else (f"{yr}Q1", "single_quarter")
        if qnum:
            end_md = {"1": "03-31", "2": "06-30", "3": "09-30", "4": "12-31"}[qnum]
            return (f"{yr}-{end_md}", "instant") if is_instant else (f"{yr}Q{qnum}", "single_quarter")
    # Plain 4-digit year
    m_yr = re.fullmatch(r"(\d{4})年?", text)
    if m_yr:
        yr = m_yr.group(1)
        return (f"{yr}-12-31", "instant") if is_instant else (yr, "annual")
    return None


def _detect_unit(text: str) -> str:
    if "亿元" in text:
        return "亿元"
    if "万元" in text:
        return "万元"
    if "元" in text:
        return "元"
    return "万元"


def _parse_numeric_cell(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("，", "").replace(" ", "")
    if not s or s in ("-", "—", "--", "N/A", "无", "空"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def _extract_rows_from_matrix(
    matrix: list[list[Any]],
    source_name: str,
    sheet_name: str = "",
) -> list[dict[str, Any]]:
    """Extract normalized input records from a 2D table (supports multi-section sheets)."""
    records: list[dict[str, Any]] = []
    if not matrix:
        return records

    doc_id = f"doc-{hashlib.sha256(source_name.encode('utf-8')).hexdigest()[:8]}"
    header_blob = " ".join(str(c or "") for row in matrix[:4] for c in row)
    unit = _detect_unit(header_blob)
    current_cols: dict[int, str] = {}

    for r_idx, row in enumerate(matrix):
        if not row:
            continue
        row_text = " ".join(str(c or "") for c in row)
        # Update unit if a section header explicitly states unit
        if any(tok in row_text for tok in ("单位：", "单位:", "（亿元）", "(亿元)", "（万元）", "(万元)", "（元）", "(元)")):
            unit = _detect_unit(row_text)

        # Detect new period header row (enables multi-section sheets with distinct period columns)
        cand_cols: dict[int, str] = {}
        for c_idx, cell in enumerate(row):
            if _normalize_period_header(str(cell or ""), is_instant=False) is not None:
                cand_cols[c_idx] = str(cell).strip()
        first_cell = _clean_line_label(str(row[0] or ""))
        if cand_cols and first_cell not in LINE_ITEM_MAP and (len(cand_cols) >= 2 or not current_cols):
            current_cols = cand_cols
            continue

        if not current_cols:
            continue

        raw_label = str(row[0] or "").strip()
        if not raw_label and len(row) > 1:
            raw_label = str(row[1] or "").strip()
        cleaned = _clean_line_label(raw_label)
        std_field = LINE_ITEM_MAP.get(cleaned)
        if not std_field:
            continue
        is_inst = std_field in INSTANT_FIELD_SET
        for c_idx, raw_hdr in current_cols.items():
            if c_idx >= len(row):
                continue
            num = _parse_numeric_cell(row[c_idx])
            if num is None:
                continue
            parsed_p = _normalize_period_header(raw_hdr, is_instant=is_inst)
            if not parsed_p:
                continue
            period_str, period_type = parsed_p
            loc = f"{source_name}" + (f"!{sheet_name}" if sheet_name else "") + f" R{r_idx + 1}"
            records.append(
                {
                    "field": std_field,
                    "original_label": raw_label,
                    "period": period_str,
                    "period_type": period_type,
                    "value": num,
                    "original_value": num,
                    "unit": unit,
                    "original_unit": unit,
                    "currency": "CNY",
                    "scope": "consolidated",
                    "adjustment_status": "as_reported",
                    "source_type": "user_upload",
                    "document_id": doc_id,
                    "source_location": loc,
                    "value_origin": "original",
                }
            )
    return records


def _resolve_upload_path(raw_path: str, workspace_dir: Path | None) -> Path | None:
    """Safely resolve an uploaded file path within the thread's user-data directory."""
    s = str(raw_path or "").strip()
    if not s:
        return None
    p = Path(s)
    if p.is_file():
        return p.resolve()
    if workspace_dir is None:
        return None
    user_data = workspace_dir.parent.resolve()
    # Map /mnt/user-data/uploads/foo.xlsx -> <user_data>/uploads/foo.xlsx
    for prefix in ("/mnt/user-data/", "mnt/user-data/"):
        if s.startswith(prefix):
            cand = (user_data / s[len(prefix) :]).resolve()
            if cand.is_relative_to(user_data) and cand.is_file():
                return cand
    for base in (user_data / "uploads", workspace_dir):
        cand = (base / p.name).resolve()
        if cand.is_relative_to(user_data) and cand.is_file():
            return cand
    return None


_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
_PDF_STATEMENT_HEADINGS = (
    "合并资产负债表",
    "合并利润表",
    "合并现金流量表",
    "资产负债表",
    "利润表",
    "现金流量表",
    "主要会计数据",
)
_EVIDENCE_TOPIC_PATTERNS: list[tuple[str, tuple[str, ...]]] = [
    ("审计意见与机构", ("标准无保留意见", "保留意见", "无法表示意见", "否定意见", "会计师事务所", "审计报告")),
    ("扣非净利润与非经常损益", ("扣除非经常性损益", "非经常性损益项目", "非经常性损益明细")),
    ("前五大客户与供应商", ("前五名客户", "前五大客户", "前五名供应商", "前五大供应商", "主要销售客户")),
    ("货币资金受限与借款担保", ("使用受到限制", "受限货币资金", "担保情况", "对外担保", "保证借款", "抵押借款", "质押借款")),
    ("监管风险与会计调整", ("行政处罚", "立案调查", "差错更正", "追溯调整", "其他风险警示")),
]


def _extract_key_evidence_snippets(
    text: str,
    source_label: str,
    *,
    max_per_topic: int = 320,
) -> list[dict[str, str]]:
    """Extract compact, topic-labeled evidence snippets from uploaded document text."""
    if not text or len(text.strip()) < 20:
        return []
    compact = re.sub(r"[ \t]+", " ", text)
    compact = re.sub(r"\n{2,}", "\n", compact)
    snippets: list[dict[str, str]] = []
    for topic, keywords in _EVIDENCE_TOPIC_PATTERNS:
        for kw in keywords:
            idx = compact.find(kw)
            if idx >= 0:
                start = max(0, idx - 60)
                end = min(len(compact), idx + max_per_topic)
                excerpt = compact[start:end].replace("\n", " ").strip()
                snippets.append({"topic": topic, "source": source_label, "excerpt": excerpt})
                break
    return snippets


def _parse_text_lines_to_matrix(text: str) -> list[list[str]]:
    """Convert pipe/tab/CSV/multi-space aligned financial text into a 2D cell matrix."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    matrix: list[list[str]] = []
    for ln in lines:
        if re.fullmatch(r"[\s|:\-=]+", ln):
            continue
        if "|" in ln:
            cells = [c.strip() for c in ln.strip("|").split("|")]
        elif "\t" in ln:
            cells = [c.strip() for c in ln.split("\t")]
        elif "," in ln and len(ln.split(",")) >= 3 and not re.search(r"\d,\d{3}", ln):
            cells = [c.strip() for c in ln.split(",")]
        else:
            cells = [c.strip() for c in re.split(r"\s{2,}", ln) if c.strip()]
        if cells:
            matrix.append(cells)
    return matrix


def _parse_xls_file(path: Path) -> tuple[list[dict[str, Any]], str, str]:
    """Parse legacy .xls via xlrd (fallback: LibreOffice headless conversion to .xlsx)."""
    records: list[dict[str, Any]] = []
    try:
        import xlrd

        book = xlrd.open_workbook(str(path))
        for sname in book.sheet_names():
            sheet = book.sheet_by_name(sname)
            matrix = [sheet.row_values(r) for r in range(sheet.nrows)]
            records.extend(_extract_rows_from_matrix(matrix, path.name, sname))
        return records, "parsed" if records else "no_records", ""
    except ImportError:
        pass
    import shutil
    import subprocess
    import tempfile

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory(prefix="df_xls_") as td:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "xlsx", "--outdir", td, str(path)],
                check=False,
                capture_output=True,
                timeout=30,
            )
            converted = Path(td) / f"{path.stem}.xlsx"
            if converted.is_file():
                from openpyxl import load_workbook

                wb = load_workbook(converted, data_only=True, read_only=True)
                for sname in wb.sheetnames:
                    ws = wb[sname]
                    matrix = [list(r) for r in ws.iter_rows(values_only=True)]
                    records.extend(_extract_rows_from_matrix(matrix, path.name, sname))
                wb.close()
                return records, "parsed" if records else "no_records", "经 LibreOffice 转换解析"
    return [], "unsupported_missing_xlrd", "环境未安装 xlrd 或 LibreOffice，无法解析 .xls"


def _parse_docx_file(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]], str, str]:
    """Parse .docx tables + paragraphs via python-docx (fallback: stdlib zipfile+xml)."""
    records: list[dict[str, Any]] = []
    paragraphs_text: list[str] = []
    try:
        from docx import Document

        doc = Document(str(path))
        for idx, tbl in enumerate(doc.tables, 1):
            matrix = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            records.extend(_extract_rows_from_matrix(matrix, path.name, f"表{idx}"))
        for para in doc.paragraphs:
            t = para.text.strip()
            if t:
                paragraphs_text.append(t)
    except ImportError:
        import xml.etree.ElementTree as ET
        import zipfile

        ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
        with zipfile.ZipFile(path, "r") as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        for idx, tbl in enumerate(root.findall(".//w:tbl", ns), 1):
            matrix: list[list[str]] = []
            for tr in tbl.findall("./w:tr", ns):
                row_cells: list[str] = []
                for tc in tr.findall("./w:tc", ns):
                    txt = "".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip()
                    row_cells.append(txt)
                if row_cells:
                    matrix.append(row_cells)
            records.extend(_extract_rows_from_matrix(matrix, path.name, f"表{idx}"))
        for p_el in root.findall(".//w:body/w:p", ns):
            txt = "".join(t.text or "" for t in p_el.findall(".//w:t", ns)).strip()
            if txt:
                paragraphs_text.append(txt)

    notes = _extract_key_evidence_snippets("\n".join(paragraphs_text), path.name)
    status = "parsed" if (records or notes) else "no_records"
    return records, notes, status, ""


def _parse_doc_file(path: Path) -> tuple[list[dict[str, Any]], list[dict[str, str]], str, str]:
    """Parse legacy .doc via LibreOffice conversion to .docx (fallback: antiword)."""
    import shutil
    import subprocess
    import tempfile

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory(prefix="df_doc_") as td:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "docx", "--outdir", td, str(path)],
                check=False,
                capture_output=True,
                timeout=30,
            )
            converted = Path(td) / f"{path.stem}.docx"
            if converted.is_file():
                recs, notes, st, note = _parse_docx_file(converted)
                for r in recs:
                    r["source_location"] = str(r.get("source_location") or "").replace(converted.name, path.name)
                for n in notes:
                    n["source"] = path.name
                return recs, notes, st, note or "经 LibreOffice 转换解析"
    antiword = shutil.which("antiword")
    if antiword:
        proc = subprocess.run([antiword, str(path)], check=False, capture_output=True, timeout=20)
        if proc.returncode == 0 and proc.stdout:
            text = proc.stdout.decode("utf-8", errors="replace")
            recs = _extract_rows_from_matrix(_parse_text_lines_to_matrix(text), path.name)
            notes = _extract_key_evidence_snippets(text, path.name)
            return recs, notes, "parsed" if (recs or notes) else "no_records", "经 antiword 抽取"
    return [], [], "needs_conversion", "环境未安装 LibreOffice/antiword，无法自动解析老版 .doc，请另存为 .docx/.pdf/.xlsx"


def _parse_pdf_file(
    path: Path,
    *,
    max_pages: int = 400,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], str, str]:
    """Parse text-based PDF 3-statements & key notes via PyMuPDF (fitz); flag scanned PDFs."""
    try:
        import fitz  # PyMuPDF
    except ImportError:
        return [], [], "unsupported_missing_pymupdf", "环境未安装 PyMuPDF(fitz)，无法自动解析 PDF"

    doc = fitz.open(str(path))
    try:
        total_pages = len(doc)
        if total_pages == 0:
            return [], [], "no_records", "空 PDF 文件"

        # Sample up to 10 evenly spaced pages to detect scanned PDFs
        sample_step = max(1, total_pages // 10)
        sample_indices = list(range(0, total_pages, sample_step))[:10]
        avg_chars = sum(len(doc[i].get_text("text").strip()) for i in sample_indices) / max(1, len(sample_indices))
        if avg_chars < 30:
            return (
                [],
                [],
                "needs_vision_extraction",
                f"疑似扫描件PDF（共{total_pages}页，页均文本不足30字），需通过视觉识别抽取关键三表",
            )

        records: list[dict[str, Any]] = []
        notes: list[dict[str, str]] = []
        seen_topics: set[str] = set()
        scan_limit = min(total_pages, max_pages)

        for pno in range(scan_limit):
            page = doc[pno]
            text = page.get_text("text") or ""
            if not text.strip():
                continue

            # Skip pure table-of-contents pages
            is_toc = text.count("....") >= 3 or text.count("……") >= 3
            page_label = f"{path.name} P{pno + 1}"

            # 1) Financial statement table extraction
            if not is_toc and any(h in text for h in _PDF_STATEMENT_HEADINGS):
                is_parent_only = (
                    any(k in text for k in ("母公司资产负债表", "母公司利润表", "母公司现金流量表"))
                    and not any(k in text for k in ("合并资产负债表", "合并利润表", "合并现金流量表"))
                )
                unit_hint = "元"
                if re.search(r"单位[：:]\s*亿元", text):
                    unit_hint = "亿元"
                elif re.search(r"单位[：:]\s*万元", text):
                    unit_hint = "万元"
                elif re.search(r"单位[：:]\s*(?:人民币)?元", text):
                    unit_hint = "元"

                page_recs: list[dict[str, Any]] = []
                if hasattr(page, "find_tables"):
                    try:
                        tables = page.find_tables()
                        for tbl in getattr(tables, "tables", []) or []:
                            matrix = tbl.extract()
                            if matrix and len(matrix) >= 2:
                                # Prepend unit hint row if table itself doesn't mention unit
                                top_blob = " ".join(str(c or "") for r in matrix[:2] for c in r)
                                if "单位" not in top_blob:
                                    matrix = [[f"单位：{unit_hint}"]] + matrix
                                page_recs.extend(_extract_rows_from_matrix(matrix, path.name, f"P{pno + 1}"))
                    except Exception:  # noqa: BLE001
                        page_recs = []

                if not page_recs:
                    fallback_matrix = [[f"单位：{unit_hint}"]] + _parse_text_lines_to_matrix(text)
                    page_recs = _extract_rows_from_matrix(fallback_matrix, path.name, f"P{pno + 1}")

                if is_parent_only:
                    for r in page_recs:
                        r["scope"] = "parent"
                records.extend(page_recs)

            # 2) Key evidence & audit-note snippet extraction (at most 1 snippet per topic per file)
            if not is_toc and len(seen_topics) < len(_EVIDENCE_TOPIC_PATTERNS):
                for sn in _extract_key_evidence_snippets(text, page_label):
                    if sn["topic"] not in seen_topics:
                        seen_topics.add(sn["topic"])
                        notes.append(sn)

        # Deduplicate records extracted from overlapping pages (keep first consolidated occurrence)
        deduped: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for r in records:
            k = (str(r["field"]), str(r["period"]), str(r.get("scope") or "consolidated"))
            if k in seen_keys:
                continue
            seen_keys.add(k)
            deduped.append(r)

        status = "parsed" if (deduped or notes) else "no_records"
        note_msg = f"文字型PDF（共{total_pages}页，提取三表{len(deduped)}条、附注线索{len(notes)}条）"
        return deduped, notes, status, note_msg
    finally:
        doc.close()


def parse_user_financial_inputs_with_notes(
    uploaded_files: list[str] | None,
    pasted_financials: str | None,
    workspace_dir: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, str]]]:
    """Parse uploaded xlsx/xls/docx/doc/pdf/csv/json/txt/zip + pasted text into (records, inventory, notes)."""
    all_records: list[dict[str, Any]] = []
    inventory: list[dict[str, Any]] = []
    all_notes: list[dict[str, str]] = []

    def _handle_one_file(resolved: Path, display_name: str | None = None) -> None:
        fname = display_name or resolved.name
        suffix = resolved.suffix.lower()
        file_records: list[dict[str, Any]] = []
        file_notes: list[dict[str, str]] = []
        status = "parsed"
        note = ""
        try:
            if suffix == ".json":
                obj = read_json(resolved)
                raw_list = obj.get("records") if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
                file_records = [r for r in raw_list if isinstance(r, dict) and r.get("field")]
                if isinstance(obj, dict) and isinstance(obj.get("notes"), list):
                    file_notes = [n for n in obj["notes"] if isinstance(n, dict) and n.get("excerpt")]
            elif suffix in (".csv", ".tsv"):
                delim = "\t" if suffix == ".tsv" else ","
                text = resolved.read_text(encoding="utf-8-sig", errors="replace")
                matrix = list(csv.reader(io.StringIO(text), delimiter=delim))
                file_records = _extract_rows_from_matrix(matrix, fname)
            elif suffix in (".txt", ".md"):
                text = resolved.read_text(encoding="utf-8-sig", errors="replace")
                file_records = _extract_rows_from_matrix(_parse_text_lines_to_matrix(text), fname)
                file_notes = _extract_key_evidence_snippets(text, fname)
                if not file_records and not file_notes:
                    status = "no_records"
            elif suffix in (".xlsx", ".xlsm"):
                try:
                    from openpyxl import load_workbook

                    wb = load_workbook(resolved, data_only=True, read_only=True)
                    for sname in wb.sheetnames:
                        ws = wb[sname]
                        matrix = [list(r) for r in ws.iter_rows(values_only=True)]
                        file_records.extend(_extract_rows_from_matrix(matrix, fname, sname))
                    wb.close()
                except ImportError:
                    status = "unsupported_missing_openpyxl"
                    note = "环境未安装 openpyxl，无法解析 xlsx"
            elif suffix == ".xls":
                file_records, status, note = _parse_xls_file(resolved)
            elif suffix == ".docx":
                file_records, file_notes, status, note = _parse_docx_file(resolved)
            elif suffix == ".doc":
                file_records, file_notes, status, note = _parse_doc_file(resolved)
            elif suffix == ".pdf":
                file_records, file_notes, status, note = _parse_pdf_file(resolved)
            elif suffix in _IMAGE_SUFFIXES:
                status = "needs_vision_extraction"
                note = f"图片格式({suffix})需通过视觉识别抽取三表或佐证信息"
            elif suffix == ".zip":
                import tempfile
                import zipfile

                max_members, max_bytes = 20, 100 * 1024 * 1024
                extracted_bytes = 0
                count = 0
                with tempfile.TemporaryDirectory(prefix="df_zip_") as td, zipfile.ZipFile(resolved, "r") as zf:
                    td_root = Path(td).resolve()
                    for info in zf.infolist():
                        if info.is_dir() or count >= max_members:
                            continue
                        extracted_bytes += info.file_size
                        if extracted_bytes > max_bytes:
                            break
                        safe_name = Path(info.filename).name
                        if not safe_name or safe_name.startswith("."):
                            continue
                        target = (td_root / f"{count:02d}_{safe_name}").resolve()
                        if not target.is_relative_to(td_root):
                            continue
                        target.write_bytes(zf.read(info))
                        count += 1
                        _handle_one_file(target, display_name=f"{fname}/{safe_name}")
                return
            else:
                status = "unsupported_format"
                note = f"暂不支持自动解析 {suffix}，需转换为 xlsx/xls/docx/pdf/csv/json 或粘贴主表数据"
        except Exception as exc:  # noqa: BLE001
            status = "parse_error"
            note = str(exc)

        all_records.extend(file_records)
        all_notes.extend(file_notes)
        inventory.append(
            {
                "source": fname,
                "name": fname,
                "kind": "user_upload",
                "format": suffix.lstrip(".") or "unknown",
                "status": status,
                "record_count": len(file_records),
                "note_count": len(file_notes),
                **({"note": note} if note else {}),
            }
        )

    for raw_path in uploaded_files or []:
        resolved = _resolve_upload_path(raw_path, workspace_dir)
        if resolved is None:
            inventory.append(
                {
                    "source": raw_path,
                    "name": Path(str(raw_path)).name,
                    "kind": "user_upload",
                    "status": "not_found",
                    "record_count": 0,
                }
            )
            continue
        _handle_one_file(resolved)

    if pasted_financials and pasted_financials.strip():
        pasted = pasted_financials.strip()
        pasted_records: list[dict[str, Any]] = []
        pasted_notes: list[dict[str, str]] = []
        try:
            if pasted.startswith("{") or pasted.startswith("["):
                obj = json.loads(pasted)
                raw_list = obj.get("records") if isinstance(obj, dict) else (obj if isinstance(obj, list) else [])
                pasted_records = [r for r in raw_list if isinstance(r, dict) and r.get("field")]
                if isinstance(obj, dict) and isinstance(obj.get("notes"), list):
                    pasted_notes = [n for n in obj["notes"] if isinstance(n, dict) and n.get("excerpt")]
            else:
                pasted_records = _extract_rows_from_matrix(_parse_text_lines_to_matrix(pasted), "用户粘贴财务三表")
                pasted_notes = _extract_key_evidence_snippets(pasted, "用户粘贴财务资料")
        except Exception:  # noqa: BLE001
            pasted_records = []
        all_records.extend(pasted_records)
        all_notes.extend(pasted_notes)
        inventory.append(
            {
                "source": "用户粘贴财务资料",
                "name": "用户粘贴财务资料",
                "kind": "user_pasted",
                "status": "parsed" if (pasted_records or pasted_notes) else "no_records",
                "record_count": len(pasted_records),
                "note_count": len(pasted_notes),
            }
        )

    # Cap total user_notes payload cleanly (<= 4000 chars)
    capped_notes: list[dict[str, str]] = []
    total_chars = 0
    for item in all_notes:
        chunk_len = len(item.get("excerpt", "")) + len(item.get("topic", "")) + len(item.get("source", ""))
        if total_chars + chunk_len > 4000:
            break
        capped_notes.append(item)
        total_chars += chunk_len

    return all_records, inventory, capped_notes


def parse_user_financial_inputs(
    uploaded_files: list[str] | None,
    pasted_financials: str | None,
    workspace_dir: Path | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Parse uploaded files and pasted financial text into standard records + inventory."""
    records, inventory, _ = parse_user_financial_inputs_with_notes(uploaded_files, pasted_financials, workspace_dir)
    return records, inventory


def convert_public_finance_report(finance_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Convert get_enterprise_finance_report annual indicators into standard records (CNY 亿元)."""
    if not isinstance(finance_data, dict):
        return []
    ind_map = {
        "营业收入": ("revenue", False),
        "净利润": ("net_profit", False),
        "总资产": ("total_assets", True),
        "净资产": ("total_equity", True),
        "总负债": ("total_liabilities", True),
    }
    records: list[dict[str, Any]] = []
    for item in finance_data.get("财务指标") or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("指标名称") or "").strip()
        if name not in ind_map:
            continue
        std_field, is_instant = ind_map[name]
        unit = str(item.get("单位") or "亿元").strip() or "亿元"
        for pt in item.get("数据") or []:
            if not isinstance(pt, dict):
                continue
            yr = str(pt.get("报告年度") or "").strip()
            val = pt.get("值")
            if not re.fullmatch(r"\d{4}", yr) or not isinstance(val, (int, float)):
                continue
            records.append(
                {
                    "field": std_field,
                    "original_label": name,
                    "period": f"{yr}-12-31" if is_instant else yr,
                    "period_type": "instant" if is_instant else "annual",
                    "value": float(val),
                    "original_value": float(val),
                    "unit": unit,
                    "original_unit": unit,
                    "currency": "CNY",
                    "scope": "consolidated",
                    "adjustment_status": "as_reported",
                    "source_type": "public_annual_report",
                    "document_id": "mcp-finance-report",
                    "source_location": f"行业洞察·get_enterprise_finance_report({yr}年报)",
                    "value_origin": "original",
                }
            )
    return records


_HYDC_STATEMENT_META: dict[str, tuple[str, str, bool]] = {
    "balance_sheet": ("queryBalanceSheet", "资产负债表", True),
    "income_statement": ("queryIncomeStatement", "利润表", False),
    "cash_flow_statement": ("queryCashFlowStatement", "现金流量表", False),
}

# Exact label precedence within a single HYDC statement when multiple rows map to the same canonical field
_HYDC_LABEL_PRIORITY: dict[tuple[str, str], int] = {
    ("total_equity", "所有者权益(或股东权益)合计"): 10,
    ("total_equity", "所有者权益合计"): 10,
    ("total_equity", "股东权益合计"): 10,
    ("total_equity", "归属母公司股东权益合计"): 3,
    ("total_equity", "归属于母公司所有者权益合计"): 3,
    ("revenue", "营业收入"): 10,
    ("revenue", "营业总收入"): 8,
    ("other_receivables", "其他应收款"): 10,
    ("other_receivables", "其他应收款(含利息和股利)"): 6,
    ("other_payables", "其他应付款"): 10,
    ("other_payables", "其他应付款(含利息和股利)"): 6,
    ("fixed_assets", "固定资产"): 10,
    ("fixed_assets", "固定资产合计"): 8,
    ("construction_in_progress", "在建工程"): 10,
    ("construction_in_progress", "在建工程合计"): 8,
}

_HYDC_NOTES_SPLIT_RE = re.compile(
    r"(?:^|\n)(?:---\s*(?:\n|$)|###\s+[^\n]*附注|\*\*📋\s*五、\s*附注)",
    re.MULTILINE,
)


def _extract_hydc_markdown(raw_payload: Any) -> str:
    """Extract Markdown statement text from HYDC query response (plain text or JSON {'table': ...})."""
    if raw_payload is None:
        return ""
    if isinstance(raw_payload, dict):
        for key in ("table", "markdown", "text"):
            val = raw_payload.get(key)
            if isinstance(val, str):
                return val
        return ""
    text = str(raw_payload).strip()
    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return _extract_hydc_markdown(obj)
        except json.JSONDecodeError:
            pass
    return text


def _parse_hydc_amount(raw: str) -> tuple[float, str] | None:
    """Parse HYDC cell amount such as '3335.13 亿', '7732.70 万', '-2000.00' into (value, unit)."""
    s = str(raw or "").strip().replace(",", "").replace("，", "")
    if not s or s in ("-", "—", "--", "N/A", "无", "空"):
        return None
    unit = "元"
    if s.endswith("亿元"):
        unit = "亿元"
        s = s[:-2].strip()
    elif s.endswith("亿"):
        unit = "亿元"
        s = s[:-1].strip()
    elif s.endswith("万元"):
        unit = "万元"
        s = s[:-2].strip()
    elif s.endswith("万"):
        unit = "万元"
        s = s[:-1].strip()
    elif s.endswith("元"):
        unit = "元"
        s = s[:-1].strip()
    num = _parse_numeric_cell(s)
    if num is None:
        return None
    return num, unit


def _hydc_period_from_date(yr: int, mo: int, dy: int, *, is_instant: bool) -> tuple[str, str]:
    if is_instant:
        return f"{yr:04d}-{mo:02d}-{dy:02d}", "instant"
    if mo == 12:
        return f"{yr:04d}", "annual"
    if mo == 3:
        return f"{yr:04d}Q1", "single_quarter"
    if mo == 6:
        return f"{yr:04d}Q1-Q2", "cumulative"
    if mo == 9:
        return f"{yr:04d}Q1-Q3", "cumulative"
    return f"{yr:04d}-{mo:02d}-{dy:02d}", "cumulative"


def _hydc_amount_to_yi(raw: str) -> float | None:
    parsed = _parse_hydc_amount(raw)
    if parsed is None:
        return None
    val, unit = parsed
    if unit == "亿元":
        return round(val, 4)
    if unit == "万元":
        return round(val / 10000.0, 4)
    return round(val / 1e8, 6)


_HYDC_NOTE_SECTIONS: dict[str, dict[str, str]] = {
    "balance_sheet": {
        "货币资金": "cash_breakdown",
        "应收账款": "ar_aging",
        "其他应收款": "other_ar_aging",
        "预付账款": "prepayment_aging",
        "存货": "inventory_breakdown",
        "应收票据": "notes_receivable_breakdown",
    },
    "income_statement": {
        "财务费用": "finance_expense_breakdown",
        "研发支出": "rd_expenditure_breakdown",
        "研发费用": "rd_expense_breakdown",
        "销售费用": "selling_expense_breakdown",
        "管理费用": "admin_expense_breakdown",
    },
}


def parse_hydc_notes(raw_payload: Any, statement_kind: str) -> dict[str, dict[str, float]]:
    """Extract high-value structured notes tables from HYDC Markdown statement appendix."""
    md = _extract_hydc_markdown(raw_payload)
    if not md or "未找到" in md[:120]:
        return {}
    parts = _HYDC_NOTES_SPLIT_RE.split(md, maxsplit=1)
    if len(parts) < 2:
        return {}
    notes_body = parts[1]

    if statement_kind == "cash_flow_statement":
        cf_notes: dict[str, float] = {}
        wanted = (
            "资产减值准备",
            "信用减值损失",
            "固定资产折旧",
            "使用权资产摊销/折旧",
            "无形资产摊销",
            "长期待摊费用摊销",
        )
        for line in notes_body.splitlines():
            s = line.strip()
            if not s.startswith("|") or not s.endswith("|"):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2:
                continue
            lbl = re.sub(r"^(?:加|减)[：:\s]*", "", cells[0]).strip()
            if any(w in lbl for w in wanted):
                v = _hydc_amount_to_yi(cells[1])
                if v is not None:
                    cf_notes[lbl] = v
        return {"cf_indirect_notes": cf_notes} if cf_notes else {}

    section_map = _HYDC_NOTE_SECTIONS.get(statement_kind)
    if not section_map:
        return {}

    out: dict[str, dict[str, float]] = {}
    current_key: str | None = None
    val_col_idx = -1
    for line in notes_body.splitlines():
        s = line.strip()
        if s.startswith("**") and s.endswith("**") and len(s) > 4:
            title = s.strip("*").strip()
            current_key = section_map.get(title)
            val_col_idx = -1
            continue
        if not current_key or not s.startswith("|") or not s.endswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        if cells[0] == "项目":
            # Prefer 期末余额 or 本期金额 column (usually last column)
            val_col_idx = len(cells) - 1
            for idx, hdr in enumerate(cells):
                if any(tok in hdr for tok in ("期末余额", "本期金额")):
                    val_col_idx = idx
                    break
            continue
        if re.fullmatch(r"[:\-\s]+", cells[0]):
            continue
        lbl = cells[0]
        if "特别调整" in lbl or lbl.startswith("##"):
            continue
        c_idx = val_col_idx if 0 < val_col_idx < len(cells) else len(cells) - 1
        v = _hydc_amount_to_yi(cells[c_idx])
        if v is not None:
            out.setdefault(current_key, {})[lbl] = v
    return out


def parse_hydc_statement(
    raw_payload: Any,
    statement_kind: str,
    *,
    company_code: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Parse a HYDC Markdown financial statement into normalized input records + metadata."""
    if statement_kind not in _HYDC_STATEMENT_META:
        raise ValueError(f"unsupported HYDC statement_kind: {statement_kind}")
    _, statement_cn, is_instant = _HYDC_STATEMENT_META[statement_kind]
    md = _extract_hydc_markdown(raw_payload)
    if not md or "未找到" in md[:120]:
        return [], {"status": "empty"}

    # Parse cutoff date from header: **截止日期**: 2025年12月31日
    m_date = re.search(r"截止日期[^0-9]*(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", md)
    if not m_date:
        m_date = re.search(r"截止日期[^0-9]*(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", md)
    if not m_date:
        return [], {"status": "unparseable_header"}
    yr, mo, dy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
    period_str, period_type = _hydc_period_from_date(yr, mo, dy, is_instant=is_instant)

    scope_val = "parent" if re.search(r"报表类型[^|\n]*母公司", md) else "consolidated"
    adj_val = "as_reported" if re.search(r"调整[^|\n]*未调整", md) else "adjusted"

    # Isolate main statement body from notes sections
    main_body = _HYDC_NOTES_SPLIT_RE.split(md, maxsplit=1)[0]

    best_by_field: dict[str, tuple[int, dict[str, Any]]] = {}
    for line in main_body.splitlines():
        s = line.strip()
        if not s.startswith("|") or not s.endswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 2:
            continue
        raw_label, raw_amt = cells[0], cells[1]
        if not raw_label or raw_label == "项目" or re.fullmatch(r"[:\-\s]+", raw_label):
            continue
        if raw_label.startswith("##") or "##" in raw_label:
            continue

        # Try exact trimmed label first, then cleaned label
        trimmed_label = re.sub(r"^[一二三四五六七八九十\d]+[、.．)）\s]+", "", raw_label).strip()
        trimmed_label = re.sub(r"^(?:其中|减|加)[：:\s]*", "", trimmed_label).strip()
        std_field = LINE_ITEM_MAP.get(trimmed_label)
        matched_label = trimmed_label
        if not std_field:
            cleaned = _clean_line_label(raw_label)
            std_field = LINE_ITEM_MAP.get(cleaned)
            matched_label = cleaned
        if not std_field:
            continue

        # Keep balance-sheet fields only from balance_sheet, duration fields only from income/cash_flow
        field_is_instant = std_field in INSTANT_FIELD_SET
        if field_is_instant != is_instant:
            continue

        parsed_amt = _parse_hydc_amount(raw_amt)
        if parsed_amt is None:
            continue
        val, unit = parsed_amt

        prio = _HYDC_LABEL_PRIORITY.get((std_field, matched_label), 5)
        rec = {
            "field": std_field,
            "original_label": raw_label,
            "period": period_str,
            "period_type": period_type,
            "value": val,
            "original_value": val,
            "unit": unit,
            "original_unit": unit,
            "currency": "CNY",
            "scope": scope_val,
            "adjustment_status": adj_val,
            "source_type": "public_annual_report",
            "document_id": f"hydc-{company_code}",
            "source_location": f"行业洞察·HYDC({statement_cn}/{period_str})",
            "value_origin": "original",
        }
        prev = best_by_field.get(std_field)
        if prev is None or prio > prev[0]:
            best_by_field[std_field] = (prio, rec)

    records = [pair[1] for pair in best_by_field.values()]
    meta = {
        "status": "ok" if records else "empty",
        "year": yr,
        "month": mo,
        "day": dy,
        "period": period_str,
        "period_type": period_type,
        "scope": scope_val,
        "adjustment_status": adj_val,
        "record_count": len(records),
    }
    return records, meta


def _resolve_hydc_company_code(
    runner: "QueryRunner",
    hydc_client: Any,
    company_name: str,
    credit_code: str | None,
) -> tuple[str | None, dict[str, Any]]:
    """Resolve HYDC company_code with strict credit_code or exact company_name matching."""
    kw = (company_name or "").strip()
    if not kw:
        return None, {"status": "skipped_empty_name"}
    cmd = f"economicData queryCompanyID --keyword {kw}"
    raw, err = runner.call_hydc(hydc_client, "hydc_queryCompanyID", cmd)
    if err or raw is None:
        return None, {"status": "error", "error": err or "empty response"}
    obj = raw
    if isinstance(raw, str):
        try:
            obj = json.loads(raw)
        except json.JSONDecodeError:
            return None, {"status": "parse_error"}
    candidates: list[dict[str, Any]] = []
    if isinstance(obj, dict):
        res = obj.get("result")
        if isinstance(res, dict) and isinstance(res.get("list"), list):
            candidates = [c for c in res["list"] if isinstance(c, dict)]
        elif isinstance(obj.get("list"), list):
            candidates = [c for c in obj["list"] if isinstance(c, dict)]
    if not candidates:
        return None, {"status": "not_found"}

    cc_target = (credit_code or "").strip().upper()
    matched: dict[str, Any] | None = None
    if cc_target:
        for item in candidates:
            item_cc = str(item.get("credit_code") or "").strip().upper()
            item_code = str(item.get("company_code") or "").strip()
            if item_cc == cc_target and item_code:
                matched = item
                break
    if matched is None:
        for item in candidates:
            item_name = str(item.get("company_name") or "").strip()
            item_code = str(item.get("company_code") or "").strip()
            if item_name == kw and item_code:
                if cc_target:
                    item_cc = str(item.get("credit_code") or "").strip().upper()
                    if item_cc and item_cc != cc_target:
                        continue
                matched = item
                break

    if matched is None:
        return None, {"status": "no_company_code"}
    code = str(matched.get("company_code") or "").strip()
    if not code:
        return None, {"status": "no_company_code"}
    return code, {
        "status": "matched",
        "company_code": code,
        "secu_list": matched.get("secu_list") or [],
        "market_list": matched.get("market_list") or [],
    }


def _quarter_token(year: int, month: int) -> str | None:
    q_map = {3: 1, 6: 2, 9: 3, 12: 4}
    q = q_map.get(month)
    if not q:
        return None
    return f"{year % 100:02d}Q{q}"


def _plan_hydc_quarters(latest_yr: int, latest_mo: int) -> list[str]:
    """Plan HYDC quarter tokens: last 3 full calendar years (12 quarters) + available quarters of current year.

    - If latest filing is interim (Q1/Q2/Q3 of latest_yr): returns Q1..latest_q of latest_yr
      plus Q1..Q4 of (latest_yr-1, latest_yr-2, latest_yr-3) -> 13..15 quarters.
    - If latest filing is annual (Q4 of latest_yr): returns Q1..Q4 of (latest_yr, latest_yr-1, latest_yr-2)
      -> 12 quarters.
    """
    latest_q = {3: 1, 6: 2, 9: 3, 12: 4}.get(latest_mo, 4)
    tokens: list[str] = []
    if latest_mo != 12:
        for q in range(latest_q, 0, -1):
            tokens.append(f"{latest_yr % 100:02d}Q{q}")
        full_years = (latest_yr - 1, latest_yr - 2, latest_yr - 3)
    else:
        full_years = (latest_yr, latest_yr - 1, latest_yr - 2)
    for yr in full_years:
        for q in (4, 3, 2, 1):
            tokens.append(f"{yr % 100:02d}Q{q}")
    return tokens


def collect_hydc_financials(
    scope: dict[str, Any],
    runner: "QueryRunner",
    hydc_client: Any,
    check_cancel: Callable[[], None],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Collect last 3 full years (12 quarters) + current-year available quarters of 3-statements from HYDC."""
    if hydc_client is None or not getattr(hydc_client, "available", False):
        return [], {"status": "skipped_no_key", "has_full_statements": False}

    check_cancel()
    company_code, match_meta = _resolve_hydc_company_code(
        runner,
        hydc_client,
        str(scope.get("company_name") or ""),
        scope.get("credit_code"),
    )
    if not company_code:
        return [], {**match_meta, "has_full_statements": False}

    # Probe latest consolidated balance sheet first (2 calls total if company has no public filings)
    bs_latest_cmd = f"economicData queryBalanceSheet --companycode {company_code} --merged 1"
    bs_raw, bs_err = runner.call_hydc(hydc_client, "hydc_queryBalanceSheet_latest", bs_latest_cmd)
    if bs_err:
        return [], {"status": "error", "company_code": company_code, "error": bs_err, "has_full_statements": False}
    bs_records, bs_meta = parse_hydc_statement(bs_raw, "balance_sheet", company_code=company_code)
    if not bs_records or bs_meta.get("status") != "ok":
        return [], {"status": "no_statements", "company_code": company_code, "has_full_statements": False}

    latest_yr = int(bs_meta["year"])
    latest_mo = int(bs_meta["month"])
    latest_qtok = _quarter_token(latest_yr, latest_mo)

    # Plan: last 3 full calendar years (12 quarters) + available quarters of current year (BS/IS/CF)
    planned_qtoks = _plan_hydc_quarters(latest_yr, latest_mo)
    tasks: list[tuple[str, str | None]] = []
    for qtok in planned_qtoks:
        if qtok != latest_qtok:
            tasks.append(("balance_sheet", qtok))
        tasks.append(("income_statement", qtok))
        tasks.append(("cash_flow_statement", qtok))

    all_records: list[dict[str, Any]] = list(bs_records)
    statement_kinds_seen: set[str] = {"balance_sheet"}
    periods_seen: set[str] = {str(bs_meta["period"])}
    notes_by_period: dict[str, dict[str, dict[str, float]]] = {}
    latest_note_period = f"{latest_yr:04d}" if latest_mo == 12 else f"{latest_yr:04d}-{latest_mo:02d}-{int(bs_meta['day']):02d}"
    bs_latest_notes = parse_hydc_notes(bs_raw, "balance_sheet")
    if bs_latest_notes:
        notes_by_period.setdefault(latest_note_period, {}).update(bs_latest_notes)
    errors: dict[str, str] = {}

    def _fetch_one(kind: str, qtok: str | None) -> tuple[str, str | None, list[dict[str, Any]], dict[str, Any], dict[str, dict[str, float]], str | None]:
        fn_name = _HYDC_STATEMENT_META[kind][0]
        cmd = f"economicData {fn_name} --companycode {company_code} --merged 1"
        if qtok:
            cmd += f" --quarter {qtok}"
        alias = f"hydc_{fn_name}_{qtok or 'latest'}"
        raw, err = runner.call_hydc(hydc_client, alias, cmd)
        if err or raw is None:
            return kind, qtok, [], {"status": "failed"}, {}, err or "empty"
        recs, meta = parse_hydc_statement(raw, kind, company_code=company_code)
        notes = parse_hydc_notes(raw, kind)
        return kind, qtok, recs, meta, notes, None

    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_fetch_one, kind, qtok) for kind, qtok in tasks]
        for fut in as_completed(futs):
            check_cancel()
            kind, qtok, recs, meta, notes, err = fut.result()
            if err:
                errors[f"{kind}:{qtok or 'latest'}"] = err
                continue
            if recs:
                all_records.extend(recs)
                statement_kinds_seen.add(kind)
                if meta.get("period"):
                    periods_seen.add(str(meta["period"]))
            if notes and meta.get("year"):
                n_period = (
                    f"{int(meta['year']):04d}"
                    if int(meta.get("month") or 0) == 12
                    else str(meta.get("period") or qtok or "latest")
                )
                notes_by_period.setdefault(n_period, {}).update(notes)

    # Deduplicate by (field, period, period_type) preserving first occurrence
    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for rec in all_records:
        key = (str(rec["field"]), str(rec["period"]), str(rec["period_type"]))
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(rec)

    has_full = statement_kinds_seen == {"balance_sheet", "income_statement", "cash_flow_statement"}
    return deduped, {
        "status": "ok",
        "company_code": company_code,
        "secu_list": match_meta.get("secu_list") or [],
        "market_list": match_meta.get("market_list") or [],
        "statement_kinds": sorted(statement_kinds_seen),
        "periods": sorted(periods_seen),
        "record_count": len(deduped),
        "has_full_statements": has_full,
        "notes_by_period": notes_by_period,
        "has_notes": bool(notes_by_period),
        **({"errors": errors} if errors else {}),
    }


def merge_public_records(
    hydc_records: list[dict[str, Any]],
    mcp_records: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge HYDC full 3-statements (primary) with MCP summary records (fallback for uncovered periods)."""
    if not hydc_records:
        return list(mcp_records)
    merged = list(hydc_records)
    covered = {(str(r["field"]), str(r["period"]), str(r["period_type"])) for r in hydc_records}
    for rec in mcp_records:
        key = (str(rec["field"]), str(rec["period"]), str(rec["period_type"]))
        if key not in covered:
            merged.append(rec)
            covered.add(key)
    return merged


class QueryRunner:
    """Thread-safe durable query runner with on-disk evidence archival."""

    def __init__(self, work_dir: Path, scope: dict[str, Any], dispatcher: Any, check_cancel: Callable[[], None]) -> None:
        self.work_dir = work_dir
        self.scope = scope
        self.dispatcher = dispatcher
        self.check_cancel = check_cancel
        self._lock = threading.Lock()
        self.records_path = work_dir / RECORDS_FILE
        if self.records_path.is_file():
            self.journal = read_json(self.records_path)
        else:
            self.journal = {"scope": scope, "queries": []}
        self._by_id: dict[str, dict[str, Any]] = {
            r["id"]: r for r in self.journal.get("queries", []) if isinstance(r, dict) and r.get("id")
        }

    def call(self, alias: str, arguments: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        self.check_cancel()
        qid = query_hash(alias, arguments)
        with self._lock:
            existing = self._by_id.get(qid)
            if existing and existing.get("snapshot") and (self.work_dir / existing["snapshot"]).is_file():
                return read_json(self.work_dir / existing["snapshot"]), None

        record: dict[str, Any] = {
            "id": qid,
            "tool": alias,
            "arguments": arguments,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            raw = self.dispatcher.call(alias, arguments)
            envelope = unwrap(raw)
            status = envelope.get("状态码")
            if status and status not in {"查询成功", "查询无数据"}:
                raise ValueError(f"服务返回未确认状态：{status}")
            snap_rel = f"evidence/{qid}.raw.json"
            write_json(self.work_dir / snap_rel, envelope)
            record["snapshot"] = snap_rel
            record["status"] = "empty" if status == "查询无数据" else "ok"
            with self._lock:
                self._by_id[qid] = record
                self.journal["queries"] = list(self._by_id.values())
                write_json(self.records_path, self.journal)
            return envelope, None
        except Exception as exc:  # noqa: BLE001
            record["status"] = "failed"
            record["issue"] = str(exc)
            with self._lock:
                self._by_id[qid] = record
                self.journal["queries"] = list(self._by_id.values())
                write_json(self.records_path, self.journal)
            return None, str(exc)

    def call_hydc(self, hydc_client: Any, alias: str, command: str) -> tuple[Any | None, str | None]:
        self.check_cancel()
        arguments = {"command": command}
        qid = query_hash(alias, arguments)
        with self._lock:
            existing = self._by_id.get(qid)
            if existing and existing.get("snapshot") and (self.work_dir / existing["snapshot"]).is_file():
                cached = read_json(self.work_dir / existing["snapshot"])
                return cached.get("data"), None

        record: dict[str, Any] = {
            "id": qid,
            "tool": alias,
            "source": "cece-hydc-data",
            "arguments": arguments,
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            data = hydc_client.query(command)
            snap_rel = f"evidence/{qid}.raw.json"
            write_json(self.work_dir / snap_rel, {"command": command, "data": data})
            record["snapshot"] = snap_rel
            is_empty = isinstance(data, str) and "未找到" in data[:120]
            record["status"] = "empty" if is_empty else "ok"
            with self._lock:
                self._by_id[qid] = record
                self.journal["queries"] = list(self._by_id.values())
                write_json(self.records_path, self.journal)
            return data, None
        except Exception as exc:  # noqa: BLE001
            record["status"] = "failed"
            record["issue"] = str(exc)
            with self._lock:
                self._by_id[qid] = record
                self.journal["queries"] = list(self._by_id.values())
                write_json(self.records_path, self.journal)
            return None, str(exc)


def run_collection(
    work_dir: Path,
    params: dict[str, Any],
    check_cancel: Callable[[], None],
    *,
    dispatcher: Any | None = None,
    hydc_client: Any | None = None,
    workspace_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute full dual-source collection (14 MCP tools + HYDC 3-statements + uploaded/pasted parser)."""
    check_cancel()
    disp = dispatcher or UpstreamDispatcher()
    # Only instantiate live HydcClient automatically in production (when dispatcher is not mocked)
    hydc = hydc_client if hydc_client is not None else (HydcClient() if dispatcher is None else None)
    as_of = params.get("as_of") or date.today().isoformat()
    raw_name = (params.get("company_name") or "").strip()
    credit_code = (params.get("credit_code") or "").strip()
    allow_unverified = bool(params.get("allow_unverified_entity"))
    entity_verified = bool(credit_code)

    # Resolve entity via NER if credit_code not provided and not explicitly unverified
    if not credit_code and not allow_unverified:
        inspected = inspect_scope(disp, raw_name)
        if inspected["status"] == "unique":
            raw_name = inspected["selected"]["name"]
            credit_code = inspected["selected"].get("credit_code") or ""
            entity_verified = True
        elif inspected["status"] == "ambiguous":
            raise NeedsClarification(
                {
                    "field": "company_name",
                    "message": f"企业「{raw_name}」命中多家候选，请从列表中选择：",
                    "candidates": inspected["candidates"],
                }
            )
        elif inspected["status"] == "not_found":
            if not (params.get("uploaded_files") or params.get("pasted_financials")):
                raise NeedsClarification(
                    {
                        "field": "company_name",
                        "message": f"行业洞察未找到企业「{raw_name}」，请提供工商全称或统一社会信用代码，或上传财务三表文件。",
                        "candidates": [],
                    }
                )
            entity_verified = False

    scope: dict[str, Any] = {
        "company_name": raw_name,
        "credit_code": credit_code or None,
        "entity_verified": entity_verified,
        "as_of": as_of,
    }

    # Parse user-uploaded / pasted financial statements and key evidence notes
    user_records, upload_inventory, user_notes = parse_user_financial_inputs_with_notes(
        params.get("uploaded_files"),
        params.get("pasted_financials"),
        workspace_dir,
    )

    # Concurrently call all 14 enterprise MCP tools; pass credit_code where supported
    runner = QueryRunner(work_dir, scope, disp, check_cancel)
    cc_arg = {"credit_code": credit_code} if credit_code else {}
    mcp_tasks: dict[str, tuple[str, dict[str, Any]]] = {
        "basic": ("get_enterprise_basic", {"company_name": raw_name, **cc_arg}),
        "tags": ("get_enterprise_tags", {"company_name": raw_name, **cc_arg}),
        "shareholders": ("get_enterprise_shareholders", {"company_name": raw_name, **cc_arg}),
        "management": ("get_enterprise_management", {"company_name": raw_name, **cc_arg}),
        "controller": ("get_enterprise_controller_beneficial", {"company_name": raw_name}),
        "graphy": ("get_company_graphy", {"company_name": raw_name, "depth": 2, **cc_arg}),
        "finance_report": ("get_enterprise_finance_report", {"company_name": raw_name}),
        "supply_chain": ("get_enterprise_supply_chain", {"company_name": raw_name}),
        "credit_line": ("get_enterprise_credit_line", {"company_name": raw_name}),
        "credit_rating": ("get_enterprise_credit_rating", {"company_name": raw_name}),
        "financing_stats": ("get_enterprise_financing_stats", {"company_name": raw_name}),
        "risk": ("get_enterprise_risk", {"company_name": raw_name}),
        "announcement": ("get_enterprise_announcement", {"company_name": raw_name}),
        "opinion": ("get_enterprise_opinion", {"company_name": raw_name}),
    }

    mcp_results: dict[str, dict[str, Any] | None] = {}
    mcp_errors: dict[str, str] = {}
    if raw_name:
        with ThreadPoolExecutor(max_workers=4) as pool:
            fmap = {
                pool.submit(runner.call, alias, args): key
                for key, (alias, args) in mcp_tasks.items()
            }
            for fut in as_completed(fmap):
                check_cancel()
                key = fmap[fut]
                resp, err = fut.result()
                mcp_results[key] = resp
                if err:
                    mcp_errors[key] = err

    def data_of(key: str) -> dict[str, Any]:
        r = mcp_results.get(key)
        if not isinstance(r, dict):
            return {}
        d = r.get("数据")
        return d if isinstance(d, dict) else {}

    # Backfill credit_code from get_enterprise_basic if missing
    basic_data = data_of("basic")
    if not scope["credit_code"] and basic_data.get("统一社会信用代码"):
        scope["credit_code"] = str(basic_data["统一社会信用代码"])
        scope["entity_verified"] = True

    finance_report_data = data_of("finance_report")
    mcp_public_records = convert_public_finance_report(finance_report_data)

    hydc_records: list[dict[str, Any]] = []
    hydc_meta: dict[str, Any] = {"status": "skipped_no_key", "has_full_statements": False}
    if raw_name and hydc is not None:
        hydc_records, hydc_meta = collect_hydc_financials(scope, runner, hydc, check_cancel)

    public_records = merge_public_records(hydc_records, mcp_public_records)
    has_full_public_statements = bool(hydc_meta.get("has_full_statements"))
    scope["has_full_public_statements"] = has_full_public_statements
    scope["public_statement_source"] = (
        "hydc_full_statements"
        if has_full_public_statements
        else ("mcp_summary_only" if public_records else "none")
    )
    scope["hydc_status"] = str(hydc_meta.get("status") or "skipped_no_key")
    if hydc_meta.get("company_code"):
        scope["hydc_company_code"] = str(hydc_meta["company_code"])

    if user_records:
        scope["data_mode"] = "dual_source" if (public_records or scope["entity_verified"]) else "upload_only"
    elif public_records:
        scope["data_mode"] = "public_only"
    else:
        scope["data_mode"] = "limited_no_financials"

    hydc_notes = hydc_meta.get("notes_by_period") if isinstance(hydc_meta.get("notes_by_period"), dict) else {}
    scope["has_hydc_notes"] = bool(hydc_notes)

    bundle: dict[str, Any] = {
        "scope": scope,
        "user_records": user_records,
        "user_notes": user_notes,
        "public_records": public_records,
        "hydc_records": hydc_records,
        "hydc_notes": hydc_notes,
        "hydc_meta": hydc_meta,
        "upload_inventory": upload_inventory,
        "mcp_errors": mcp_errors,
        "mcp_status": {
            key: (
                "failed"
                if key in mcp_errors
                else ("ok" if data_of(key) else ("empty" if mcp_results.get(key) else "not_queried"))
            )
            for key in mcp_tasks
        },
        "basic": basic_data,
        "tags": data_of("tags"),
        "shareholders": data_of("shareholders"),
        "management": data_of("management"),
        "controller": data_of("controller"),
        "graphy": data_of("graphy"),
        "finance_report": finance_report_data,
        "supply_chain": data_of("supply_chain"),
        "credit_line": data_of("credit_line"),
        "credit_rating": data_of("credit_rating"),
        "financing_stats": data_of("financing_stats"),
        "risk": data_of("risk"),
        "announcement": data_of("announcement"),
        "opinion": data_of("opinion"),
    }

    materials = build_materials(work_dir, bundle)
    return {
        "scope": scope,
        "materials": materials,
        "summary": {
            "company_name": scope["company_name"],
            "credit_code": scope.get("credit_code"),
            "data_mode": scope["data_mode"],
            "has_full_public_statements": has_full_public_statements,
            "has_hydc_notes": bool(hydc_notes),
            "public_statement_source": scope["public_statement_source"],
            "hydc_status": scope["hydc_status"],
            "hydc_record_count": len(hydc_records),
            "user_record_count": len(user_records),
            "public_record_count": len(public_records),
            "mcp_ok_count": sum(1 for v in bundle["mcp_status"].values() if v == "ok"),
            "mcp_failed_count": len(mcp_errors),
        },
    }
