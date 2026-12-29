"""Offline tests for cecemate-enterprise-profile collector, brief builder, checks, and renderer."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills" / "public" / "cecemate-enterprise-profile"
SCRIPTS_DIR = SKILL_DIR / "scripts"
FORMAT_RENDERER = (
    ROOT / "skills" / "public" / "cecemate-format" / "scripts" / "render.py"
)

sys.path.insert(0, str(SCRIPTS_DIR))

from profile_brief import EDITORIAL_INPUT_MAX_BYTES, format_ratio_pct  # noqa: E402
from profile_checks import validate_editorial  # noqa: E402
from profile_client import ALLOWED  # noqa: E402
from profile_collection import inspect_scope, run_collection  # noqa: E402


class FakeDispatcher:
    """Offline mock dispatcher recording calls and returning deterministic envelopes."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, alias: str, arguments: dict[str, Any], **kwargs: Any) -> Any:
        assert alias in ALLOWED, f"unallowlisted alias called: {alias}"
        self.calls.append((alias, dict(arguments)))
        handler = self.responses.get(alias)
        if callable(handler):
            return handler(arguments)
        return handler if handler is not None else {"状态码": "查询无数据", "数据": {}}


def _sample_responses(
    *, shareholders_broken: bool = True, heavy_risk: bool = False
) -> dict[str, Any]:
    def _risk_handler(args: dict[str, Any]) -> dict[str, Any]:
        rtypes = args.get("risk_types")
        if rtypes == ["失信被执行人"]:
            return {
                "状态码": "查询成功",
                "数据": {
                    "分类计数": {"司法风险": 28, "经营风险": 0},
                    "风险总数": 28,
                    "明细": {
                        "失信被执行人": [
                            {
                                "日期": "2026-08-04",
                                "案号": "（2025）浙0108执5592号",
                                "执行法院": "杭州市滨江区人民法院",
                                "被执行人行为具体情形": "违反财产报告制度",
                            }
                        ]
                    },
                    "风险等级": "高",
                },
            }
        if heavy_risk:
            # 10 items hits truncation cap -> triggers selective drill-down!
            return {
                "状态码": "查询成功",
                "数据": {
                    "分类计数": {"司法风险": 169, "经营风险": 19},
                    "风险总数": 188,
                    "明细": {
                        "失信被执行人": [
                            {"日期": f"2026-01-{i + 1:02d}", "案号": f"案{i}"}
                            for i in range(10)
                        ],
                        "限制高消费": [
                            {
                                "日期": "2026-05-01",
                                "限制人员": "王某某",
                                "执行法院": "某法院",
                            }
                        ],
                        "行政处罚": [
                            {
                                "日期": "2025-09-01",
                                "处罚决定机关": "某监管局",
                                "处罚金额（万元）": "50",
                            }
                        ],
                    },
                    "风险等级": "高",
                },
            }
        return {
            "状态码": "查询成功",
            "数据": {
                "分类计数": {"司法风险": 2, "经营风险": 0},
                "风险总数": 2,
                "明细": {
                    "裁判文书": [
                        {
                            "日期": "2025-08-05",
                            "案号": "（2025）浙0108民初1号",
                            "案由": "合同纠纷",
                        }
                    ]
                },
                "风险等级": "低",
            },
        }

    def _hist_handler(args: dict[str, Any]) -> dict[str, Any]:
        if args.get("change_types"):
            return {
                "状态码": "查询成功",
                "数据": {
                    "变更记录": [
                        {
                            "变更日期": "2024-03-01",
                            "变更类型": "法定代表人变更",
                            "变更前": "甲",
                            "变更后": "乙",
                        }
                    ],
                    "统计": {"总条数": 1, "已返回条数": 1},
                },
            }
        return {
            "状态码": "查询成功",
            "数据": {
                "变更记录": [
                    {
                        "变更日期": "2025-02-02",
                        "变更类型": "注册资本变更",
                        "变更前": "100",
                        "变更后": "200",
                    }
                ],
                "统计": {
                    "总条数": 45,
                    "已返回条数": 10,
                    "首次变更日期": "2018-01-01",
                    "最近变更日期": "2025-02-02",
                },
            },
        }

    return {
        "search_enterprise_by_name": {
            "状态码": "查询成功",
            "企业名称": "示例科技有限公司",
            "企业统一社会信用代码": "91330108MA27YJ5H56",
            "其他候选企业列表": [
                {
                    "企业名称": "示例科技(上海)有限公司",
                    "企业统一社会信用代码": "91310115MA1K000001",
                }
            ],
        },
        "get_enterprise_basic": {
            "状态码": "查询成功",
            "数据": {
                "企业名称": "示例科技有限公司",
                "统一社会信用代码": "91330108MA27YJ5H56",
                "法人": "张三",
                "经营状态": "存续(在营、开业、在册)",
                "企业类型": "股份有限公司",
                "企业规模": "中型",
                "成立日期": "2016-08-26",
                "注册资本": "4.04亿元",
                "实缴资本": "3.64亿元",
                "注册地址": "浙江省杭州市滨江区示例路88号",
                "所属省": "浙江省",
                "所属市": "杭州市",
                "所属区县": "滨江区",
                "人员规模": 0,
            },
        },
        "find_companies": {
            "状态码": "查询成功",
            "数据": {
                "列表": [
                    {
                        "企业名称": "示例科技有限公司",
                        "企业性质": "民营企业",
                        "参保人数": 501,
                    }
                ]
            },
        },
        "get_enterprise_tags": {
            "状态码": "查询成功",
            "数据": {
                "资本市场标签": ["示例科技 688888.SH"],
                "科技标签": ["国家级高新技术企业", "国家级专精特新小巨人企业"],
                "所属国标产业": ["应用软件开发"],
                "所属新华产业": ["智能机器人"],
                "所属国战新产业": ["机器人伺服电机"],
            },
        },
        "get_enterprise_score": {
            "状态码": "查询成功",
            "数据": {
                "价值评分": {
                    "总分": 86.85,
                    "等级": "A",
                    "细项": [
                        {"名称": "规模", "得分": 87.56},
                        {"名称": "成长", "得分": 86.67},
                        {"名称": "创新", "得分": 85.97},
                        {"名称": "风险", "得分": 88.49},
                        {"名称": "运营", "得分": 67.57},
                        {"名称": "资质", "得分": 96.32},
                    ],
                },
                "科创评分": {"总分": 83.59, "等级": "A", "细项": []},
                "评分日期": "2026-12-24",
            },
        },
        "get_enterprise_shareholders": "params invalid"
        if shareholders_broken
        else {
            "状态码": "查询成功",
            "数据": {
                "工商登记股东": [
                    {
                        "股东名称": "张三",
                        "持股比例": "0.354938",
                        "持股数量": "35493800",
                        "股东类型": "自然人",
                    }
                ]
            },
        },
        "get_company_graphy": {
            "状态码": "查询成功",
            "数据": {
                "关系列表": [
                    {
                        "关系名称": "股东",
                        "关联数量": 2,
                        "关联对象": [
                            {"名称": "张三"},
                            {"名称": "某某股权投资合伙企业(有限合伙)"},
                        ],
                    }
                ]
            },
        },
        "get_enterprise_controller_beneficial": {
            "状态码": "查询成功",
            "数据": {
                "实际控制人": {
                    "姓名": "张三",
                    "类型": "自然人",
                    "持股比例": 1.0,
                    "穿透路径": [],
                },
                "受益所有人": [
                    {
                        "姓名": "'张三'",
                        "受益类型": "'直接或间接持股'",
                        "受益股份": "0.2697",
                    }
                ],
            },
        },
        "get_enterprise_change_history": _hist_handler,
        "get_enterprise_risk": _risk_handler,
        "get_enterprise_intellectual_property": {
            "状态码": "查询成功",
            "数据": {
                "分类计数": {
                    "专利": 1194,
                    "发明专利": 778,
                    "实用新型": 164,
                    "外观设计": 252,
                    "商标": 858,
                    "软件著作权": 8,
                    "作品著作权": 18,
                    "网站备案": 3,
                },
                "趋势": [
                    {"年份": "'2024'", "存量": "500", "新增": "180"},
                    {"年份": "'2025'", "存量": "820", "新增": "320"},
                    {"年份": "'2026'", "存量": "1194", "新增": "374"},
                ],
            },
        },
        "get_enterprise_opinion": {
            "状态码": "查询成功",
            "数据": {
                "舆情事件": [
                    {
                        "舆情标题": "'示例科技发布新一代产品'",
                        "发布时间": "'2026-12-28 10:00:00'",
                        "来源": "'示例财经'",
                        "事件类型": "'经营业绩'",
                        "情绪类型": "'正面舆情'",
                    }
                ]
            },
        },
        "search_opinion_events": {
            "状态码": "查询成功",
            "舆情列表": [
                {
                    "标题": "示例科技年内营收暴涨333%、订单排到2027年底",
                    "发布时间": "2026-12-26",
                    "事件类型": "财务预警-财务向好",
                    "情感倾向": "负面",
                    "来源": "某自媒体",
                },
                {
                    "标题": "示例科技因专利侵权纠纷被起诉立案",
                    "发布时间": "2026-12-20",
                    "事件类型": "违法违规-诉讼纠纷",
                    "情感倾向": "负面",
                    "来源": "某法制报",
                },
            ],
        },
        "get_enterprise_finance_report": {
            "状态码": "查询成功",
            "摘要": "2025 年报：资产负债率 18.82%；按产品 2 个分部，人形机器人占 51.06%。",
            "数据": {
                "财务指标": [
                    {
                        "指标名称": "资产负债率",
                        "单位": "%",
                        "数据": [{"报告年度": "2025", "值": 18.82}],
                    }
                ],
                "主营构成-当年": {
                    "年份": "2025",
                    "拆分口径": "按产品",
                    "构成": [{"名称": "人形机器人", "占比": 0.5106, "金额": "12.5"}],
                },
            },
        },
        "get_enterprise_supply_chain": {
            "状态码": "查询成功",
            "摘要": "供应商 0 家、客户 150 家。",
            "数据": {
                "供应商": [],
                "客户": [
                    {
                        "名称": "中移(杭州)信息技术有限公司",
                        "金额（万元）": 4534.0,
                        "占比": 0.2896,
                    }
                ],
                "集中度": {"供应商前五大占比": None, "客户前五大占比": 0.5357},
            },
        },
        "get_query_winTenderer_tenderee": {
            "状态码": "查询成功",
            "摘要": "作为招标方 2 条、作为投标方 174 条。",
            "数据": {
                "招标项目": [],
                "投标项目": [],
                "统计": {"作为招标方": 2, "作为投标方": 174},
            },
        },
        "get_enterprise_financing_stats": {
            "状态码": "查询成功",
            "摘要": "累计 94.24 亿元、26 笔。",
            "数据": {
                "按渠道汇总": {"总金额（万元）": 942443.18},
                "类型分布": {"总笔数": 26},
            },
        },
        "get_enterprise_financing_detail": {
            "状态码": "查询成功",
            "数据": {
                "融资事件": [
                    {
                        "融资日期": "'2026-08-19'",
                        "融资类型": "'创投融资'",
                        "原始轮次": "'C轮'",
                        "融资金额": "136062.0",
                        "金额单位": "'万元'",
                        "投资方": ["'红杉中国'"],
                    }
                ]
            },
        },
        "get_enterprise_listing_process": {
            "状态码": "查询成功",
            "摘要": "已上市，板块 科创板。",
            "数据": {
                "上市状态": {"是否上市": True, "板块": "科创板", "当前阶段": "PASSED"}
            },
        },
        "get_query_competitive_Finance": {
            "状态码": "查询成功",
            "数据": {
                "本公司": {
                    "企业名称": "示例科技有限公司",
                    "最新轮次": "C轮",
                    "首次融资年份": 2019,
                    "最新融资年份": 2026,
                    "累计融资金额(万元)": 332510,
                },
                "竞品对比列表": [
                    {
                        "企业名称": "竞品机器人有限公司",
                        "最新轮次": "B轮",
                        "首次融资年份": 2021,
                        "最新融资年份": 2025,
                        "累计融资金额(万元)": 120000,
                    }
                ],
            },
        },
        "get_enterprise_credit_rating": {
            "状态码": "查询成功",
            "摘要": "税务评级 5 条、进出口信用 2 条、债券评级 0 条。",
            "数据": {
                "税务评级": [{"年份": "2025", "纳税信用级别": "A"}],
                "进出口信用评级": [],
                "债券主体评级": [],
            },
        },
        "get_enterprise_outbound_investment": {
            "状态码": "查询成功",
            "数据": {"总数": 17, "被投企业列表": []},
        },
        "get_enterprise_branch": {
            "状态码": "查询无数据",
            "数据": {"总数": 0, "分支机构": []},
        },
        "search_group_by_name": {
            "状态码": "查询成功",
            "数据": {"集团名称": "示例科技集团", "集团性质": "民企", "成员数": 10},
        },
        "get_enterprise_recruitment": {
            "状态码": "查询成功",
            "数据": {
                "概览": {"企业全量岗位数": 12, "最新公告日期": "2026-12-03"},
                "招聘趋势": [{"季度": "'2026-Q4'", "岗位数": "12"}],
                "学历结构": [],
            },
        },
        "get_enterprise_qualification_honor": {
            "状态码": "查询成功",
            "摘要": "科技资质 27 条、标准 20 条。",
            "数据": {
                "科技资质": [{"名称": "'国家级独角兽企业'"}],
                "标准制定": [],
                "计数": {"科技资质": 27},
            },
        },
        "search_person_by_name": {
            "状态码": "查询成功",
            "数据": {
                "匹配列表": [
                    {
                        "编号": "'person_001'",
                        "名称": "'张三'",
                        "关联企业总数量": 5,
                        "法人数量": 3,
                        "实控人数量": 3,
                        "企业主要区域分布": "浙江省：示例科技有限公司等",
                    }
                ]
            },
        },
        "get_person_basic": {
            "状态码": "查询成功",
            "数据": {"基础档案": {"所属集团": ["示例科技集团"]}},
        },
        "get_person_enterprise_relations": {
            "状态码": "查询成功",
            "数据": {
                "关联企业列表": [
                    {
                        "企业名称": "示例科技有限公司",
                        "状态": "存续(在营、开业、在册)",
                        "关联企业分类": "法定代表人，实际控制人(100.00%)，股东(23.82%)",
                    }
                ]
            },
        },
        "get_enterprise_announcement": {
            "状态码": "查询成功",
            "数据": {
                "A股公告": [
                    {"发布日期": "2026-12-01", "公告标题": "关于签订重大合同的公告"}
                ]
            },
        },
        "get_enterprise_research_report": {
            "状态码": "查询成功",
            "数据": {"研报列表": []},
        },
        "get_enterprise_credit_line": {
            "状态码": "查询无数据",
            "数据": {"总数": 0, "列表": []},
        },
        "get_enterprise_bondHolder": {
            "状态码": "查询无数据",
            "数据": {"总数": 0, "列表": []},
        },
    }


