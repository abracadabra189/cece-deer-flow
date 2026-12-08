import json
from pathlib import Path
import sys

import pytest

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2]
    / "skills/public/cecemate-region-industry-monitor/scripts"
)
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import region_brief
import region_checks
import region_collection
import region_tasks
import render_region
import report_data


def manifest(queries):
    return {
        "scope": {
            "region_name": "Shanghai",
            "region_code": "310000",
            "industry_name": "IC",
            "industry_code": "verified",
            "industry_type": "SELECTED",
            "as_of": "2026-12-01",
        },
        "queries": queries,
    }


def query(result):
    return {
        "tool": "industry_get_industry_policy_list",
        "arguments": {"industry_code": "verified"},
        "result": result,
    }


def _wrap(payload: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}


def test_policy_missing_optional_fields_and_deduplication(tmp_path):
    row = {"政策标题": "Policy", "发布时间": "2026-01-01", "发布机构": "Issuer"}
    result = {"状态码": "查询成功", "数据": {"政策列表": [row, row]}}
    wrapped = [{"type": "text", "text": json.dumps(result)}]
    report_data.import_results(tmp_path, manifest([query(wrapped)]))
    data = report_data.read_json(tmp_path / report_data.DATA)
    policies = data["modules"]["policy"][0]["data"]["policies"]
    assert len(policies) == 1
    assert policies[0]["document_number"] is None
    assert policies[0]["url"] is None


def test_success_is_reused_and_deleted_view_is_rebuilt(tmp_path):
    entry = query({"状态码": "查询成功", "数据": {"政策列表": []}})
    report_data.import_results(tmp_path, manifest([entry]))
    (tmp_path / report_data.DATA).unlink()
    report_data.import_results(
        tmp_path, manifest([dict(entry, source="does-not-exist.json")])
    )
    assert len(report_data.read_json(tmp_path / report_data.RECORDS)["queries"]) == 1
    assert (tmp_path / report_data.DATA).is_file()


def test_module_mappings_and_view_evidence(tmp_path):
    assert report_data.module_for("search_region_by_name") == "scope"
    assert report_data.module_for("find_companies") == "companies"
    assert report_data.module_for("search_opinion_events") == "news"

    comp_resp = {
        "状态码": "查询成功",
        "数据": {
            "总数": 1,
            "列表": [
                {
                    "企业名称": "测试芯片有限公司",
                    "统一社会信用代码": "913100001234567890",
                    "工商信息": {"注册资本": "50000万元", "成立日期": "2018-05-01", "区县": "浦东新区"},
                    "评分信息": {"综合评分": 88.5},
                    "标签信息": {"资本市场": ["A股上市"], "科技": ["高新技术企业"]},
                }
            ],
        },
    }
    report_data.import_results(
        tmp_path,
        manifest([{"tool": "find_companies", "arguments": {"page": 1}, "result": comp_resp}]),
    )
    found = report_data.view_evidence(tmp_path, module="companies", company="测试芯片有限公司")
    assert len(found) == 1
    assert found[0]["district"] == "浦东新区"
    assert found[0]["value_score"] == 88.5
    assert "A股上市" in found[0]["qualifications"]


class _FakeDispatcher:
    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def call(self, alias, arguments):
        self.calls.append((alias, arguments))
        handler = self.responses[alias]
        return handler(arguments) if callable(handler) else handler


