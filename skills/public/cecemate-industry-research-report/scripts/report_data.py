"""Pure-function extraction, archival and read-only evidence viewer for region-industry reports."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

RECORDS = "取数记录.json"
DATA = "报告数据.json"

QUALIFICATION_ORDER: tuple[str, ...] = (
    "A股上市",
    "新三板企业",
    "发债企业",
    "私募创投企业",
    "标准制定企业",
    "专精特新小巨人",
    "专精特新中小企业",
    "高新技术企业",
    "科技型中小企业",
    "制造业单项冠军",
    "企业技术中心",
)

# Normalize slight upstream naming variants into the canonical 11 labels
_QUAL_ALIASES: dict[str, str] = {
    "单项制造冠军": "制造业单项冠军",
    "专精特新“小巨人”": "专精特新小巨人",
    "专精特新\"小巨人\"": "专精特新小巨人",
    "专精特新小巨人企业": "专精特新小巨人",
    "A股上市公司": "A股上市",
}

MODULES: dict[str, tuple[str, ...]] = {
    "scope": (
        "search_region_by_name",
        "search_industry_by_name",
        "search_park_by_name",
        "search_enterprise_by_name",
        "get_region_tree",
    ),
    "basic": (
        "get_industry_detail",
        "get_industry_evaluation",
        "get_industry_company_portrait",
        "get_industry_innovation",
        "get_industry_listed_financial",
    ),
    "chain": (
        "get_industry_chain_tree",
        "get_industry_score_node_contrast",
    ),
    "comparison": ("get_industry_score_region_contrast",),
    "financing": (
        "get_industry_financing_overview",
        "get_industry_financing_trend",
        "get_industry_financing_events",
        "get_industry_investors",
    ),
    "policy": (
        "get_industry_policy_list",
        "get_industry_policy_detail",
        "policy_advance_search",
        "get_policy_detail",
    ),
    "companies": (
        "find_companies",
        "get_enterprise_basic",
        "get_enterprise_tags",
    ),
    "news": (
        "search_opinion_events",
        "get_enterprise_opinion",
    ),
    "external": (
        "search_pro",
    ),
}

_EXCLUDED_POLICY_TYPES = {"申报通知", "公示公告"}
_EXCLUDED_POLICY_TITLE_KEYWORDS = ("公示", "名单公布", "会议通知", "申报通知", "征集通知", "拟入选")

# Mod 22: Positive operating-related opinion whitelist & strict exclusion blacklist
_OPINION_POSITIVE_PRIORITY_KEYWORDS: tuple[str, ...] = (
    "投产", "扩产", "扩建", "竣工", "开工", "产能", "产线", "基地",
    "中标", "订单", "签约", "大单", "采购合同",
    "新品", "新产品", "发布", "上市", "量产", "流片", "交付",
    "融资", "增资", "领投", "战略投资", "获投",
    "渠道", "门店", "出海", "海外", "拓展",
    "预增", "扭亏", "增长", "营收", "净利润",
    "战略合作", "合作协议", "联合",
    "获批", "注册证", "临床", "专利", "突破", "首台", "首个", "认证",
)
_OPINION_EXCLUDE_KEYWORDS: tuple[str, ...] = (
    "股价", "异常波动", "交易风险", "交易异动", "涨停", "跌停", "回落",
    "e互动", "互动易", "投资者质询", "质询", "提问", "答复投资者", "投资者关系",
    "回购", "护盘", "增持股份",
    "减持", "质押", "解除质押", "冻结",
    "诉讼", "仲裁", "处罚", "罚单", "立案", "监管问询", "问询函", "警示函", "监管函", "关注函",
    "澄清公告", "澄清", "辟谣",
    "会议通知", "股东大会", "董事会决议", "监事会", "召开", "停牌", "复牌",
)

_MUNICIPALITIES = ("北京市", "上海市", "天津市", "重庆市")
_DOWNSTREAM_L1_KEYWORDS = ("下游", "应用", "流通", "销售", "终端", "渠道", "服务")


def format_region_fullname(
    name: str | None = None,
    full_name: str | None = None,
    region_code: str | None = None,
) -> str:
    """G3: Normalize region name to canonical 3-level full name without '市辖区'."""
    raw = str(full_name or name or "").strip()
    if not raw:
        return ""
    # Split slash/space separated components and deduplicate consecutive identical parts
    parts = [p.strip() for p in re.split(r"[/\s]+", raw) if p.strip()]
    cleaned: list[str] = []
    for p in parts:
        if p in ("市辖区", "县", "省直辖县级行政区划", "自治区直辖县级行政区划"):
            continue
        if cleaned and cleaned[-1] == p:
            continue
        cleaned.append(p)
    joined = "".join(cleaned)
    # Strip embedded 市辖区 or duplicated municipality prefix like 上海市上海市浦东新区
    joined = joined.replace("市辖区", "")
    for mun in _MUNICIPALITIES:
        if joined.startswith(mun + mun):
            joined = mun + joined[len(mun) * 2 :]
    return joined or str(name or "").strip()


def clean_policy_issuer(raw: Any) -> str:
    """Mod 21: Official agency names joined by '、', without '等' or inline source tags."""
    text = str(raw or "").strip()
    if not text:
        return "—"
    # Remove trailing inline source tags like （来源：xxx网站）
    text = re.sub(r"[（(]\s*来源[:：][^）)]*[）)]", "", text).strip()
    # Replace comma / semicolon / space separators with '、'
    parts = [p.strip() for p in re.split(r"[、,，;；]+", text) if p.strip()]
    cleaned = [re.sub(r"等(?:[一二三四五六七八九十两多\d]+)?(?:部门|单位|机关|部委)?$", "", p).strip() for p in parts]
    cleaned = [p for p in cleaned if p]
    return "、".join(cleaned) if cleaned else "—"


def format_policy_date(raw: Any) -> tuple[str, bool]:
    """Mod 21: Normalize date to YYYY-MM-DD or YYYY-MM; returns (formatted, is_month_only)."""
    text = str(raw or "").strip()
    if not text:
        return "—", False
    m_full = re.search(r"(\d{4})[-/.年](\d{1,2})[-/.月](\d{1,2})", text)
    if m_full:
        return f"{int(m_full.group(1)):04d}-{int(m_full.group(2)):02d}-{int(m_full.group(3)):02d}", False
    m_ym = re.search(r"(\d{4})[-/.年](\d{1,2})", text)
    if m_ym:
        return f"{int(m_ym.group(1)):04d}-{int(m_ym.group(2)):02d}", True
    return text[:10], False


def select_core_segment_rows(
    tree_root: dict[str, Any] | None,
    *,
    max_rows: int = 20,
) -> list[dict[str, Any]]:
    """G5 (upstream/midstream priority, ignoring weight): extract core segments (L2) and subnodes (L3).

    Returns ordered rows (<= max_rows), guaranteeing >= 1 row per core segment,
    with 'core_code', 'core_name', 'sub_code', 'sub_name', 'node_code' (effective code),
    'l1_name', 'l1_order', 'local_count', 'rowspan' (first row of group >0, others 0),
    'group_idx' (0-based core group index for left color bar).
    """
    if not isinstance(tree_root, dict):
        return []
    l1_list = [n for n in (tree_root.get("下级节点") or []) if isinstance(n, dict)]
    if not l1_list:
        return []

    def _is_downstream(l1: dict[str, Any]) -> bool:
        seg_ord = str(l1.get("链段序号") or "").strip()
        if seg_ord:
            return "下游" in seg_ord
        nm = str(l1.get("节点名称") or "")
        return any(kw in nm for kw in _DOWNSTREAM_L1_KEYWORDS)

    def _l1_rank(l1: dict[str, Any], orig_idx: int) -> tuple[int, int]:
        seg_ord = str(l1.get("链段序号") or "").strip()
        if "上游" in seg_ord:
            return (0, orig_idx)
        if "中游" in seg_ord:
            return (1, orig_idx)
        return (2, orig_idx)

    # Filter to upstream & midstream L1 segments; fallback to non-downstream or first 2 L1s
    eligible_l1 = [
        (idx, l1) for idx, l1 in enumerate(l1_list) if not _is_downstream(l1)
    ]
    if not eligible_l1:
        eligible_l1 = list(enumerate(l1_list[:2]))
    eligible_l1.sort(key=lambda pair: _l1_rank(pair[1], pair[0]))

    # Collect core segments (L2 children of eligible L1) and their subnodes (L3 children)
    groups: list[dict[str, Any]] = []
    for _, l1 in eligible_l1:
        l1_name = str(l1.get("节点名称") or "")
        l1_ord = str(l1.get("链段序号") or "")
        l2_kids = [n for n in (l1.get("下级节点") or []) if isinstance(n, dict)]
        if not l2_kids:
            # Degenerate L1 with no L2 children -> L1 itself becomes a core group
            groups.append(
                {
                    "l1_name": l1_name,
                    "l1_order": l1_ord,
                    "core_code": str(l1.get("产业编码") or ""),
                    "core_name": l1_name,
                    "core_count": l1.get("企业数量"),
                    "core_score": l1.get("综合评分"),
                    "subnodes": [],
                }
            )
            continue
        for l2 in l2_kids:
            l3_kids = [n for n in (l2.get("下级节点") or []) if isinstance(n, dict)]
            # Sort subnodes within each core segment by local company count descending
            l3_sorted = sorted(
                l3_kids,
                key=lambda x: int(x.get("企业数量") or 0),
                reverse=True,
            )
            groups.append(
                {
                    "l1_name": l1_name,
                    "l1_order": l1_ord,
                    "core_code": str(l2.get("产业编码") or ""),
                    "core_name": str(l2.get("节点名称") or ""),
                    "core_count": l2.get("企业数量"),
                    "core_score": l2.get("综合评分"),
                    "subnodes": l3_sorted,
                }
            )

    if not groups:
        return []

    # Cap total rows <= max_rows while ensuring >= 1 row per core segment (up to max_rows groups)
    groups = groups[:max_rows]
    # Allocate at least 1 slot per group, then distribute remaining slots in group order
    alloc = [1] * len(groups)
    remaining = max_rows - len(groups)
    for idx, g in enumerate(groups):
        if remaining <= 0:
            break
        want_extra = max(0, len(g["subnodes"]) - 1)
        take = min(want_extra, remaining)
        alloc[idx] += take
        remaining -= take

    rows: list[dict[str, Any]] = []
    for g_idx, (g, cap) in enumerate(zip(groups, alloc)):
        subs = g["subnodes"][:cap]
        if not subs:
            rows.append(
                {
                    "group_idx": g_idx,
                    "rowspan": 1,
                    "l1_name": g["l1_name"],
                    "l1_order": g["l1_order"],
                    "core_code": g["core_code"],
                    "core_name": g["core_name"],
                    "sub_code": None,
                    "sub_name": "—",
                    "node_code": g["core_code"],
                    "local_count": g["core_count"],
                    "score": g["core_score"],
                }
            )
        else:
            for s_idx, sub in enumerate(subs):
                sub_code = str(sub.get("产业编码") or "")
                rows.append(
                    {
                        "group_idx": g_idx,
                        "rowspan": len(subs) if s_idx == 0 else 0,
                        "l1_name": g["l1_name"],
                        "l1_order": g["l1_order"],
                        "core_code": g["core_code"],
                        "core_name": g["core_name"],
                        "sub_code": sub_code,
                        "sub_name": str(sub.get("节点名称") or ""),
                        "node_code": sub_code or g["core_code"],
                        "local_count": sub.get("企业数量"),
                        "score": sub.get("综合评分"),
                    }
                )
    return rows


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value: Any) -> None:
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


def query_hash(tool: str, arguments: dict[str, Any]) -> str:
    identity = json.dumps(
        [tool, arguments], ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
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
            raise ValueError("多个文本块，请分别保存原始响应，避免错误拼接")
        return unwrap(json.loads(value[0]["text"]))
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象形式的 MCP 响应")
    return value


def module_for(tool: str) -> str:
    for module, names in MODULES.items():
        if any(tool == name or tool.endswith("_" + name) for name in names):
            return module
    raise ValueError(f"工具尚无固定映射：{tool}；请明确指定 module")


def first(row: dict[str, Any], *names: str) -> Any:
    for name in names:
        if name in row and row[name] is not None and row[name] != "":
            return row[name]
    return None


def _flatten_tags(tag_info: Any) -> list[str]:
    if not tag_info:
        return []
    if isinstance(tag_info, list):
        return [str(x) for x in tag_info if x]
    if isinstance(tag_info, dict):
        result: list[str] = []
        for v in tag_info.values():
            if isinstance(v, list):
                for item in v:
                    if isinstance(item, dict):
                        lbl = first(item, "名称", "标签名称", "name", "label")
                        if lbl:
                            result.append(str(lbl))
                    elif item:
                        result.append(str(item))
            elif isinstance(v, str) and v.strip():
                result.append(v.strip())
        # Preserve order, deduplicate
        seen: set[str] = set()
        out: list[str] = []
        for t in result:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out
    return []


def _extract_score_num(raw: Any) -> float | None:
    if isinstance(raw, dict):
        raw = first(raw, "得分", "评分", "score")
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.strip())
        except ValueError:
            return None
    return None


_REGION_ADDR_RE = re.compile(
    r"^(?:中国)?"
    r"((?:北京|上海|天津|重庆)市|(?:[^省市区县]{2,6}(?:省|自治区)))?"
    r"([^省市区县]{2,8}(?:市|自治州|地区|盟))?"
    r"([^省市区县]{2,10}(?:区|县|市|旗))"
)


def extract_region_from_address(addr: Any) -> str | None:
    """Extract normalized 省/市/区县 full region name from a Chinese registered address."""
    s = str(addr or "").strip()
    if not s:
        return None
    s = re.sub(r"^[（(][^）)]*[）)]", "", s).strip()
    # Strip FTZ / park zone prefixes that end with 区 so they are not mistaken for an administrative district
    s = re.sub(r"中国[（(][^）)]+[）)]自由贸易试验区", "", s)
    s = re.sub(r"[^省市区县]{0,8}(?:自由贸易试验区|自贸试验区|高科技园区|高新技术产业开发区|经济技术开发区)", "", s)
    m = _REGION_ADDR_RE.search(s)
    if not m:
        return None
    prov, city, dist = m.group(1) or "", m.group(2) or "", m.group(3) or ""
    if prov in ("北京市", "上海市", "天津市", "重庆市"):
        return f"{prov}{dist}" if dist else prov
    parts = [p for p in (prov, city, dist) if p]
    return "".join(parts) if parts else None


def extract_enterprise_tags_list(tag_data: dict[str, Any]) -> list[str]:
    """1209(4): Extract ordered quality tags preserving exact level prefixes (国家级/省级/市级/团体/地方)."""
    if not isinstance(tag_data, dict):
        return []
    out: list[str] = []
    seen: set[str] = set()

    def _add(lbl: str) -> None:
        s = str(lbl or "").strip()
        if not s or s in seen:
            return
        seen.add(s)
        out.append(s)

    # Capital market tags first (detect A股上市 cleanly)
    cap_tags = tag_data.get("资本市场标签") or []
    if isinstance(cap_tags, list):
        for item in cap_tags:
            s = str(item or "").strip()
            if not s:
                continue
            if re.search(r"\.(?:SH|SZ|BJ)\b", s, re.I) and "退市" not in s:
                _add("A股上市")
            elif any(kw in s for kw in ("A股上市", "港股上市", "美股上市", "科创板", "创业板", "北交所", "发债")):
                _add(s)

    # Tech qualifications, honors, standard-setting (preserve exact level prefix!)
    for key in ("科技标签", "榜单荣誉标签", "标准制定标签"):
        vals = tag_data.get(key) or []
        if isinstance(vals, list):
            for item in vals:
                _add(str(item or ""))
    return out


_BAD_URL_PATTERNS = (
    r"^https?://[^/]+/?$",  # bare homepage
    r"/search[/?]",
    r"baidu\.com/s\?",
    r"sogou\.com/web",
    r"bing\.com/search",
    r"google\.com/search",
    r"(?:t\.cn|dwz\.cn|bit\.ly|url\.cn)/",
)


def extract_search_pages(payload: dict[str, Any], *, query_tag: str = "") -> list[dict[str, Any]]:
    """Parse qwen-enhanced-search.search_pro pages and filter out homepages/search pages/shortlinks."""
    if not isinstance(payload, dict):
        return []
    pages = payload.get("pages") or (payload.get("数据") or {}).get("pages") or []
    if not isinstance(pages, list):
        return []
    out: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for p in pages:
        if not isinstance(p, dict):
            continue
        url = str(p.get("url") or "").strip()
        title = str(p.get("title") or "").strip()
        snippet = str(p.get("snippet") or "").strip()
        hostname = str(p.get("hostname") or "").strip()
        if not url or not title or not snippet:
            continue
        if not url.startswith(("http://", "https://")):
            continue
        if any(re.search(pat, url, re.I) for pat in _BAD_URL_PATTERNS):
            continue
        if url in seen_urls:
            continue
        seen_urls.add(url)
        out.append(
            {
                "title": title[:100],
                "url": url,
                "hostname": hostname,
                "snippet": re.sub(r"\s+", " ", snippet)[:480],
                "query_tag": query_tag,
            }
        )
    return out


def extract_companies(payload: dict[str, Any]) -> dict[str, Any]:
    rows = payload.get("列表")
    if not isinstance(rows, list):
        raise ValueError("企业响应缺少 数据.列表，保留原始响应并核对 schema")
    companies: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("企业列表行需要对象")
        business = row.get("工商信息") or {}
        if not isinstance(business, dict):
            raise ValueError("工商信息需要对象")
        score_info = row.get("评分信息") if isinstance(row.get("评分信息"), dict) else {}
        addr_info = row.get("地址信息") if isinstance(row.get("地址信息"), dict) else {}
        tag_info = row.get("标签信息")
        quals = first(row, "资质标签", "企业资质", "荣誉资质", "资质荣誉")
        if quals is None and tag_info is not None:
            quals = _flatten_tags(tag_info)
        raw_addr = first(row, "注册地址", "经营地址") or first(business, "注册地址", "经营地址")
        district = (
            first(row, "区县", "所在区")
            or first(addr_info, "区县", "区域名称", "区县名称", "行政区划", "城市")
            or first(business, "区县", "所在区", "地区")
            or extract_region_from_address(raw_addr)
        )
        est = first(business, "成立日期", "成立时间") or first(row, "成立日期")
        est_date = str(est)[:10] if est else None
        reg_cap = first(business, "注册资本", "注册资本万元") or first(row, "注册资本")
        value_score = _extract_score_num(
            first(score_info, "综合评分", "企业综合评分", "valueScore") or first(row, "价值评分", "综合评分")
        )
        tech_score = _extract_score_num(
            first(score_info, "科创评分", "techScore") or first(row, "科创评分")
        )
        companies.append(
            {
                "name": first(row, "企业名称", "公司名称"),
                "credit_code": first(row, "统一社会信用代码"),
                "district": district,
                "registered_capital": reg_cap,
                "established_date": est_date,
                "established_year": est_date[:4] if est_date else None,
                "scale": first(business, "企业规模", "规模划型") or first(row, "企业规模"),
                "value_score": value_score,
                "tech_score": tech_score,
                "qualifications": quals if isinstance(quals, list) else ([quals] if quals else []),
                "business": {
                    k: business[k]
                    for k in ("注册资本", "实缴资本", "成立日期", "企业规模", "经营状态", "区县", "所在区")
                    if k in business
                },
            }
        )
    return {
        "total": payload.get("总数"),
        "page": payload.get("页码"),
        "has_more": payload.get("是否有下一页"),
        "filters": payload.get("生效筛选"),
        "companies": companies,
    }


def extract_policies(payload: dict[str, Any], *, filter_notices: bool = False) -> dict[str, Any]:
    rows = payload.get("政策列表")
    if not isinstance(rows, list):
        raise ValueError("政策响应缺少政策列表，保留原始响应并核对 schema")
    policies: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("政策列表行需要对象")
        title = first(row, "政策标题", "标题")
        raw_date = first(row, "发布时间", "发布日期")
        pub_date, date_month_only = format_policy_date(raw_date)
        issuer = clean_policy_issuer(first(row, "发布机构", "publishDept"))
        ptype = first(row, "政策类型")
        if filter_notices:
            if ptype in _EXCLUDED_POLICY_TYPES:
                continue
            if title and any(kw in str(title) for kw in _EXCLUDED_POLICY_TITLE_KEYWORDS):
                continue
        norm_title = re.sub(r"[（(]\s*(?:[^）)]{0,12}\d{4}[^）)]{0,12}号)\s*[）)]\s*$", "", str(title or "")).strip()
        norm_title = re.sub(r"\s+", "", norm_title)
        identity = (norm_title or title, issuer)
        dedup_key = json.dumps(identity, ensure_ascii=False, sort_keys=True)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        policies.append(
            {
                "policy_id": first(row, "政策编号", "政策ID", "policy_id", "id"),
                "title": title,
                "date": pub_date,
                "date_month_only": date_month_only,
                "issuer": issuer,
                "url": first(row, "原文链接", "网址", "来源链接"),
                "document_number": first(row, "文号", "决定文书号"),
                "level": first(row, "政策级别", "等级"),
                "type": ptype,
                "region": first(row, "所属地区", "地区"),
                "tags": first(row, "政策标签", "labels"),
                "industries": first(row, "涉及产业", "产业信息"),
            }
        )
    return {
        "pagination": payload.get("分页"),
        "policies": policies,
        "note": "候选政策，相关性与核心内容需终审",
    }


def extract_tree(payload: dict[str, Any]) -> dict[str, Any]:
    root = payload.get("产业树")
    if not isinstance(root, dict):
        raise ValueError("产业树响应缺少 数据.产业树")
    nodes: list[dict[str, Any]] = []
    pending: list[tuple[dict[str, Any], list[str]]] = [(root, [])]
    while pending:
        node, parents = pending.pop()
        if not isinstance(node, dict):
            raise ValueError("产业树节点需要对象")
        name = node.get("节点名称")
        path = parents + [name]
        entry = {key: value for key, value in node.items() if key != "下级节点"}
        entry["path"] = path
        entry["path_length"] = len(path)
        entry["has_children"] = bool(node.get("下级节点"))
        nodes.append(entry)
        pending.extend((child, path) for child in reversed(node.get("下级节点") or []))
    return {key: value for key, value in payload.items() if key != "产业树"} | {
        "nodes": nodes,
        "tree": root,
    }


def extract_portrait(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize portrait response including canonical 11 qualification rows and park distribution."""
    raw_quals = payload.get("优质主体分布") or payload.get("企业资质分布") or payload.get("企业类型分布") or []
    qual_map: dict[str, int | None] = {}
    for item in raw_quals:
        if not isinstance(item, dict):
            continue
        raw_name = first(item, "名称", "类型", "标签")
        if not raw_name:
            continue
        canonical = _QUAL_ALIASES.get(str(raw_name).strip(), str(raw_name).strip())
        cnt = item.get("数量")
        if isinstance(cnt, (int, float)):
            qual_map[canonical] = int(cnt)

    # Company total: prefer explicit 企业总数, fallback to 全部企业 in 企业类型分布
    company_total = payload.get("企业总数")
    if company_total is None:
        for item in payload.get("企业类型分布") or []:
            if isinstance(item, dict) and first(item, "名称", "类型") == "全部企业":
                company_total = item.get("数量")
                break

    qual_rows = [
        {"name": qname, "count": qual_map.get(qname)}
        for qname in QUALIFICATION_ORDER
    ]
    return {
        "industry_code": payload.get("产业编码"),
        "industry_name": payload.get("产业名称"),
        "industry_type": payload.get("产业体系"),
        "region_code": payload.get("行政区划代码"),
        "region_name": payload.get("区域名称"),
        "company_total": int(company_total) if isinstance(company_total, (int, float)) else None,
        "quality_entities": qual_rows,
        "nature_distribution": payload.get("企业性质分布") or [],
        "age_distribution": payload.get("经营年限分布") or [],
        "capital_distribution": payload.get("注册资本分布") or [],
        "region_distribution": payload.get("企业区域分布") or [],
        "park_distribution": payload.get("园区分布") or [],
        "park_total": payload.get("园区总数"),
        "park_covered_companies": payload.get("园区覆盖企业数"),
        "scale_stock_trend": payload.get("规模趋势存量") or payload.get("规模趋势-存量") or [],
        "scale_increment_trend": payload.get("规模趋势增量") or payload.get("规模趋势-增量") or [],
        "coverage_note": payload.get("口径说明"),
    }


