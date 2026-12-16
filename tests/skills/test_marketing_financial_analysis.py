"""Offline end-to-end tests for cecemate-marketing-financial-analysis."""

from __future__ import annotations

import json
from pathlib import Path
import sys
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "skills" / "public" / "cecemate-marketing-financial-analysis" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import marketing_brief  # noqa: E402
import marketing_checks  # noqa: E402
import marketing_collection  # noqa: E402
import render_marketing  # noqa: E402


class FakeDispatcher:
    """In-memory mock MCP dispatcher for offline testing."""

    def __init__(self, responses: dict[str, Any]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call(self, alias: str, arguments: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((alias, arguments))
        payload = self.responses.get(alias)
        if isinstance(payload, Exception):
            raise payload
        if payload is None:
            return {"数据": {}}
        return payload


def _sample_mcp_responses(company: str = "示例科技股份有限公司") -> dict[str, Any]:
    return {
        "search_enterprise_by_name": {
            "数据": {
                "匹配企业": {
                    "企业名称": company,
                    "统一社会信用代码": "91310000MA1FL00001",
                    "经营状态": "存续",
                }
            }
        },
        "get_enterprise_basic": {
            "数据": {
                "企业名称": company,
                "统一社会信用代码": "91310000MA1FL00001",
                "经营状态": "存续",
                "所属行业": "电子设备制造",
                "注册资本": "50000万元",
                "成立日期": "2015-03-18",
            }
        },
        "get_enterprise_tags": {"数据": {"标签": ["高新技术企业", "专精特新"]}},
        "get_enterprise_shareholders": {"数据": {"股东列表": [{"名称": "示例控股集团", "持股比例": "55%"}]}},
        "get_enterprise_management": {"数据": {"高管列表": [{"姓名": "张某", "职务": "董事长"}]}},
        "get_enterprise_controller_beneficial": {"数据": {"实际控制人": "张某"}},
        "get_company_graphy": {"数据": {"节点数": 12}},
        "get_enterprise_finance_report": {
            "数据": {
                "财务指标": [
                    {"指标名称": "营业收入", "单位": "亿元", "数据": [{"报告年度": "2023", "值": 10.0}, {"报告年度": "2024", "值": 12.5}]},
                    {"指标名称": "营收同比", "单位": "%", "数据": [{"报告年度": "2023", "值": 12.5}, {"报告年度": "2024", "值": 25.0}]},
                    {"指标名称": "净利润", "单位": "亿元", "数据": [{"报告年度": "2023", "值": 1.2}, {"报告年度": "2024", "值": 1.5}]},
                    {"指标名称": "净利同比", "单位": "%", "数据": [{"报告年度": "2023", "值": 8.0}, {"报告年度": "2024", "值": 25.0}]},
                    {"指标名称": "总资产", "单位": "亿元", "数据": [{"报告年度": "2023", "值": 20.0}, {"报告年度": "2024", "值": 25.0}]},
                    {"指标名称": "净资产", "单位": "亿元", "数据": [{"报告年度": "2023", "值": 8.0}, {"报告年度": "2024", "值": 9.5}]},
                    {"指标名称": "总负债", "单位": "亿元", "数据": [{"报告年度": "2023", "值": 12.0}, {"报告年度": "2024", "值": 15.5}]},
                    {"指标名称": "资产负债率", "单位": "%", "数据": [{"报告年度": "2023", "值": 60.0}, {"报告年度": "2024", "值": 62.0}]},
                    {"指标名称": "流动比率", "单位": "倍", "数据": [{"报告年度": "2023", "值": 1.45}, {"报告年度": "2024", "值": 1.38}]},
                    {"指标名称": "速动比率", "单位": "倍", "数据": [{"报告年度": "2023", "值": 1.05}, {"报告年度": "2024", "值": 0.98}]},
                ]
            }
        },
        "get_enterprise_supply_chain": {
            "数据": {
                "集中度": {"客户前五大占比": "56.2%", "供应商前五大占比": "38.4%"},
                "客户": [{"名称": "头部整车厂A", "金额（万元）": "35000", "占比": "28%"}],
                "供应商": [{"名称": "上游材料厂B", "金额（万元）": "18000", "占比": "19%"}],
            }
        },
        "get_enterprise_credit_line": {
            "数据": {
                "列表": [
                    {
                        "披露日期": "2024-06-30",
                        "授信额度（万元）": 80000,
                        "已使用额度（万元）": 32000,
                        "未使用额度（万元）": 48000,
                    }
                ]
            }
        },
        "get_enterprise_credit_rating": {"数据": {"税务评级": "A", "债券主体评级": "AA"}},
        "get_enterprise_financing_stats": {"数据": {"按年汇总": [{"年份": "2024", "次数": 2}]}},
        "get_enterprise_risk": {"数据": {"风险总数": 3, "分类计数": {"司法风险": 1, "经营风险": 2}, "明细": []}},
        "get_enterprise_announcement": {"数据": {"公告列表": [{"标题": "2024年年度报告摘要", "日期": "2025-04-10"}]}},
        "get_enterprise_opinion": {"数据": {"舆情列表": [{"标题": "新增产能项目签约", "日期": "2025-03-01"}]}},
    }


def test_inspect_scope_unique_ambiguous_not_found() -> None:
    disp_unique = FakeDispatcher(_sample_mcp_responses())
    res_u = marketing_collection.inspect_scope(disp_unique, "示例科技")
    assert res_u["status"] == "unique"
    assert res_u["selected"]["name"] == "示例科技股份有限公司"
    assert res_u["selected"]["credit_code"] == "91310000MA1FL00001"
    assert disp_unique.calls[0] == ("search_enterprise_by_name", {"query": "示例科技"})

    disp_amb = FakeDispatcher(
        {
            "search_enterprise_by_name": {
                "数据": {
                    "候选企业": [
                        {"企业名称": "示例科技（上海）有限公司", "统一社会信用代码": "91310000A", "经营状态": "存续"},
                        {"企业名称": "示例科技（深圳）有限公司", "统一社会信用代码": "91440300B", "经营状态": "存续"},
                    ]
                }
            }
        }
    )
    res_a = marketing_collection.inspect_scope(disp_amb, "示例科技")
    assert res_a["status"] == "ambiguous"
    assert len(res_a["candidates"]) == 2

    disp_nf = FakeDispatcher({"search_enterprise_by_name": {"数据": {}}})
    res_nf = marketing_collection.inspect_scope(disp_nf, "不存在企业XYZ")
    assert res_nf["status"] == "not_found"


def test_public_only_end_to_end_html_and_excel(tmp_path: Path) -> None:
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())

    result = marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司"},
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    assert result["scope"]["data_mode"] == "public_only"
    assert result["materials"]["editorial_input_bytes"] <= marketing_brief.EDITORIAL_INPUT_MAX_BYTES

    # Verify editorial_input & editorial.template exist and are compact
    ed_in = json.loads((work_dir / "editorial_input.json").read_text(encoding="utf-8"))
    assert ed_in["company"]["rating_cap"] == "B"
    assert len(ed_in["financial_series"]) == 2

    # Craft editorial.json attempting forbidden rating A and Markdown ** to verify sanitizer & cap
    ed_tpl = json.loads((work_dir / "editorial.template.json").read_text(encoding="utf-8"))
    ed_tpl["rating"] = "A"
    ed_tpl["financial_judgments"]["solvency"] = "**最新资产负债率62.00%**，短期流动性指标尚可，需核实有息负债到期分布。"
    editorial_path = tmp_path / "editorial.json"
    editorial_path.write_text(json.dumps(ed_tpl, ensure_ascii=False, indent=2), encoding="utf-8")

    out_html = tmp_path / "outputs" / "示例科技股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "outputs" / "示例科技股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir,
        output_html=out_html,
        output_xlsx=out_xlsx,
        editorial_path=editorial_path,
        receipt_dir=tmp_path / "receipt",
    )

    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    assert receipt["rating"] == "B"  # capped from A -> B in public_only mode
    assert out_html.exists() and out_html.stat().st_size > 10000
    assert out_xlsx.exists() and out_xlsx.stat().st_size > 5000

    html_text = out_html.read_text(encoding="utf-8")
    assert "**最新资产负债率62.00%**" not in html_text
    assert "最新资产负债率62.00%" in html_text
    assert 'id="decision-conclusion"' in html_text
    assert 'id="financial-dimensions"' in html_text
    assert 'id="risk-map"' in html_text
    assert 'id="fraud-review"' in html_text
    assert 'id="materials-section"' in html_text
    assert "基于行业洞察公开财务与工商风险数据整理" in html_text


