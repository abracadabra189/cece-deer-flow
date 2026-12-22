import json
from pathlib import Path
import sys

import pytest

SCRIPTS_DIR = (
    Path(__file__).resolve().parents[2]
    / "skills/public/cecemate-industry-research-report/scripts"
)
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import region_brief  # noqa: E402
import region_checks  # noqa: E402
import region_collection  # noqa: E402
import render_region  # noqa: E402
import report_data  # noqa: E402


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
    assert "数据截至 2026 年 12 月 7 日" in html_text
    assert "新华社中国经济信息社" not in html_text
    # v9.0 graceful fallback (no search_pro): 5-chapter order & NO appendix
    assert (
        html_text.index("一、产业政策指引")
        < html_text.index("二、区域产业概况")
        < html_text.index("三、区域产业活跃度监测")
        < html_text.index("四、区域产业对标分析")
        < html_text.index("五、重点企业动向")
    )
    assert 'id="sa"' not in html_text
    assert "缺失模块说明" not in html_text
    # 1209(1)+(2): 3 KPI cards with 产业评分与等级 & 城市级对标 (municipality contrast_type="城市级")
    assert html_text.count('<div class="kpi">') == 3
    assert "产业评分与等级" in html_text
    assert "城市级对标" in html_text
    assert "全国同层级（城市级）集成电路产业评分及分维度对标" in html_text
    # v9.0: L1 card removed from Ch3(1), replaced by hierarchy tree + summary line
    assert "产业链一级结构" not in html_text
    assert "一级环节分布概览" in html_text
    # Mod 8: 占比 instead of 产业密度
    assert "产业密度" not in html_text
    # 1209(4): 所在地区 & 成立日期 (YYYY-MM-DD)
    assert "<th>所在地区</th>" in html_text
    assert '<th class="n nw">成立日期</th>' in html_text
    assert "2000-12-21" in html_text
    # 1209(5): single unit 亿元 (never 亿元/万元)
    assert "亿元/万元" not in html_text
    # 1209(6): 9-item benchmark order & NO 国家级专利（累计）
    assert "国家级专利（累计）" not in html_text
    bench_sec = html_text[html_text.index("重点指标对标") :]
    assert (
        bench_sec.index("<td>产业企业数</td>")
        < bench_sec.index("<td>私募创投企业</td>")
        < bench_sec.index("<td>高新技术企业</td>")
        < bench_sec.index("<td>科技型中小企业</td>")
        < bench_sec.index("<td>专精特新中小企业</td>")
        < bench_sec.index("<td>专精特新小巨人企业</td>")
        < bench_sec.index("<td>A股上市企业</td>")
        < bench_sec.index("<td>企业技术中心</td>")
        < bench_sec.index("<td>标准制定企业</td>")
    )
    # 1209(8): deleted grade definition table, kept single-line note
    assert "产业链综合评价等级说明" not in html_text
    assert 'class="grade-note"' in html_text
    # 1209(9): unified internal source line
    assert "资料来源：中经社行业洞察系统" not in html_text
    assert "资料来源：中经社行业洞察</div>" in html_text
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
    # Mod 21 & 22: unified 4-col table headers
    assert '<th class="nw">发布日期</th><th>发布机构</th>' in html_text
    assert '<th>标题</th><th class="nw">发布日期</th><th>核心内容</th>' in html_text

    # G2 + 1209(2) + 1209(7): Forbidden negative words, 综合评分, and rank contradiction trigger violations
    bad_res = render_region.render_html(
        work,
        {
            "ch1_lead": "上游偏弱且存在明显短板，综合评分领先。",
            "ch4_score_lead": "上海市列第 1 位，仅次于江苏省（85.00 分）。",
        },
        tmp_path / "bad.html",
    )
    assert bad_res["status"] == "violations"
    assert any(v["code"] == "forbidden_word" and "偏弱" in v["detail"] and "ch1_lead" in v["detail"] for v in bad_res["violations"])
    assert any(v["code"] == "forbidden_word" and "短板" in v["detail"] for v in bad_res["violations"])
    assert any(v["code"] == "score_term_unify" and "综合评分" in v["detail"] for v in bad_res["violations"])
    assert any(v["code"] == "rank_contradiction" for v in bad_res["violations"])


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


