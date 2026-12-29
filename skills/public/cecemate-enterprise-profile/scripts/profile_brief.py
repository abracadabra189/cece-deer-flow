"""Deterministic normalization, pitfall neutralization, and <=16KB editorial input builder."""

from __future__ import annotations

from datetime import date
import json
import re
from typing import Any

EDITORIAL_INPUT_MAX_BYTES = 16 * 1024

REDLINE_RISK_TYPES: tuple[str, ...] = (
    "失信被执行人",
    "被执行人",
    "限制高消费",
    "股权冻结",
    "经营异常",
    "行政处罚",
)

OTHER_JUDICIAL_TYPES: tuple[str, ...] = (
    "破产重整",
    "终本案件",
    "司法拍卖",
    "裁判文书",
    "开庭公告",
    "立案信息",
    "法院公告",
)

OTHER_OPERATION_TYPES: tuple[str, ...] = (
    "欠税公告",
    "环保处罚",
    "股权出质",
    "对外担保",
)

# Keywords to calibrate mislabeled negative opinions from research.search_opinion_events
_POSITIVE_ONLY_EVENT_HINTS = (
    "财务向好",
    "经营发展",
    "对外投资",
    "经营业绩",
    "产品发布",
    "合作签约",
    "中标",
    "获奖",
    "融资",
)
_NEGATIVE_TITLE_KEYWORDS = (
    "失信",
    "限高",
    "被执行",
    "冻结",
    "查封",
    "处罚",
    "罚没",
    "罚款",
    "违规",
    "违法",
    "立案",
    "调查",
    "警示",
    "问询",
    "监管函",
    "诉讼",
    "仲裁",
    "纠纷",
    "违约",
    "逾期",
    "欠税",
    "欠薪",
    "裁员",
    "亏损",
    "下滑",
    "暴跌",
    "大跌",
    "退市",
    "破产",
    "重整",
    "停产",
    "召回",
    "事故",
    "环保",
    "投诉",
    "造假",
    "索赔",
    "涉嫌",
    "风险",
    "爆雷",
    "减持",
    "质押",
    "终止",
    "撤回",
    "被驳回",
)
_STRONG_POSITIVE_TITLE_KEYWORDS = (
    "暴涨",
    "大涨",
    "新高",
    "突破",
    "领涨",
    "拉升",
    "中标",
    "获批",
    "获奖",
    "订单排到",
    "同比增长",
    "增长",
    "盈利",
    "签约",
    "量产",
    "荣登",
    "入选",
    "领先",
)


def clean_str(value: Any) -> str:
    """Clean upstream string artifacts (stray single quotes, 'None', whitespace)."""
    if value is None:
        return ""
    s = str(value).strip()
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        s = s[1:-1].strip()
    if s in {"None", "null", "NULL", "nan", "NaN", "-", "--"}:
        return ""
    s = re.sub(r"[\r\n\t]+", " ", s)
    return re.sub(r"\s{2,}", " ", s).strip()


def clean_num_str(value: Any) -> str:
    """Return raw numeric string without rounding, stripping stray quotes."""
    if value is None or isinstance(value, bool):
        return ""
    s = clean_str(value)
    return s


def is_success_envelope(payload: Any) -> bool:
    return isinstance(payload, dict) and payload.get("状态码") == "查询成功"


def format_ratio_pct(raw: Any) -> str:
    """Format a raw ratio (either 0.2697 decimal or '26.97%' string) preserving original precision."""
    s = clean_num_str(raw)
    if not s:
        return ""
    if s.endswith("%"):
        return s
    try:
        val = float(s)
    except ValueError:
        return s
    if 0 < val <= 1.0:
        # Preserve significant decimal precision without rounding off trailing precision
        # e.g., 0.2697 -> 26.97%, 0.354938 -> 35.4938%
        parts = s.split(".")
        frac_len = len(parts[1]) if len(parts) == 2 else 0
        pct_decimals = max(frac_len - 2, 2)
        formatted = f"{val * 100:.{pct_decimals}f}".rstrip("0").rstrip(".")
        if "." not in formatted:
            formatted += ".00"
        elif len(formatted.split(".")[1]) == 1:
            formatted += "0"
        return f"{formatted}%"
    return f"{s}%"


def _parse_iso_date(raw: Any) -> str:
    s = clean_str(raw)
    if not s:
        return ""
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m8 = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
    if m8:
        return f"{m8.group(1)}-{m8.group(2)}-{m8.group(3)}"
    return s[:10]


def _company_age_years(est_date: str, as_of: str) -> int | None:
    try:
        d0 = date.fromisoformat(est_date)
        d1 = date.fromisoformat(as_of)
        years = d1.year - d0.year - ((d1.month, d1.day) < (d0.month, d0.day))
        return max(years, 0)
    except ValueError:
        return None