def test_dual_source_csv_upload_with_conflict_detection(tmp_path: Path) -> None:
    # Create a user-uploaded CSV with 2024 revenue differing by >1% from MCP public report (12.50亿元 = 125000万元)
    csv_path = tmp_path / "three_statements.csv"
    csv_path.write_text(
        "科目,2023,2024\n"
        "营业收入,100000,138000\n"
        "净利润,12000,15200\n"
        "货币资金,30000,36000\n"
        "应收账款,18000,26000\n"
        "存货,15000,17000\n"
        "流动资产合计,75000,92000\n"
        "资产总计,200000,252000\n"
        "短期借款,20000,24000\n"
        "流动负债合计,52000,66000\n"
        "负债合计,120000,156000\n"
        "所有者权益合计,80000,96000\n"
        "销售商品、提供劳务收到的现金,95000,105000\n"
        "经营活动产生的现金流量净额,11000,9500\n",
        encoding="utf-8",
    )

    work_dir = tmp_path / "work_dual"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())

    result = marketing_collection.run_collection(
        work_dir=work_dir,
        params={
            "company_name": "示例科技股份有限公司",
            "uploaded_files": [str(csv_path)],
        },
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    assert result["scope"]["data_mode"] == "dual_source"
    assert result["summary"]["user_record_count"] >= 20

    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))
    risk_ids = [r["id"] for r in base_fields["risks"]]
    assert "data-dual-source-conflict" in risk_ids

    out_html = tmp_path / "outputs_dual" / "示例科技股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "outputs_dual" / "示例科技股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir,
        output_html=out_html,
        output_xlsx=out_xlsx,
    )
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    assert out_html.exists()
    assert out_xlsx.exists()


def test_compliance_gate_blocks_credit_commitment_and_public_only_rating_a(tmp_path: Path) -> None:
    work_dir = tmp_path / "work_check"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())
    marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司"},
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))

    # Direct check: public_only + rating A must fail compliance gate
    bad_fields = json.loads(json.dumps(base_fields, ensure_ascii=False))
    bad_fields["rating"] = "A"
    fake_html = (
        "<html><head><title>示例科技股份有限公司对公营销财务初筛报告</title></head>"
        '<body><div id="decision-conclusion"></div><div id="financial-dimensions"></div>'
        '<div id="risk-map"></div><div id="fraud-review"></div><div id="materials-section"></div>'
        "<p>建议给予授信并批复额度5000万元，**重点推进**。</p></body></html>"
    )
    res = marketing_checks.run_checks(bad_fields, fake_html)
    assert not res["passed"]
    joined = "\n".join(res["errors"])
    assert "不得评为 A" in joined
    assert "批复额度" in joined
    assert "Markdown 粗体标记" in joined


def test_skill_frontmatter_preserves_display_description() -> None:
    skill_md = (REPO_ROOT / "skills" / "public" / "cecemate-marketing-financial-analysis" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "display_name: 对公营销财务初筛" in skill_md
    assert "display_description: 对公营销场景财务初筛工具" in skill_md
    assert "marketing_submit_collection" in skill_md
    assert "render_marketing.py" in skill_md


def test_live_dev172_ner_shape_primary_and_candidates() -> None:
    # Exact live dev172 shape for "东方财富"
    disp = FakeDispatcher(
        {
            "search_enterprise_by_name": {
                "状态码": "查询成功",
                "企业总数": 3,
                "候选企业数": 2,
                "企业名称": "东方财富信息股份有限公司",
                "企业统一社会信用代码": "913100007714584745",
                "其他候选企业列表": [
                    {"企业名称": "东方财富证券股份有限公司", "企业统一社会信用代码": "91540000710910420Y"},
                    {"企业名称": "上海天天基金销售有限公司", "企业统一社会信用代码": "91310000682253629E"},
                ],
            }
        }
    )
    res = marketing_collection.inspect_scope(disp, "东方财富")
    assert res["status"] == "ambiguous"
    assert res["candidates"][0]["name"] == "东方财富信息股份有限公司"
    assert res["candidates"][0]["credit_code"] == "913100007714584745"
    assert res["candidates"][0]["is_primary"] is True
    assert "推荐" in res["options"][0]
    assert len(res["options"]) == 3

    # Exact full name matches uniquely even when other candidates exist
    res_exact = marketing_collection.inspect_scope(disp, "东方财富信息股份有限公司")
    assert res_exact["status"] == "unique"
    assert res_exact["selected"]["credit_code"] == "913100007714584745"


def test_allow_unverified_still_queries_mcp_and_empty_workbook_renders(tmp_path: Path) -> None:
    # Regression for Bug 2: allow_unverified_entity=True must STILL invoke 14 enterprise MCP tools
    work_dir = tmp_path / "work_unverified"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())
    res = marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司", "allow_unverified_entity": True},
        check_cancel=lambda: None,
        dispatcher=disp,
    )
    assert res["scope"]["data_mode"] == "public_only"
    assert res["summary"]["mcp_ok_count"] >= 10

    # Regression for Bug 3: 0 normalized records (limited_no_financials) must render Excel cleanly
    work_empty = tmp_path / "work_empty"
    work_empty.mkdir()
    disp_empty = FakeDispatcher({})
    res_empty = marketing_collection.run_collection(
        work_dir=work_empty,
        params={"company_name": "空数据测试有限公司", "allow_unverified_entity": True},
        check_cancel=lambda: None,
        dispatcher=disp_empty,
    )
    assert res_empty["scope"]["data_mode"] == "limited_no_financials"
    out_html = tmp_path / "out_empty" / "空数据测试有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "out_empty" / "空数据测试有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(data_dir=work_empty, output_html=out_html, output_xlsx=out_xlsx)
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    assert out_html.exists()
    assert out_xlsx.exists()