def test_v9_1209_modifications_district_city_dist_and_9_metrics(tmp_path):
    """Verify 1209(1)-(9): district city-wide 3-col table (no 占比), company tags/district enrichment, 9-item benchmark, rank_facts."""
    portrait_dist = {
        "状态码": "查询成功",
        "数据": {
            "产业编码": "XHICC002001",
            "产业名称": "生物医药",
            "产业体系": "SELECTED",
            "行政区划代码": "310115",
            "区域名称": "浦东新区",
            "企业总数": 1800,
            "优质主体分布": [
                {"名称": "高新技术企业", "数量": 620},
                {"名称": "私募创投企业", "数量": 210},
                {"名称": "科技型中小企业", "数量": 450},
                {"名称": "专精特新中小企业", "数量": 180},
                {"名称": "专精特新小巨人企业", "数量": 45},
                {"名称": "A股上市", "数量": 32},
                {"名称": "企业技术中心", "数量": 28},
                {"名称": "标准制定企业", "数量": 19},
            ],
            "注册资本分布": [{"名称": "1000万以上", "数量": 900}],
            "经营年限分布": [{"名称": "5-10年", "数量": 700}],
            "企业区域分布": [],
            "园区分布": [],
        },
    }
    portrait_city = {
        "状态码": "查询成功",
        "数据": {
            "行政区划代码": "310000",
            "区域名称": "上海市",
            "企业总数": 5200,
            "企业区域分布": [
                {"区域代码": "310115", "区域名称": "浦东新区", "企业数量": 1800, "综合评分": 91.2, "等级": "A"},
                {"区域代码": "310112", "区域名称": "闵行区", "企业数量": 950, "综合评分": 82.4, "等级": "B"},
                {"区域代码": "310104", "区域名称": "徐汇区", "企业数量": 780, "综合评分": 80.1, "等级": "B"},
            ],
            "优质主体分布": [{"名称": "高新技术企业", "数量": 1500}],
        },
    }
    portrait_peer = {
        "状态码": "查询成功",
        "数据": {
            "企业总数": 1400,
            "优质主体分布": [
                {"名称": "私募创投企业", "数量": 160},
                {"名称": "高新技术企业", "数量": 510},
                {"名称": "科技型中小企业", "数量": 390},
                {"名称": "专精特新中小企业", "数量": 140},
                {"名称": "专精特新小巨人企业", "数量": 30},
                {"名称": "A股上市", "数量": 20},
                {"名称": "企业技术中心", "数量": 18},
                {"名称": "标准制定企业", "数量": 12},
            ],
        },
    }
    portrait_cn = {
        "状态码": "查询成功",
        "数据": {"企业总数": 100000, "优质主体分布": [{"名称": "高新技术企业", "数量": 20000}]},
    }
    tree_resp = {
        "状态码": "查询成功",
        "数据": {
            "产业树": {
                "产业编码": "XHICC002001",
                "节点名称": "生物医药",
                "企业数量": 1800,
                "下级节点": [
                    {
                        "产业编码": "xh_002001001",
                        "节点名称": "上游研发",
                        "链段序号": "上游",
                        "企业数量": 900,
                        "下级节点": [
                            {"产业编码": "xh_002001001001", "节点名称": "CRO服务", "企业数量": 400, "下级节点": []}
                        ],
                    }
                ],
            }
        },
    }

    def _portrait_dispatch(args):
        rc = args.get("region_code")
        if rc == "310115":
            return _wrap(portrait_dist)
        if rc == "310000":
            return _wrap(portrait_city)
        if rc == "320505":
            return _wrap(portrait_peer)
        return _wrap(portrait_cn)

    disp = _FakeDispatcher(
        {
            "search_region_by_name": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "树": [
                            {
                                "名称": "上海市",
                                "代码": "310000",
                                "等级": "市级",
                                "下级": [{"名称": "浦东新区", "代码": "310115", "等级": "区县级"}],
                            }
                        ]
                    },
                }
            ),
            "get_industry_detail": _wrap({"状态码": "查询成功", "数据": {"产业编码": "XHICC002001", "产业名称": "生物医药", "产业简介": "生物医药产业覆盖创新药研发与生产。"}}),
            "get_industry_company_portrait": _portrait_dispatch,
            "get_industry_chain_tree": _wrap(tree_resp),
            "get_industry_evaluation": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "评价年份": "2025",
                        "评分维度明细": [
                            {"维度": "综合", "评分": 91.2, "等级": "A", "全国排名": 1, "全国同业数": 2800},
                            {"维度": "产业规模", "评分": 92.0, "等级": "A", "全国排名": 1},
                        ],
                    },
                }
            ),
            "get_industry_score_region_contrast": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "对比层级": "区县",
                        "对比范围": "全国",
                        "匹配总数": 2800,
                        "对比结果": [
                            {"全国排名": 1, "区域代码": "310115", "区域名称": "浦东新区", "地区全称": "上海市/上海市/浦东新区", "产业综合得分": 91.2, "产业等级": "A", "产业规模得分": 92.0},
                            {"全国排名": 2, "区域代码": "320505", "区域名称": "苏州工业园区", "地区全称": "江苏省/苏州市/苏州工业园区", "产业综合得分": 88.7, "产业等级": "A", "产业规模得分": 89.0},
                        ],
                    },
                }
            ),
            "get_industry_innovation": _wrap({"状态码": "查询成功", "数据": {"年份": 2026, "专利总量": 5000, "软件著作权总量": 300, "商标总量": 400}}),
            "get_industry_financial_analysis": _wrap({"状态码": "查询成功", "数据": {"上市企业财务趋势": []}}),
            "get_industry_financing_overview": _wrap({"状态码": "查询成功", "数据": {"事件数": 0}}),
            "get_industry_financing_trend": _wrap({"状态码": "查询成功", "数据": {"历年趋势": []}}),
            "get_industry_financing_events": _wrap({"状态码": "查询成功", "数据": {"融资事件列表": []}}),
            "get_industry_investors": _wrap({"状态码": "查询成功", "数据": {"投资机构列表": []}}),
            "get_industry_policy_list": _wrap({"状态码": "查询成功", "数据": {"政策列表": []}}),
            "find_companies": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "总数": 1,
                        "列表": [
                            {
                                "企业名称": "上海张江生物科技有限公司",
                                "统一社会信用代码": "91310115MA1K3XYZ01",
                                "工商信息": {"注册资本": "50000万元", "成立日期": "2018-06-15", "区县": ""},
                                "标签信息": {},
                            }
                        ],
                    },
                }
            ),
            "get_enterprise_tags": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "科技标签": [
                            "国家级专精特新小巨人",
                            "国家级高新技术企业",
                            "省级企业技术中心",
                            "市级科技小巨人",
                        ],
                    },
                }
            ),
            "get_enterprise_basic": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {"注册地址": "中国（上海）自由贸易试验区张江高科技园区上海市浦东新区蔡伦路100号"},
                }
            ),
            "search_opinion_events": _wrap({"状态码": "查询成功", "舆情列表": []}),
        }
    )

    work = tmp_path / "work_dist"
    region_collection.run_collection(
        work,
        {
            "region": "浦东新区",
            "region_code": "310115",
            "industry": "生物医药",
            "industry_code": "XHICC002001",
            "industry_type": "SELECTED",
            "as_of": "2026-12-09",
            "mode": "full",
        },
        lambda: None,
        dispatcher=disp,
    )
    ch01 = report_data.read_json(work / "分章材料" / "ch01.json")
    ch03 = report_data.read_json(work / "分章材料" / "ch03.json")
    ch04 = report_data.read_json(work / "分章材料" / "ch04.json")

    assert ch01["is_district_report"] is True
    assert ch01["city_name"] == "上海市"
    assert any(r.get("is_local") and r.get("short_name") == "浦东新区" for r in ch01["region_distribution"])
    # 1209(4): enriched exact-prefix tags & address-parsed district
    comp0 = ch03["companies"][0]
    assert comp0["established_date"] == "2018-06-15"
    assert "国家级专精特新小巨人" in comp0["qualifications"]
    assert "省级企业技术中心" in comp0["qualifications"]
    assert "浦东新区" in comp0["district"]
    # 1209(7): pre-computed rank_facts
    assert "高 2.50 分" in ch04["rank_facts"]["reference_sentence"]
    assert "第 1 位" in ch04["rank_facts"]["reference_sentence"]

    out_html = tmp_path / "浦东新区生物医药产业发展监测报告.html"
    res = render_region.render_html(work, {}, out_html)
    assert res["status"] == "ready", res["violations"]
    html_text = out_html.read_text("utf-8")
    # 1209(1): district level label
    assert "区县级对标" in html_text
    assert "全国同层级（区县级）生物医药产业评分及分维度对标" in html_text
    # 1209(3): city-wide table title without district name, 3 cols (no 占比), local row highlighted
    assert "上海市生物医药区域产业分布" in html_text
    assert "浦东新区生物医药区域产业分布" not in html_text
    assert '<th>区域</th><th class="n">企业数</th><th class="n">产业评分(评级)</th>' in html_text
    assert '<tr class="hl"><td>上海市浦东新区</td>' in html_text
    # 1209(4): exact-prefix tags rendered with >3 truncation
    assert "国家级专精特新小巨人、国家级高新技术企业、省级企业技术中心等" in html_text
    # 1209(6): peer benchmark values populated for 9 items
    assert "<td>私募创投企业</td>" in html_text and "160" in html_text