def _valid_editorial() -> dict[str, str]:
    return {
        "overall_positioning": "聚焦智能机器人赛道的科创板上市企业，本画像仅供初步筛查，不构成投资或授信决策依据。",
        "risk_and_scope_alert": "本次扫描范围内核心 6 项红线未发现公开记录，存在 1 条专利侵权诉讼预警舆情待进一步核验。",
        "one_sentence_profile": "成立于 2016 年、位于杭州滨江，实控人张三（受益股份 26.97%），价值评分 86.85、科创评分 83.59，核心风险面清洁。",
        "basic_commentary": "企业主体存续且参保人数 501 人，属民企集团核心主体；工商变更共 45 条（含首屏样本与 1 次法代变更），治理稳定性列为关注。",
        "ownership_commentary": "实际控制人为张三，受益股份 26.97%，关联企业 5 家且状态正常；完整股东出资比例本次未获取，仅展示关系网络股东名单。",
        "risk_commentary": "核心 6 项红线未发现公开记录，历史存在 1 条合同纠纷裁判文书；预警舆情提示 1 起专利诉讼立案线索，需后续核实进展。",
        "ip_commentary": "累计专利 1194 件，其中发明专利 778 件，近三年知产保持高速增长，具备较强研发壁垒。",
        "business_commentary": "2025 年资产负债率 18.82%，人形机器人贡献 51.06% 营收；前五大客户占比 53.57%，招投标活跃，累计融资 26 笔且已完成科创板上市。",
        "closing_conclusion": "综合评分与科创实力突出、财务杠杆较低，但客户集中度偏高且存在专利诉讼舆情线索；本报告仅供初步筛查，不可直接作为投资或授信决策依据，正式决策须升级至专项尽调。",
    }