def test_bank_institution_rules_direct_decision_and_credit_code_passthrough(tmp_path: Path) -> None:
    import openpyxl

    resps = _sample_mcp_responses("示例商业银行股份有限公司")
    resps["get_enterprise_basic"]["数据"]["行业代码中文"] = "货币金融服务"
    resps["get_enterprise_finance_report"]["数据"]["财务指标"] = [
        {"指标名称": "营业收入", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 150.0}]},
        {"指标名称": "净利润", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 52.0}]},
        {"指标名称": "总资产", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 9000.0}]},
        {"指标名称": "净资产", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 580.0}]},
        {"指标名称": "总负债", "单位": "亿元", "数据": [{"报告年度": "2024", "值": 8420.0}]},
        {"指标名称": "资产负债率", "单位": "%", "数据": [{"报告年度": "2024", "值": 93.56}]},
        {"指标名称": "流动比率", "单位": "倍", "数据": [{"报告年度": "2024", "值": 0.0}]},
        {"指标名称": "速动比率", "单位": "倍", "数据": [{"报告年度": "2024", "值": 0.0}]},
    ]
    resps["get_enterprise_finance_report"]["数据"]["主营构成-当年"] = [
        {"项目名称": "公司银行业务", "主营收入": "95.0亿元", "收入占比": "63.3%"},
        {"项目名称": "零售银行业务", "主营收入": "42.0亿元", "收入占比": "28.0%"},
    ]

    work_dir = tmp_path / "work_bank"
    work_dir.mkdir()
    disp = FakeDispatcher(resps)
    marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例商业银行股份有限公司", "credit_code": "91500000202869177Y"},
        check_cancel=lambda: None,
        dispatcher=disp,
    )

    # 1. Verify credit_code passthrough on supported tools
    basic_calls = [args for alias, args in disp.calls if alias == "get_enterprise_basic"]
    assert basic_calls and basic_calls[0].get("credit_code") == "91500000202869177Y"

    # 2. Verify financial institution avoids industrial high-leverage red alert and 0.00x current ratio
    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))
    risk_ids = [r["id"] for r in base_fields["risks"]]
    assert "debt-bank-regulatory-pending" in risk_ids
    assert "debt-high-leverage-pressure" not in risk_ids
    short_rows = base_fields["financialAnalysis"][0]["sections"][0]["rows"]
    assert short_rows[0]["valueType"] == "text" and "不适用" in short_rows[0]["text"]

    # 3. Verify main_business_breakdown and override_schema present in editorial_input
    ed_in = json.loads((work_dir / "editorial_input.json").read_text(encoding="utf-8"))
    assert ed_in["company"]["is_financial_institution"] is True
    assert len(ed_in["main_business_breakdown"]) == 2
    assert "risk_overrides" in ed_in["override_schema"]

    # 4. Verify direct decisionReason.decision works for rating B without broken concatenation
    ed_tpl = json.loads((work_dir / "editorial.template.json").read_text(encoding="utf-8"))
    ed_tpl["rating"] = "B"
    ed_tpl["decisionReason"] = {"decision": "主体为上市城商行，先补资本充足率与不良率监管指标再推进同业合作。"}
    ed_path = tmp_path / "editorial_bank.json"
    ed_path.write_text(json.dumps(ed_tpl, ensure_ascii=False), encoding="utf-8")

    out_html = tmp_path / "out_bank" / "示例商业银行股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "out_bank" / "示例商业银行股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir, output_html=out_html, output_xlsx=out_xlsx, editorial_path=ed_path
    )
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    html_text = out_html.read_text(encoding="utf-8")
    assert "主体为上市城商行，先补资本充足率与不良率监管指标再推进同业合作。" in html_text
    assert "因已识别" not in html_text

    # 5. Verify Excel 原始三表 original_value & original_unit are populated (not None)
    wb = openpyxl.load_workbook(out_xlsx, data_only=True)
    ws_raw = wb["原始三表"]
    assert ws_raw.cell(2, 6).value is not None  # 原始值
    assert ws_raw.cell(2, 7).value == "亿元"     # 原始单位


def test_multi_section_csv_with_cumulative_headers() -> None:
    matrix = [
        ["资产负债表（单位：万元）", "", ""],
        ["科目", "2024年报", "2025H1累计"],
        ["总资产", "100000", "112000"],
        ["负债合计", "60000", "65000"],
        ["利润表（单位：亿元）", "", ""],
        ["科目", "2024年报", "2025Q1-3累计"],
        ["营业收入", "12.5", "9.8"],
        ["净利润", "1.4", "1.1"],
    ]
    recs = marketing_collection._extract_rows_from_matrix(matrix, "multi.xlsx", "合并三表")
    by_key = {(r["field"], r["period"]): r for r in recs}
    assert by_key[("total_assets", "2024-12-31")]["unit"] == "万元"
    assert by_key[("total_assets", "2025-06-30")]["original_value"] == 112000.0
    assert by_key[("revenue", "2024")]["unit"] == "亿元"
    assert by_key[("revenue", "2025Q1-Q3")]["period_type"] == "cumulative"
    assert by_key[("net_profit", "2025Q1-Q3")]["document_id"].startswith("doc-")


class FakeHydcClient:
    """In-memory mock HYDC client for offline testing."""

    def __init__(self, handler: Any, *, available: bool = True) -> None:
        self._handler = handler
        self.available = available
        self.commands: list[str] = []

    def query(self, command: str) -> Any:
        self.commands.append(command)
        return self._handler(command)


def _sample_hydc_bs(cutoff: str, cash_yi: float, ar_yi: float, ta_yi: float, tl_yi: float, eq_yi: float) -> str:
    return (
        f"### 示例科技(300999) 资产负债表\n\n"
        f"**截止日期**: {cutoff} | **报表类型**: 合并报表 | **调整**: 未调整 | **单位**: 元\n\n"
        f"**📋 资产**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 货币资金 | {cash_yi:.2f} 亿 |\n"
        f"| 应收账款 | {ar_yi:.2f} 亿 |\n"
        f"| 其他应收款(含利息和股利) | 1.25 亿 |\n"
        f"| 其他应收款 | 1.10 亿 |\n"
        f"| 存货 | 3.50 亿 |\n"
        f"| 流动资产合计 | {ta_yi * 0.6:.2f} 亿 |\n"
        f"| 固定资产合计 | 4.80 亿 |\n"
        f"| 在建工程合计 | 8500.00 万 |\n"
        f"| ##非流动资产调整项目 | -2000.00 |\n"
        f"| 资产总计 | {ta_yi:.2f} 亿 |\n\n"
        f"**📋 负债**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 短期借款 | 1.50 亿 |\n"
        f"| 应付账款 | 2.60 亿 |\n"
        f"| 一年内到期的非流动负债 | 5000.00 万 |\n"
        f"| 流动负债合计 | {tl_yi * 0.7:.2f} 亿 |\n"
        f"| 长期借款 | 2.00 亿 |\n"
        f"| 负债合计 | {tl_yi:.2f} 亿 |\n\n"
        f"**📋 所有者权益**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 资本公积 | 2.00 亿 |\n"
        f"| 归属母公司股东权益合计 | {eq_yi - 0.3:.2f} 亿 |\n"
        f"| 所有者权益(或股东权益)合计 | {eq_yi:.2f} 亿 |\n\n"
        f"---\n\n"
        f"### 资产负债表附注\n\n"
        f"**货币资金**\n\n"
        f"| 项目 | 期初余额 | 期末余额 |\n|---|---:|---:|\n"
        f"| 银行存款 | 5.00 亿 | {cash_yi - 0.5:.2f} 亿 |\n"
        f"| 其他货币资金 | 0.40 亿 | 0.50 亿 |\n"
        f"| 合计 | 5.40 亿 | {cash_yi:.2f} 亿 |\n\n"
        f"**应收账款**\n\n"
        f"| 项目 | 期初余额 | 期末余额 |\n|---|---:|---:|\n"
        f"| 1年以内(含1年) | 1.90 亿 | {ar_yi * 0.9:.2f} 亿 |\n"
        f"| 1至2年 | 0.15 亿 | {ar_yi * 0.1:.2f} 亿 |\n"
        f"| 合计 | 2.05 亿 | {ar_yi:.2f} 亿 |\n\n"
        f"**存货**\n\n"
        f"| 项目 | 期初余额 | 期末余额 |\n|---|---:|---:|\n"
        f"| 原材料 | 1.00 亿 | 1.20 亿 |\n"
        f"| 库存商品 | 1.80 亿 | 2.30 亿 |\n"
        f"| 合计 | 2.80 亿 | 3.50 亿 |\n"
    )