def _parse_basic(raw: dict[str, Any], as_of: str) -> dict[str, Any]:
    basic_env = raw.get("basic")
    basic = (basic_env.get("数据") or {}) if is_success_envelope(basic_env) else {}
    tags_env = raw.get("tags")
    tags = (tags_env.get("数据") or {}) if is_success_envelope(tags_env) else {}
    find_env = raw.get("find_company")
    find_item: dict[str, Any] = {}
    if is_success_envelope(find_env):
        lst = (find_env.get("数据") or {}).get("列表") or []
        if lst and isinstance(lst[0], dict):
            find_item = lst[0]
    group_env = raw.get("group")
    group_data = (group_env.get("数据") or {}) if is_success_envelope(group_env) else {}
    prod_env = raw.get("products")
    prod_list = (
        ((prod_env.get("数据") or {}).get("产品清单") or [])
        if is_success_envelope(prod_env)
        else []
    )

    est_date = _parse_iso_date(basic.get("成立日期") or find_item.get("成立日期"))
    age_years = _company_age_years(est_date, as_of) if est_date else None

    insured = basic.get("养老保险参保人数")
    if not insured or insured == 0:
        insured = find_item.get("参保人数")
    insured_str = ""
    if insured not in (None, "", 0, 0.0, "0"):
        try:
            insured_str = f"{int(float(insured))} 人"
        except (TypeError, ValueError):
            insured_str = clean_str(insured)

    province = clean_str(basic.get("所属省"))
    city = clean_str(basic.get("所属市"))
    district = clean_str(basic.get("所属区县"))
    region_parts = [p for p in (province, city, district) if p]

    gb_ind = [clean_str(x) for x in (tags.get("所属国标产业") or []) if clean_str(x)]
    xinhua_ind = [
        clean_str(x) for x in (tags.get("所属新华产业") or []) if clean_str(x)
    ]
    zhanxin_ind = [
        clean_str(x) for x in (tags.get("所属国战新产业") or []) if clean_str(x)
    ]

    products_out = []
    for item in prod_list[:10]:
        if isinstance(item, dict):
            pname = clean_str(item.get("产品服务"))
            pdesc = clean_str(item.get("产品介绍"))
            if pname:
                products_out.append({"name": pname, "intro": pdesc[:160]})

    group_name = clean_str(group_data.get("集团名称"))
    group_nature = clean_str(group_data.get("集团性质"))
    group_members = group_data.get("成员数")
    group_summary = ""
    if group_name:
        bits = [group_name]
        if group_nature:
            bits.append(group_nature)
        if group_members not in (None, "", 0):
            bits.append(f"成员 {group_members} 家")
        group_summary = "（" + " · ".join(bits[1:]) + "）" if len(bits) > 1 else ""
        group_summary = f"{group_name}{group_summary}"

    return {
        "company_name": clean_str(basic.get("企业名称") or find_item.get("企业名称")),
        "credit_code": clean_str(
            basic.get("统一社会信用代码") or find_item.get("统一社会信用代码")
        ),
        "legal_rep": clean_str(basic.get("法人") or find_item.get("法定代表人")),
        "status": clean_str(basic.get("经营状态") or find_item.get("经营状态")),
        "company_type": clean_str(basic.get("企业类型") or find_item.get("企业类型")),
        "company_nature": clean_str(find_item.get("企业性质")),
        "scale": clean_str(basic.get("企业规模") or find_item.get("企业规模")),
        "established_date": est_date,
        "age_years": age_years,
        "registered_capital": clean_str(
            basic.get("注册资本") or find_item.get("注册资本")
        ),
        "paid_capital": clean_str(basic.get("实缴资本") or find_item.get("实缴资本")),
        "insured_count": insured_str,
        "reg_authority": clean_str(basic.get("登记机关")),
        "reg_address": clean_str(basic.get("注册地址") or find_item.get("注册地址")),
        "region_hierarchy": " / ".join(region_parts),
        "province": province,
        "city": city,
        "district": district,
        "website": clean_str(basic.get("公司网站") or find_item.get("网站")),
        "business_scope": clean_str(basic.get("经营范围"))[:260],
        "group_summary": group_summary,
        "gb_industries": gb_ind,
        "xinhua_industries": xinhua_ind[:8],
        "zhanxin_industries": zhanxin_ind[:5],
        "capital_tags": [
            clean_str(x) for x in (tags.get("资本市场标签") or []) if clean_str(x)
        ],
        "tech_tags": [
            clean_str(x) for x in (tags.get("科技标签") or []) if clean_str(x)
        ],
        "honor_tags": [
            clean_str(x) for x in (tags.get("榜单荣誉标签") or []) if clean_str(x)
        ],
        "standard_tags": [
            clean_str(x) for x in (tags.get("标准制定标签") or []) if clean_str(x)
        ],
        "risk_tags": [
            clean_str(x) for x in (tags.get("风险标签") or []) if clean_str(x)
        ],
        "products": products_out,
    }


def _parse_score(raw: dict[str, Any]) -> dict[str, Any]:
    env = raw.get("score")
    if not is_success_envelope(env):
        return {"available": False}
    data = env.get("数据") or {}
    val = data.get("价值评分") or {}
    tech = data.get("科创评分") or {}
    dims = []
    for item in val.get("细项") or []:
        if isinstance(item, dict) and clean_str(item.get("名称")):
            dims.append(
                {"name": clean_str(item.get("名称")), "score": item.get("得分")}
            )
    return {
        "available": True,
        "value_score": val.get("总分"),
        "value_grade": clean_str(val.get("等级")),
        "tech_score": tech.get("总分"),
        "tech_grade": clean_str(tech.get("等级")),
        "dimensions": dims,
        "score_date": _parse_iso_date(data.get("评分日期")),
    }


def _parse_governance(raw: dict[str, Any]) -> dict[str, Any]:
    hist_env = raw.get("change_history")
    legal_env = raw.get("change_history_legal")
    if not is_success_envelope(hist_env):
        return {
            "available": False,
            "stability_label": "本次未核验",
            "total_changes": None,
            "returned_changes": 0,
            "legal_rep_changes": None,
            "recent_changes": [],
            "note": "工商变更历史本次未获取。",
        }
    data = hist_env.get("数据") or {}
    stats = data.get("统计") or {}
    total = int(stats.get("总条数") or 0)
    returned = int(stats.get("已返回条数") or 0)
    first_dt = _parse_iso_date(stats.get("首次变更日期"))
    last_dt = _parse_iso_date(stats.get("最近变更日期"))

    legal_changes: list[dict[str, Any]] = []
    if is_success_envelope(legal_env):
        for r in (legal_env.get("数据") or {}).get("变更记录") or []:
            if isinstance(r, dict):
                legal_changes.append(
                    {
                        "date": _parse_iso_date(r.get("变更日期")),
                        "type": clean_str(r.get("变更类型")),
                        "before": clean_str(r.get("变更前"))[:80],
                        "after": clean_str(r.get("变更后"))[:80],
                    }
                )
    legal_count = len(legal_changes)

    recent = []
    for r in (data.get("变更记录") or [])[:6]:
        if isinstance(r, dict):
            recent.append(
                {
                    "date": _parse_iso_date(r.get("变更日期")),
                    "type": clean_str(r.get("变更类型")).split("(")[0].strip(),
                    "before": clean_str(r.get("变更前"))[:60],
                    "after": clean_str(r.get("变更后"))[:60],
                }
            )

    # Three-tier governance stability label based on observable legal-rep & total changes
    if legal_count >= 3 or (legal_count >= 2 and total >= 50):
        label = "频繁变动"
    elif legal_count >= 1 or total >= 40:
        label = "关注"
    else:
        label = "稳定"

    sample_note = (
        f"工商登记变更记录累计共 {total} 条（当前明细覆盖首屏 {returned} 条"
        + (f"，时间范围 {first_dt} 至 {last_dt}" if first_dt and last_dt else "")
        + f"；专项筛选识别法定代表人/负责人变更 {legal_count} 条）。"
    )
    return {
        "available": True,
        "stability_label": label,
        "total_changes": total,
        "returned_changes": returned,
        "first_date": first_dt,
        "last_date": last_dt,
        "legal_rep_changes": legal_count,
        "legal_rep_records": legal_changes[:5],
        "recent_changes": recent,
        "note": sample_note,
    }