def test_resolve_scope_narrow_auto_pass_and_disambiguation():
    disp = _FakeDispatcher(
        {
            "search_region_by_name": lambda a: _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "树": (
                            [{"名称": "上海市", "代码": "310000", "等级": "市级"}]
                            if a["keyword"] == "上海市"
                            else [
                                {"名称": "朝阳区", "代码": "110105", "等级": "区县级"},
                                {"名称": "朝阳区", "代码": "220104", "等级": "区县级"},
                            ]
                        )
                    },
                }
            ),
            "search_industry_by_name": lambda a: _wrap(
                {
                    "状态码": "查询成功",
                    "匹配列表": (
                        [
                            {
                                "产业编码": "XHICC005006",
                                "产业名称": "集成电路",
                                "产业体系": "SELECTED",
                                "级别": "1",
                                "根类目": "XHICC005006",
                                "所属路径": "信息技术>集成电路",
                            }
                        ]
                        if a["keyword"] == "集成电路"
                        else [
                            {
                                "产业编码": "xh_005001001001",
                                "产业名称": "芯片",
                                "产业体系": "SELECTED",
                                "级别": "4",
                                "根类目": "XHICC005001",
                                "所属路径": "信息技术>元宇宙>基础层>芯片",
                            }
                        ]
                    ),
                }
            ),
        }
    )

    # Exact unique pass
    scope = region_collection.resolve_scope(
        disp, {"region": "上海市", "industry": "集成电路", "as_of": "2026-12-07"}
    )
    assert scope["region_code"] == "310000"
    assert scope["region_level"] == "直辖市"
    assert scope["industry_code"] == "XHICC005006"

    # Ambiguous region -> NeedsClarification
    with pytest.raises(region_collection.NeedsClarification) as exc_reg:
        region_collection.resolve_scope(
            disp, {"region": "朝阳区", "industry": "集成电路", "as_of": "2026-12-07"}
        )
    assert exc_reg.value.payload["field"] == "region"
    assert len(exc_reg.value.payload["candidates"]) == 2

    # Alias/child industry ("芯片") -> NeedsClarification
    with pytest.raises(region_collection.NeedsClarification) as exc_ind:
        region_collection.resolve_scope(
            disp, {"region": "上海市", "industry": "芯片", "as_of": "2026-12-07"}
        )
    assert exc_ind.value.payload["field"] == "industry"


def test_contrast_params_chinese_enum_mapping():
    assert region_collection.contrast_params_for("310000", "直辖市") == ("城市级", "全国")
    assert region_collection.contrast_params_for("320000", "省级") == ("省级", "全国")
    assert region_collection.contrast_params_for("320500", "市级") == ("城市级", "全国")
    assert region_collection.contrast_params_for("310115", "区县级") == ("区县级", "全国")


def test_granularity_layer_rules():
    # L3 > 30 -> cap at 20
    many_l3 = [{"path_length": 4, "节点名称": f"环节{i}", "企业数量": i} for i in range(35)]
    plen, rows, _ = region_brief._select_granularity_layer(many_l3)
    assert plen == 4
    assert len(rows) == 20
    assert rows[0]["企业数量"] == 34

    # L3 < 8 and L2 >= 5 with real business names -> float to L2
    few_l3 = [{"path_length": 4, "节点名称": f"细{i}", "企业数量": 10} for i in range(3)]
    good_l2 = [{"path_length": 3, "节点名称": f"芯片设计{i}", "企业数量": 20} for i in range(6)]
    plen, rows, _ = region_brief._select_granularity_layer(few_l3 + good_l2)
    assert plen == 3

    # L2 names mostly end with 层 -> force L3
    layer_l2 = [{"path_length": 3, "节点名称": f"基础{i}层", "企业数量": 20} for i in range(6)]
    plen, rows, _ = region_brief._select_granularity_layer(few_l3 + layer_l2)
    assert plen == 4


def test_root_empty_drilldown_capped_at_l2_and_fails_when_all_empty(tmp_path):
    tree_payload = {
        "状态码": "查询成功",
        "数据": {
            "产业树": {
                "产业编码": "XHICC005002",
                "节点名称": "人工智能",
                "下级节点": [
                    {
                        "产业编码": "xh_005002001",
                        "节点名称": "基础层",
                        "下级节点": [
                            {"产业编码": "xh_005002001001", "节点名称": "AI芯片", "下级节点": []}
                        ],
                    }
                ],
            }
        },
    }
    empty_resp = _wrap({"状态码": "查询无数据", "数据": {}})
    disp = _FakeDispatcher(
        {
            "get_industry_detail": empty_resp,
            "get_industry_evaluation": empty_resp,
            "get_industry_company_portrait": empty_resp,
            "get_industry_innovation": empty_resp,
            "get_industry_listed_financial": empty_resp,
            "get_industry_chain_tree": _wrap(tree_payload),
            "get_industry_score_node_contrast": empty_resp,
            "get_industry_score_region_contrast": empty_resp,
        }
    )
    with pytest.raises(ValueError, match="下钻至 L2 均无有效数据"):
        region_collection.run_collection(
            tmp_path,
            {
                "region": "上海市",
                "region_code": "310000",
                "industry": "人工智能",
                "industry_code": "XHICC005002",
                "industry_type": "SELECTED",
                "as_of": "2026-12-07",
                "mode": "quick",
            },
            lambda: None,
            dispatcher=disp,
        )