def _sample_hydc_is(cutoff: str, rev_yi: float, cost_yi: float, np_yi: float) -> dict[str, Any]:
    return {
        "table": (
            f"### 示例科技(300999) 利润分配表（利润表）\n\n"
            f"**截止日期**: {cutoff} | **报表类型**: 合并报表 | **调整**: 未调整 | **单位**: 元\n\n"
            f"**📋 一、营业总收入**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 一、营业总收入 | {rev_yi:.2f} 亿 |\n"
            f"| 营业收入 | {rev_yi:.2f} 亿 |\n\n"
            f"**📋 二、营业总成本**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 营业成本 | {cost_yi:.2f} 亿 |\n"
            f"| 营业税金及附加 | 1200.00 万 |\n"
            f"| 销售费用 | 0.60 亿 |\n"
            f"| 管理费用 | 0.80 亿 |\n"
            f"| 研发费用 | 0.90 亿 |\n"
            f"| 财务费用 | -1500.00 万 |\n"
            f"|   其中:利息费用 | 1000.00 万 |\n\n"
            f"**📋 三、非经营性净收益**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 投资净收益 | 2000.00 万 |\n"
            f"| 公允价值变动净收益 | 500.00 万 |\n"
            f"| 其他收益 | 1500.00 万 |\n\n"
            f"**📋 六、净利润**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 四、营业利润 | {np_yi * 1.15:.2f} 亿 |\n"
            f"| 五、利润总额 | {np_yi * 1.16:.2f} 亿 |\n"
            f"| 减:所得税费用 | {np_yi * 0.16:.2f} 亿 |\n"
            f"| 六、净利润 | {np_yi:.2f} 亿 |\n"
            f"|   归属于母公司所有者的净利润 | {np_yi * 0.95:.2f} 亿 |\n"
            f"|   少数股东损益 | {np_yi * 0.05:.2f} 亿 |\n\n"
            f"---\n\n### 利润分配表附注\n\n"
            f"**财务费用**\n\n"
            f"| 项目 | 上年同期金额 | 本期金额 |\n|---|---:|---:|\n"
            f"| 减:利息资本化 | 0.05 亿 | 0.08 亿 |\n"
            f"| 利息支出 | 0.12 亿 | 0.10 亿 |\n"
            f"| 合计 | -0.10 亿 | -0.15 亿 |\n\n"
            f"**研发支出**\n\n"
            f"| 项目 | 上年同期金额 | 本期金额 |\n|---|---:|---:|\n"
            f"| 其中:费用化研发支出 | 0.80 亿 | 0.90 亿 |\n"
            f"| 合计 | 0.80 亿 | 0.90 亿 |\n"
        ),
        "pscnCount": 12,
    }


def _sample_hydc_cf(cutoff: str, sales_cash_yi: float, ocf_yi: float, capex_yi: float) -> str:
    return (
        f"### 示例科技(300999) 现金流量表\n\n"
        f"**截止日期**: {cutoff} | **报表类型**: 合并报表 | **调整**: 未调整 | **单位**: 元\n\n"
        f"**📋 一、经营活动产生的现金流量**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 销售商品、提供劳务收到的现金 | {sales_cash_yi:.2f} 亿 |\n"
        f"| 购买商品、接受劳务支付的现金 | {sales_cash_yi * 0.65:.2f} 亿 |\n"
        f"| 经营活动产生的现金流量净额 | {ocf_yi:.2f} 亿 |\n\n"
        f"**📋 二、投资活动产生的现金流量**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 购建固定资产、无形资产和其他长期资产支付的现金 | {capex_yi:.2f} 亿 |\n"
        f"| 投资活动产生的现金流量净额 | {-capex_yi:.2f} 亿 |\n\n"
        f"**📋 三、筹资活动产生的现金流量**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 筹资活动产生的现金流量净额 | -0.20 亿 |\n\n"
        f"**📋 四、汇率变动及现金等价物**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 期末现金及现金等价物余额 | 5.50 亿 |\n\n"
        f"**📋 五、附注(将净利润调节为经营活动现金流量)**\n\n"
        f"| 项目 | 金额 |\n|------|------:|\n"
        f"| 净利润 | 999.00 亿 |\n"
        f"| 加:资产减值准备 | 0.18 亿 |\n"
        f"| 信用减值损失 | 0.06 亿 |\n"
        f"| 固定资产折旧 | 0.45 亿 |\n"
    )


def test_parse_hydc_statements_units_notes_and_priority() -> None:
    bs_recs, bs_meta = marketing_collection.parse_hydc_statement(
        _sample_hydc_bs("2025年12月31日", 6.20, 2.40, 28.00, 14.00, 14.00),
        "balance_sheet",
        company_code="235979",
    )
    assert bs_meta["status"] == "ok"
    assert bs_meta["period"] == "2025-12-31"
    bs_by_field = {r["field"]: r for r in bs_recs}
    # Priority: exact 其他应收款 (1.10亿) beats 其他应收款(含利息和股利) (1.25亿)
    assert bs_by_field["other_receivables"]["value"] == 1.10
    # Priority: 所有者权益(或股东权益)合计 (14.00亿) beats 归属母公司股东权益合计 (13.70亿)
    assert bs_by_field["total_equity"]["value"] == 14.00
    # Unit handling: 万 -> 万元, 亿 -> 亿元
    assert bs_by_field["construction_in_progress"]["value"] == 8500.0
    assert bs_by_field["construction_in_progress"]["unit"] == "万元"
    # Notes section after --- must not overwrite cash (6.20亿)
    assert bs_by_field["cash"]["value"] == 6.20

    is_recs, is_meta = marketing_collection.parse_hydc_statement(
        _sample_hydc_is("2025年12月31日", 15.00, 10.20, 2.10),
        "income_statement",
        company_code="235979",
    )
    assert is_meta["status"] == "ok"
    assert is_meta["period"] == "2025"
    is_by_field = {r["field"]: r for r in is_recs}
    assert is_by_field["revenue"]["value"] == 15.00
    assert is_by_field["taxes_surcharges"]["value"] == 1200.0
    assert is_by_field["taxes_surcharges"]["unit"] == "万元"
    assert is_by_field["investment_income"]["value"] == 2000.0
    assert is_by_field["fair_value_change"]["value"] == 500.0

    cf_recs, cf_meta = marketing_collection.parse_hydc_statement(
        _sample_hydc_cf("2026年09月30日", 12.80, 2.40, 0.80),
        "cash_flow_statement",
        company_code="235979",
    )
    assert cf_meta["period"] == "2026Q1-Q3"
    assert cf_meta["period_type"] == "cumulative"
    cf_by_field = {r["field"]: r for r in cf_recs}
    assert cf_by_field["operating_cash_flow"]["value"] == 2.40
    # Indirect-method notes section (📋 五、附注) must not leak net_profit=999
    assert "net_profit" not in cf_by_field