def _parse_shareholders_and_control(
    raw: dict[str, Any], company_name: str
) -> dict[str, Any]:
    sh_env = raw.get("shareholders")
    graphy_env = raw.get("graphy_shareholders")
    ctrl_env = raw.get("controller")

    shareholders_mode = "unavailable"
    shareholders_list: list[dict[str, Any]] = []
    shareholders_note = ""

    if is_success_envelope(sh_env):
        sdata = sh_env.get("数据") or {}
        # Support both listed-announcement and industrial-registration keys
        candidates = (
            sdata.get("上市公告股东")
            or sdata.get("工商登记股东")
            or sdata.get("股东列表")
            or sdata.get("股东信息")
            or []
        )
        if isinstance(candidates, list) and candidates:
            shareholders_mode = "full"
            for item in candidates[:10]:
                if not isinstance(item, dict):
                    continue
                name = clean_str(
                    item.get("股东名称") or item.get("名称") or item.get("股东")
                )
                if not name:
                    continue
                shareholders_list.append(
                    {
                        "name": name,
                        "ratio": format_ratio_pct(
                            item.get("持股比例") or item.get("出资比例")
                        ),
                        "shares": clean_num_str(
                            item.get("持股数量")
                            or item.get("持股数")
                            or item.get("认缴出资额")
                        ),
                        "type": clean_str(item.get("股东类型") or item.get("性质")),
                    }
                )
        else:
            shareholders_mode = "empty"
            shareholders_note = "本次查询范围内未发现公开股东明细记录。"
    elif is_success_envelope(graphy_env):
        rels = (graphy_env.get("数据") or {}).get("关系列表") or []
        for rel in rels:
            if isinstance(rel, dict) and clean_str(rel.get("关系名称")) == "股东":
                objs = rel.get("关联对象") or []
                for obj in objs[:10]:
                    if isinstance(obj, dict) and clean_str(obj.get("名称")):
                        shareholders_list.append(
                            {
                                "name": clean_str(obj.get("名称")),
                                "ratio": "未获取",
                                "shares": "未获取",
                                "type": "未披露",
                            }
                        )
                break
        if shareholders_list:
            shareholders_mode = "names_only_fallback"
            shareholders_note = "工商股东出资比例明细本次未获取，以下仅展示企业关系网络中已识别的股东名单。"
        else:
            shareholders_mode = "unavailable"
            shareholders_note = "股权结构明细本次未获取。"
    else:
        shareholders_note = "股权结构明细本次未获取。"

    # Actual controller & beneficial owners (CRITICAL 172/224 pitfall guard: block ratio == 1.0 placeholder)
    controller_name = ""
    controller_type = ""
    beneficial_owners: list[dict[str, Any]] = []
    if is_success_envelope(ctrl_env):
        cdata = ctrl_env.get("数据") or {}
        ac = cdata.get("实际控制人") or {}
        if isinstance(ac, dict):
            controller_name = clean_str(ac.get("姓名") or ac.get("名称"))
            controller_type = clean_str(ac.get("类型"))
        for bo in cdata.get("受益所有人") or []:
            if not isinstance(bo, dict):
                continue
            bname = clean_str(bo.get("姓名") or bo.get("名称"))
            if not bname:
                continue
            beneficial_owners.append(
                {
                    "name": bname,
                    "type": clean_str(bo.get("受益类型")),
                    "ratio": format_ratio_pct(bo.get("受益股份")),
                }
            )

    # Key persons landscape (from park person tools)
    persons_out: list[dict[str, Any]] = []
    for p in raw.get("persons") or []:
        if not isinstance(p, dict):
            continue
        pname = clean_str(p.get("name"))
        role = clean_str(p.get("role"))
        pbasic_env = p.get("basic")
        prel_env = p.get("relations")
        psearch = p.get("search_pick") or {}

        total_ent = psearch.get("关联企业总数量")
        legal_cnt = psearch.get("法人数量")
        ctrl_cnt = psearch.get("实控人数量")
        partner_cnt = psearch.get("合作伙伴数量")

        groups: list[str] = []
        if is_success_envelope(pbasic_env):
            bf = (pbasic_env.get("数据") or {}).get("基础档案") or {}
            groups = [clean_str(g) for g in (bf.get("所属集团") or []) if clean_str(g)][
                :3
            ]

        active_cnt = 0
        cancelled_cnt = 0
        revoked_cnt = 0
        target_role_tag = ""
        if is_success_envelope(prel_env):
            for ent in (prel_env.get("数据") or {}).get("关联企业列表") or []:
                if not isinstance(ent, dict):
                    continue
                st = clean_str(ent.get("状态"))
                if "吊销" in st:
                    revoked_cnt += 1
                elif "注销" in st:
                    cancelled_cnt += 1
                elif st:
                    active_cnt += 1
                if clean_str(ent.get("企业名称")) == company_name:
                    raw_tag = clean_str(ent.get("关联企业分类"))
                    # Strip buggy "实际控制人(100.00%)" placeholder inside relation tag
                    raw_tag = re.sub(
                        r"实际控制人\(100(?:\.0+)?%\)", "实际控制人", raw_tag
                    )
                    target_role_tag = raw_tag

        persons_out.append(
            {
                "name": pname,
                "identity": role,
                "matched": bool(p.get("person_no")),
                "total_enterprises": total_ent,
                "legal_rep_count": legal_cnt,
                "controller_count": ctrl_cnt,
                "partner_count": partner_cnt,
                "sample_active": active_cnt,
                "sample_cancelled": cancelled_cnt,
                "sample_revoked": revoked_cnt,
                "groups": groups,
                "target_role_tag": target_role_tag,
            }
        )

    return {
        "shareholders_mode": shareholders_mode,
        "shareholders": shareholders_list,
        "shareholders_note": shareholders_note,
        "controller_name": controller_name,
        "controller_type": controller_type,
        "beneficial_owners": beneficial_owners,
        "key_persons": persons_out,
    }