def test_full_collection_render_and_compliance_gate(tmp_path):
    portrait_sh = {
        "状态码": "查询成功",
        "数据": {
            "产业编码": "XHICC005006",
            "产业名称": "集成电路",
            "产业体系": "SELECTED",
            "行政区划代码": "310000",
            "区域名称": "上海市",
            "企业总数": 22587,
            "优质主体分布": [{"名称": "A股上市", "数量": 90}, {"名称": "高新技术企业", "数量": 1800}],
            "注册资本分布": [{"名称": "1000万以上", "数量": 8000}],
            "经营年限分布": [{"名称": "5-10年", "数量": 7000}],
            "企业区域分布": [{"区域名称": "浦东新区", "企业数量": 6000, "企业数量比例": "26.6%"}],
            "园区分布": [{"园区名称": "张江科学城", "园区级别": "国家级", "本产业企业数": 1200, "园区企业总数": 15000, "产业密度": "8.0%"}],
        },
    }
    portrait_cn = {
        "状态码": "查询成功",
        "数据": {
            "企业总数": 200000,
            "优质主体分布": [{"名称": "A股上市", "数量": 500}, {"名称": "高新技术企业", "数量": 15000}],
        },
    }
    tree_resp = {
        "状态码": "查询成功",
        "数据": {
            "产业树": {
                "产业编码": "XHICC005006",
                "节点名称": "集成电路",
                "企业数量": 19072,
                "综合评分": 92.59,
                "全国排名": 1,
                "下级节点": [
                    {
                        "产业编码": "xh_005006001",
                        "节点名称": "支撑层",
                        "企业数量": 10000,
                        "综合评分": 91.5,
                        "全国排名": 1,
                        "下级节点": [
                            {
                                "产业编码": "xh_005006001001",
                                "节点名称": "EDA与IP",
                                "企业数量": 200,
                                "综合评分": 93.0,
                                "全国排名": 1,
                                "下级节点": [
                                    {"产业编码": "xh_005006001001001", "节点名称": "EDA软件", "企业数量": 80, "综合评分": 94.0, "全国排名": 1, "下级节点": []}
                                ],
                            }
                        ],
                    },
                    {
                        "产业编码": "xh_005006002",
                        "节点名称": "核心层",
                        "企业数量": 11000,
                        "综合评分": 93.1,
                        "全国排名": 1,
                        "下级节点": [],
                    },
                ],
            }
        },
    }
    disp = _FakeDispatcher(
        {
            "get_industry_detail": _wrap({"状态码": "查询成功", "数据": {"产业简介": "集成电路产业链覆盖支撑层与核心层。", "企业数量": 21817}}),
            "get_industry_evaluation": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "年份": "2025",
                    "评分维度明细": [
                        {"维度": "综合", "等级": "A", "评分": 92.59, "全国排名": 1, "全国同业数": 337},
                        {"维度": "产业规模", "等级": "A", "评分": 92.68, "全国排名": 1, "全国同业数": 337},
                    ],
                },
            }),
            "get_industry_company_portrait": lambda a: _wrap(portrait_sh if a.get("region_code") else portrait_cn),
            "get_industry_innovation": _wrap({"状态码": "查询成功", "数据": {"年份": "2025", "专利总量": 50000, "软件著作权总量": 12000, "商标总量": 8000}}),
            "get_industry_listed_financial": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "上市企业财务趋势": [
                        {"报告期": "2024Q4", "营业总收入": 1200.0, "平均销售毛利率": 32.5, "平均销售净利率": 11.2, "总资产周转率": 0.55, "平均资产负债率": 42.1},
                        {"报告期": "2025Q4", "营业总收入": 1350.0, "平均销售毛利率": 33.8, "平均销售净利率": 12.0, "总资产周转率": 0.58, "平均资产负债率": 41.5},
                    ]
                },
            }),
            "get_industry_chain_tree": _wrap(tree_resp),
            "get_industry_score_node_contrast": _wrap({"状态码": "查询成功", "数据": {"节点数": 2}}),
            "get_industry_score_region_contrast": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "对比层级": "城市级",
                    "对比范围": "全国",
                    "匹配总数": 337,
                    "对比结果": [
                        {"区域代码": "310000", "区域名称": "上海市", "产业综合得分": 92.59, "产业等级": "A", "全国排名": 1, "产业规模得分": 92.68, "优质企业得分": 95.0, "创新能力得分": 94.0, "融资能力得分": 91.0, "产业效益得分": 88.0, "成长能力得分": 90.0},
                        {"区域代码": "440300", "区域名称": "深圳市", "产业综合得分": 91.80, "产业等级": "A", "全国排名": 2, "产业规模得分": 93.0, "优质企业得分": 92.0, "创新能力得分": 93.0, "融资能力得分": 90.0, "产业效益得分": 87.0, "成长能力得分": 89.0},
                    ],
                },
            }),
            "get_industry_financing_overview": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "年份": "2026",
                    "事件数": 500,
                    "融资类型分布": [{"融资类型": "创投融资", "事件数": 200}],
                    "金额区间分布": [{"区间标签": "1-10亿", "事件数": 120}],
                },
            }),
            "get_industry_financing_trend": _wrap({
                "状态码": "查询成功",
                "数据": {"历年趋势": [{"年份": "2025", "事件数": 450, "金额": 1000000.0}, {"年份": "2026", "事件数": 500, "金额": 1200000.0}]},
            }),
            "get_industry_investors": _wrap({
                "状态码": "查询成功",
                "数据": {"投资方": [{"投资方名称": "示例资本", "投资金额": 50000.0, "投资金额单位": "万元", "事件数": 3, "首次投资日期": "2026-05-01"}]},
            }),
            "get_industry_policy_list": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "政策列表": [
                        {"政策编号": 1, "政策标题": "关于促进集成电路产业高质量发展的若干措施", "发布时间": "2026-03-01", "发布机构": "上海市人民政府", "政策类型": "政策文件"},
                        {"政策编号": 2, "政策标题": "关于开展2026年项目申报通知", "发布时间": "2026-04-01", "发布机构": "上海市经信委", "政策类型": "申报通知"},
                    ]
                },
            }),
            "find_companies": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "总数": 23284,
                    "列表": [
                        {
                            "企业名称": "中芯国际集成电路制造（上海）有限公司",
                            "统一社会信用代码": "91310000607426461L",
                            "工商信息": {"注册资本": "1000000万元", "成立日期": "2000-12-21", "区县": "浦东新区"},
                            "评分信息": {"综合评分": 96.5},
                            "标签信息": {"资本市场": ["A股上市"]},
                        }
                    ],
                },
            }),
            "search_opinion_events": _wrap({
                "状态码": "查询成功",
                "舆情列表": [
                    {"标题": "中芯国际扩产新线投产", "摘要": "产能持续释放", "发布时间": "2026-09-01", "事件类型": "公司经营", "情感倾向": "正面", "情感重要度": "三星", "来源": "新华社"}
                ],
            }),
        }
    )

    work = tmp_path / "work"
    receipt = region_collection.run_collection(
        work,
        {
            "region": "上海市",
            "region_code": "310000",
            "industry": "集成电路",
            "industry_code": "XHICC005006",
            "industry_type": "SELECTED",
            "as_of": "2026-12-07",
            "mode": "full",
        },
        lambda: None,
        dispatcher=disp,
    )
    assert receipt["summary"]["company_total"] == 22587
    assert (work / "brief.json").is_file()
    assert (work / "分章材料" / "ch01.json").is_file()
    # Notice policy was filtered out
    ch04 = report_data.read_json(work / "分章材料" / "ch04.json")
    all_pols = ch04["national_policies"] + ch04["local_policies"]
    assert all("申报通知" not in (p.get("title") or "") for p in all_pols)

    # Render clean HTML -> ready with next_action guidance
    assert (work / "editorial_input.json").is_file()
    ei_bytes = (work / "editorial_input.json").stat().st_size
    assert ei_bytes <= region_brief.MAX_EDITORIAL_INPUT_BYTES
    out_html = tmp_path / "上海市集成电路产业发展监测报告.html"
    res = render_region.render_html(work, {"ch1_park_judgment": "张江科学城集聚度居全市首位。"}, out_html)
    assert res["status"] == "ready", res["violations"]
    assert "present_files" in res.get("next_action", "")
    assert res["figure_count"] >= 10
    html_text = out_html.read_text("utf-8")
    assert "张江科学城" in html_text
    assert "新华社中国经济信息社" in html_text

    # Forbidden word triggers violations with exact field location
    bad_res = render_region.render_html(work, {"ch1_lead": "建议加快推进集成电路发展。"}, tmp_path / "bad.html")
    assert bad_res["status"] == "violations"
    assert any(v["code"] == "forbidden_word" and "ch1_lead" in v["detail"] for v in bad_res["violations"])