def test_hydc_full_statements_end_to_end_and_rating_a_unlocked(tmp_path: Path) -> None:
    work_dir = tmp_path / "work_hydc"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())

    def _hydc_handler(cmd: str) -> Any:
        if "queryCompanyID" in cmd:
            return {
                "result": {
                    "list": [
                        {
                            "company_code": "999000",
                            "credit_code": "91310000WRONG00000",
                            "company_name": "示例科技股份有限公司",
                        },
                        {
                            "company_code": "235979",
                            "credit_code": "91310000MA1FL00001",
                            "company_name": "示例科技股份有限公司",
                            "secu_list": ["300999"],
                            "market_list": ["深圳证券交易所"],
                        },
                    ]
                }
            }
        assert "--companycode 235979" in cmd, f"expected exact credit_code match 235979, got: {cmd}"
        if "queryBalanceSheet" in cmd:
            if "--quarter 25Q4" in cmd:
                return _sample_hydc_bs("2025年12月31日", 6.20, 2.40, 28.00, 14.00, 14.00)
            if "--quarter 24Q4" in cmd:
                return _sample_hydc_bs("2024年12月31日", 5.50, 2.10, 25.00, 13.00, 12.00)
            if "--quarter 23Q4" in cmd:
                return _sample_hydc_bs("2023年12月31日", 4.80, 1.80, 20.00, 11.00, 9.00)
            return _sample_hydc_bs("2026年09月30日", 6.80, 2.60, 30.00, 14.50, 15.50)
        if "queryIncomeStatement" in cmd:
            if "--quarter 25Q4" in cmd:
                return _sample_hydc_is("2025年12月31日", 15.00, 10.20, 2.10)
            if "--quarter 24Q4" in cmd:
                return _sample_hydc_is("2024年12月31日", 12.50, 8.60, 1.50)
            if "--quarter 23Q4" in cmd:
                return _sample_hydc_is("2023年12月31日", 10.00, 7.00, 1.20)
            return _sample_hydc_is("2026年09月30日", 12.20, 8.20, 1.75)
        if "queryCashFlowStatement" in cmd:
            if "--quarter 25Q4" in cmd:
                return _sample_hydc_cf("2025年12月31日", 16.00, 2.80, 0.90)
            if "--quarter 24Q4" in cmd:
                return _sample_hydc_cf("2024年12月31日", 13.20, 2.10, 0.80)
            if "--quarter 23Q4" in cmd:
                return _sample_hydc_cf("2023年12月31日", 10.50, 1.60, 0.70)
            return _sample_hydc_cf("2026年09月30日", 12.80, 2.20, 0.65)
        return ""

    hydc = FakeHydcClient(_hydc_handler)
    result = marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司"},
        check_cancel=lambda: None,
        dispatcher=disp,
        hydc_client=hydc,
    )
    assert result["scope"]["data_mode"] == "public_only"
    assert result["scope"]["has_full_public_statements"] is True
    assert result["scope"]["public_statement_source"] == "hydc_full_statements"
    assert result["scope"]["hydc_company_code"] == "235979"
    assert result["summary"]["hydc_record_count"] >= 80

    ed_in = json.loads((work_dir / "editorial_input.json").read_text(encoding="utf-8"))
    assert ed_in["company"]["has_full_statements"] is True
    assert ed_in["company"]["rating_cap"] == "A"

    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))
    assert base_fields["hasFullStatements"] is True
    fin_mat = next(m for m in base_fields["materialCatalog"] if m["id"] == "mat-fin-01")
    assert fin_mat["coverage"] == "partial"
    assert fin_mat["acquisitionChannel"] == "hybrid"

    # Rating A is now allowed when full public 3-statements are collected via HYDC
    ed_tpl = json.loads((work_dir / "editorial.template.json").read_text(encoding="utf-8"))
    ed_tpl["rating"] = "A"
    ed_tpl["decisionReason"] = {"decision": "近三年营收与经营现金流持续增长，杠杆稳健，建议优先首访并推进立项。"}
    ed_path = tmp_path / "editorial_hydc.json"
    ed_path.write_text(json.dumps(ed_tpl, ensure_ascii=False), encoding="utf-8")

    out_html = tmp_path / "out_hydc" / "示例科技股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "out_hydc" / "示例科技股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir, output_html=out_html, output_xlsx=out_xlsx, editorial_path=ed_path
    )
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    assert receipt["rating"] == "A"
    html_text = out_html.read_text(encoding="utf-8")
    assert "HYDC" in html_text

    # Verify HYDC financial notes ("审计附录"/附注) parsed and surfaced into fraud scans, catalog, and editorial_input
    assert ed_in["company"]["has_hydc_notes"] is True
    assert "financial_notes_summary" in ed_in
    assert ed_in["financial_notes_summary"]["cash_breakdown"]["其他货币资金"] == 0.5
    assert ed_in["financial_notes_summary"]["rd_expenditure_breakdown"]["合计"] == 0.9
    assert ed_in["financial_notes_summary"]["cf_indirect_notes"]["资产减值准备"] == 0.18
    asset_mat = next(m for m in base_fields["materialCatalog"] if m["id"] == "mat-asset-01")
    assert asset_mat["coverage"] == "partial"
    assert asset_mat["acquisitionChannel"] == "hybrid"
    scans_by_id = {
        s["id"]: s for g in base_fields["fraudScans"].values() for s in g["scans"]
    }
    assert scans_by_id["fraud-profit-expense-cap"]["status"] == "clear"
    assert scans_by_id["fraud-profit-impairment"]["status"] == "clear"
    assert scans_by_id["fraud-debt-cash-borrowing"]["status"] == "clear"

    # Verify Indicators tab (主要指标) contract: metric_catalog has id/name/period_series & flow_by_period has profit/cash
    assert base_fields["metric_catalog"]
    m0 = base_fields["metric_catalog"][0]
    assert m0["id"] == "revenue" and m0["name"] == "营业收入" and m0["display_unit"] == "亿元"
    assert m0["period_series"], "metric_catalog must populate period_series for report-interactions.js"
    assert base_fields["flow_period_order"]
    latest_flow = base_fields["flow_by_period"][base_fields["flow_period_order"][-1]]
    assert latest_flow["profit"] and latest_flow["profit"]["graph"]["nodes"]
    assert latest_flow["cash"] and latest_flow["cash"]["graph"]["nodes"]


def test_hydc_no_statements_graceful_fallback(tmp_path: Path) -> None:
    work_dir = tmp_path / "work_hydc_empty"
    work_dir.mkdir()
    disp = FakeDispatcher(_sample_mcp_responses())

    def _empty_hydc(cmd: str) -> Any:
        if "queryCompanyID" in cmd:
            return {
                "result": {
                    "list": [
                        {
                            "company_code": "147085961",
                            "credit_code": "91310000MA1FL00001",
                            "company_name": "示例科技股份有限公司",
                        }
                    ]
                }
            }
        return "未找到 CompanyCode=147085961 的资产负债表数据"

    hydc = FakeHydcClient(_empty_hydc)
    result = marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司"},
        check_cancel=lambda: None,
        dispatcher=disp,
        hydc_client=hydc,
    )
    # Only 2 HYDC calls: queryCompanyID + latest balance sheet probe
    assert len(hydc.commands) == 2
    assert result["scope"]["hydc_status"] == "no_statements"
    assert result["scope"]["has_full_public_statements"] is False
    assert result["scope"]["public_statement_source"] == "mcp_summary_only"

    ed_in = json.loads((work_dir / "editorial_input.json").read_text(encoding="utf-8"))
    assert ed_in["company"]["rating_cap"] == "B"