def test_v9_six_chapter_architecture_with_search_pro(tmp_path):
    """Verify full 6-chapter v9.0 rendering with search_pro external evidence E1..En, Ch1 SVGs, and Ch6(1)(2)(3)."""
    def _search_pro_dispatch(args):
        q = str(args.get("query") or "")
        if "发展历程" in q or "定义" in q:
            return _wrap(
                {
                    "pages": [
                        {
                            "title": "工信部解读人工智能产业发展历程",
                            "url": "https://www.miit.gov.cn/ai-history-2026.html",
                            "hostname": "www.miit.gov.cn",
                            "snippet": "人工智能历经萌芽期、深度学习突破期与大模型爆发期，全球市场规模持续扩大。",
                        }
                    ]
                }
            )
        if "市场规模" in q:
            return _wrap(
                {
                    "pages": [
                        {
                            "title": "信通院发布2026全球与中国人工智能市场规模报告",
                            "url": "https://www.caict.ac.cn/ai-scale-2026.html",
                            "hostname": "www.caict.ac.cn",
                            "snippet": "2025年全球人工智能市场规模达3200亿美元，中国核心产业规模超6000亿元。",
                        }
                    ]
                }
            )
        if "热点" in q or "动态" in q or "趋势" in q or "大事件" in q:
            return _wrap(
                {
                    "pages": [
                        {
                            "title": "2026世界人工智能大会发布多项行业标准",
                            "url": "https://www.xinhuanet.com/tech/2026-07-05/waic.htm",
                            "hostname": "www.xinhuanet.com",
                            "snippet": "大会聚焦多模态大模型与具身智能生态，推动算力基础设施协同。",
                        }
                    ]
                }
            )
        return _wrap(
            {
                "pages": [
                    {
                        "title": "北京市发布人工智能算力补贴专项行动方案",
                        "url": "https://www.beijing.gov.cn/ai-action-2026.html",
                        "hostname": "www.beijing.gov.cn",
                        "snippet": "北京市经信局宣布设立百亿级人工智能算力券与创新基金。",
                    }
                ]
            }
        )

    disp = _FakeDispatcher(
        {
            "search_region_by_name": _wrap({"状态码": "查询成功", "数据": {"树": [{"名称": "北京市", "代码": "110000", "等级": "市级"}]}}),
            "get_industry_detail": _wrap({"状态码": "查询成功", "数据": {"产业编码": "XHICC005001", "产业名称": "人工智能", "产业简介": "人工智能产业覆盖算力、算法与应用。"}}),
            "get_industry_company_portrait": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "企业总数": 12000,
                        "优质主体分布": [{"名称": "高新技术企业", "数量": 3200}],
                        "注册资本分布": [{"名称": "1000万以上", "数量": 4000}],
                        "经营年限分布": [{"名称": "5-10年", "数量": 3500}],
                        "企业区域分布": [{"区域名称": "海淀区", "企业数量": 6000, "企业数量比例": "50.0%"}],
                        "园区分布": [],
                    },
                }
            ),
            "get_industry_chain_tree": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "产业树": {
                            "产业编码": "XHICC005001",
                            "节点名称": "人工智能",
                            "企业数量": 12000,
                            "下级节点": [
                                {
                                    "产业编码": "xh_005001001",
                                    "节点名称": "基础层",
                                    "链段序号": "上游",
                                    "企业数量": 5000,
                                    "下级节点": [{"产业编码": "xh_005001001001", "节点名称": "AI芯片", "企业数量": 800, "下级节点": []}],
                                }
                            ],
                        }
                    },
                }
            ),
            "get_industry_evaluation": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "评价年份": "2025",
                        "评分维度明细": [{"维度": "综合", "评分": 94.0, "等级": "A", "全国排名": 1, "全国同业数": 31}],
                    },
                }
            ),
            "get_industry_score_region_contrast": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "对比层级": "省级",
                        "对比范围": "全国",
                        "匹配总数": 31,
                        "对比结果": [
                            {"全国排名": 1, "区域代码": "110000", "区域名称": "北京市", "地区全称": "北京市", "产业综合得分": 94.0, "产业等级": "A"},
                            {"全国排名": 2, "区域代码": "310000", "区域名称": "上海市", "地区全称": "上海市", "产业综合得分": 91.5, "产业等级": "A"},
                        ],
                    },
                }
            ),
            "get_industry_innovation": _wrap({"状态码": "查询成功", "数据": {"年份": 2026, "专利总量": 30000}}),
            "get_industry_financial_analysis": _wrap({"状态码": "查询成功", "数据": {"上市企业财务趋势": []}}),
            "get_industry_financing_overview": _wrap({"状态码": "查询成功", "数据": {"事件数": 0}}),
            "get_industry_financing_trend": _wrap({"状态码": "查询成功", "数据": {"历年趋势": []}}),
            "get_industry_financing_events": _wrap({"状态码": "查询成功", "数据": {"融资事件列表": []}}),
            "get_industry_investors": _wrap({"状态码": "查询成功", "数据": {"投资机构列表": []}}),
            "get_industry_policy_list": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "政策列表": [
                            {"政策编号": 1, "政策标题": "关于加快人工智能高质量发展的指导意见", "发布时间": "2026-05-01", "发布机构": "工业和信息化部", "政策类型": "政策文件"}
                        ]
                    },
                }
            ),
            "find_companies": _wrap(
                {
                    "状态码": "查询成功",
                    "数据": {
                        "总数": 1,
                        "列表": [
                            {"企业名称": "北京智谱华章科技有限公司", "统一社会信用代码": "91110108MA01K9XYZ2", "工商信息": {"注册资本": "5000万元", "成立日期": "2019-06-11", "区县": "海淀区"}}
                        ],
                    },
                }
            ),
            "search_opinion_events": _wrap(
                {
                    "状态码": "查询成功",
                    "舆情列表": [
                        {"标题": "智谱发布新一代多模态基座模型", "摘要": "推理效率大幅提升", "发布时间": "2026-10-15", "事件类型": "公司经营", "情感倾向": "正面", "来源": "新华社"}
                    ],
                }
            ),
            "search_pro": _search_pro_dispatch,
        }
    )

    work = tmp_path / "work_v9"
    region_collection.run_collection(
        work,
        {
            "region": "北京市",
            "region_code": "110000",
            "industry": "人工智能",
            "industry_code": "XHICC005001",
            "industry_type": "SELECTED",
            "as_of": "2026-12-09",
            "mode": "full",
        },
        lambda: None,
        dispatcher=disp,
    )
    ext_doc = report_data.read_json(work / "分章材料" / "external_evidence.json")
    assert ext_doc["enabled"] is True
    assert len(ext_doc["items"]) >= 3
    first_id = ext_doc["items"][0]["id"]
    ind_ev = next(x for x in ext_doc["items"] if x["bucket"] == "ch6_ind")
    reg_ev = next(x for x in ext_doc["items"] if x["bucket"] == "ch6_reg")

    editorial = {
        "ch1_intro_quote": "人工智能（Artificial Intelligence，AI）是以算法模型、算力芯片与高质量数据为核心的战略性新兴产业，赋能制造、医疗与科研等多场景。",
        "ch1_intro_paragraphs": [
            "据中国信通院 2026 年测算，我国人工智能核心产业规模已突破 6000 亿元，大模型进入产业化落地阶段。",
            "产业正从通用模型竞赛阶段迈向垂直行业深度融合阶段。",
        ],
        "ch1_history_global": "全球人工智能历经符号主义萌芽期、深度学习提速期与生成式大模型爆发期三个阶段。",
        "ch1_history_china": "我国人工智能依托政策引导与场景优势，在大模型与多模态应用领域位居全球第一梯队。",
        "ch1_stage_nodes": [
            {"period": "2012-2017", "stage": "深度学习期", "event": "视觉与语音识别突破", "evidence_id": first_id},
            {"period": "2018-2022", "stage": "预训练提速期", "event": "Transformer架构普及", "evidence_id": first_id},
            {"period": "2023-2026", "stage": "大模型爆发期", "event": "多模态与智能体商用", "evidence_id": first_id},
        ],
        "ch1_scale_global_cards": [{"value": "3200亿美元", "label": "全球市场规模", "note": "2025年·中国信通院", "evidence_id": first_id}],
        "ch1_scale_china_cards": [{"value": "6000亿元", "label": "中国核心规模", "note": "2025年·中国信通院", "evidence_id": first_id}],
        "ch1_scale_trend": {
            "title": "中国人工智能核心产业规模走势与预测",
            "unit": "亿元",
            "source_label": "中国信通院",
            "evidence_id": first_id,
            "points": [
                {"year": "2024", "value": 5200, "is_forecast": False},
                {"year": "2025", "value": 6000, "is_forecast": False},
                {"year": "2026E", "value": 7100, "is_forecast": True},
            ],
        },
        "ch1_global_share": {
            "title": "全球人工智能区域市场份额",
            "source_label": "中国信通院",
            "evidence_id": first_id,
            "segments": [{"name": "北美", "pct": 42.0}, {"name": "亚太", "pct": 33.0}, {"name": "欧洲", "pct": 25.0}],
        },
        "ch1_china_pattern": {
            "title": "中国人工智能细分环节结构",
            "unit": "%",
            "source_label": "中国信通院",
            "evidence_id": first_id,
            "items": [{"name": "算力硬件", "value": 45.0}, {"name": "大模型与平台", "value": 35.0}, {"name": "行业应用", "value": 20.0}],
        },
        "ch6_industry_news_narrative": "2026年行业聚焦多模态标准体系与算力协同，推动技术向实体经济深度渗透。",
        "ch6_industry_news": [
            {
                "title": "2026世界人工智能大会发布多项行业标准",
                "date": "2026-07-05",
                "core_summary": "大会发布多模态评测与算力互联标准，明确跨平台协同路线。",
                "source": "新华网",
                "evidence_id": ind_ev["id"],
            }
        ],
        "ch6_region_news_narrative": "北京市持续加码算力券与创新基金布局，强化大模型生态先发优势。",
        "ch6_region_news": [
            {
                "title": "北京市发布人工智能算力补贴专项行动方案",
                "date": "2026-08-12",
                "tier": "local",
                "core_summary": "北京市于2026年8月推出百亿级算力券与专项创新基金，支持大模型研发。",
                "source": "北京市人民政府网",
                "evidence_id": reg_ev["id"],
            }
        ],
    }

    out_html = tmp_path / "北京市人工智能产业发展监测报告.html"
    res = render_region.render_html(work, editorial, out_html)
    assert res["status"] == "ready", res["violations"]
    html_text = out_html.read_text("utf-8")
    # Verify exact 6-chapter order
    assert (
        html_text.index("一、产业总览")
        < html_text.index("二、产业政策指引")
        < html_text.index("三、区域产业概况")
        < html_text.index("四、区域产业活跃度监测")
        < html_text.index("五、区域产业对标分析")
        < html_text.index("六、产业热点资讯及重点企业动向")
    )
    # Verify Ch1 visuals rendered (quote, dual cards, timeline, forecast dashed, donut, hbar)
    assert 'class="intro-quote"' in html_text
    assert 'class="scale-dual"' in html_text
    assert "产业发展阶段演进示意图" in html_text
    assert "中国人工智能核心产业规模走势与预测" in html_text
    assert "全球人工智能区域市场份额" in html_text
    assert "中国人工智能细分环节结构" in html_text
    # Verify Ch6 3 sub-sections & clickable external links
    assert "（一）产业资讯热点</h3>" in html_text
    assert "（二）重点区域动向</h3>" in html_text
    assert "（三）重点企业动向</h3>" in html_text
    assert 'class="ext-link"' in html_text
    assert "https://www.xinhuanet.com/tech/2026-07-05/waic.htm" in html_text
    assert "https://www.beijing.gov.cn/ai-action-2026.html" in html_text