def _parse_risk(raw: dict[str, Any]) -> dict[str, Any]:
    all_env = raw.get("risk_all")
    drills: dict[str, Any] = raw.get("risk_drills") or {}
    detail_limit = int(raw.get("risk_detail_limit") or 10)

    judicial_total: int | None = None
    operation_total: int | None = None
    risk_level = ""
    all_details: dict[str, list[dict[str, Any]]] = {}

    if is_success_envelope(all_env):
        rdata = all_env.get("数据") or {}
        counts = rdata.get("分类计数") or {}
        judicial_total = int(counts.get("司法风险") or 0)
        operation_total = int(counts.get("经营风险") or 0)
        risk_level = clean_str(rdata.get("风险等级"))
        all_details = rdata.get("明细") or {}

    redlines: list[dict[str, Any]] = []
    hit_summaries: list[dict[str, Any]] = []
    restricted_persons: list[str] = []

    def _summarize_rows(cat: str, rows: list[dict[str, Any]]) -> str:
        highlights = []
        for row in rows[:3]:
            if not isinstance(row, dict):
                continue
            dt = _parse_iso_date(
                row.get("日期")
                or row.get("发布日期")
                or row.get("立案日期")
                or row.get("处罚日期")
                or row.get("开庭日期")
            )
            case_no = clean_str(
                row.get("案号") or row.get("决定文书号") or row.get("执行通知书文号")
            )
            court_or_org = clean_str(
                row.get("执行法院")
                or row.get("处罚决定机关")
                or row.get("公告法院")
                or row.get("法院")
            )
            reason = clean_str(
                row.get("案由")
                or row.get("被执行人行为具体情形")
                or row.get("文书名称")
                or row.get("标题")
            )
            amt = clean_num_str(
                row.get("执行标的（万元）")
                or row.get("处罚金额（万元）")
                or row.get("案件金额（万元）")
                or row.get("金额（万元）")
            )
            if cat == "限制高消费":
                rp = clean_str(row.get("限制人员"))
                if rp and rp not in restricted_persons:
                    restricted_persons.append(rp)
            parts = [
                p
                for p in (dt, court_or_org, case_no, reason[:36] if reason else "")
                if p
            ]
            if amt and amt not in ("0", "0.0", "0.00"):
                parts.append(f"涉及金额 {amt} 万元")
            if parts:
                highlights.append(" / ".join(parts))
        return "；".join(highlights)

    for cat in REDLINE_RISK_TYPES:
        drill_env = drills.get(cat)
        if is_success_envelope(drill_env):
            ddata = drill_env.get("数据") or {}
            exact_count = int(ddata.get("风险总数") or 0)
            rows = (ddata.get("明细") or {}).get(cat) or []
            status_text = f"{exact_count} 条" if exact_count > 0 else "无公开记录"
            redlines.append(
                {
                    "dimension": cat,
                    "count": exact_count,
                    "truncated": False,
                    "display": status_text,
                    "checked": True,
                }
            )
            if exact_count > 0:
                hit_summaries.append(
                    {
                        "dimension": cat,
                        "display": status_text,
                        "sample": _summarize_rows(cat, rows),
                    }
                )
        elif is_success_envelope(all_env):
            rows = all_details.get(cat) or []
            cnt = len(rows)
            truncated = cnt >= detail_limit
            if cnt == 0:
                display = "无公开记录"
            elif truncated:
                display = f"≥{cnt} 条（已达单次展示上限）"
            else:
                display = f"{cnt} 条"
            redlines.append(
                {
                    "dimension": cat,
                    "count": cnt,
                    "truncated": truncated,
                    "display": display,
                    "checked": True,
                }
            )
            if cnt > 0:
                hit_summaries.append(
                    {
                        "dimension": cat,
                        "display": display,
                        "sample": _summarize_rows(cat, rows),
                    }
                )
        else:
            redlines.append(
                {
                    "dimension": cat,
                    "count": None,
                    "truncated": False,
                    "display": "本次未核验",
                    "checked": False,
                }
            )

    other_hits: list[dict[str, Any]] = []
    if is_success_envelope(all_env):
        for cat in OTHER_JUDICIAL_TYPES + OTHER_OPERATION_TYPES:
            rows = all_details.get(cat) or []
            if rows:
                cnt = len(rows)
                truncated = cnt >= detail_limit
                disp = f"≥{cnt} 条" if truncated else f"{cnt} 条"
                other_hits.append(
                    {
                        "dimension": cat,
                        "count": cnt,
                        "truncated": truncated,
                        "display": disp,
                        "sample": _summarize_rows(cat, rows),
                    }
                )

    redline_hit_count = sum(1 for r in redlines if (r.get("count") or 0) > 0)
    return {
        "available": is_success_envelope(all_env) or bool(drills),
        "judicial_total": judicial_total,
        "operation_total": operation_total,
        "risk_level": risk_level,
        "redlines": redlines,
        "redline_hit_count": redline_hit_count,
        "hit_summaries": hit_summaries,
        "other_hits": other_hits,
        "restricted_persons": restricted_persons,
    }


def _calibrate_opinion_is_negative(
    title: str, event_type: str, raw_sent: str, source_tool: str
) -> bool:
    """Deterministically filter out mislabeled positive news from research.search_opinion_events."""
    has_neg_kw = any(k in title for k in _NEGATIVE_TITLE_KEYWORDS)
    has_pos_kw = any(k in title for k in _STRONG_POSITIVE_TITLE_KEYWORDS)
    is_pos_event = any(k in event_type for k in _POSITIVE_ONLY_EVENT_HINTS)

    if source_tool == "enterprise_opinion":
        # enterprise.get_enterprise_opinion sentiment is empirically reliable
        if "负面" in raw_sent or "消极" in raw_sent:
            return not (has_pos_kw and not has_neg_kw)
        return has_neg_kw and not has_pos_kw

    # research.search_opinion_events has empirical positive/negative inversion bug:
    # require genuine warning event type (not positive subtype) OR explicit negative keyword
    if is_pos_event and not has_neg_kw:
        return False
    if has_pos_kw and not has_neg_kw:
        return False
    if has_neg_kw:
        return True
    if any(k in event_type for k in ("违法违规", "信用预警", "风险", "诉讼", "处罚")):
        return True
    return False