def extract_opinions(payload: dict[str, Any], *, company_name: str = "") -> list[dict[str, Any]]:
    """Mod 22: Keep ONLY positive operating-related company events; strictly exclude stock/capital/litigation noise."""
    rows = payload.get("舆情列表") or (payload.get("数据") or {}).get("舆情列表") or []
    if not isinstance(rows, list):
        return []
    kept: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        emotion = str(first(row, "情感倾向", "情绪类型") or "")
        event_type = str(first(row, "事件类型") or "")
        title = str(first(row, "标题", "舆情标题") or "").strip()
        summary = str(first(row, "摘要") or "").strip()
        combined = f"{title} {summary}"
        # Strict exclusion: negative sentiment, risk/capital event types, or excluded keywords
        if "负" in emotion:
            continue
        if any(bad_t in event_type for bad_t in ("违法违规", "预警", "资本运作")):
            continue
        if any(kw in combined for kw in _OPINION_EXCLUDE_KEYWORDS):
            continue
        # Must be positive sentiment OR explicitly match positive operating keywords
        is_pos = "正" in emotion
        prio_hits = sum(1 for kw in _OPINION_POSITIVE_PRIORITY_KEYWORDS if kw in combined)
        if not is_pos and prio_hits == 0:
            continue
        raw_date = first(row, "发布时间", "发布日期") or ""
        fmt_date, _ = format_policy_date(raw_date)
        kept.append(
            {
                "company": company_name or first(payload, "企业名称") or "",
                "title": title,
                "summary": summary,
                "date": fmt_date if fmt_date != "—" else "",
                "event_type": event_type,
                "emotion": emotion,
                "importance": str(first(row, "情感重要度", "重要度") or ""),
                "priority_score": prio_hits,
                "source": first(row, "来源") or "",
                "url": first(row, "原文链接") or "",
            }
        )
    return kept