def test_inspect_scope_four_tier_funnel_supersedes_child_nodes():
    """e30d3f71 regression: XHICC L1 root must supersede same-named xh_ child nodes without asking user."""
    disp = _FakeDispatcher(
        {
            "search_region_by_name": _wrap(
                {"状态码": "查询成功", "数据": {"树": [{"名称": "上海市", "代码": "310000", "等级": "市级"}]}}
            ),
            "search_industry_by_name": lambda a: _wrap(
                {
                    "状态码": "查询成功",
                    "匹配列表": (
                        [
                            {"产业编码": "XHICC005006", "产业名称": "集成电路", "产业体系": "SELECTED", "级别": "1", "根类目": "XHICC005006", "所属路径": "信息技术>集成电路"},
                            {"产业编码": "xh_005007003006", "产业名称": "集成电路", "产业体系": "SELECTED", "级别": "3", "根类目": "XHICC005007", "所属路径": "信息技术>半导体>应用>集成电路"},
                            {"产业编码": "xh_005032001001", "产业名称": "集成电路", "产业体系": "SELECTED", "级别": "3", "根类目": "XHICC005032", "所属路径": "信息技术>新一代信息技术>集成电路"},
                        ]
                        if a["keyword"] == "集成电路"
                        else (
                            [
                                {"产业编码": "xh_005001001001", "产业名称": "芯片", "产业体系": "SELECTED", "级别": "4", "根类目": "XHICC005001", "所属路径": "信息技术>元宇宙>基础硬件>芯片"},
                                {"产业编码": "xh_005001001002", "产业名称": "芯片", "产业体系": "SELECTED", "级别": "4", "根类目": "XHICC005001", "所属路径": "信息技术>元宇宙>另一支>芯片"},
                                {"产业编码": "xh_001007001001", "产业名称": "芯片", "产业体系": "SELECTED", "级别": "4", "根类目": "XHICC001007", "所属路径": "高端装备>机器人>核心零部件>芯片"},
                            ]
                            if a["keyword"] == "芯片"
                            else []
                        )
                    ),
                }
            ),
        }
    )

    # Tier 1: unique XHICC L1 root supersedes 2 same-named xh_ children
    res_ic = region_collection.inspect_scope(disp, "上海市", "集成电路")
    assert res_ic["status"] == "unique"
    assert res_ic["submit_args"]["industry_code"] == "XHICC005006"

    # Tier 3: child-only matches deduplicated by root chain -> 2 options, not 3
    res_chip = region_collection.inspect_scope(disp, "上海市", "芯片")
    assert res_chip["status"] == "ambiguous"
    assert len(res_chip["industry"]["candidates"]) == 2
    assert all("label" in c for c in res_chip["industry"]["candidates"])

    # Tier 4: empty -> not_found so LLM can retry with standard term
    res_none = region_collection.inspect_scope(disp, "上海市", "旅游产业")
    assert res_none["status"] == "not_found"
    assert res_none["industry"]["candidates"] == []


def test_leaf_node_gracefully_deletes_segments_section():
    leaf_only = [{"path_length": 1, "节点名称": "光模块", "企业数量": 62}]
    plen, rows, note = region_brief._select_granularity_layer(leaf_only)
    assert plen == 1
    assert rows == []
    assert "末级" in note

    checks = region_checks.run_checks(
        {
            "scope": {"drilldown_level": None},
            "portrait_local": {"company_total": 62},
            "portrait_national": {"company_total": 1492},
            "tree_local": {"nodes": leaf_only},
        }
    )
    assert "ch2_segments" in checks["deleted_sections"]
    assert any(m["section"] == "ch2_segments" for m in checks["missing_modules"])
