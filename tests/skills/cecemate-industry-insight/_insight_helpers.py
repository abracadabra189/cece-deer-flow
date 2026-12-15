"""Shared offline fixtures for the cecemate-industry-insight tests.

No test touches a live MCP service: every dispatcher is either the skill's
``FixtureDispatcher`` or a hand-written fake client factory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[2]
SKILL = REPO_ROOT / "skills" / "public" / "cecemate-industry-insight"
SKILL_SCRIPTS = SKILL / "scripts"
FORMAT_SCRIPTS = SKILL / "vendor" / "cecemate-format" / "scripts"

PORTRAIT_LOCAL = {
    "状态码": "查询成功",
    "数据": {
        "产业编码": "XHICC005006",
        "产业名称": "集成电路",
        "产业体系": "SELECTED",
        "行政区划代码": "310000",
        "区域名称": "上海市",
        "企业总数": 22587,
        "优质主体分布": [
            {"名称": "A股上市", "数量": 90},
            {"名称": "高新技术企业", "数量": 1800},
            {"名称": "专精特新小巨人", "数量": 300},
        ],
        "注册资本分布": [
            {"名称": "1000万以上", "数量": 8000, "占比": "35.4%"},
            {"名称": "500-1000万", "数量": 6000, "占比": "26.6%"},
        ],
        "经营年限分布": [
            {"名称": "5-10年", "数量": 7000, "占比": "31.0%"},
            {"名称": "10年以上", "数量": 5000, "占比": "22.1%"},
        ],
        "企业区域分布": [
            {"区域名称": "浦东新区", "行政区划代码": "310115", "企业数量": 6000, "企业数量比例": "26.6%"},
            {"区域名称": "徐汇区", "行政区划代码": "310104", "企业数量": 3000, "企业数量比例": "13.3%"},
        ],
        "园区分布": [
            {
                "园区名称": "张江科学城",
                "园区级别": "国家级",
                "本产业企业数": 1200,
                "园区企业总数": 15000,
                "占比": "8.0%",
            }
        ],
        "规模趋势存量": [
            {
                "年份": "2022",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 90},
                    {"规模": "中型企业", "企业数量": 500},
                    {"规模": "小型企业", "企业数量": 1500},
                    {"规模": "微型企业", "企业数量": 16000},
                ],
            },
            {
                "年份": "2023",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 95},
                    {"规模": "中型企业", "企业数量": 540},
                    {"规模": "小型企业", "企业数量": 1650},
                    {"规模": "微型企业", "企业数量": 18000},
                ],
            },
            {
                "年份": "2024",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 98},
                    {"规模": "中型企业", "企业数量": 580},
                    {"规模": "小型企业", "企业数量": 1800},
                    {"规模": "微型企业", "企业数量": 20109},
                ],
            },
        ],
        "规模趋势增量": [
            {
                "年份": "2022",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 3},
                    {"规模": "中型企业", "企业数量": 20},
                    {"规模": "小型企业", "企业数量": 120},
                    {"规模": "微型企业", "企业数量": 1800},
                ],
            },
            {
                "年份": "2023",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 4},
                    {"规模": "中型企业", "企业数量": 25},
                    {"规模": "小型企业", "企业数量": 140},
                    {"规模": "微型企业", "企业数量": 2000},
                ],
            },
            {
                "年份": "2024",
                "规模明细": [
                    {"规模": "大型企业", "企业数量": 5},
                    {"规模": "中型企业", "企业数量": 30},
                    {"规模": "小型企业", "企业数量": 160},
                    {"规模": "微型企业", "企业数量": 2200},
                ],
            },
        ],
    },
}

PORTRAIT_NATIONAL = {
    "状态码": "查询成功",
    "数据": {
        "企业总数": 200000,
        "优质主体分布": [
            {"名称": "A股上市", "数量": 500},
            {"名称": "高新技术企业", "数量": 15000},
            {"名称": "专精特新小巨人", "数量": 2000},
        ],
    },
}

CHAIN_TREE = {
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
                    "链段序号": "上游",
                    "企业数量": 10000,
                    "综合评分": 91.5,
                    "下级节点": [
                        {
                            "产业编码": "xh_005006001001",
                            "节点名称": "EDA与IP",
                            "企业数量": 200,
                            "综合评分": 93.0,
                            "下级节点": [
                                {
                                    "产业编码": "xh_005006001001001",
                                    "节点名称": "EDA软件",
                                    "企业数量": 80,
                                    "综合评分": 94.0,
                                    "下级节点": [],
                                }
                            ],
                        }
                    ],
                },
                {
                    "产业编码": "xh_005006002",
                    "节点名称": "核心层",
                    "链段序号": "中游",
                    "企业数量": 11000,
                    "综合评分": 93.1,
                    "下级节点": [
                        {
                            "产业编码": "xh_005006002001",
                            "节点名称": "晶圆制造",
                            "企业数量": 500,
                            "综合评分": 92.0,
                            "下级节点": [],
                        }
                    ],
                },
            ],
        }
    },
}

EVALUATION = {
    "状态码": "查询成功",
    "数据": {
        "年份": "2025",
        "评分维度明细": [
            {"维度": "综合", "等级": "A", "评分": 92.59, "全国排名": 1, "全国同业数": 337},
            {"维度": "产业规模", "等级": "A", "评分": 92.68, "全国排名": 1, "全国同业数": 337},
            {"维度": "优质企业", "等级": "A", "评分": 95.0, "全国排名": 2, "全国同业数": 337},
            {"维度": "创新能力", "等级": "A", "评分": 94.0, "全国排名": 2, "全国同业数": 337},
            {"维度": "融资能力", "等级": "A", "评分": 91.0, "全国排名": 3, "全国同业数": 337},
            {"维度": "产业效益", "等级": "B", "评分": 88.0, "全国排名": 5, "全国同业数": 337},
            {"维度": "成长能力", "等级": "A", "评分": 90.0, "全国排名": 4, "全国同业数": 337},
        ],
        "优势指标": [{"指标": "产业规模"}],
    },
}

REGION_CONTRAST = {
    "状态码": "查询成功",
    "数据": {
        "对比层级": "城市级",
        "对比范围": "全国",
        "匹配总数": 337,
        "对比结果": [
            {
                "区域代码": "310000",
                "区域名称": "上海市",
                "地区全称": "上海市",
                "产业综合得分": 92.59,
                "产业等级": "A",
                "全国排名": 1,
                "产业规模得分": 92.68,
                "优质企业得分": 95.0,
                "创新能力得分": 94.0,
                "融资能力得分": 91.0,
                "产业效益得分": 88.0,
                "成长能力得分": 90.0,
            },
            {
                "区域代码": "440300",
                "区域名称": "深圳市",
                "地区全称": "广东省深圳市",
                "产业综合得分": 91.8,
                "产业等级": "A",
                "全国排名": 2,
                "产业规模得分": 93.0,
                "优质企业得分": 92.0,
                "创新能力得分": 93.0,
                "融资能力得分": 90.0,
                "产业效益得分": 87.0,
                "成长能力得分": 89.0,
            },
            {
                "区域代码": "110000",
                "区域名称": "北京市",
                "地区全称": "北京市",
                "产业综合得分": 91.5,
                "产业等级": "A",
                "全国排名": 3,
                "产业规模得分": 90.0,
                "优质企业得分": 96.6,
                "创新能力得分": 86.55,
                "融资能力得分": 94.35,
                "产业效益得分": 71.7,
                "成长能力得分": 91.79,
            },
            {
                "区域代码": "320200",
                "区域名称": "无锡市",
                "地区全称": "江苏省无锡市",
                "产业综合得分": 90.2,
                "产业等级": "A",
                "全国排名": 4,
                "产业规模得分": 85.05,
                "优质企业得分": 93.75,
                "创新能力得分": 81.39,
                "融资能力得分": 92.76,
                "产业效益得分": 89.63,
                "成长能力得分": 91.17,
            },
            {
                "区域代码": "330100",
                "区域名称": "杭州市",
                "地区全称": "浙江省杭州市",
                "产业综合得分": 89.9,
                "产业等级": "A",
                "全国排名": 5,
                "产业规模得分": 79.06,
                "优质企业得分": 96.32,
                "创新能力得分": 89.38,
                "融资能力得分": 93.37,
                "产业效益得分": 76.07,
                "成长能力得分": 91.37,
            },
        ],
    },
}

# 同体量对标用的各候选地区企业数（`get_industry_detail` 口径，与本地画像口径一致）。
PEER_COMPANY_TOTALS = {
    "440300": 33402,
    "110000": 20673,
    "320200": 9059,
    "330100": 15804,
}

POLICY_NATIONAL = {
    "状态码": "查询成功",
    "数据": {
        "政策列表": [
            {
                "政策编号": 11,
                "政策标题": "关于促进集成电路产业高质量发展的若干措施",
                "发布时间": "2026-03-01",
                "发布机构": "工业和信息化部",
                "政策类型": "政策文件",
                "政策级别": "国家级",
                "政策标签": ["技术创新", "资金支持"],
            }
        ]
    },
}

POLICY_LOCAL = {
    "状态码": "查询成功",
    "数据": {
        "政策列表": [
            {
                "政策编号": 21,
                "政策标题": "关于加快推进集成电路产业发展的实施意见",
                "发布时间": "2026-04-01",
                "发布机构": "上海市人民政府",
                "政策类型": "政策文件",
                "政策级别": "省级",
            },
            {
                "政策编号": 22,
                "政策标题": "关于开展2026年项目申报通知",
                "发布时间": "2026-05-01",
                "发布机构": "上海市经信委",
                "政策类型": "申报通知",
            },
        ]
    },
}

FINANCING_EVENTS = {
    "状态码": "查询成功",
    "数据": {
        "总条数": 2,
        "融资事件列表": [
            {
                "子类型": "A轮",
                "折人民币金额": "2500.00",
                "融资日期": "2026-12-01",
                "融资方": [{"企业": "上海示例芯片有限公司"}],
                "投资方": [{"企业": "机构甲"}, {"企业": "机构乙"}, {"企业": "机构丙"}],
                "持股比例": "21.77",
            },
            {
                "子类型": "战略投资",
                "折人民币金额": None,
                "融资日期": "2026-11-15",
                "融资方": [{"企业": "上海二号微电子有限公司"}],
                "投资方": [{"企业": "机构丁"}],
                "持股比例": None,
            },
        ],
    },
}

COMPANIES = {
    "状态码": "查询成功",
    "数据": {
        "总数": 23284,
        "列表": [
            {
                "企业名称": "中芯国际集成电路制造（上海）有限公司",
                "统一社会信用代码": "91310000607426461L",
                "工商信息": {"注册资本": "1000000万元", "成立日期": "2000-12-21", "区县": "浦东新区"},
                "评分信息": {"综合评分": 96.5},
                "标签信息": {"资本市场": ["A股上市"], "科技": ["高新技术企业"]},
            },
            {
                "企业名称": "上海示例芯片有限公司",
                "统一社会信用代码": "913100001234567890",
                "工商信息": {"注册资本": "50000万元", "成立日期": "2018-05-01", "区县": "徐汇区"},
                "评分信息": {"综合评分": 88.5},
                "标签信息": {"科技": ["专精特新小巨人"]},
            },
        ],
    },
}

OPINIONS = {
    "状态码": "查询成功",
    "舆情列表": [
        {
            "标题": "中芯国际扩产新线投产",
            "摘要": "产能持续释放，产线建设按计划推进。",
            "发布时间": "2026-09-01",
            "事件类型": "公司经营",
            "情感倾向": "正面",
            "来源": "新华社",
        }
    ],
}

POLICY_DETAIL = {
    "状态码": "查询成功",
    "数据": {
        "政策标题": "关于促进集成电路产业高质量发展的若干措施",
        "摘要": "支持集成电路设计、制造与封测环节协同创新，加大资金支持力度，推动产业链上下游配套能力提升。",
        "正文": "一、支持技术创新；二、加大资金支持。",
        "涉及产业": ["集成电路"],
    },
}

# --------------------------------------------------------------- 可选补充夹具
PATENT_LIST_BY_YEAR = {
    "2026": ["一种智能光伏清扫机器人", "具有可循环补钠功能性电解液及其于钠基电池中的应用"],
    "2024": ["一种光伏组件及光伏系统", "用于集成电路封装的散热结构"],
    "2022": ["一种集成电路晶圆制造设备", "用于光伏发电的逆变器装置"],
}
PATENT_LIST_TOTAL = {"2026": 1084, "2024": 952, "2022": 811}

PATENT_TYPE_TREND = {
    "状态码": "查询成功",
    "数据": {
        "产业编码": "XHICC005006",
        "类型趋势": [
            {"时间": f"{year}-06-01", "年份": year, "类型分布": distribution}
            for year, distribution in (
                ("2016", [{"类型": "发明申请", "数量": 10}, {"类型": "实用新型", "数量": 20}]),
                ("2017", [{"类型": "发明申请", "数量": 20}, {"类型": "实用新型", "数量": 30}]),
                ("2018", [{"类型": "发明申请", "数量": 40}, {"类型": "实用新型", "数量": 40}]),
                ("2019", [{"类型": "发明申请", "数量": 60}, {"类型": "实用新型", "数量": 50}]),
                ("2020", [{"类型": "发明申请", "数量": 90}, {"类型": "实用新型", "数量": 60}]),
                ("2021", [{"类型": "发明申请", "数量": 120}, {"类型": "实用新型", "数量": 80}]),
                ("2022", [{"类型": "发明申请", "数量": 160}, {"类型": "实用新型", "数量": 100}]),
                ("2023", [{"类型": "发明申请", "数量": 210}, {"类型": "实用新型", "数量": 120}]),
                ("2024", [{"类型": "发明申请", "数量": 260}, {"类型": "实用新型", "数量": 140}]),
                ("2025", [{"类型": "发明申请", "数量": 320}, {"类型": "实用新型", "数量": 160}]),
                ("2026", [{"类型": "发明申请", "数量": 200}, {"类型": "实用新型", "数量": 100}]),
            )
        ],
    },
}

RESEARCH_REPORTS = {
    "状态码": "查询成功",
    "总数": 2,
    "报告列表": [
        {
            "报告ID": "AP1",
            "标题": "集成电路行业2027年策略报告",
            "报告类型": "行业策略",
            "发布机构": "示例证券股份有限公司",
            "发布时间": "2026-11-20",
            "页数": 39,
            "评级": "增持",
        },
        {
            "报告ID": "AP2",
            "标题": "集成电路设备国产化跟踪",
            "报告类型": "行业动态分析",
            "发布机构": "另一证券有限公司",
            "发布时间": "2026-11-05",
            "页数": 16,
            "评级": "看好",
        },
    ],
}

ENTERPRISE_BASIC = {
    "状态码": "查询成功",
    "数据": {
        "企业名称": "中芯国际集成电路制造（上海）有限公司",
        "经营状态": "存续",
        "企业类型": "有限责任公司(中外合资)",
        "企业规模": "大型",
        "注册资本": "1000000万元",
        "成立日期": "2000-12-21",
        "所属省": "上海市",
        "所属市": "上海市",
        "所属区县": "浦东新区",
        "行业代码中文": "集成电路制造",
        "行业代码": "C3972",
        "所属园区名称": "张江科学城",
    },
}

ENTERPRISE_TAGS = {
    "状态码": "查询成功",
    "数据": {
        "资本市场标签": ["A股上市"],
        "科技标签": ["国家级高新技术企业", "国家级专精特新小巨人"],
        "榜单荣誉标签": [],
        "标准制定标签": ["国家标准计划制定"],
        "风险标签": [],
        "所属新华产业": ["集成电路制造"],
        "所属国战新产业": ["电子核心产业"],
        "所属国标产业": ["集成电路制造"],
    },
}

ENTERPRISE_SCORE = {
    "状态码": "查询成功",
    "数据": {
        "价值评分": {
            "总分": 96.5,
            "等级": "A",
            "细项": [
                {"名称": "规模", "得分": 95.0},
                {"名称": "成长", "得分": 92.0},
                {"名称": "创新", "得分": 97.0},
                {"名称": "风险", "得分": 98.0},
                {"名称": "运营", "得分": 90.0},
                {"名称": "资质", "得分": 94.0},
            ],
        },
        "科创评分": {"总分": 91.2, "等级": "A", "细项": []},
        "评分日期": "2026-11-25",
    },
}

ENTERPRISE_LISTING = {
    "状态码": "查询成功",
    "数据": {"上市状态": "已上市", "IPO进程": [], "解禁记录": []},
}

ENTERPRISE_IP = {
    "状态码": "查询成功",
    "数据": {
        "分类计数": {"专利": 1200, "发明专利": 900, "实用新型": 280, "外观设计": 20, "商标": 30, "软件著作权": 12},
        "趋势": [{"年份": "2025", "存量": 900, "新增": 120}],
    },
}

ENTERPRISE_QUALIFICATION = {
    "状态码": "查询成功",
    "数据": {
        "科技资质": [{"名称": "国家级高新技术企业", "获证年份": "2024"}],
        "绿色资质": [],
        "管理体系认证": [],
        "荣誉奖项": [{"名称": "质量管理体系认证"}],
        "榜单排名": [],
        "标准制定": [{"名称": "国家标准计划制定"}],
    },
}

DISTRICT_TREE = {
    "状态码": "查询成功",
    "数据": {
        "产业树": {
            "产业编码": "XHICC005006",
            "节点名称": "集成电路",
            "企业数量": 6000,
            "下级节点": [
                {
                    "产业编码": "xh_005006001",
                    "节点名称": "支撑层",
                    "链段序号": "上游",
                    "企业数量": 4000,
                    "综合评分": 91.5,
                    "下级节点": [],
                },
                {
                    "产业编码": "xh_005006002",
                    "节点名称": "核心层",
                    "链段序号": "中游",
                    "企业数量": 2000,
                    "综合评分": 93.1,
                    "下级节点": [],
                },
            ],
        }
    },
}


def patent_list_response(year: str) -> dict:
    return {
        "状态码": "查询成功",
        "摘要": f"查询成功，共 {PATENT_LIST_TOTAL.get(year, 0)} 条专利，返回 2 条。",
        "数据": {
            "产业编码": "XHICC005006",
            "专利列表": [
                {"专利名称": title, "申请日期": f"{year}-06-01", "专利类型": "发明申请"}
                for title in PATENT_LIST_BY_YEAR.get(year, [])
            ],
            "分页": {
                "页码": 1,
                "每页条数": 2,
                "总条数": PATENT_LIST_TOTAL.get(year, 0),
                "总页数": 1,
            },
        },
    }


def fixture_spec(**overrides: Any) -> dict[str, Any]:
    """Full offline fixture: one response per alias used by the collector."""
    spec: dict[str, Any] = {
        "responses": {
            "search_region_by_name": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {"树": [{"名称": "上海市", "代码": "310000", "等级": "市级"}]},
                }
            },
            "search_industry_by_name": {
                "response": {
                    "状态码": "查询成功",
                    "匹配列表": [
                        {
                            "产业编码": "XHICC005006",
                            "产业名称": "集成电路",
                            "产业体系": "SELECTED",
                            "级别": "1",
                            "根类目": "XHICC005006",
                            "所属路径": "信息技术>集成电路",
                        }
                    ],
                }
            },
            "get_industry_detail": [
                {
                    "when": {"region_code": code},
                    "response": {
                        "状态码": "查询成功",
                        "数据": {
                            "产业编码": "XHICC005006",
                            "产业名称": "集成电路",
                            "产业体系": "SELECTED",
                            "行政区划代码": code,
                            "产业简介": "集成电路产业链覆盖支撑层与核心层。",
                            "企业数量": total,
                            "产业链路径": "信息技术>集成电路",
                        },
                    },
                }
                for code, total in PEER_COMPANY_TOTALS.items()
            ]
            + [
                {
                    "when": {},
                    "response": {
                        "状态码": "查询成功",
                        "数据": {
                            "产业编码": "XHICC005006",
                            "产业名称": "集成电路",
                            "产业体系": "SELECTED",
                            "行政区划代码": "310000",
                            "产业简介": "集成电路产业链覆盖支撑层与核心层。",
                            "企业数量": 21817,
                            "产业链路径": "信息技术>集成电路",
                        },
                    },
                }
            ],
            "get_industry_evaluation": {"response": EVALUATION},
            "get_industry_company_portrait": [
                {"when": {"region_code": "310000"}, "response": PORTRAIT_LOCAL},
                {"when": {}, "response": PORTRAIT_NATIONAL},
            ],            "get_industry_innovation": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "年份": "2025",
                        "专利总量": 50000,
                        "软件著作权总量": 12000,
                        "商标总量": 8000,
                        "统计区间": "2016-01-01 ~ 2026-12-07",
                        "指标": [
                            {"指标名": "申请专利数", "指标值": 50000},
                            {"指标名": "有效专利数", "指标值": 32000},
                            {"指标名": "申请人数量", "指标值": 2151},
                            {"指标名": "申请人集中度CR10", "指标值": 20.0},
                            {"指标名": "发明专利占比", "指标值": 66.0},
                            {"指标名": "高价值专利占比", "指标值": 37.3},
                        ],
                        "专利类型分布": [
                            {"类型": "发明专利", "数量": 33000, "占比": 66.0},
                            {"类型": "实用新型", "数量": 16000, "占比": 32.0},
                            {"类型": "外观设计", "数量": 1000, "占比": 2.0},
                        ],
                    },
                }
            },
            "get_industry_listed_financial": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "上市企业财务趋势": [
                            {
                                "报告期": "2024Q4",
                                "营业总收入": 1200.0,
                                "平均销售毛利率": 32.5,
                                "平均销售净利率": 11.2,
                                "总资产周转率": 0.55,
                                "平均资产负债率": 42.1,
                            },
                            {
                                "报告期": "2025Q4",
                                "营业总收入": 1350.0,
                                "平均销售毛利率": 33.8,
                                "平均销售净利率": 12.0,
                                "总资产周转率": 0.58,
                                "平均资产负债率": 41.5,
                            },
                        ]
                    },
                }
            },
            "get_industry_chain_tree": [
                {"when": {"region_code": "310115"}, "response": DISTRICT_TREE},
                {"when": {"region_code": "310104"}, "response": DISTRICT_TREE},
                {"when": {}, "response": CHAIN_TREE},
            ],
            "get_industry_score_node_contrast": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "对比结果": [
                            {"产业编码": "xh_005006001001", "产业综合得分": 93.0, "产业等级": "A"},
                            {"产业编码": "xh_005006001001001", "产业综合得分": 94.0, "产业等级": "A"},
                            {"产业编码": "xh_005006002001", "产业综合得分": 92.0, "产业等级": "A"},
                        ]
                    },
                }
            },
            "get_industry_score_region_contrast": {"response": REGION_CONTRAST},
            "get_industry_financing_overview": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "年份": "2026",
                        "事件数": 500,
                        "第一大融资类型": "创投融资",
                        "融资类型分布": [
                            {"融资类型": "创投融资", "事件数": 200, "占比": 0.4},
                            {"融资类型": "银行借款", "事件数": 150, "占比": 0.3},
                        ],
                        "金额区间分布": [
                            {"区间标签": "1-10亿", "事件数": 120},
                            {"区间标签": "1000万-1亿", "事件数": 80},
                        ],
                        "地区分布": [
                            {
                                "区域名称": "上海市",
                                "地区全称": "上海市/上海市/浦东新区",
                                "层级": "市",
                                "事件数": 300,
                                "金额": 900000.0,
                                "单位": "万元",
                            },
                            {
                                "区域名称": "上海市",
                                "地区全称": "上海市/上海市/徐汇区",
                                "层级": "市",
                                "事件数": 150,
                                "金额": 300000.0,
                                "单位": "万元",
                            },
                            {
                                "区域名称": "上海市",
                                "地区全称": "上海市/上海市/闵行区",
                                "层级": "市",
                                "事件数": 50,
                                "金额": 100000.0,
                                "单位": "万元",
                            },
                        ],
                    },
                }
            },
            "get_industry_financing_trend": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "历年趋势": [
                            {"年份": "2024", "事件数": 400, "金额": 900000.0},
                            {"年份": "2025", "事件数": 450, "金额": 1000000.0},
                            {"年份": "2026", "事件数": 500, "金额": 1200000.0},
                        ]
                    },
                }
            },
            "get_industry_financing_events": {"response": FINANCING_EVENTS},
            "get_industry_investors": {
                "response": {
                    "状态码": "查询成功",
                    "数据": {
                        "机构总数": 100,
                        "投资机构列表": [
                            {
                                "机构名称": "深创投集团",
                                "机构类型": "VC",
                                "最近投资日期": "2026-12-04",
                                "投资事件数": 59,
                            }
                        ],
                    },
                }
            },
            "get_industry_policy_list": [
                {"when": {"levels": ["国家级"]}, "response": POLICY_NATIONAL},
                {"when": {}, "response": POLICY_LOCAL},
            ],
            "get_industry_policy_detail": {"response": POLICY_DETAIL},
            "find_companies": {"response": COMPANIES},
            "search_opinion_events": {"response": OPINIONS},
            # 补充分析用的可选接口
            "get_industry_patent_list": [
                {"when": {"application_year": year}, "response": patent_list_response(year)}
                for year in ("2026", "2024", "2022")
            ],
            "get_industry_patent_type_trend": {"response": PATENT_TYPE_TREND},
            "search_reports": {"response": RESEARCH_REPORTS},
            "get_enterprise_basic": {"response": ENTERPRISE_BASIC},
            "get_enterprise_tags": {"response": ENTERPRISE_TAGS},
            "get_enterprise_score": {"response": ENTERPRISE_SCORE},
            "get_enterprise_listing_process": {"response": ENTERPRISE_LISTING},
            "get_enterprise_intellectual_property": {"response": ENTERPRISE_IP},
            "get_enterprise_qualification_honor": {"response": ENTERPRISE_QUALIFICATION},
        }
    }
    spec["responses"].update(overrides)
    return spec


def fixture_spec_without_optional() -> dict[str, Any]:
    """可选补充接口全部不可用的夹具，用于验证降级路径。"""
    spec = fixture_spec()
    for alias in (
        "get_industry_patent_list",
        "get_industry_patent_type_trend",
        "search_reports",
        "get_enterprise_basic",
        "get_enterprise_tags",
        "get_enterprise_score",
        "get_enterprise_listing_process",
        "get_enterprise_intellectual_property",
        "get_enterprise_qualification_honor",
    ):
        spec["responses"][alias] = {"error": f"本地服务不可用：{alias}"}
    # 区县—节点矩阵按区县重取链树；这里让区县级调用失败，全国链树照常返回。
    spec["responses"]["get_industry_chain_tree"] = [
        {"when": {"region_code": "310115"}, "error": "本地服务不可用：区县链树"},
        {"when": {"region_code": "310104"}, "error": "本地服务不可用：区县链树"},
        {"when": {}, "response": CHAIN_TREE},
    ]
    return spec


PARAMS = {
    "region": "上海市",
    "industry": "集成电路",
    "region_code": "310000",
    "industry_code": "XHICC005006",
    "industry_type": "SELECTED",
    "as_of": "2026-12-07",
    "mode": "full",
}


def write_fixture(path: Path, spec: dict[str, Any] | None = None) -> Path:
    path.write_text(json.dumps(spec or fixture_spec(), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def collect_workdir(work_dir: Path, spec: dict[str, Any] | None = None, **params: Any) -> dict[str, Any]:
    """Run the skill's collection stage in-process against an offline fixture."""
    from insight_collect import collect
    from insight_dispatch import FixtureDispatcher

    call_params = dict(PARAMS)
    call_params.update(params)
    return collect(work_dir, call_params, FixtureDispatcher(spec or fixture_spec()))