def test_positive_cashflow_period_comparison_fin_inst_and_excel_header(tmp_path: Path) -> None:
    """Regression suite for 4 audit defects:
    1) Positive OCF must not emit cashflow-statement-pending or unknown fraud-profit-ocf-gap.
    2) Interim cumulative period (2026Q1-Q3) must not be compared against full-year (2025).
    3) Financial institution: debt_to_asset_ratio includes 2026Q1-Q3 (from debt_to_assets),
       current_ratio=0.0 placeholder is suppressed, solvency periods are not duplicated.
    4) Excel 多期报表 labels Income Statement as 利润表（年度／累计） for annual/cumulative data.
    """
    from openpyxl import load_workbook

    work_dir = tmp_path / "work_insurer"
    work_dir.mkdir()
    mcp_res = _sample_mcp_responses("示例人寿保险股份有限公司")
    mcp_res["search_enterprise_by_name"]["数据"]["匹配企业"]["统一社会信用代码"] = "9110000071092841XX"
    mcp_res["get_enterprise_basic"]["数据"].update(
        {
            "企业名称": "示例人寿保险股份有限公司",
            "统一社会信用代码": "9110000071092841XX",
            "所属行业": "保险业",
        }
    )
    mcp_res["get_enterprise_finance_report"]["数据"]["财务指标"] = [
        {"指标名称": "营业收入", "单位": "亿元", "数据": [{"报告年度": "2022", "值": 8000.0}, {"报告年度": "2023", "值": 8378.0}, {"报告年度": "2024", "值": 5285.0}, {"报告年度": "2025", "值": 5900.0}]},
        {"指标名称": "净利润", "单位": "亿元", "数据": [{"报告年度": "2022", "值": 320.0}, {"报告年度": "2023", "值": 461.0}, {"报告年度": "2024", "值": 1069.0}, {"报告年度": "2025", "值": 1565.52}]},
        {"指标名称": "资产负债率", "单位": "%", "数据": [{"报告年度": "2022", "值": 89.5}, {"报告年度": "2023", "值": 90.1}, {"报告年度": "2024", "值": 92.0}, {"报告年度": "2025", "值": 91.5}]},
        {"指标名称": "流动比率", "单位": "倍", "数据": [{"报告年度": "2022", "值": 0.0}, {"报告年度": "2023", "值": 0.0}, {"报告年度": "2024", "值": 0.0}, {"报告年度": "2025", "值": 0.0}]},
    ]

    def _insurer_bs(cutoff: str, ta_yi: float, tl_yi: float, te_yi: float) -> str:
        return (
            f"### 示例人寿保险(601628) 资产负债表\n\n"
            f"**截止日期**: {cutoff} | **报表类型**: 合并报表 | **调整**: 未调整 | **单位**: 元\n\n"
            f"**📋 一、资产**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 货币资金 | 110.00 亿 |\n"
            f"| 资产总计 | {ta_yi:.2f} 亿 |\n\n"
            f"**📋 二、负债**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 负债合计 | {tl_yi:.2f} 亿 |\n\n"
            f"**📋 三、所有者权益**\n\n"
            f"| 项目 | 金额 |\n|------|------:|\n"
            f"| 所有者权益(或股东权益)合计 | {te_yi:.2f} 亿 |\n"
        )

    def _insurer_hydc(cmd: str) -> Any:
        if "queryCompanyID" in cmd:
            return {
                "result": {
                    "list": [
                        {
                            "company_code": "100001",
                            "credit_code": "9110000071092841XX",
                            "company_name": "示例人寿保险股份有限公司",
                        }
                    ]
                }
            }
        if "queryBalanceSheet" in cmd:
            if "--report-period 2025Q4" in cmd:
                return _insurer_bs("2025年12月31日", 74000.0, 67710.0, 6290.0)
            if "--report-period 2024Q4" in cmd:
                return _insurer_bs("2024年12月31日", 67000.0, 61640.0, 5360.0)
            if "--report-period 2023Q4" in cmd:
                return _insurer_bs("2023年12月31日", 58000.0, 52258.0, 5742.0)
            return _insurer_bs("2026年09月30日", 80000.0, 73464.0, 6536.0)
        if "queryIncomeStatement" in cmd:
            if "--report-period 2025Q4" in cmd:
                return _sample_hydc_is("2025年12月31日", 5900.0, 4200.0, 1565.52)
            if "--report-period 2024Q4" in cmd:
                return _sample_hydc_is("2024年12月31日", 5285.0, 3900.0, 1069.0)
            if "--report-period 2023Q4" in cmd:
                return _sample_hydc_is("2023年12月31日", 8378.0, 7500.0, 461.0)
            # 2026Q1-Q3 (9 months) is lower than 2025 full year (12 months), must NOT trigger fake drop
            return _sample_hydc_is("2026年09月30日", 4100.0, 3000.0, 913.29)
        if "queryCashFlowStatement" in cmd:
            if "--report-period 2025Q4" in cmd:
                return _sample_hydc_cf("2025年12月31日", 6000.0, 4599.25, 100.0)
            if "--report-period 2024Q4" in cmd:
                return _sample_hydc_cf("2024年12月31日", 5400.0, 3787.95, 90.0)
            if "--report-period 2023Q4" in cmd:
                return _sample_hydc_cf("2023年12月31日", 5000.0, 3843.66, 80.0)
            return _sample_hydc_cf("2026年09月30日", 4200.0, 3949.90, 70.0)
        return ""

    marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例人寿保险股份有限公司", "credit_code": "9110000071092841XX"},
        check_cancel=lambda: None,
        dispatcher=FakeDispatcher(mcp_res),
        hydc_client=FakeHydcClient(_insurer_hydc),
    )
    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))

    # 1) Cashflow contradiction fixed in both eight-dim risks & fraud scans
    risk_ids = {r["id"] for r in base_fields["risks"]}
    assert "cashflow-statement-pending" not in risk_ids
    assert "cashflow-operating-positive" in risk_ids
    scans_by_id = {s["id"]: s for g in base_fields["fraudScans"].values() for s in g["scans"]}
    assert scans_by_id["fraud-profit-ocf-gap"]["status"] == "clear"
    assert "净现比" in scans_by_id["fraud-profit-ocf-gap"]["evidence"]

    # 2) Incomparable 2026Q1-Q3 vs 2025 must NOT trigger profit-decline-or-loss
    assert "profit-decline-or-loss" not in risk_ids
    assert marketing_brief._find_comparable_period_pair({"2024": 100.0, "2025": 60.0, "2026Q1-Q3": 50.0}) == ("2024", 100.0, "2025", 60.0)
    assert marketing_brief._find_comparable_period_pair({"2025Q1-Q3": 100.0, "2025": 150.0, "2026Q1-Q3": 70.0}) == ("2025Q1-Q3", 100.0, "2026Q1-Q3", 70.0)

    # 3) Financial institution: debt_to_asset_ratio has 2026Q1-Q3, current_ratio has no 0.0, solvency periods deduped
    catalog_by_id = {m["id"]: m for m in base_fields["metric_catalog"]}
    dar_series = catalog_by_id["debt_to_asset_ratio"]["period_series"]
    assert "report:2026Q1-Q3" in dar_series
    assert dar_series["report:2026Q1-Q3"]["value"] is not None
    assert abs(dar_series["report:2026Q1-Q3"]["value"] - 0.9183) < 0.001
    cr_vals = [pt["value"] for pt in catalog_by_id["current_ratio"]["values"] if pt["value"] is not None]
    assert cr_vals == [], f"Financial institution current_ratio must suppress 0.0 placeholder, got {cr_vals}"
    assert "金融机构" in catalog_by_id["current_ratio"]["reading"]

    solvency = next(d for d in base_fields["financialAnalysis"] if d["id"] == "solvency")
    long_rows = next(s["rows"] for s in solvency["sections"] if s["id"] == "long_term")
    dar_row = next(r for r in long_rows if r["name"] == "资产负债率")
    assert "2026-09-30" in dar_row["values"]
    assert "2022-12-31" in dar_row["values"]
    assert "2022" not in dar_row["values"], "Instant backfill keys must normalize YYYY -> YYYY-12-31"

    # 4) Excel 多期报表 Income Statement header must be 利润表（年度／累计）
    ed = json.loads((work_dir / "editorial.template.json").read_text(encoding="utf-8"))
    ed["rating"] = "A"
    ed_path = work_dir / "editorial.json"
    ed_path.write_text(json.dumps(ed, ensure_ascii=False, indent=2), encoding="utf-8")
    out_html = tmp_path / "out_insurer" / "示例人寿保险股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "out_insurer" / "示例人寿保险股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir, output_html=out_html, output_xlsx=out_xlsx, editorial_path=ed_path
    )
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    wb = load_workbook(out_xlsx, read_only=True)
    multi_a_col = [row[0] for row in wb["多期报表"].iter_rows(values_only=True) if row and row[0]]
    assert "利润表（年度／累计）" in multi_a_col
    assert "利润表（单季）" not in multi_a_col