def test_skill_frontmatter_complete() -> None:
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8-sig")
    assert text.startswith("---\n")
    frontmatter = text.split("---", 2)[1]
    for key in (
        "name: cecemate-enterprise-profile",
        "display_name:",
        "display_description:",
        "catalog_category: business_scenario",
        "icon_path: /images/skills/enterprise-profile.svg",
        "example_queries:",
        "reference_cases:",
        "starter_prompt:",
        "starter_references:",
        "description:",
        "version:",
    ):
        assert key in frontmatter, f"missing frontmatter key: {key}"
    assert (
        ROOT / "frontend" / "public" / "images" / "skills" / "enterprise-profile.svg"
    ).is_file()


def test_inspect_scope_exact_vs_ambiguous() -> None:
    disp = FakeDispatcher(_sample_responses())
    exact = inspect_scope(disp, "示例科技有限公司")
    assert exact["status"] == "unique"
    assert exact["submit_args"]["credit_code"] == "91330108MA27YJ5H56"

    ambig = inspect_scope(disp, "示例科技")
    assert ambig["status"] == "ambiguous"
    assert len(ambig["options"]) == 2


def test_collection_pitfall_neutralization_and_budget(tmp_path: Path) -> None:
    disp = FakeDispatcher(_sample_responses(shareholders_broken=True, heavy_risk=False))
    summary = run_collection(
        tmp_path,
        {
            "company_name": "示例科技有限公司",
            "credit_code": "91330108MA27YJ5H56",
            "depth": "standard",
            "as_of": "2026-12-29",
        },
        check_cancel=lambda: None,
        dispatcher=disp,
    )

    # 1. Shareholder fallback triggered without passing 'enrich'
    sh_calls = [
        args for alias, args in disp.calls if alias == "get_enterprise_shareholders"
    ]
    assert sh_calls and "enrich" not in sh_calls[0]
    assert any(alias == "get_company_graphy" for alias, _ in disp.calls)
    assert summary["summary"]["shareholders_mode"] == "names_only_fallback"

    # 2. Compact editorial_input fits <=16KB
    ed_input_bytes = (tmp_path / "editorial_input.json").read_bytes()
    assert len(ed_input_bytes) <= EDITORIAL_INPUT_MAX_BYTES

    profile = json.loads((tmp_path / "profile_data.json").read_text(encoding="utf-8"))

    # 3. Controller 1.0 placeholder stripped from person role tag, beneficial ratio preserved
    assert profile["ownership"]["beneficial_owners"][0]["ratio"] == "26.97%"
    assert "100.00%" not in profile["ownership"]["key_persons"][0]["target_role_tag"]

    # 4. Opinion sentiment calibration filtered out positive headline mislabeled as negative
    op_titles = [item["title"] for item in profile["opinions"]["items"]]
    assert not any("暴涨333%" in t for t in op_titles)
    assert any("专利侵权纠纷" in t for t in op_titles)