def _parse_opinions(raw: dict[str, Any]) -> dict[str, Any]:
    ent_env = raw.get("opinion_enterprise")
    res_env = raw.get("opinion_warning")

    checked = is_success_envelope(ent_env) or is_success_envelope(res_env)
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    calibrated_filtered = 0

    def _add(row: dict[str, Any], source_tool: str) -> None:
        nonlocal calibrated_filtered
        title = clean_str(row.get("舆情标题") or row.get("标题"))
        if not title:
            return
        pub_date = _parse_iso_date(row.get("发布时间"))
        ev_type = clean_str(row.get("事件类型"))
        raw_sent = clean_str(row.get("情绪类型") or row.get("情感倾向"))
        src = clean_str(row.get("来源"))
        url = clean_str(row.get("原文链接"))
        if not _calibrate_opinion_is_negative(title, ev_type, raw_sent, source_tool):
            calibrated_filtered += 1
            return
        dedup_key = re.sub(r"[\W_]+", "", title)[:24]
        if dedup_key in seen:
            return
        seen.add(dedup_key)
        items.append(
            {
                "date": pub_date,
                "title": title[:90],
                "source": src[:30],
                "event_type": ev_type,
                "url": url,
                "verification": "公开报道标题线索（未核验原文正文）",
            }
        )

    if is_success_envelope(ent_env):
        for row in (ent_env.get("数据") or {}).get("舆情事件") or []:
            if isinstance(row, dict):
                _add(row, "enterprise_opinion")

    if is_success_envelope(res_env):
        for row in res_env.get("舆情列表") or []:
            if isinstance(row, dict):
                _add(row, "research_opinion")

    items.sort(key=lambda x: x.get("date") or "", reverse=True)
    return {
        "available": checked,
        "negative_count": len(items),
        "items": items[:8],
        "calibrated_filtered": calibrated_filtered,
    }


def _parse_ip(raw: dict[str, Any]) -> dict[str, Any]:
    env = raw.get("ip")
    if not is_success_envelope(env):
        return {"available": False}
    data = env.get("数据") or {}
    counts = data.get("分类计数") or {}
    trends = []
    for t in (data.get("趋势") or [])[-5:]:
        if isinstance(t, dict):
            trends.append(
                {
                    "year": clean_str(t.get("年份")),
                    "stock": int(float(clean_str(t.get("存量")) or 0)),
                    "new": int(float(clean_str(t.get("新增")) or 0)),
                }
            )
    return {
        "available": True,
        "patent_total": int(counts.get("专利") or 0),
        "invention": int(counts.get("发明专利") or 0),
        "utility_model": int(counts.get("实用新型") or 0),
        "design": int(counts.get("外观设计") or 0),
        "trademark": int(counts.get("商标") or 0),
        "software_copyright": int(counts.get("软件著作权") or 0),
        "work_copyright": int(counts.get("作品著作权") or 0),
        "website_icp": int(counts.get("网站备案") or 0),
        "trends": trends,
    }


def _parse_finance(raw: dict[str, Any]) -> dict[str, Any]:
    env = raw.get("finance")
    if not is_success_envelope(env):
        return {"available": False}
    data = env.get("数据") or {}
    indicators: list[dict[str, Any]] = []
    for ind in data.get("财务指标") or []:
        if not isinstance(ind, dict):
            continue
        name = clean_str(ind.get("指标名称"))
        unit = clean_str(ind.get("单位"))
        series = ind.get("数据") or []
        if not name or not series:
            continue
        clean_series = [
            {"year": clean_str(pt.get("报告年度")), "value": pt.get("值")}
            for pt in series[-3:]
            if isinstance(pt, dict) and pt.get("值") is not None
        ]
        if clean_series:
            indicators.append({"name": name, "unit": unit, "series": clean_series})

    segments: list[dict[str, Any]] = []
    seg_curr = data.get("主营构成-当年") or {}
    seg_year = clean_str(seg_curr.get("年份"))
    seg_dim = clean_str(seg_curr.get("拆分口径"))
    raw_segs = (
        seg_curr.get("构成") or seg_curr.get("明细") or seg_curr.get("分部") or []
    )
    for s in raw_segs[:6]:
        if isinstance(s, dict):
            sname = clean_str(
                s.get("名称") or s.get("项目") or s.get("分部名称") or s.get("产品名称")
            )
            sratio = format_ratio_pct(
                s.get("占比") or s.get("营收占比") or s.get("收入占比")
            )
            samt = clean_num_str(
                s.get("收入（亿元）")
                or s.get("金额（亿元）")
                or s.get("营收（万元）")
                or s.get("金额")
            )
            if sname:
                segments.append({"name": sname, "ratio": sratio, "amount": samt})

    return {
        "available": bool(indicators or segments),
        "summary_text": clean_str(env.get("摘要")),
        "indicators": indicators[:10],
        "segment_year": seg_year,
        "segment_dim": seg_dim,
        "segments": segments,
    }


def _parse_supply_and_tender(raw: dict[str, Any]) -> dict[str, Any]:
    sc_env = raw.get("supply_chain")
    supply: dict[str, Any] = {"available": False}
    if is_success_envelope(sc_env):
        sdata = sc_env.get("数据") or {}
        conc = sdata.get("集中度") or {}
        suppliers = [
            {
                "name": clean_str(x.get("名称")),
                "amount_wan": clean_num_str(x.get("金额（万元）")),
                "ratio": format_ratio_pct(x.get("占比")),
            }
            for x in (sdata.get("供应商") or [])[:5]
            if isinstance(x, dict) and clean_str(x.get("名称"))
        ]
        customers = [
            {
                "name": clean_str(x.get("名称")),
                "amount_wan": clean_num_str(x.get("金额（万元）")),
                "ratio": format_ratio_pct(x.get("占比")),
            }
            for x in (sdata.get("客户") or [])[:5]
            if isinstance(x, dict) and clean_str(x.get("名称"))
        ]
        supply = {
            "available": True,
            "summary": clean_str(sc_env.get("摘要")),
            "supplier_top5_ratio": format_ratio_pct(conc.get("供应商前五大占比")),
            "customer_top5_ratio": format_ratio_pct(conc.get("客户前五大占比")),
            "suppliers": suppliers,
            "customers": customers,
        }

    td_env = raw.get("tender")
    tender: dict[str, Any] = {"available": False}
    if is_success_envelope(td_env):
        tdata = td_env.get("数据") or {}
        stats = tdata.get("统计") or {}
        bid_samples = [
            {
                "date": _parse_iso_date(x.get("发布日期") or x.get("日期")),
                "title": clean_str(x.get("项目名称") or x.get("标题"))[:60],
                "role": "投标/中标方",
            }
            for x in (tdata.get("投标项目") or [])[:3]
            if isinstance(x, dict) and clean_str(x.get("项目名称") or x.get("标题"))
        ]
        tender = {
            "available": True,
            "summary": clean_str(td_env.get("摘要")),
            "tenderee_count": stats.get("招标项目数") or stats.get("作为招标方"),
            "bidder_count": stats.get("投标项目数") or stats.get("作为投标方"),
            "samples": bid_samples,
        }
    return {"supply_chain": supply, "tender": tender}


