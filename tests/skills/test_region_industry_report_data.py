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
            "get_industry_financing_events": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "总条数": 2,
                    "融资事件列表": [
                        {
                            "子类型": "A轮",
                            "金额": "2500.00",
                            "折人民币金额": "2500.00",
                            "融资日期": "2026-12-01",
                            "融资方": [{"企业": "上海示例芯片有限公司"}],
                            "投资方": [{"企业": "机构甲"}, {"企业": "机构乙"}, {"企业": "机构丙"}],
                            "持股比例": "21.77",
                        },
                        {
                            "子类型": "战略投资",
                            "金额": None,
                            "折人民币金额": None,
                            "融资日期": "2026-11-15",
                            "融资方": [{"企业": "上海二号微电子有限公司"}],
                            "投资方": [{"企业": "机构丁"}],
                            "持股比例": None,
                        },
                    ],
                },
            }),
            "get_industry_investors": _wrap({
                "状态码": "查询成功",
                "数据": {
                    "机构总数": 100,
                    "投资机构列表": [
                        {
                            "机构序号": 1,
                            "机构名称": "深创投集团",
                            "机构类型": "VC",
                            "最近投资日期": "2026-12-04",
                            "投资事件数": 59,
                        }
                    ],
                },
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
    # Notice policy was filtered out (Mod 23: Policy is now Ch2)
    ch02 = report_data.read_json(work / "分章材料" / "ch02.json")
    all_pols = ch02["national_policies"] + ch02["local_policies"]
    assert all("申报通知" not in (p.get("title") or "") for p in all_pols)

    # Render clean HTML -> ready with next_action guidance
    assert (work / "editorial_input.json").is_file()
    ei_bytes = (work / "editorial_input.json").stat().st_size
    assert ei_bytes <= region_brief.MAX_EDITORIAL_INPUT_BYTES
    out_html = tmp_path / "上海市集成电路产业发展监测报告.html"
    res = render_region.render_html(work, {"ch1_park_lead": "张江科学城集聚度居全市首位。"}, out_html)
    assert res["status"] == "ready", res["violations"]
    assert "present_files" in res.get("next_action", "")
    assert res["figure_count"] >= 10
    html_text = out_html.read_text("utf-8")
    assert "张江科学城" in html_text
    assert "新华社中国经济信息社" in html_text
    # Mod 23: 5-chapter order & NO appendix
    assert html_text.index("一、区域产业概况") < html_text.index("二、产业政策") < html_text.index("三、产业活跃度监测") < html_text.index("四、区域对标分析") < html_text.index("五、重点企业动向")
    assert 'id="sa"' not in html_text
    assert "缺失模块说明" not in html_text
    # Mod 3: 3 KPI cards only (no 产业链一级分段 card)
    assert html_text.count('<div class="kpi">') == 3
    # Mod 7 & 2: 产业链一级结构 & 行业洞察新华产业链
    assert "产业链一级结构" in html_text
    assert "行业洞察新华产业链" in html_text
    # Mod 8: 占比 instead of 产业密度
    assert "产业密度" not in html_text
    # Mod 11: find_companies sorted by industry relevance (INDUSTRY_RELEVANCE_1 / DESC)
    comp_calls = [args for alias, args in disp.calls if alias == "find_companies"]
    assert comp_calls and comp_calls[0]["sort_by"] == "INDUSTRY_RELEVANCE_1"
    assert comp_calls[0]["sort_order"] == "DESC"
    # Mod 16: get_industry_investors uses Tool 2-12-v2 schema (singular industry_code, national scope)
    inv_calls = [args for alias, args in disp.calls if alias == "get_industry_investors"]
    assert inv_calls and inv_calls[0]["industry_code"] == "XHICC005006"
    assert "region_code" not in inv_calls[0]
    assert inv_calls[0]["sort_by"] == "投资事件数"
    # Mod 12: 口径说明 callout with national investor scope
    assert '<div class="callout-hd">口径说明</div>' in html_text
    assert "2026 年累计投资全国企业次数" in html_text
    # Mod 13: 5-year VC dual-axis trend
    assert "近 5 年创投融资趋势" in html_text
    # Mod 15: 7-column financing events table
    assert "融资事件明细（近 10 条）" in html_text
    assert "<th>融资企业</th>" in html_text and "投资持股比例" in html_text
    assert "机构甲、机构乙等 3 家" in html_text
    assert "21.77%" in html_text
    assert "未披露" in html_text
    # Mod 16: 5-column active investors table
    assert "活跃投资机构（2026 年累计投资全国企业次数）" in html_text
    assert "<th>投资机构</th>" in html_text and "59 次" in html_text
    # Mod 17 & 18: 10 full-name cols & deleted old 分维度对标 section
    assert "产业评分及分维度对标分析" in html_text
    assert "分维度对标</h3>" not in html_text
    # Mod 19: no 口径 col in key metrics table
    assert "<th>指标</th><th>口径</th>" not in html_text
    # Mod 21 & 22: 发布日期 / 发布机构 columns
    assert '<th class="nw">发布日期</th><th>发布机构</th>' in html_text
    assert '<th class="nw">发布日期</th><th>动态标题</th>' in html_text

    # G2: Forbidden negative/meta words trigger violations with exact field location
    bad_res = render_region.render_html(work, {"ch1_lead": "上游偏弱且存在明显短板。"}, tmp_path / "bad.html")
    assert bad_res["status"] == "violations"
    assert any(v["code"] == "forbidden_word" and "偏弱" in v["detail"] and "ch1_lead" in v["detail"] for v in bad_res["violations"])
    assert any(v["code"] == "forbidden_word" and "短板" in v["detail"] for v in bad_res["violations"])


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


def test_v8_helpers_g3_g5_mod11_mod21_mod22():
    # G3: 3-level region full names without 市辖区
    assert report_data.format_region_fullname("浦东新区", "上海市/上海市/浦东新区") == "上海市浦东新区"
    assert report_data.format_region_fullname("上海市", "上海市市辖区") == "上海市"
    assert report_data.format_region_fullname("谯城区", "安徽省亳州市谯城区") == "安徽省亳州市谯城区"

    # G5 (upstream/midstream priority, ignoring weight): excludes downstream, merges rowspan, handles degeneracy
    tree_root = {
        "产业编码": "XHICC005006",
        "节点名称": "集成电路",
        "下级节点": [
            {
                "产业编码": "l1_down",
                "节点名称": "应用层",
                "链段序号": "下游",
                "下级节点": [{"产业编码": "l2_app", "节点名称": "消费电子", "企业数量": 9999, "下级节点": []}],
            },
            {
                "产业编码": "l1_up",
                "节点名称": "支撑层",
                "链段序号": "上游",
                "下级节点": [
                    {
                        "产业编码": "l2_eda",
                        "节点名称": "EDA工具与IP核",
                        "企业数量": 56,
                        "下级节点": [
                            {"产业编码": "l3_ip", "节点名称": "IP核", "企业数量": 20},
                            {"产业编码": "l3_eda", "节点名称": "EDA软件", "企业数量": 36},
                        ],
                    }
                ],
            },
            {
                "产业编码": "l1_mid",
                "节点名称": "核心层",
                "链段序号": "中游",
                "下级节点": [
                    {"产业编码": "l2_fab", "节点名称": "晶圆制造", "企业数量": 18, "下级节点": []}
                ],
            },
        ],
    }
    rows = report_data.select_core_segment_rows(tree_root, max_rows=20)
    assert len(rows) == 3
    assert all(r["core_name"] != "消费电子" for r in rows)
    # Upstream before midstream; within EDA group sorted by local_count desc
    assert rows[0]["core_name"] == "EDA工具与IP核" and rows[0]["sub_name"] == "EDA软件" and rows[0]["rowspan"] == 2
    assert rows[1]["core_name"] == "EDA工具与IP核" and rows[1]["sub_name"] == "IP核" and rows[1]["rowspan"] == 0
    # Degenerate core segment with no L3 children -> sub_name == "—"
    assert rows[2]["core_name"] == "晶圆制造" and rows[2]["sub_name"] == "—" and rows[2]["rowspan"] == 1

    # Mod 11: tag truncation > 3
    assert render_region._fmt_tags(["A股上市", "专精特新小巨人", "高新技术企业"]) == "A股上市、专精特新小巨人、高新技术企业"
    assert render_region._fmt_tags(["A股上市", "专精特新小巨人", "高新技术企业", "企业技术中心"]) == "A股上市、专精特新小巨人、高新技术企业等"

    # Mod 21: policy issuer & date normalization
    assert report_data.clean_policy_issuer("国家药监局等三部门（来源：药监局网站）") == "国家药监局"
    assert report_data.format_policy_date("2026年11月") == ("2026-11", True)
    assert report_data.format_policy_date("2026-11-02") == ("2026-11-02", False)

    # Mod 22: positive operating opinions only; exclude stock/e-互动/buyback/litigation
    ops = report_data.extract_opinions(
        {
            "舆情列表": [
                {"标题": "公司新产线正式投产", "摘要": "产能大幅提升", "发布时间": "2026-10-01", "事件类型": "公司经营", "情感倾向": "正面"},
                {"标题": "股票交易异常波动公告", "摘要": "股价连续三日异动", "发布时间": "2026-10-02", "事件类型": "公司经营", "情感倾向": "正面"},
                {"标题": "投资者在上证e互动质询", "摘要": "回应投资者提问", "发布时间": "2026-10-03", "事件类型": "公司经营", "情感倾向": "中性"},
                {"标题": "收到监管问询函", "摘要": "监管部门问询", "发布时间": "2026-10-04", "事件类型": "违法违规", "情感倾向": "负面"},
            ]
        },
        company_name="测试科技",
    )
    assert len(ops) == 1
    assert ops[0]["title"] == "公司新产线正式投产"
    assert ops[0]["date"] == "2026-10-01"