def test_v9_p0_p1_chart_data_quota_and_dedup_fixes():
    """Regression suite for P0/P1 visual, data, quota, and compliance fixes."""
    # 1. Stage timeline wraps long text into <tspan> with safe horizontal margins
    tl_svg = render_region._svg_stage_timeline(
        [
            {"period": "1947-1958", "stage": "萌芽期", "event": "晶体管问世，基尔比与诺伊斯相继发明集成电路"},
            {"period": "2000s至今", "stage": "爆发期", "event": "产能与需求重心向亚太转移，占全球约54%"},
        ]
    )
    assert "<tspan " in tl_svg
    assert 'x="56.0"' not in tl_svg  # pad_x widened >= 92

    # 2. Bar chart top label sits strictly above tallest bar (never inside bar)
    bar_svg = render_region._svg_bar_chart([("2025Q4", 3801.0), ("2026Q3", 3902.5)], unit="亿元")
    assert "3,902.5" in bar_svg
    import re as _re
    rect_ys = [float(m) for m in _re.findall(r'<rect [^>]*y="([\d.]+)"', bar_svg)]
    label_ys = [float(m) for m in _re.findall(r'<text [^>]*y="([\d.]+)"[^>]*>3,902\.5</text>', bar_svg)]
    assert rect_ys and label_ys and label_ys[-1] < min(rect_ys)

    # 3. Line chart auto dual Y-axis when 2 series diverge >10x (e.g. bio-pharma -26176.6% net margin)
    line_svg = render_region._svg_line_chart(
        ["2025Q4", "2026Q1", "2026Q2", "2026Q3"],
        [("毛利率", [67.0, 67.5, 67.15, 68.1], "#1f3a5f"), ("净利率", [-500.0, -26176.6, -1200.0, -2893.9], "#2e7d6b")],
        unit="%",
    )
    assert "毛利率（左轴）" in line_svg and "净利率（右轴）" in line_svg

    # 4. _select_benchmark_peers tops up to 4 when requested_names only partially matches
    ranking = [
        {"区域代码": "440000", "区域名称": "广东省", "产业综合得分": 91.33},
        {"区域代码": "320000", "区域名称": "江苏省", "产业综合得分": 87.15},
        {"区域代码": "330000", "区域名称": "浙江省", "产业综合得分": 85.41},
        {"区域代码": "340000", "区域名称": "安徽省", "产业综合得分": 84.44},
        {"区域代码": "370000", "区域名称": "山东省", "产业综合得分": 82.73},
    ]
    peers = region_collection._select_benchmark_peers(ranking, "440000", 91.33, ["江苏省", "上海市"], max_peers=4)
    assert len(peers) == 4
    assert peers[0]["区域名称"] == "江苏省"
    assert {p["区域名称"] for p in peers} == {"江苏省", "浙江省", "安徽省", "山东省"}

    # 5. Policy dedup strips trailing doc-number parens
    pols = report_data.extract_policies(
        {
            "政策列表": [
                {"政策编号": 1, "政策标题": "关于推进中药注射剂上市后研究和评价工作的公告（2026年第112号）", "发布时间": "2026-11-30", "发布机构": "国家药监局"},
                {"政策编号": 2, "政策标题": "关于推进中药注射剂上市后研究和评价工作的公告", "发布时间": "2026-11-20", "发布机构": "国家药监局"},
            ]
        },
        filter_notices=True,
    )["policies"]
    assert len(pols) == 1

    # 6. Park dedup keeps higher count entry
    parks, _ = region_brief._build_park_rows(
        [
            {"园区名称": "中关村科技园区亦庄园", "园区级别": "省级", "本产业企业数": 1818, "园区企业总数": 95572},
            {"园区名称": "中关村科技园区亦庄园", "园区级别": "其他", "本产业企业数": 102, "园区企业总数": 7072},
        ]
    )
    assert len(parks) == 1 and parks[0]["count"] == 1818

    # 7. Municipality contrast_type="城市级" overrides region_level="直辖市"
    assert render_region._region_level_labels("直辖市", "城市级") == ("城市级对标", "城市级")

    # 8. Compliance allows 相应加快 while still flagging 应加快
    ok_v = render_region._check_compliance("<body><p>产业链上下游协同节奏相应加快。</p></body>", "", 0)
    assert not any(v["code"] == "forbidden_word" for v in ok_v)
    bad_v = render_region._check_compliance("<body><p>本地应加快推进产业升级。</p></body>", "", 0)
    assert any(v["code"] == "forbidden_word" and "应加快" in v["detail"] for v in bad_v)