def _parse_financing_and_peers(raw: dict[str, Any]) -> dict[str, Any]:
    stats_env = raw.get("financing_stats")
    detail_env = raw.get("financing_detail")
    listing_env = raw.get("listing")
    comp_env = raw.get("competitive_finance")

    listing: dict[str, Any] = {
        "available": False,
        "is_listed": False,
        "board": "",
        "stage": "",
    }
    if is_success_envelope(listing_env):
        ldata = listing_env.get("数据") or {}
        st = ldata.get("上市状态") or {}
        ipo = ldata.get("IPO进程") or {}
        listing = {
            "available": True,
            "is_listed": bool(st.get("是否上市")),
            "board": clean_str(st.get("板块")),
            "stage": clean_str(st.get("当前阶段") or ipo.get("当前阶段")),
            "accept_date": _parse_iso_date(ipo.get("受理日期")),
            "update_date": _parse_iso_date(ipo.get("最新更新")),
            "summary": clean_str(listing_env.get("摘要")),
        }

    fin_stats: dict[str, Any] = {"available": False}
    if is_success_envelope(stats_env):
        fdata = stats_env.get("数据") or {}
        ch = fdata.get("按渠道汇总") or {}
        dist = fdata.get("类型分布") or {}
        fin_stats = {
            "available": True,
            "summary": clean_str(stats_env.get("摘要")),
            "total_events": int(dist.get("总笔数") or 0),
            "total_amount_wan": ch.get("总金额（万元）"),
            "vc_amount_wan": ch.get("创投（万元）"),
            "stock_amount_wan": ch.get("股票（万元）"),
            "bond_amount_wan": ch.get("债券（万元）"),
        }

    recent_events: list[dict[str, Any]] = []
    if is_success_envelope(detail_env):
        for ev in (detail_env.get("数据") or {}).get("融资事件") or []:
            if not isinstance(ev, dict):
                continue
            investors = [
                clean_str(i) for i in (ev.get("投资方") or []) if clean_str(i)
            ][:4]
            amt = clean_num_str(ev.get("融资金额"))
            unit = clean_str(ev.get("金额单位"))
            is_zero_amt = amt in ("", "0", "0.0", "0.00")
            recent_events.append(
                {
                    "date": _parse_iso_date(ev.get("融资日期")),
                    "type": clean_str(ev.get("融资类型")),
                    "round": clean_str(ev.get("原始轮次") or ev.get("子类型")),
                    "amount": f"{amt}{unit}" if not is_zero_amt else "未披露",
                    "investors": "、".join(investors) if investors else "未披露",
                }
            )
            if len(recent_events) >= 5:
                break

    peers: list[dict[str, Any]] = []
    self_fin_bench: dict[str, Any] = {}
    if is_success_envelope(comp_env):
        pdata = comp_env.get("数据") or {}
        me = pdata.get("本公司") or {}
        if isinstance(me, dict) and clean_str(me.get("企业名称")):
            self_fin_bench = {
                "name": clean_str(me.get("企业名称")),
                "latest_round": clean_str(me.get("最新轮次")),
                "first_year": clean_str(me.get("首次融资年份")),
                "latest_year": clean_str(me.get("最新融资年份")),
                "total_wan": clean_num_str(me.get("累计融资金额(万元)")),
                "top_investors": [
                    clean_str(x) for x in (me.get("头部机构参与") or []) if clean_str(x)
                ][:3],
            }
        for peer in (pdata.get("竞品对比列表") or [])[:5]:
            if not isinstance(peer, dict):
                continue
            peers.append(
                {
                    "name": clean_str(peer.get("企业名称") or peer.get("竞品名称")),
                    "latest_round": clean_str(peer.get("最新轮次")),
                    "first_year": clean_str(peer.get("首次融资年份")),
                    "latest_year": clean_str(peer.get("最新融资年份")),
                    "total_wan": clean_num_str(peer.get("累计融资金额(万元)")),
                }
            )

    return {
        "listing": listing,
        "financing_stats": fin_stats,
        "recent_events": recent_events,
        "self_benchmark": self_fin_bench,
        "peers": peers,
    }