def test_hydc_quarterly_collection_single_quarter_derivation_and_fraud_spike(tmp_path: Path) -> None:
    """Verify 3Y(12Q) + current-year YTD quarterly HYDC collection and all downstream consumers."""
    # 1) Quarter planner: mid-year Q3 -> 15 quarters (26Q3..26Q1 + 25Q4..23Q1); annual Q4 -> 12 quarters
    q_mid = marketing_collection._plan_hydc_quarters(2026, 9)
    assert len(q_mid) == 15
    assert q_mid[:3] == ["26Q3", "26Q2", "26Q1"]
    assert q_mid[-4:] == ["23Q4", "23Q3", "23Q2", "23Q1"]
    q_ann = marketing_collection._plan_hydc_quarters(2025, 12)
    assert len(q_ann) == 12
    assert q_ann[0] == "25Q4" and q_ann[-1] == "23Q1"

    # 2) Full 15-quarter HYDC mock
    work_dir = tmp_path / "work_quarterly"
    work_dir.mkdir()
    q_dates = {"1": "03月31日", "2": "06月30日", "3": "09月30日", "4": "12月31日"}
    # Cumulative revenue ratios across Q1/Q2/Q3/Q4: 22%, 48%, 74%, 100% (balanced -> Q4=26% < 45%)
    cum_share = {"1": 0.22, "2": 0.48, "3": 0.74, "4": 1.00}
    yr_rev = {2023: 100.0, 2024: 120.0, 2025: 150.0, 2026: 160.0}

    def _quarterly_hydc(cmd: str) -> Any:
        if "queryCompanyID" in cmd:
            return {
                "result": {
                    "list": [
                        {
                            "company_code": "235979",
                            "credit_code": "91310000MA1FL00001",
                            "company_name": "示例科技股份有限公司",
                        }
                    ]
                }
            }
        import re as _re

        m = _re.search(r"--quarter (\d{2})Q([1-4])", cmd)
        yr = 2000 + int(m.group(1)) if m else 2026
        q = m.group(2) if m else "3"
        cutoff = f"{yr}年{q_dates[q]}"
        r_val = round(yr_rev[yr] * cum_share[q], 2)
        c_val = round(r_val * 0.68, 2)
        np_val = round(r_val * 0.14, 2)
        ocf_val = round(r_val * 0.16, 2)
        if "queryBalanceSheet" in cmd:
            return _sample_hydc_bs(cutoff, 20.0, 8.0, 100.0 + (yr - 2023) * 15.0, 50.0, 50.0 + (yr - 2023) * 15.0)
        if "queryIncomeStatement" in cmd:
            return _sample_hydc_is(cutoff, r_val, c_val, np_val)
        if "queryCashFlowStatement" in cmd:
            return _sample_hydc_cf(cutoff, round(r_val * 1.05, 2), ocf_val, 3.0)
        return ""

    marketing_collection.run_collection(
        work_dir=work_dir,
        params={"company_name": "示例科技股份有限公司", "credit_code": "91310000MA1FL00001"},
        check_cancel=lambda: None,
        dispatcher=FakeDispatcher(_sample_mcp_responses()),
        hydc_client=FakeHydcClient(_quarterly_hydc),
    )
    base_fields = json.loads((work_dir / "base_fields.json").read_text(encoding="utf-8"))
    ed_in = json.loads((work_dir / "editorial_input.json").read_text(encoding="utf-8"))

    # A) Indicators tab: both report & single-quarter (Q1..Q4) populated with exact derived math
    catalog_by_id = {m["id"]: m for m in base_fields["metric_catalog"]}
    rev_ps = catalog_by_id["revenue"]["period_series"]
    assert "quarter:2025Q1" in rev_ps and "quarter:2025Q2" in rev_ps
    assert "quarter:2025Q3" in rev_ps and "quarter:2025Q4" in rev_ps
    assert "quarter:2026Q1" in rev_ps and "quarter:2026Q2" in rev_ps and "quarter:2026Q3" in rev_ps
    assert abs(rev_ps["quarter:2025Q1"]["value"] - 33.0) < 0.05  # 150 * 0.22
    assert abs(rev_ps["quarter:2025Q2"]["value"] - 39.0) < 0.05  # 150 * (0.48 - 0.22)
    assert abs(rev_ps["quarter:2025Q3"]["value"] - 39.0) < 0.05  # 150 * (0.74 - 0.48)
    assert abs(rev_ps["quarter:2025Q4"]["value"] - 39.0) < 0.05  # 150 * (1.00 - 0.74)
    # Stock metrics also have quarter-end entries for clustered quarter mode
    assert "quarter:2025Q3" in catalog_by_id["debt_to_asset_ratio"]["period_series"]
    assert "quarter:2026Q3" in catalog_by_id["total_assets"]["period_series"]

    # B) Fraud scan R5 (fraud-rev-quarter-spike) is now evaluated instead of unknown
    scans_by_id = {s["id"]: s for g in base_fields["fraudScans"].values() for s in g["scans"]}
    assert scans_by_id["fraud-rev-quarter-spike"]["status"] == "clear"
    assert "2025年" in scans_by_id["fraud-rev-quarter-spike"]["evidence"]
    assert "Q4" in scans_by_id["fraud-rev-quarter-spike"]["evidence"]

    # C) Sankey & statementTables retain all 15 quarterly periods, while summary & editorial_input stay compact
    assert len(base_fields["statementTables"]["is"]["periods"]) >= 15
    assert len(base_fields["flow_period_order"]) >= 15
    ed_periods = [r["period"] for r in ed_in["financial_series"]]
    assert len(ed_periods) <= 6
    assert "2023" in ed_periods and "2025" in ed_periods and "2026Q1-Q3" in ed_periods and "2025Q1-Q3" in ed_periods
    profit_dim = next(d for d in base_fields["financialAnalysis"] if d["id"] == "profitability")
    rev_row = next(r for r in profit_dim["rows"] if r["name"] == "营业收入")
    assert len(rev_row["values"]) <= 6

    # D) 4 upgraded fraud scans are evaluated (not unknown), leaving only truly offline items unknown
    assert scans_by_id["fraud-profit-margin-anomaly"]["status"] == "clear"
    assert scans_by_id["fraud-profit-nonrecurring"]["status"] in ("clear", "attention")
    assert scans_by_id["fraud-debt-maturity-cliff"]["status"] in ("clear", "attention")
    assert scans_by_id["fraud-debt-other-ar-ap"]["status"] in ("clear", "attention")
    unknown_ids = {s["id"] for s in scans_by_id.values() if s["status"] == "unknown"}
    assert unknown_ids == {"fraud-rev-tax-invoice", "fraud-rev-physical-match", "fraud-debt-pledge"}

    # E) calculate_indicators.py now computes quarterly YoY receivables_growth & annual turnover days
    metrics_data = json.loads((work_dir / "metrics.json").read_text(encoding="utf-8"))
    metric_ids_by_period = {(m["metric_id"], m["period"]) for m in metrics_data["metrics"]}
    assert ("revenue_growth", "2026Q1") in metric_ids_by_period
    assert ("revenue_growth", "2026Q1-Q3") in metric_ids_by_period
    assert ("receivables_growth", "2026Q1-Q3") in metric_ids_by_period
    assert ("receivable_turnover_days", "2025") in metric_ids_by_period
    assert ("inventory_turnover_days", "2025") in metric_ids_by_period

    # F) Supply-chain tiny-sample sanity check catches 1-record 2.9万元 & 2-customer 100% distortion
    sc_tiny = {
        "集中度": {"客户前五大占比": "100%"},
        "客户": [{"名称": "某机构", "金额（万元）": "2.9", "占比": "100%"}],
    }
    ok_tiny, reason_tiny = marketing_brief._is_supply_chain_concentration_credible(sc_tiny, 1.0, {"2025": 60.0})
    assert ok_tiny is False and "抽样口径残缺" in reason_tiny
    sc_two = {
        "集中度": {"客户前五大占比": "100%"},
        "客户": [{"名称": "客户A"}, {"名称": "客户B"}],
    }
    ok_two, reason_two = marketing_brief._is_supply_chain_concentration_credible(sc_two, 1.0, {"2025": 1000.0})
    assert ok_two is False and "抽样口径残缺" in reason_two
    # Genuine concentration (3.5亿 / 12.5亿 = 28%) remains credible
    sc_real = _sample_mcp_responses()["get_enterprise_supply_chain"]["数据"]
    ok_real, _ = marketing_brief._is_supply_chain_concentration_credible(sc_real, 0.562, {"2024": 12.5})
    assert ok_real is True

    # G) Eight-dim healthy dimensions emit normal/green instead of pending/unknown
    risks_by_dim = {r["dimension"]: r for r in base_fields["risks"]}
    for dim in ("data", "operations", "debt", "profit", "cashflow"):
        assert risks_by_dim[dim]["conclusionStatus"] == "normal", f"{dim} should be normal, got {risks_by_dim[dim]}"
        assert risks_by_dim[dim]["level"] == "green"
    assert "缺乏账龄结构" not in risks_by_dim["operations"]["conclusion"]
    assert "公开附注已披露" in risks_by_dim["operations"]["conclusion"]

    # H) Specialty-note not_calculable items are only emitted for annual periods (no quarterly spam)
    rd_nc_periods = [x["period"] for x in metrics_data["not_calculable"] if x["metric_id"] == "rd_capitalization_rate"]
    assert all(len(p) == 4 and p.isdigit() for p in rd_nc_periods)

    # I) Rendered HTML shows 未见异常 for healthy dimensions and 公开数据口径 instead of 用户上传
    ed = json.loads((work_dir / "editorial.template.json").read_text(encoding="utf-8"))
    ed["rating"] = "A"
    ed_path = work_dir / "editorial.json"
    ed_path.write_text(json.dumps(ed, ensure_ascii=False, indent=2), encoding="utf-8")
    out_html = tmp_path / "out_q" / "示例科技股份有限公司对公营销财务初筛报告.html"
    out_xlsx = tmp_path / "out_q" / "示例科技股份有限公司财务分析与首访核查总表.xlsx"
    receipt = render_marketing.render_all(
        data_dir=work_dir, output_html=out_html, output_xlsx=out_xlsx, editorial_path=ed_path
    )
    assert receipt["status"] == "ready", receipt["checks"]["errors"]
    html_text = out_html.read_text(encoding="utf-8")
    assert "未见异常" in html_text
    assert "基于行业洞察（含 HYDC 公开合并三表）" in html_text
    assert "用户上传《行业洞察" not in html_text
    # Risk overview pending section must stay synced with eight-dim pending & fraud unknown items
    expected_map_pending = sum(1 for r in base_fields["risks"] if r["kind"] == "pending")
    expected_fraud_unknown = sum(1 for s in scans_by_id.values() if s["status"] == "unknown")
    assert expected_map_pending >= 1
    assert f"待判断<span>{expected_map_pending}项摘要</span>" in html_text
    assert f"待判断<span>{expected_fraud_unknown}项摘要</span>" in html_text