def test_heavy_risk_selective_drilldown_and_gate_blocks_false_clean(
    tmp_path: Path,
) -> None:
    disp = FakeDispatcher(_sample_responses(shareholders_broken=False, heavy_risk=True))
    run_collection(
        tmp_path,
        {
            "company_name": "示例科技有限公司",
            "credit_code": "91330108MA27YJ5H56",
            "depth": "quick",
            "as_of": "2026-12-29",
        },
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    # Truncated 失信被执行人 (10 rows) triggered selective drill-down returning exact 28
    drill_calls = [
        args
        for alias, args in disp.calls
        if alias == "get_enterprise_risk" and args.get("risk_types")
    ]
    assert any(args["risk_types"] == ["失信被执行人"] for args in drill_calls)

    profile = json.loads((tmp_path / "profile_data.json").read_text(encoding="utf-8"))
    dishonest = next(
        r for r in profile["risk"]["redlines"] if r["dimension"] == "失信被执行人"
    )
    assert dishonest["count"] == 28
    assert dishonest["truncated"] is False
    assert "王某某" in profile["risk"]["restricted_persons"]

    # Gate must block claiming "无风险", leaking tool names, or leaking 100% controller ratio
    bad_ed = _valid_editorial()
    bad_ed["risk_commentary"] = "经 get_enterprise_risk 核查无风险，可放心放款。"
    bad_ed["ownership_commentary"] = "实际控制人持股比例 100.00%。"
    violations = validate_editorial(bad_ed, profile)
    fields = {v["field"] for v in violations}
    assert "risk_commentary" in fields
    assert "ownership_commentary" in fields


def test_render_profile_bridge_to_cecemate_format_md(tmp_path: Path) -> None:
    mat_dir = tmp_path / "material"
    out_dir = tmp_path / "outputs"
    receipt_dir = tmp_path / "receipt"
    disp = FakeDispatcher(_sample_responses(shareholders_broken=True, heavy_risk=False))
    run_collection(
        mat_dir,
        {
            "company_name": "示例科技有限公司",
            "credit_code": "91330108MA27YJ5H56",
            "depth": "standard",
            "as_of": "2026-12-29",
        },
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    editorial_path = tmp_path / "editorial.json"
    editorial_path.write_text(
        json.dumps(_valid_editorial(), ensure_ascii=False), encoding="utf-8"
    )

    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS_DIR / "render_profile.py"),
            str(mat_dir),
            "--out-dir",
            str(out_dir),
            "--editorial",
            str(editorial_path),
            "--formats",
            "md",
            "--receipt-dir",
            str(receipt_dir),
            "--format-renderer",
            str(FORMAT_RENDERER),
        ],
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}\nstdout={proc.stdout}"
    receipt = json.loads(proc.stdout.strip().splitlines()[-1])
    assert receipt["status"] == "ready"
    assert len(receipt["files"]) == 1
    md_path = Path(receipt["files"][0])
    assert md_path.is_file()
    md_text = md_path.read_text(encoding="utf-8")
    assert "示例科技有限公司" in md_text
    assert "26.97%" in md_text
    assert "get_enterprise_" not in md_text
    assert (receipt_dir / "figures" / "score_dims.svg").is_file()
    assert (receipt_dir / "figures" / "ip_trend.svg").is_file()


def test_format_ratio_preserves_precision() -> None:
    assert format_ratio_pct("0.354938") == "35.4938%"
    assert format_ratio_pct("0.2697") == "26.97%"
    assert format_ratio_pct("53.0011%") == "53.0011%"