def _parse_operations_and_capital(raw: dict[str, Any]) -> dict[str, Any]:
    # Outbound investment & branches
    inv_env = raw.get("outbound_investment")
    inv_total = None
    inv_list: list[dict[str, Any]] = []
    if is_success_envelope(inv_env):
        idata = inv_env.get("数据") or {}
        inv_total = int(idata.get("总数") or 0)
        for x in (idata.get("被投企业列表") or [])[:6]:
            if isinstance(x, dict) and clean_str(x.get("被投企业名称")):
                inv_list.append(
                    {
                        "name": clean_str(x.get("被投企业名称")),
                        "ratio": format_ratio_pct(x.get("持股比例")),
                        "status": clean_str(x.get("企业状态")),
                        "established_date": _parse_iso_date(x.get("成立日期")),
                    }
                )

    br_env = raw.get("branch")
    branch_total = (
        int((br_env.get("数据") or {}).get("总数") or 0)
        if is_success_envelope(br_env)
        else None
    )

    # Credit ratings (tax / customs / bond)
    cr_env = raw.get("credit_rating")
    credit_rating: dict[str, Any] = {"available": False}
    if is_success_envelope(cr_env):
        cr = cr_env.get("数据") or {}
        tax_list = cr.get("税务评级") or []
        customs_list = cr.get("进出口信用评级") or []
        bond_list = cr.get("债券主体评级") or []
        latest_tax = ""
        if tax_list and isinstance(tax_list[0], dict):
            latest_tax = f"{clean_str(tax_list[0].get('年份') or tax_list[0].get('评价年度'))} {clean_str(tax_list[0].get('纳税信用级别') or tax_list[0].get('评级') or tax_list[0].get('等级'))}".strip()
        latest_customs = ""
        if customs_list and isinstance(customs_list[0], dict):
            latest_customs = clean_str(
                customs_list[0].get("信用等级") or customs_list[0].get("等级")
            )
        latest_bond = ""
        if bond_list and isinstance(bond_list[0], dict):
            latest_bond = f"{clean_str(bond_list[0].get('主体信用等级') or bond_list[0].get('信用等级') or bond_list[0].get('评级'))}（{clean_str(bond_list[0].get('评级展望') or bond_list[0].get('评级机构'))}）".rstrip(
                "（）"
            )
        credit_rating = {
            "available": True,
            "summary": clean_str(cr_env.get("摘要")),
            "tax_count": len(tax_list),
            "latest_tax": latest_tax,
            "customs_count": len(customs_list),
            "latest_customs": latest_customs,
            "bond_count": len(bond_list),
            "latest_bond": latest_bond,
        }

    # Recruitment
    rec_env = raw.get("recruitment")
    recruitment: dict[str, Any] = {"available": False}
    if is_success_envelope(rec_env):
        rdata = rec_env.get("数据") or {}
        ov = rdata.get("概览") or {}
        trends = [
            {"quarter": clean_str(x.get("季度")), "count": clean_str(x.get("岗位数"))}
            for x in (rdata.get("招聘趋势") or [])[-4:]
            if isinstance(x, dict) and clean_str(x.get("季度"))
        ]
        edu = [
            {"level": clean_str(x.get("学历")), "ratio": clean_str(x.get("占比"))}
            for x in (rdata.get("学历结构") or [])[:3]
            if isinstance(x, dict) and clean_str(x.get("学历"))
        ]
        recruitment = {
            "available": True,
            "total_jobs": ov.get("企业全量岗位数"),
            "latest_date": _parse_iso_date(ov.get("最新公告日期")),
            "recent_trends": trends,
            "education": edu,
        }

    # Qualifications & honors
    hon_env = raw.get("honors")
    honors: dict[str, Any] = {"available": False}
    if is_success_envelope(hon_env):
        hdata = hon_env.get("数据") or {}
        counts = hdata.get("计数") or {}
        tech_names = [
            clean_str(x.get("名称"))
            for x in (hdata.get("科技资质") or [])[:8]
            if isinstance(x, dict) and clean_str(x.get("名称"))
        ]
        std_names = [
            f"{clean_str(x.get('标准号'))}《{clean_str(x.get('名称'))}》".strip()
            for x in (hdata.get("标准制定") or [])[:4]
            if isinstance(x, dict) and clean_str(x.get("名称"))
        ]
        honors = {
            "available": True,
            "summary": clean_str(hon_env.get("摘要")),
            "counts": counts,
            "tech_highlights": tech_names,
            "standard_highlights": std_names,
        }

    # Listed / bond-issuer optional modules
    ann_env = raw.get("announcements")
    announcements: list[dict[str, str]] = []
    if is_success_envelope(ann_env):
        adata = ann_env.get("数据") or {}
        for key in ("A股公告", "H股公告", "新三板公告"):
            for item in (adata.get(key) or [])[:3]:
                if isinstance(item, dict):
                    t = clean_str(item.get("公告标题") or item.get("标题"))
                    if t:
                        announcements.append(
                            {
                                "market": key.replace("公告", ""),
                                "date": _parse_iso_date(
                                    item.get("发布日期") or item.get("公告日期")
                                ),
                                "title": t[:70],
                            }
                        )

    rep_env = raw.get("research_reports")
    reports: list[dict[str, str]] = []
    if is_success_envelope(rep_env):
        for item in ((rep_env.get("数据") or {}).get("研报列表") or [])[:4]:
            if isinstance(item, dict):
                t = clean_str(item.get("研报标题") or item.get("标题"))
                if t:
                    reports.append(
                        {
                            "date": _parse_iso_date(item.get("发布日期")),
                            "org": clean_str(item.get("发布机构") or item.get("机构")),
                            "rating": clean_str(item.get("评级")),
                            "title": t[:65],
                        }
                    )

    cl_env = raw.get("credit_line")
    credit_line_summary = ""
    if is_success_envelope(cl_env):
        cl_list = (cl_env.get("数据") or {}).get("列表") or []
        if cl_list and isinstance(cl_list[0], dict):
            latest = cl_list[0]
            dt = _parse_iso_date(latest.get("截止日期") or latest.get("披露日期"))
            unused = clean_num_str(latest.get("未使用额度（万元）"))
            used = clean_num_str(latest.get("已使用额度（万元）"))
            total_cl = clean_num_str(latest.get("授信额度（万元）"))
            parts = []
            if total_cl:
                parts.append(f"总授信 {total_cl} 万元")
            if used:
                parts.append(f"已用 {used} 万元")
            if unused:
                parts.append(f"未用 {unused} 万元")
            if parts:
                credit_line_summary = f"截至 {dt}：" + "，".join(parts)

    bh_env = raw.get("bond_holders")
    bond_holder_count = (
        int((bh_env.get("数据") or {}).get("总数") or 0)
        if is_success_envelope(bh_env)
        else 0
    )

    return {
        "outbound_investment": {"total": inv_total, "list": inv_list},
        "branch_total": branch_total,
        "credit_rating": credit_rating,
        "recruitment": recruitment,
        "honors": honors,
        "capital_market_extras": {
            "announcements": announcements[:5],
            "research_reports": reports,
            "credit_line_summary": credit_line_summary,
            "bond_holder_count": bond_holder_count,
        },
    }


def build_profile_data(raw: dict[str, Any], *, scope: dict[str, Any]) -> dict[str, Any]:
    """Assemble the complete, deterministically cleaned profile_data.json."""
    as_of = scope["as_of"]
    basic = _parse_basic(raw, as_of)
    company_name = basic["company_name"] or scope["company_name"]
    basic["company_name"] = company_name
    basic["credit_code"] = basic["credit_code"] or scope.get("credit_code") or ""

    score = _parse_score(raw)
    governance = _parse_governance(raw)
    ownership = _parse_shareholders_and_control(raw, company_name)
    risk = _parse_risk(raw)
    opinions = _parse_opinions(raw)
    ip = _parse_ip(raw)
    finance = _parse_finance(raw)
    supply_tender = _parse_supply_and_tender(raw)
    financing_peers = _parse_financing_and_peers(raw)
    ops_capital = _parse_operations_and_capital(raw)

    data_gaps: list[str] = []
    if ownership["shareholders_mode"] != "full":
        data_gaps.append(
            "工商股东出资比例明细本次未获取（已自动降级展示关系网络股东名单或标注缺口）"
        )
    data_gaps.append(
        "自然人个人司法失信/限高/被执行/限出境库未纳入当前数据源覆盖范围（仅呈现核心人物商业版图及企业限高中的限制人员线索）"
    )
    if governance.get("available") and (governance.get("total_changes") or 0) > (
        governance.get("returned_changes") or 0
    ):
        data_gaps.append(
            "工商变更历史明细仅覆盖首屏样本，已结合累计变更总数与法定代表人专项筛选评估"
        )

    return {
        "scope": {
            "company_name": company_name,
            "credit_code": basic["credit_code"],
            "depth": scope.get("depth") or "standard",
            "as_of": as_of,
            "collected_at": scope.get("collected_at") or f"{as_of} 00:00:00",
        },
        "basic": basic,
        "score": score,
        "governance": governance,
        "ownership": ownership,
        "risk": risk,
        "opinions": opinions,
        "ip": ip,
        "finance": finance,
        "supply_chain": supply_tender["supply_chain"],
        "tender": supply_tender["tender"],
        "financing": financing_peers,
        "operations": ops_capital,
        "data_gaps": data_gaps,
    }