def test_multiformat_uploads_inspect_hydc_priority_and_strict_conflicts(tmp_path: Path) -> None:
    """Verify .pdf (text/scanned), .docx, .jpg, .zip parsing, inspect_uploads.py, HYDC priority, and strict same-period conflicts."""
    import zipfile
    import fitz
    from docx import Document
    import inspect_uploads

    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir()

    # 1) Create a text PDF with a financial table + audit opinion note (using builtin CJK font or ASCII/Chinese via fitz)
    text_pdf = uploads_dir / "demo_2025_report.pdf"
    doc = fitz.open()
    p1 = doc.new_page()
    # Use china-s builtin CJK font so PyMuPDF extracts Chinese cleanly offline
    p1.insert_text(
        (50, 60),
        "合并利润表  单位：万元\n"
        "项目        2025年        2024年\n"
        "营业收入    1650000       1200000\n"
        "净利润      210000        168000\n"
        "审计报告：天职国际会计师事务所出具了标准无保留意见审计报告。\n"
        "前五名客户销售额合计34673万元，占年度销售总额6.34%。\n",
        fontname="china-s",
        fontsize=11,
    )
    doc.save(str(text_pdf))
    doc.close()

    # 2) Create a scanned (blank-text) PDF + dummy .jpg image
    scanned_pdf = uploads_dir / "scanned_audit.pdf"
    sdoc = fitz.open()
    sdoc.new_page()
    sdoc.save(str(scanned_pdf))
    sdoc.close()

    jpg_file = uploads_dir / "balance_sheet_photo.jpg"
    jpg_file.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 32)

    # 3) Create a .docx with a financial table + note paragraph
    docx_file = uploads_dir / "demo_financials.docx"
    wdoc = Document()
    wdoc.add_paragraph("审计报告说明：天职国际出具标准无保留意见。扣除非经常性损益后净利润为18.5亿元。")
    tbl = wdoc.add_table(rows=3, cols=3)
    tbl.rows[0].cells[0].text = "项目（单位：亿元）"
    tbl.rows[0].cells[1].text = "2025"
    tbl.rows[0].cells[2].text = "2024"
    tbl.rows[1].cells[0].text = "营业收入"
    tbl.rows[1].cells[1].text = "165.0"
    tbl.rows[1].cells[2].text = "120.0"
    tbl.rows[2].cells[0].text = "净利润"
    tbl.rows[2].cells[1].text = "21.0"
    tbl.rows[2].cells[2].text = "16.8"
    wdoc.save(str(docx_file))

    # 4) Create a .zip containing a CSV
    zip_file = uploads_dir / "bundle.zip"
    with zipfile.ZipFile(zip_file, "w") as zf:
        zf.writestr("bs.csv", "项目（单位：亿元）,2025-12-31\n资产总计,200.0\n负债合计,90.0\n")

    # A) inspect_uploads.py classification + scanned PDF PNG preview rendering
    render_dir = tmp_path / "vision_pages"
    inspected = inspect_uploads.inspect_files(
        [str(text_pdf), str(scanned_pdf), str(jpg_file), str(docx_file), str(zip_file)],
        render_dir=render_dir,
    )
    direct_fmts = {x["format"] for x in inspected["direct_parse"]}
    assert {"pdf_text", "docx", "zip"}.issubset(direct_fmts)
    vision_kinds = {x["kind"] for x in inspected["needs_vision"]}
    assert vision_kinds == {"scanned_pdf", "image"}
    scanned_entry = next(x for x in inspected["needs_vision"] if x["kind"] == "scanned_pdf")
    assert scanned_entry["pages"] and Path(scanned_entry["pages"][0]).is_file()

    # B) Multi-format parser extracts records & notes from text PDF, DOCX, ZIP and flags scanned/jpg
    recs, inv, notes = marketing_collection.parse_user_financial_inputs_with_notes(
        [str(text_pdf), str(scanned_pdf), str(jpg_file), str(docx_file), str(zip_file)],
        None,
        tmp_path,
    )
    inv_by_name = {u["name"]: u for u in inv}
    assert inv_by_name["demo_2025_report.pdf"]["status"] == "parsed"
    assert inv_by_name["demo_2025_report.pdf"]["record_count"] >= 2
    assert inv_by_name["demo_financials.docx"]["status"] == "parsed"
    assert inv_by_name["demo_financials.docx"]["record_count"] >= 2
    assert inv_by_name["bundle.zip/bs.csv"]["status"] == "parsed"
    assert inv_by_name["scanned_audit.pdf"]["status"] == "needs_vision_extraction"
    assert inv_by_name["balance_sheet_photo.jpg"]["status"] == "needs_vision_extraction"
    assert any("标准无保留意见" in n["excerpt"] for n in notes)

    # C) HYDC priority merge + strict same-period conflict detection (no fake annual vs quarterly conflict!)
    hydc_recs = [
        {"field": "revenue", "period": "2025Q1", "period_type": "single_quarter", "value": 33.0, "unit": "亿元", "scope": "consolidated", "source_type": "public_annual_report", "source_location": "HYDC/2025Q1"},
        {"field": "revenue", "period": "2025Q1-Q2", "period_type": "cumulative", "value": 72.0, "unit": "亿元", "scope": "consolidated", "source_type": "public_annual_report", "source_location": "HYDC/2025Q1-Q2"},
        {"field": "revenue", "period": "2025", "period_type": "annual", "value": 150.0, "unit": "亿元", "scope": "consolidated", "source_type": "public_annual_report", "source_location": "HYDC/2025"},
    ]
    user_recs = [
        {"field": "revenue", "period": "2025", "period_type": "annual", "value": 165.0, "unit": "亿元", "scope": "consolidated", "source_type": "user_upload", "source_location": "demo_financials.docx"},
        {"field": "revenue", "period": "2022", "period_type": "annual", "value": 95.0, "unit": "亿元", "scope": "consolidated", "source_type": "user_upload", "source_location": "demo_financials.docx"},
    ]
    conflicts = marketing_brief._detect_dual_source_conflicts(user_recs, hydc_recs, prefer_hydc=True)
    # Exactly 1 conflict (2025 vs 2025), NOT 3 fake conflicts against 2025Q1 / 2025Q1-Q2!
    assert len(conflicts) == 1
    assert conflicts[0]["period"] == "2025"
    assert conflicts[0]["primary_source"] == "hydc"

    merged = marketing_brief._merge_records_for_normalization(user_recs, hydc_recs, hydc_records=hydc_recs)
    by_p = {r["period"]: r for r in merged if r["field"] == "revenue"}
    assert by_p["2025"]["value"] == 150.0  # HYDC wins on overlap!
    assert by_p["2022"]["value"] == 95.0   # User upload fills uncovered 2022!







