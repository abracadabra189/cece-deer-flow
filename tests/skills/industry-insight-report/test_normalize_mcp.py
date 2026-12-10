import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / "skills" / "public" / "industry-insight-report" / "scripts"


def _dump(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def _write_raw(raw: Path):
    _dump(raw / "manifest.json", {
        "as_of": "2026-11-27", "fetched_at": "2026-11-27T10:00:00",
        "industry_name": "摩托车", "industry_code": "3709", "industry_type": "CSF",
        "industry_codes": ["3709", "3710"], "limitations": [],
    })
    _dump(raw / "evaluation.json", {"数据": {
        "区域名称": "重庆市", "年份": "2025",
        "评分维度明细": [
            {"维度": "综合", "等级": "A", "评分": 91.62, "全国排名": 1, "全国同业数": 319,
             "区域排名": 1, "区域同业数": 48},
            {"维度": "产业规模", "等级": "A", "评分": 96.22},
        ],
    }})
    _dump(raw / "region_contrast.json", {"数据": {
        "参数回显": {"region_code": "500000"},
        "对比结果": [
            {"区域代码": "500000", "区域名称": "重庆市", "产业综合得分": 91.62, "产业等级": "A",
             "全国排名": 1, "全国排名分母": 319, "产业规模得分": 96.22, "优质企业得分": 93.69,
             "创新能力得分": 84.83, "融资能力得分": 90.93, "产业效益得分": 94.16, "成长能力得分": 89.48},
            {"区域代码": "320200", "区域名称": "无锡市", "产业综合得分": 85.53, "产业等级": "A",
             "全国排名": 2, "全国排名分母": 319, "产业规模得分": 92.57, "优质企业得分": 88.39,
             "创新能力得分": 79.15, "融资能力得分": 76.67, "产业效益得分": 90.69, "成长能力得分": 88.99},
            {"区域代码": "331000", "区域名称": "台州市", "产业综合得分": 82.79, "产业等级": "B",
             "全国排名": 3, "全国排名分母": 319, "产业规模得分": 92.01, "优质企业得分": 89.58,
             "创新能力得分": 76.65, "融资能力得分": 67.3, "产业效益得分": 98.14, "成长能力得分": 77.42},
        ],
    }})
    _dump(raw / "patents_2026.json", {"数据": {"专利列表": [
        {"专利名称": "一种电动摩托车电池热管理系统", "申请日期": "2026-03-01"},
        {"专利名称": "电动摩托车用永磁电机控制方法", "申请日期": "2026-04-01"},
        {"专利名称": "全地形车车架轻量化结构", "申请日期": "2026-05-01"},
    ]}})
    _dump(raw / "policy_list.json", {"数据": {"政策列表": [
        {"政策编号": 1001, "政策标题": "摩托车产业高质量发展行动方案", "政策级别": "省级",
         "政策类型": "政策文件", "发布机构": "某市政府", "发布时间": "2026-01-01",
         "政策标签": {"政策主题": ["产业发展", "科技创新"]}},
    ]}})
    _dump(raw / "policy_details.json", [
        {"policy_id": "1001", "detail": {"数据": {
            "摘要": "支持电动摩托车技术攻关、产业基金和人才引育，推动出口与场景应用。",
            "正文": "支持电动摩托车技术攻关、产业基金和人才引育，推动出口与场景应用。"}}},
    ])
    _dump(raw / "chain.json", {"数据": {"产业树": {
        "产业名称": "摩托车整车", "企业数量": None,
        "下级节点": [
            {"产业名称": "电动摩托车", "链段序号": None, "企业数量": None},
            {"产业名称": "两轮摩托车", "链段序号": None, "企业数量": None},
        ],
    }}})
    _dump(raw / "portrait.json", {"数据": {
        "企业总数": 392,
        "注册资本分布": [{"名称": "100万元以下", "数量": 361, "占比": "53.2%"}],
        "经营年限分布": [{"名称": "10年以上", "数量": 378, "占比": "52.8%"}],
        "企业区域分布": [{"区域名称": "两江新区", "企业数量": 73, "企业数量占比": 10.8, "综合评分": 62.39}],
        "园区分布": [{"园区名称": "两江新区", "园区级别": "国家级", "企业数量": 80,
                      "园区企业总数": 284118, "占比": 0.03}],
        "规模趋势存量": [{"月份": "2024", "规模明细": [
            {"规模": "大型企业", "企业数量": 8}, {"规模": "微型企业", "企业数量": 622}]},
            {"月份": "2025", "规模明细": [
            {"规模": "大型企业", "企业数量": 9}, {"规模": "微型企业", "企业数量": 660}]}],
        "规模趋势增量": [{"月份": "2025", "规模明细": [{"企业数量": 40}]}],
    }})
    _dump(raw / "innovation.json", {"数据": {
        "专利类型分布": [{"名称": "发明申请", "数量": 229}, {"名称": "实用新型", "数量": 1097}],
        "专利趋势": [{"年份": "2023", "类型分布": [
            {"类型": "发明申请", "数量": 17}, {"类型": "实用新型", "数量": 52}]}],
    }})
    _dump(raw / "fin_overview.json", {"数据": {
        "事件数": 100,
        "融资类型分布": [{"融资类型": "创投融资", "事件数": 17, "占比": 0.17}],
        "地区分布": [{"区域名称": "重庆市", "地区全称": "重庆市/重庆市/璧山区",
                      "事件数": 661, "金额": 958951.96}],
    }})
    _dump(raw / "fin_trend.json", {"数据": {"历年趋势": [
        {"年份": "1900", "事件数": 0, "金额": 0.0},
        {"年份": "2024", "事件数": 669, "金额": 640021.25},
    ]}})
    _dump(raw / "fin_events.json", {"数据": {"融资事件列表": [
        {"金额": "100", "子类型": "A轮", "融资日期": "2024-01-01",
         "融资方": [{"企业": "甲公司"}], "投资方": [{"企业": "乙机构"}]},
    ]}})
    _dump(raw / "fin_investors.json", {"数据": {"投资方": [
        {"投资方名称": "乙机构", "投资金额": 10000, "投资金额单位": "万元", "事件数": 2},
    ]}})
    _dump(raw / "ent_top.json", {"数据": {"列表": [
        {"企业名称": "甲公司", "工商信息": {"注册资本": "1亿元"},
         "地址信息": {"市": "重庆市", "区县": "九龙坡区"},
         "评分信息": {"综合评分": {"得分": "91.22", "评级": "A"}}},
    ]}})
    _dump(raw / "industry_detail.json", {"数据": {
        "产业简介": "摩托车产业简介", "企业数量": 392, "产业链路径": "交通运输设备>摩托车整车"}})
    _dump(raw / "reports.json", {"报告列表": [
        {"标题": "摩托车行业报告", "发布机构": "某券商", "发布时间": "2024-05-21",
         "评级": "看好", "页数": 15}]})
    _dump(raw / "policies.json", {"政策列表": [
        {"标题": "摩托车产业支持政策", "发布机构": "某政府", "发布时间": "2024-01-01",
         "政策级别": "省级", "产业标签": ["摩托车整车"]},
        {"标题": "无关政策", "发布机构": "某政府", "发布时间": "2024-01-02",
         "政策级别": "省级", "产业标签": ["体育服务"]},
    ]})
    _dump(raw / "talent.json", {"数据": {"总数": None, "高层次人才数": None, "区域排名": None}})
    _dump(raw / "ent_detail.json", [
        {"rank": 1, "name": "甲公司",
         "ip": {"数据": {"分类计数": {"专利": 10, "发明专利": 5, "实用新型": 3,
                                      "外观设计": 2, "商标": 1, "软件著作权": 0}}},
         "qualification": {"数据": {"科技资质": [1, 2], "荣誉奖项": [1]}}},
    ])


def test_normalize_chinese_mcp_schema(tmp_path):
    _write_raw(tmp_path / "raw_mcp")
    r = subprocess.run([sys.executable, str(SCRIPTS / "normalize_mcp.py"),
                        "--run-dir", str(tmp_path)],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace",
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    assert r.returncode == 0, r.stdout + r.stderr

    def rows(name):
        return json.loads((tmp_path / "data" / f"{name}.json").read_text(encoding="utf-8"))["rows"]

    score = rows("score")[0]
    assert score["total"] == 91.62 and score["rank_region"] == [1, 48]

    chain = rows("chain")[0]
    assert chain["mode"] == "taxonomy"
    assert [m["name"] for m in chain["blocks"][0]["mids"]] == ["电动摩托车", "两轮摩托车"]

    trend = rows("ent_trend")[-1]
    assert trend["stock"] == 669 and trend["new_reg"] == 40

    assert rows("ent_top")[0]["score"] == 91.22
    assert rows("ent_detail")[0]["tech_quals"] == 2

    patent = rows("patent_summary")[0]
    assert patent["total"] == 1326 and patent["new_year"] == 2023 and patent["year_new"] == 69
    assert rows("patent_trend")[0]["total"] == 69

    assert rows("fin_region")[0]["name"] == "璧山区"
    assert rows("fin_events")[0]["name"] == "甲公司"
    assert rows("fin_inst")[0]["rank"] == 1 and rows("fin_inst")[0]["amount_yi"] == 1.0
    assert rows("fin_trend") == [{"year": 2024, "amount_yi": 64.0, "count": 669}]

    policies = rows("policies")
    assert len(policies) == 1 and "摩托车" in policies[0]["title"]
    assert "技术攻关" in policies[0]["summary"]
    pa = rows("policy_analysis")
    assert any(r["dimension"] == "total" and r["count"] == 1 for r in pa)
    assert any(r["dimension"] == "keyword" and r["name"] == "技术创新" for r in pa)

    bench = rows("benchmark")
    assert len(bench) == 3 and bench[0]["is_current"] and bench[0]["region"] == "重庆市"
    assert bench[1]["region"] == "无锡市"

    st = {r["metric"]: r["value"] for r in rows("stats")}
    assert st["ent_stock_cagr"] is not None
    assert st["capital_median"] == "100万元以下"

    kw = rows("patent_keywords")
    assert kw and kw[0]["period"] == "2026"
    assert any(t["term"] == "电动摩托车" for t in kw[0]["terms"])

    assert rows("research_reports")[0]["org"] == "某券商"
    assert rows("industry_intro")[0]["intro"] == "摩托车产业简介"