STUB_RENDERER = '''#!/usr/bin/env python3
"""Minimal stand-in for the internal renderer used by offline tests."""
from __future__ import annotations

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

FORMATS = {formats}


def stem(meta):
    name = re.sub(r'[<>:"/\\\\|?*\\x00-\\x1f]', "-", str(meta.get("title") or "文档")).strip(" .")
    return name[:80] or "文档"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("content", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--formats", default="docx")
    args = parser.parse_args()
    requested = [item.strip().lower() for item in args.formats.split(",") if item.strip()]
    unknown = sorted(set(requested) - set(FORMATS))
    if unknown:
        print("渲染失败：未知格式：" + ",".join(unknown), file=sys.stderr)
        return 1
    meta = json.loads(args.content.read_text(encoding="utf-8"))["meta"]
    name = stem(meta)
    args.out.mkdir(parents=True, exist_ok=True)
    for fmt in requested:
        target = args.out / f"{{name}}.{{fmt}}"
        if fmt == "md":
            target.write_text("# " + str(meta.get("title")) + "\\n\\n正文。\\n", encoding="utf-8")
        elif fmt == "html":
            target.write_text("<html><body><h1>" + str(meta.get("title")) + "</h1></body></html>", encoding="utf-8")
        elif fmt == "docx":
            with zipfile.ZipFile(target, "w") as archive:
                archive.writestr("word/document.xml", "<w:document xmlns:w=\\"x\\"><w:body/></w:document>")
        elif fmt == "pdf":
            target.write_bytes(b"%PDF-1.4\\n%stub\\n")
        print(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''

FAILING_RENDERER = '''#!/usr/bin/env python3
"""Renderer stub that always fails."""
import sys

print("渲染失败：stub", file=sys.stderr)
raise SystemExit(1)
'''


def write_stub_renderer(path: Path, formats: tuple[str, ...] = ("md", "html", "docx", "pdf")) -> Path:
    path.write_text(STUB_RENDERER.format(formats=repr(tuple(formats))), encoding="utf-8")
    return path


def write_failing_renderer(path: Path) -> Path:
    path.write_text(FAILING_RENDERER, encoding="utf-8")
    return path


def run_cli(args: list[str], *, timeout: float = 600.0) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    return subprocess.run(
        [sys.executable, str(SKILL_SCRIPTS / "run_insight.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
        check=False,
    )