def _to_float_or_none(val: Any) -> float | None:
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip().replace(",", "").rstrip("%")
        if not cleaned or cleaned in ("—", "-", "未披露", "null", "None"):
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def extract_financing_events(
    payload: dict[str, Any],
    *,
    financing_type: str = "创投融资",
) -> list[dict[str, Any]]:
    """Mod 15: Normalize financing events for the 7-column recent-10 detail table."""
    rows = payload.get("融资事件列表") or []
    if not isinstance(rows, list):
        return []
    events: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        # Company full name(s) from 融资方 list
        fin_parties = row.get("融资方") or []
        companies: list[str] = []
        if isinstance(fin_parties, list):
            for fp in fin_parties:
                if isinstance(fp, dict):
                    nm = first(fp, "企业", "企业名称", "公司名称", "名称")
                    if nm:
                        companies.append(str(nm).strip())
                elif isinstance(fp, str) and fp.strip():
                    companies.append(fp.strip())
        elif isinstance(fin_parties, str) and fin_parties.strip():
            companies.append(fin_parties.strip())
        company_name = "、".join(companies) if companies else ""
        if not company_name:
            continue

        # Investors list (full institution names)
        inv_parties = row.get("投资方") or []
        investors: list[str] = []
        if isinstance(inv_parties, list):
            for ip in inv_parties:
                if isinstance(ip, dict):
                    nm = first(ip, "企业", "机构名称", "名称")
                    if nm:
                        investors.append(str(nm).strip())
                elif isinstance(ip, str) and ip.strip():
                    investors.append(ip.strip())
        elif isinstance(inv_parties, str) and inv_parties.strip():
            investors.append(inv_parties.strip())

        raw_round = first(row, "子类型", "融资轮次", "融资类型") or financing_type
        raw_date = first(row, "融资日期", "发布日期") or ""
        fmt_date, _ = format_policy_date(raw_date)
        amt = _to_float_or_none(first(row, "折人民币金额", "金额"))
        if amt is not None and amt <= 0:
            amt = None
        equity_ratio = _to_float_or_none(first(row, "持股比例", "投资持股比例"))

        events.append(
            {
                "company": company_name,
                "round": str(raw_round).strip() or financing_type,
                "date": fmt_date if fmt_date != "—" else "",
                "amount_wan": amt,
                "investors": investors,
                "equity_ratio": equity_ratio,
                "financing_type": str(row.get("融资类型") or financing_type),
            }
        )
    return events