def build_editorial_artifacts(
    profile: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build compact <=16KB editorial_input.json and matching editorial.template.json."""
    basic = profile["basic"]
    score = profile["score"]
    gov = profile["governance"]
    own = profile["ownership"]
    risk = profile["risk"]
    op = profile["opinions"]
    ip = profile["ip"]
    fin = profile["finance"]
    sc = profile["supply_chain"]
    td = profile["tender"]
    fp = profile["financing"]
    ops = profile["operations"]

    editorial_input: dict[str, Any] = {
        "scope": profile["scope"],
        "basic_snapshot": {
            "company_name": basic["company_name"],
            "credit_code": basic["credit_code"],
            "legal_rep": basic["legal_rep"],
            "status": basic["status"],
            "company_type": basic["company_type"],
            "company_nature": basic["company_nature"],
            "scale": basic["scale"],
            "established_date": basic["established_date"],
            "age_years": basic["age_years"],
            "registered_capital": basic["registered_capital"],
            "paid_capital": basic["paid_capital"],
            "insured_count": basic["insured_count"],
            "region": basic["region_hierarchy"],
            "group": basic["group_summary"],
            "gb_industries": basic["gb_industries"],
            "xinhua_industries": basic["xinhua_industries"][:5],
            "tech_tags": basic["tech_tags"][:6],
            "capital_tags": basic["capital_tags"][:4],
            "risk_tags": basic["risk_tags"][:6],
        },
        "score": score,
        "governance": {
            "stability_label": gov["stability_label"],
            "total_changes": gov.get("total_changes"),
            "legal_rep_changes": gov.get("legal_rep_changes"),
            "note": gov.get("note"),
        },
        "ownership": {
            "shareholders_mode": own["shareholders_mode"],
            "shareholders_top5": own["shareholders"][:5],
            "controller_name": own["controller_name"],
            "beneficial_owners": own["beneficial_owners"],
            "key_persons": own["key_persons"],
        },
        "risk": {
            "risk_level": risk["risk_level"],
            "judicial_total": risk["judicial_total"],
            "operation_total": risk["operation_total"],
            "redline_hit_count": risk["redline_hit_count"],
            "redlines": [
                {k: r[k] for k in ("dimension", "display")} for r in risk["redlines"]
            ],
            "hit_summaries": risk["hit_summaries"][:6],
            "other_hits": [
                {k: o[k] for k in ("dimension", "display")}
                for o in risk["other_hits"][:6]
            ],
            "restricted_persons": risk["restricted_persons"][:5],
        },
        "opinions": {
            "available": op["available"],
            "negative_count": op["negative_count"],
            "items": [
                {k: i[k] for k in ("date", "title", "source", "event_type")}
                for i in op["items"][:5]
            ],
        },
        "ip": {
            "available": ip.get("available"),
            "patent_total": ip.get("patent_total"),
            "invention": ip.get("invention"),
            "trademark": ip.get("trademark"),
            "software_copyright": ip.get("software_copyright"),
            "website_icp": ip.get("website_icp"),
            "trends": (ip.get("trends") or [])[-3:],
        },
        "business_and_capital": {
            "finance_summary": fin.get("summary_text") if fin.get("available") else "",
            "segments": (fin.get("segments") or [])[:4],
            "supply_summary": sc.get("summary") if sc.get("available") else "",
            "customer_top5_ratio": sc.get("customer_top5_ratio")
            if sc.get("available")
            else "",
            "supplier_top5_ratio": sc.get("supplier_top5_ratio")
            if sc.get("available")
            else "",
            "tender_summary": td.get("summary") if td.get("available") else "",
            "listing_summary": fp["listing"].get("summary")
            if fp["listing"].get("available")
            else "",
            "financing_summary": fp["financing_stats"].get("summary")
            if fp["financing_stats"].get("available")
            else "",
            "peers_count": len(fp.get("peers") or []),
            "credit_rating_summary": ops["credit_rating"].get("summary")
            if ops["credit_rating"].get("available")
            else "",
            "outbound_investment_total": ops["outbound_investment"].get("total"),
            "honors_summary": ops["honors"].get("summary")
            if ops["honors"].get("available")
            else "",
        },
        "data_gaps": profile["data_gaps"],
    }

    # Ensure <= 16KB budget by trimming optional verbose lists if needed
    raw_bytes = json.dumps(editorial_input, ensure_ascii=False).encode("utf-8")
    if len(raw_bytes) > EDITORIAL_INPUT_MAX_BYTES:
        editorial_input["risk"]["hit_summaries"] = editorial_input["risk"][
            "hit_summaries"
        ][:3]
        editorial_input["opinions"]["items"] = editorial_input["opinions"]["items"][:3]
        editorial_input["ownership"]["key_persons"] = editorial_input["ownership"][
            "key_persons"
        ][:2]

    editorial_template: dict[str, Any] = {
        "overall_positioning": "一句话定位（客观概括企业赛道、阶段与体量，明确写明仅供初步筛查，不构成投资或授信决策依据）",
        "risk_and_scope_alert": "先写已证实的重大司法/经营风险或重要负面舆情线索；若核查无重大红线则客观陈述已扫描范围内未发现失信/限高等红线记录，并简要交代必要数据边界",
        "one_sentence_profile": "一句话画像（成立年份、注册地、实控/受益人、注册资本、主营/财务体量、综合评分、核心风险面与资本阶段，严格复用原值数字）",
        "basic_commentary": "1-2句点评企业主体基本面、产业归属与治理稳定性（不得超出首屏变更样本口径做无证据推断）",
        "ownership_commentary": "1-2句点评股权/控制权与核心人物商业版图（严禁虚构实控人持股比例或推算间接持股）",
        "risk_commentary": "1-2句客观综述企业自身风险面与重要负面舆情线索（未下钻维度不得凭计数定性，不替客户作合作或审批决策）",
        "ip_commentary": "1-2句点评专利结构（发明占比）、近3年趋势与科创实力",
        "business_commentary": "2-3句综合点评财务/主营构成、供应链集中度、招投标活跃度、融资/IPO进程与同赛道竞品身位（quick模式精简为1-2句）",
        "closing_conclusion": "一句话初筛结论（客观总结亮点与待核查重点，明确写明不可直接作为投资或授信决策依据，正式决策须升级至专项尽调）",
    }

    return editorial_input, editorial_template