_VALID_INVESTOR_TYPES = {"PE", "VC", "战略投资者", "CVC", "其他"}


def extract_investors(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Mod 16: Normalize active investors (Tool 2-12-v2 投资机构列表 + legacy 投资方 fallback)."""
    rows = payload.get("投资机构列表") or payload.get("投资方") or []
    if not isinstance(rows, list):
        return []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = first(row, "机构名称", "投资方名称", "名称")
        if not name:
            continue
        raw_type = str(first(row, "机构类型", "类型") or "").strip()
        if raw_type in _VALID_INVESTOR_TYPES:
            inv_type = raw_type
        elif "战略" in raw_type:
            inv_type = "战略投资者"
        elif raw_type:
            inv_type = "其他"
        else:
            inv_type = "其他"
        raw_date = first(row, "最近投资日期", "最新投资时间", "首次投资日期") or ""
        fmt_date, _ = format_policy_date(raw_date)
        cnt_raw = first(row, "投资事件数", "事件数")
        cnt = int(cnt_raw) if isinstance(cnt_raw, (int, float)) else (
            int(str(cnt_raw).strip()) if str(cnt_raw or "").strip().isdigit() else None
        )
        out.append(
            {
                "name": str(name).strip(),
                "type": inv_type,
                "latest_date": fmt_date if fmt_date != "—" else "—",
                "event_count": cnt,
            }
        )
    out.sort(key=lambda x: (x["event_count"] if isinstance(x["event_count"], int) else -1, x["latest_date"]), reverse=True)
    return out[:10]


def extract(tool: str, result: dict[str, Any]) -> Any:
    code = result.get("状态码")
    if code and code not in {"查询成功", "查询无数据"}:
        raise ValueError(f"服务返回未确认的状态：{code}")
    payload = result.get("数据", result)
    if (payload == [] or payload is None) and code == "查询无数据":
        return {"empty": True, "response": result}
    if not isinstance(payload, dict):
        raise ValueError("响应数据结构改变，请核对原始文件")
    if tool.endswith("find_companies"):
        return extract_companies(payload)
    if tool.endswith("get_industry_policy_list") or tool.endswith("policy_advance_search"):
        return extract_policies(payload)
    if tool.endswith("get_industry_chain_tree"):
        return extract_tree(payload)
    return payload


def rebuild(directory: Path, journal: dict[str, Any]) -> None:
    modules: dict[str, list[dict[str, Any]]] = {name: [] for name in MODULES}
    for record in journal["queries"]:
        if record.get("extracted"):
            modules[record["module"]].append(
                {
                    "query_id": record["id"],
                    "tool": record["tool"],
                    "arguments": record["arguments"],
                    "source": record.get("source"),
                    "data": read_json(directory / record["extracted"]),
                }
            )
    write_json(
        directory / DATA,
        {
            "scope": journal["scope"],
            "modules": modules,
            "issues": [record for record in journal["queries"] if record.get("issue")],
            "note": "记录已执行查询及其覆盖，供分章材料与渲染器使用",
        },
    )


def import_results(directory: Path, manifest: dict[str, Any]) -> dict[str, Any]:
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
        qid = query_hash(tool, arguments)
        if qid in existing and existing[qid].get("extracted"):
            continue
        module = item.get("module") or module_for(tool)
        if module not in MODULES:
            raise ValueError("未知业务模块")
        record: dict[str, Any] = {
            "id": qid,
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
            write_json(directory / "evidence" / (qid + ".raw.json"), raw)
            record["snapshot"] = "evidence/" + qid + ".raw.json"
            extracted = extract(tool, unwrap(raw))
            record["extracted"] = "evidence/" + qid + ".data.json"
            write_json(directory / record["extracted"], extracted)
        except (OSError, ValueError, KeyError, TypeError) as error:
            record["issue"] = str(error)
        existing[qid] = record
        journal["queries"] = list(existing.values())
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


def view_evidence(
    directory: Path,
    *,
    module: str | None = None,
    company: str | None = None,
    evidence_id: str | None = None,
) -> Any:
    """Read-only lookup for inspecting specific fields during editorial writing."""
    if evidence_id:
        path = directory / "evidence" / f"{evidence_id}.data.json"
        if not path.is_file():
            raise FileNotFoundError(f"evidence not found: {evidence_id}")
        return read_json(path)
    data = read_json(directory / DATA)
    if module:
        entries = data.get("modules", {}).get(module, [])
        if company and module == "companies":
            matched = []
            for entry in entries:
                for row in entry.get("data", {}).get("companies", []):
                    if row.get("name") == company:
                        matched.append(row)
            return matched
        return entries
    return {
        "scope": data.get("scope"),
        "module_counts": {k: len(v) for k, v in data.get("modules", {}).items()},
        "issue_count": len(data.get("issues", [])),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd")

    p_view = sub.add_parser("view", help="Read-only inspection of archived report data")
    p_view.add_argument("directory", type=Path)
    p_view.add_argument("--module", default=None)
    p_view.add_argument("--company", default=None)
    p_view.add_argument("--evidence", default=None)

    p_imp = sub.add_parser("import", help="Import manifest into report directory")
    p_imp.add_argument("directory", type=Path)
    p_imp.add_argument("manifest", type=Path)

    args, rest = parser.parse_known_args()
    try:
        if args.cmd == "view":
            result = view_evidence(
                args.directory,
                module=args.module,
                company=args.company,
                evidence_id=args.evidence,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return
        if args.cmd == "import":
            result = import_results(args.directory, read_json(args.manifest))
            print(json.dumps(result, ensure_ascii=False))
            if result["issues"]:
                parser.exit(1)
            return
        # Legacy positional compatibility: report_data.py <directory> <manifest>
        if len(rest) == 2:
            result = import_results(Path(rest[0]), read_json(Path(rest[1])))
            print(json.dumps(result, ensure_ascii=False))
            if result["issues"]:
                parser.exit(1)
            return
        parser.print_help()
        parser.exit(2)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"失败：{error}\n")


if __name__ == "__main__":
    main()
