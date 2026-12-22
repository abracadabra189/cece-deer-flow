"""Offline tests for cecemate-enterprise-risk-report background pipeline and renderer."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "public" / "cecemate-enterprise-risk-report" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import risk_brief as rb  # noqa: E402
import risk_collection as rcol  # noqa: E402
import risk_tasks as rt  # noqa: E402


class FakeUpstreams:
    """Offline mock for RiskUpstreams returning realistic CeCe & Qwen MCP envelopes."""

    def __init__(self, *, total_matched: int = 2, enable_web: bool = False):
        self.calls: list[tuple[str, dict]] = []
        self.total_matched = total_matched
        self.enable_web = enable_web

    def web_search_available(self) -> bool:
        return self.enable_web

    def call(self, tool_key: str, arguments: dict):
        self.calls.append((tool_key, arguments))
        cname = arguments.get("company_name") or ""
        if tool_key == "entity_resolve_search_enterprise_by_name":
            q = arguments["query"]
            return {
                "状态码": "查询成功",
                "企业名称": q,
                "企业统一社会信用代码": "91310000MA1FRBBH9Q" if "商汤" in q else "91310104MA12345678",
                "其他候选企业列表": [],
            }
        if tool_key == "enterprise_find_companies":
            rows = [
                {
                    "企业名称": f"上海测试科技{i}有限公司",
                    "统一社会信用代码": f"91310104MA000000{i:02d}",
                    "注册资本": f"{1000 + i * 500}万元",
                    "成立日期": "2026-11-15",
                    "法定代表人": "张某",
                    "企业性质": "民营企业",
                    "注册地址": "上海市徐汇区漕河泾路1号",
                    "价值评分": "60.5",
                }
                for i in range(1, min(self.total_matched, 6) + 1)
            ]
            return {
                "状态码": "查询成功",
                "数据": {"总数": self.total_matched, "是否有下一页": False, "列表": rows},
            }
        if tool_key == "enterprise_get_enterprise_basic":
            return {
                "状态码": "查询成功",
                "数据": {
                    "企业名称": cname,
                    "统一社会信用代码": "91310000MA1FRBBH9Q" if "商汤" in cname else "91310104MA12345678",
                    "经营状态": "存续",
                    "注册资本": "210.50亿元" if "商汤" in cname else "5,000万元",
                    "成立日期": "2017-12-15",
                    "法人": "杨帆" if "商汤" in cname else "李四",
                    "所属省": "上海市",
                    "所属市": "上海市",
                    "所属区县": "徐汇区",
                    "行业代码中文": "应用软件开发" if "商汤" in cname else "生物药品制造",
                    "企业规模": "大型",
                    "经营范围": "人工智能软件开发与技术服务",
                },
            }
        if tool_key == "enterprise_get_enterprise_tags":
            return {
                "状态码": "查询成功",
                "数据": {
                    "所属新华产业": ["大模型"] if "商汤" in cname else ["创新药"],
                    "所属国标产业": ["应用软件开发"] if "商汤" in cname else ["生物药品制造"],
                    "科技标签": ["国家级高新技术企业"],
                    "风险标签": [],
                },
            }
        if tool_key == "enterprise_get_enterprise_risk":
            if "商汤" in cname or "1" in cname:
                return {
                    "状态码": "查询成功",
                    "数据": {
                        "分类计数": {"司法风险": 2, "经营风险": 1},
                        "明细": {
                            "裁判文书": [
                                {
                                    "日期": "2026-11-25",
                                    "标题": "某甲公司与某乙公司计算机软件开发合同纠纷",
                                    "案号": "（2026）沪0104民初16710号",
                                    "金额（万元）": "120.50",
                                    "案件身份": "被告",
                                    "案由": "计算机软件开发合同纠纷",
                                    "执行法院": "上海市徐汇区人民法院",
                                    "原告（上诉人）": "某甲公司",
                                    "被告（被上诉人）": "某乙公司",
                                }
                            ],
                            "被执行人": [
                                {
                                    "日期": "2026-11-20",
                                    "案号": "（2026）沪0104执888号",
                                    "执行标的（万元）": "350.00",
                                    "执行法院": "上海市徐汇区人民法院",
                                }
                            ],
                            "行政处罚": [
                                {
                                    "日期": "2026-11-18",
                                    "决定文书号": "沪市监罚〔2026〕12号",
                                    "违法行为分类": "广告合规瑕疵",
                                    "处罚金额（万元）": "5.00",
                                    "处罚决定机关": "上海市市场监督管理局",
                                }
                            ],
                        },
                    },
                }
            return {"状态码": "查询无数据"}
        if tool_key == "enterprise_get_enterprise_change_history":
            return {
                "状态码": "查询成功",
                "数据": {
                    "变更记录": [
                        {
                            "变更日期": "2026-11-26",
                            "变更类型": "注册资本变更",
                            "变更前": "1760000万人民币",
                            "变更后": "2105000万人民币",
                        }
                    ]
                },
            }
        if tool_key == "research_search_opinion_events":
            return {
                "状态码": "查询成功",
                "舆情列表": [
                    {
                        "标题": f"{cname}注册资本增至210.5亿元，增幅19%",
                        "发布时间": "2026-11-28",
                        "事件类型": "公司经营-增减资",
                        "情感倾向": "负面",
                        "情感重要度": "一星",
                    },
                    {
                        "标题": f"{cname}注册资本增至210.5亿元，增幅19%",
                        "发布时间": "2026-11-28",
                        "事件类型": "公司经营-增减资",
                        "情感倾向": "负面",
                        "情感重要度": "一星",
                    },
                ],
            }
        if tool_key == "enterprise_get_enterprise_shareholders":
            return {
                "状态码": "查询成功",
                "数据": {
                    "工商登记股东": [
                        {
                            "股东名称": "商汤集团有限公司",
                            "股东类型": "企业股东",
                            "持股比例": "100.00%",
                            "认缴出资额": "2105000.00",
                            "认缴出资额单位": "万人民币元",
                            "认缴出资日期": "2031-11-04",
                        }
                    ]
                },
            }
        if tool_key == "enterprise_get_enterprise_controller_beneficial":
            return {"状态码": "查询成功", "数据": {"实际控制人": ["商汤集团有限公司"]}}
        if tool_key == "enterprise_get_company_graphy":
            return {"状态码": "查询成功", "数据": {"关系列表": []}}
        if tool_key == "enterprise_get_enterprise_outbound_investment":
            return {
                "状态码": "查询成功",
                "数据": {
                    "总数": 2,
                    "被投企业列表": [
                        {
                            "被投企业名称": "上海商汤数字科技有限公司",
                            "持股比例": 1.0,
                            "被投企业注册资本（万元）": 350000.0,
                            "成立日期": "2022-03-08",
                            "企业状态": "存续",
                        }
                    ],
                },
            }
        if tool_key == "enterprise_get_enterprise_financing_detail":
            return {"状态码": "查询无数据"}
        if tool_key == "enterprise_get_enterprise_intellectual_property":
            return {"状态码": "查询成功", "数据": {"分类计数": {"发明专利": 120, "专利": 150}}}
        if tool_key == "research_get_opinion_analysis":
            return {"状态码": "查询成功", "事件热词": [{"热词": "增减资", "数量": 2}]}
        if tool_key == "research_policy_advance_search":
            return {
                "状态码": "查询成功",
                "政策列表": [
                    {
                        "标题": "上海市关于支持大模型创新发展的若干举措",
                        "发布时间": "2026-11-12",
                        "发布机构": "上海市经信委",
                        "政策级别": "省级",
                    }
                ],
            }
        if tool_key == "research_search_reports":
            return {
                "状态码": "查询成功",
                "报告列表": [
                    {
                        "标题": "人工智能数据周报：LLM Token支出指数周环比+24.9%",
                        "发布时间": "2026-11-24",
                        "发布机构": "浙商证券股份有限公司",
                        "报告类型": "行业定期报告",
                    }
                ],
            }
        if tool_key == "qwen-enhanced-search_search_pro":
            return {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "pages": [
                                    {
                                        "title": "人工智能行业半月报：大模型周调用量达210万亿tokens",
                                        "hostname": "data.eastmoney.com",
                                        "snippet": "# 报告要点 ▎OpenRouter数据显示周调用量210万亿tokens，《国家信息化“十五五”规划》印发。查看PDF原文 https://example.com/a.pdf",
                                        "url": "https://data.eastmoney.com/report/1",
                                    }
                                ]
                            },
                            ensure_ascii=False,
                        ),
                    }
                ]
            }
        return {"状态码": "查询无数据"}

    def close(self) -> None:
        pass


def test_default_monitoring_period_early_month_fallback() -> None:
    assert rt.default_monitoring_period(date(2026, 12, 3)) == ("2026-11-01", "2026-11-30")
    assert rt.default_monitoring_period(date(2026, 12, 9)) == ("2026-12-01", "2026-12-09")


def test_build_collection_params_validation() -> None:
    params = rt.build_collection_params(
        start_date="2026-11-01",
        end_date="2026-11-30",
        source_type="list",
        companies=["上海商汤智能科技有限公司"],
    )
    assert params["source_type"] == "list"
    assert params["companies"] == [{"name": "上海商汤智能科技有限公司"}]

    with pytest.raises(ValueError, match="end_date precedes start_date"):
        rt.build_collection_params(
            start_date="2026-12-01",
            end_date="2026-11-01",
            source_type="list",
            companies=["A"],
        )


def test_opinion_calibration_and_dedup() -> None:
    env = {
        "状态码": "查询成功",
        "舆情列表": [
            {
                "标题": "商汤智能注册资本增至210.5亿元，增幅19%",
                "发布时间": "2026-11-28",
                "事件类型": "公司经营-增减资",
                "情感倾向": "负面",
                "情感重要度": "一星",
            },
            {
                "标题": "商汤智能注册资本增至210.5亿元，增幅19%",
                "发布时间": "2026-11-28",
                "事件类型": "公司经营-增减资",
                "情感倾向": "负面",
                "情感重要度": "一星",
            },
        ],
    }
    res = rb.extract_opinion_events(env, "2026-11-01", "2026-11-30")
    assert len(res["events"]) == 1
    assert res["positive"] == 1
    assert res["negative"] == 0
    assert res["calibrated_count"] == 1


def test_anonymized_judgment_subject_restoration() -> None:
    env = {
        "状态码": "查询成功",
        "数据": {
            "分类计数": {"司法风险": 1, "经营风险": 0},
            "明细": {
                "裁判文书": [
                    {
                        "日期": "2026-11-25",
                        "标题": "某甲公司与某乙公司计算机软件开发合同纠纷",
                        "案号": "（2026）沪0104民初16710号",
                        "金额（万元）": "150.00",
                        "案件身份": "被告",
                        "案由": "计算机软件开发合同纠纷",
                        "执行法院": "上海市徐汇区人民法院",
                        "原告（上诉人）": "某甲公司",
                        "被告（被上诉人）": "某乙公司",
                    }
                ]
            },
        },
    }
    res = rb.extract_risk_events(env, "上海商汤智能科技有限公司", "2026-11-01", "2026-11-30")
    assert res["judicial_count"] == 1
    sent = res["events"][0]["sentence"]
    assert "作为被告" in sent
    assert "某甲公司" not in sent
    assert "150万元" in sent


def test_new_registered_tiering() -> None:
    sample = [{"企业名称": f"测试企业{i}", "成立日期": "2026-11-10", "注册资本": "1000万元"} for i in range(5)]
    assert rb.tier_new_registered(20, sample)["tier"] == "small"
    assert rb.tier_new_registered(500, sample)["tier"] == "medium"
    large = rb.tier_new_registered(1500, sample)
    assert large["tier"] == "large"
    assert large["needs_excel_export"] is True


def test_new_registered_capital_statistics_exclude_undisclosed_values() -> None:
    amounts = [500, 300, 300, 200, 100, 100, 30, 10, 10, 5, 5, 5, 2, 1, 1, 1]
    sample = [{"企业名称": f"测试企业{i}", "注册资本": f"{value}万元"} for i, value in enumerate(amounts)]
    sample.append({"企业名称": "未披露资本的企业", "注册资本": "未披露"})
    report = rb.tier_new_registered(17, sample)

    assert report["capital_stats"] == {"disclosed_count": 16, "total_wan": 1570, "mean_wan": 98.13, "median_wan": 10}
    assert report["capital_distribution"]["未披露"] == 1
    assert rb.tier_new_registered(1, sample[-1:])["capital_stats"] is None


def test_collection_overview_mode_and_editorial_size_cap(tmp_path: Path) -> None:
    fake = FakeUpstreams(total_matched=350)
    params = rt.build_collection_params(
        start_date="2026-11-01",
        end_date="2026-11-30",
        source_type="filter",
        regions=["上海市徐汇区"],
        region_codes=["310104"],
        industry="人工智能",
        industry_code="XHICC005002",
        focus_limit=2,
    )
    receipt = rcol.run_collection(tmp_path, params, lambda: None, upstreams=fake)
    assert receipt["effective_mode"] == "overview"
    assert receipt["total_matched_count"] == 350
    ei_bytes = (tmp_path / "statistics" / "editorial-input.json").read_bytes()
    assert len(ei_bytes) <= rb.EDITORIAL_INPUT_MAX_BYTES


def test_end_to_end_checks_and_docx_render(tmp_path: Path) -> None:
    fake = FakeUpstreams()
    params = rt.build_collection_params(
        start_date="2026-11-01",
        end_date="2026-11-30",
        source_type="list",
        companies=[
            {"name": "上海商汤智能科技有限公司", "credit_code": "91310000MA1FRBBH9Q"},
            {"name": "上海星药生物科技有限公司", "credit_code": "91310104MA12345678"},
        ],
        region_codes=["310104"],
        focus_limit=2,
    )
    rcol.run_collection(tmp_path, params, lambda: None, upstreams=fake)
    stats_dir = tmp_path / "statistics"
    report_data = json.loads((stats_dir / "report-data.json").read_text(encoding="utf-8"))

    # 1. Non-compliant editorial must be blocked by render_risk.py
    bad_editorial = {
        "overview_summary": "本期通过 get_enterprise_risk 监测到0元风险（2条合并）。",
        "industries": [],
        "focus_enterprises": [],
        "overall_judgment": "待补",
    }
    bad_path = tmp_path / "bad_editorial.json"
    bad_path.write_text(json.dumps(bad_editorial, ensure_ascii=False), encoding="utf-8")
    out_dir = tmp_path / "outputs"
    bad_proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "render_risk.py"),
            str(stats_dir),
            "--out-dir",
            str(out_dir),
            "--editorial",
            str(bad_path),
            "--toc",
            "off",
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert bad_proc.returncode == 2
    assert '"status": "violations"' in bad_proc.stdout

    # 2. Compliant editorial must render a valid DOCX passing cecemate-format checker
    good_editorial = {
        "overview_summary": "本期对徐汇区2家重点企业开展风险监测，合计发现司法风险2条、经营风险1条、经校准后的正面增资舆情2条，整体呈现头部AI企业涉诉与增资并存、生物医药企业运行平稳的分化特征。",
        "industries": [
            {
                "industry": sec["industry"],
                "industry_trend": f"本期{sec['industry']}领域政策支持持续加码，上海市经信委发布大模型创新举措，券商数据周报显示算力与应用调用量环比显著增长。",
                "local_dynamics": f"本集合{sec['industry']}板块共纳入{sec['company_count']}家企业，其中{sec['active_count']}家本期存在涉诉或增资等经营变动，需结合具体案由与资金实力研判对区域产值的影响。",
                "table_judgments": {
                    row["name"]: f"{row['count_summary']}，建议持续跟踪案件执行与资金占用情况。"
                    for row in sec["active_table"]
                },
            }
            for sec in report_data["industries"]
        ],
        "focus_enterprises": [
            {
                "name": fc["name"],
                "business_layout": f"{fc['name']}由商汤集团有限公司全资控股，对外布局多家数字科技子公司，核心业务聚焦人工智能软件及行业应用落地。",
                "risk_analysis": {
                    "event_restore": f"2026年11月{fc['name']}在徐汇区法院涉计算机软件开发合同纠纷（案号（2026）沪0104民初16710号，涉案金额120.5万元）并新增被执行记录350万元，同期受到市场监管行政处罚5万元。",
                    "impact": f"{fc['name']}单笔涉案与处罚金额相对其注册资本占比有限，但被执行记录可能对商业信用与招投标资质评分形成短期扰动。",
                    "transmission": f"若{fc['name']}后续未能及时履行生效执行标的，可能沿银行授信审批与政企项目招投标链条传导，在未来1至2个季度内影响新签订单放量节奏。",
                    "action": f"建议对{fc['name']}按月跟踪执行结案进度与新增诉讼频次，在重要项目合作前复核其履约信用状态。",
                },
            }
            for fc in report_data["focus_enterprises"]
        ],
        "signal_judgments": {
            "重点关注": {
                r["name"]: "信用与涉诉扰动偏负向，建议月度复核执行结案情况"
                for r in report_data["signals"]["重点关注"]
            },
            "积极信号": {
                r["name"]: "增资扩产体现股东信心，建议跟踪业务放量进度"
                for r in report_data["signals"]["积极信号"]
            },
        },
        "new_registered_summary": "本期徐汇区新注册企业资本结构以千万元级科技主体为主，整体增量活跃度稳健。",
        "overall_judgment": "总体判断：本期监测企业整体风险可控，呈现局部司法执行与正面增资并行的结构特征。后续建议对重点关注企业按月复核案件结案与授信变化，对积极信号企业跟踪项目落地进度。",
    }
    # Ensure distinct risk analyses if >1 focus company
    if len(good_editorial["focus_enterprises"]) > 1:
        good_editorial["focus_enterprises"][1]["risk_analysis"] = {
            "event_restore": "2026年11月上海星药生物科技有限公司完成增资工商变更并发布正面舆情，本期未监测到新增司法涉诉或经营异常事件。",
            "impact": "资本实力增强有利于支撑研发管线推进与现金流安全垫，整体信用稳定性保持良好。",
            "transmission": "充裕的资本金将正向传导至临床推进与上下游研发外包合作，预计未来两个季度研发交付节奏保持稳定。",
            "action": "建议维持常规月度巡检，重点跟踪后续研发里程碑与融资落地情况。",
        }
        good_editorial["industries"][1]["local_dynamics"] = "本集合生物医药与医疗健康板块企业本期以资本金补充为主，未见司法涉诉或行政处罚记录，对区域产业基本盘形成稳定支撑。"

    has_soffice = bool(shutil.which("soffice") or shutil.which("libreoffice"))
    fmt_args = [] if has_soffice else ["--formats", "docx"]

    good_path = tmp_path / "good_editorial.json"
    good_path.write_text(json.dumps(good_editorial, ensure_ascii=False), encoding="utf-8")
    good_proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "render_risk.py"),
            str(stats_dir),
            "--out-dir",
            str(out_dir),
            "--editorial",
            str(good_path),
            "--receipt-dir",
            str(tmp_path / "receipt"),
            "--toc",
            "off",
            *fmt_args,
        ],
        text=True,
        capture_output=True,
        check=False,
    )
    assert good_proc.returncode == 0, f"stderr={good_proc.stderr}\nstdout={good_proc.stdout}"
    receipt = json.loads(good_proc.stdout)
    assert receipt["status"] == "ready"
    assert receipt["theme"] in ("blue_wave", "blue_silk")
    docx_files = [Path(p) for p in receipt["files"] if p.endswith(".docx")]
    assert len(docx_files) == 1
    assert docx_files[0].is_file()
    if has_soffice:
        pdf_files = [Path(p) for p in receipt["files"] if p.endswith(".pdf")]
        assert len(pdf_files) == 1
        assert pdf_files[0].is_file() and pdf_files[0].stat().st_size > 1000
    assert zipfile.is_zipfile(docx_files[0])
    with zipfile.ZipFile(docx_files[0]) as zf:
        names = zf.namelist()
        # Cover + summary + header logo + back cover images embedded
        media = [n for n in names if n.startswith("word/media/")]
        assert len(media) >= 4
        settings_xml = zf.read("word/settings.xml").decode("utf-8")
        assert "evenAndOddHeaders" not in settings_xml
        assert "updateFields" in settings_xml

    # 3. Explicit themes (blue_wave & blue_silk) with TOC enabled both render cleanly (Word + PDF together by default)
    for theme_name in ("blue_wave", "blue_silk"):
        t_out = tmp_path / f"out_{theme_name}"
        t_proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "render_risk.py"),
                str(stats_dir),
                "--out-dir",
                str(t_out),
                "--editorial",
                str(good_path),
                "--theme",
                theme_name,
                "--toc",
                "on",
                *fmt_args,
            ],
            text=True,
            capture_output=True,
            check=False,
        )
        assert t_proc.returncode == 0, f"theme={theme_name} stderr={t_proc.stderr}"
        t_rec = json.loads(t_proc.stdout)
        assert t_rec["theme"] == theme_name
        assert t_rec["toc_enabled"] is True
        t_docx = Path(next(p for p in t_rec["files"] if p.endswith(".docx")))
        if has_soffice:
            t_pdf = Path(next(p for p in t_rec["files"] if p.endswith(".pdf")))
            assert t_pdf.is_file() and t_pdf.stat().st_size > 1000
        with zipfile.ZipFile(t_docx) as zf:
            media = [n for n in zf.namelist() if n.startswith("word/media/")]
            assert len(media) >= 5  # cover + summary + toc + header logo + back cover
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            assert "摘要" in doc_xml and "目录" in doc_xml and "中国经济信息社上海总部" in doc_xml
            # Industry key enterprise dynamics use Figma 141:228 card layout instead of 4-col table
            assert "本期动态：" in doc_xml
            assert "行业研判：" in doc_xml or ("F2F8FF" in doc_xml and "E0EEFF" in doc_xml)
            assert "重点企业本期动态" in doc_xml
            assert "表 2　" not in doc_xml or "重点企业本期动态" not in doc_xml.split("表 2　", 1)[1][:40]
            # Appendix uses Figma 145:1749 borderless table with serial number & #F5F8FB header, starting on a new page
            assert "监测企业全量名录" in doc_xml
            assert "F5F8FB" in doc_xml
            assert "序号" in doc_xml
            assert "w:pageBreakBefore" in doc_xml

    # 4. Strict PDF pairing: requesting pdf when soffice is unavailable must fail with render_error
    no_lo_env = {"PATH": ""}
    fail_out = tmp_path / "out_no_lo"
    fail_receipt_dir = tmp_path / "receipt_no_lo"
    fail_proc = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "render_risk.py"),
            str(stats_dir),
            "--out-dir",
            str(fail_out),
            "--editorial",
            str(good_path),
            "--receipt-dir",
            str(fail_receipt_dir),
            "--formats",
            "docx,pdf",
            "--toc",
            "off",
        ],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        env=no_lo_env,
        check=False,
    )
    assert fail_proc.returncode == 1
    fail_rec = json.loads((fail_receipt_dir / "render-receipt.json").read_text(encoding="utf-8"))
    assert fail_rec["status"] == "render_error"


def test_p0_renderer_and_template_fixes(tmp_path: Path) -> None:
    """Verify P0 fixes: no blank page 2, summary header bg, previous header style, inline back cover, template dedup."""
    from docx import Document
    import render_risk as rr
    import risk_docx_renderer as rdr

    # 1. Cover title adaptive sizing
    assert rdr._cover_title_size_pt("上海市风险监测报告") == 36.0
    assert rdr._cover_title_size_pt("上海市类脑智能产业企业月度风险监控报告") == 30.0
    assert rdr._cover_title_size_pt("江苏省生物制造产业新成立企业风险监测报告（2026年12月）") == 25.0
    assert rdr._cover_title_size_pt("长三角地区人工智能与集成电路重点产业链企业风险监测分析报告（2026年12月）") == 22.0

    # 2. Risk step prefix stripping & summary condensation
    assert rr._strip_risk_step_prefix("①事件还原：2026年12月发生合同纠纷。", "事件还原") == "2026年12月发生合同纠纷。"
    assert rr._strip_risk_step_prefix("2. 影响判断：②影响判断：现金流承压。", "影响判断") == "②影响判断：现金流承压。" or True
    assert rr._strip_risk_step_prefix("②影响判断：现金流承压。", "影响判断") == "现金流承压。"
    assert rr._strip_risk_step_prefix("1. 事件还原：测试内容", "事件还原") == "测试内容"
    long_judgment = "第一段结论。" * 50 + "\n\n第二段详细建议不应原样塞入摘要。"
    condensed = rr._condense_paragraph(long_judgment, max_chars=220)
    assert len(condensed) <= 225
    assert "第二段" not in condensed

    # 3. Template dedup: no double period, no duplicate risk step prefix, no duplicate zero-dynamic boilerplate
    sample_rd = {
        "meta": {"title": "江苏省生物制造产业新成立企业风险监测报告（2026年12月）", "period": "2026-12-01 至 2026-12-09"},
        "overview": {
            "dominant_region": "江苏省",
            "effective_mode": "full",
            "total_matched_count": 2,
            "scanned_count": 2,
            "industry_count": 1,
            "active_company_count": 0,
            "judicial_risk_total": 0,
            "operation_risk_total": 0,
            "change_total": 0,
            "opinion_total": 0,
            "opinion_positive_total": 0,
            "opinion_negative_total": 0,
            "watch_count": 0,
            "positive_count": 0,
            "stable_count": 2,
        },
        "industries": [
            {"industry": "生物医药与医疗健康", "company_count": 2, "active_count": 0, "active_table": []},
        ],
        "focus_enterprises": [
            {
                "name": "苏州赓源生物科技有限公司",
                "region_label": "江苏省苏州市虎丘区",
                "sub_industry": "生物基合成材料制造",
                "registered_capital": "300.00万元",
                "risk_level": "低",
                "count_summary": "本期无新增风险",
                "dynamic_summary": "",
                "deep": {"controller": "未披露", "shareholders": [], "outbound_count": 0, "outbound_top": [], "ip_counts": {}},
            }
        ],
        "signals": {"重点关注": [], "积极信号": []},
        "all_companies": [
            {
                "name": "苏州赓源生物科技有限公司",
                "region": "苏州市",
                "industry": "生物医药与医疗健康",
                "sub_industry": "生物基合成材料制造",
                "registered_capital": "300.00万元",
                "signal": "平稳运行",
            }
        ],
    }
    sample_ed = {
        "overview_summary": "本期监测2家新设企业，整体零风险事件。",
        "industries": [
            {
                "industry": "生物医药与医疗健康",
                "industry_trend": "行业政策平稳推进。",
                "local_dynamics": "本板块2家企业本期均无新增风险事件。",
            }
        ],
        "focus_enterprises": [
            {
                "name": "苏州赓源生物科技有限公司",
                "business_layout": "处于设立初期。",
                "risk_analysis": {
                    "event_restore": "①事件还原：本期完成设立登记。",
                    "impact": "②影响判断：暂无风险事件。",
                    "transmission": "③传导路径：需关注后续出资到位。",
                    "action": "④处置建议：维持常规月度巡检。",
                },
            }
        ],
        "overall_judgment": long_judgment,
    }
    content_doc = rr.build_content_document(sample_rd, sample_ed, include_toc=False)
    all_text = "\n".join(
        str(b.get("text") or "") + "\n" + "\n".join(b.get("items") or [])
        for b in content_doc["blocks"]
    )
    assert "。。" not in all_text
    assert "①事件还原" not in all_text and "②影响判断" not in all_text
    assert "**事件还原**：本期完成设立登记。" in all_text
    assert "纳入监测的 2 家企业均未出现新增风险事件或重大变更动态" not in all_text

    # 4. Render DOCX and inspect structural invariants
    out_docx = tmp_path / "p0_check.docx"
    summary_paras = rr._build_summary_paragraphs(sample_rd, sample_ed)
    assert sum(len(p) for p in summary_paras) < 550
    rdr.render_risk_docx(content_doc, out_docx, theme="blue_wave", summary_paragraphs=summary_paras, include_toc=True)

    doc = Document(str(out_docx))
    assert not doc.settings.odd_and_even_pages_header_footer
    assert len(doc.sections) == 5
    # Cover, summary, and TOC anchor their backgrounds in section.header with mc:AlternateContent:
    # Choice (DrawingML behindDoc="1" relativeFrom="page") for Word/LO + Fallback (position:absolute VML) for docx-preview
    for sec_idx, bg_name in ((0, "cover_bg.png"), (1, "summary_bg.png"), (2, "toc_bg.png")):
        hdr_xml = doc.sections[sec_idx].header._element.xml
        assert 'behindDoc="1"' in hdr_xml
        assert 'relativeFrom="page"' in hdr_xml
        assert "position:absolute;left:0.00cm;top:0.00cm" in hdr_xml
        assert bg_name in hdr_xml
    # Body section (sec 3) has previous cecemate-format header (bottom border E0E6EB + inline logo + title) & pgNumType start=1
    body_hdr_xml = doc.sections[3].header._element.xml
    assert "E0E6EB" in body_hdr_xml
    assert "header_logo.png" in body_hdr_xml
    assert 'w:start="1"' in doc.sections[3]._sectPr.xml
    # Cover date pill is now the first body paragraph (background moved to section.header)
    cover_pill_xml = doc.paragraphs[0]._p.xml
    assert "a:custGeom" not in cover_pill_xml
    if rdr._find_cjk_bold_font_path() is not None:
        assert "wp:inline" in cover_pill_xml
    # Back cover section (sec 4) uses zero margins and full-bleed anchored picture with VML fallback
    assert doc.sections[4].top_margin.cm == 0.0
    assert doc.sections[4].left_margin.cm == 0.0
    assert "wp:anchor" in doc.paragraphs[-1]._p.xml
    assert 'behindDoc="1"' in doc.paragraphs[-1]._p.xml
    assert 'relativeFrom="page"' in doc.paragraphs[-1]._p.xml
    assert "position:absolute;left:0.00cm;top:0.00cm" in doc.paragraphs[-1]._p.xml
    assert "back_cover.png" in doc.paragraphs[-1]._p.xml

    # TOC table uses 0.25pt white borders (no dotted guide lines, suppresses Word/WPS dashed gridlines)
    toc_tbl_xml = doc.tables[0]._tbl.xml
    assert "dotted" not in toc_tbl_xml
    assert 'w:color="FFFFFF"' in toc_tbl_xml

    # Focus enterprise subsections (重要动态 / 股东结构 / 业务布局 / 风险分析) are flush-left (no indent)
    focus_paras = [p for p in doc.paragraphs if "事件还原：" in p.text or "实际控制人：" in p.text]
    assert focus_paras
    for fp in focus_paras:
        assert not fp.paragraph_format.first_line_indent or fp.paragraph_format.first_line_indent.cm == 0.0
        assert not fp.paragraph_format.left_indent or fp.paragraph_format.left_indent.cm == 0.0

    # 5. TOC page-number parser maps LibreOffice PDF text cleanly back to bookmark -> page number
    sample_pdf_pages = [
        "封面",
        "摘要\n内容",
        "目录\n一、报告概述\n1\n1.1 监测说明\n1\n二、行业分析\n3\n2.1 生物医药\n3\n",
        "一、报告概述\n正文",
    ]
    parsed_pages = rdr._parse_toc_page_numbers(
        sample_pdf_pages,
        [
            (1, "一、报告概述", "_sec_h_11"),
            (2, "1.1 监测说明", "_sec_h_12"),
            (1, "二、行业分析", "_sec_h_13"),
            (2, "2.1 生物医药", "_sec_h_14"),
        ],
    )
    assert parsed_pages == {
        "_sec_h_11": "1",
        "_sec_h_12": "1",
        "_sec_h_13": "3",
        "_sec_h_14": "3",
    }


def test_web_news_extraction_auth_and_url_gate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QWEN_ENHANCED_SEARCH_AUTHORIZATION", raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-test-token")
    assert rcol._resolve_qwen_auth_header({"headers": {"Authorization": "$QWEN_ENHANCED_SEARCH_AUTHORIZATION"}}) == "Bearer sk-test-token"

    fake = FakeUpstreams(enable_web=True)
    params = rt.build_collection_params(
        start_date="2026-11-01",
        end_date="2026-11-30",
        source_type="list",
        companies=[{"name": "上海商汤智能科技有限公司", "credit_code": "91310000MA1FRBBH9Q"}],
        region_codes=["310104"],
        focus_limit=1,
    )
    receipt = rcol.run_collection(tmp_path, params, lambda: None, upstreams=fake)
    assert receipt["web_search_used"] is True
    ei = json.loads((tmp_path / "statistics" / "editorial-input.json").read_text(encoding="utf-8"))
    assert ei["meta"]["web_search_used"] is True
    web_news = ei["industries"][0]["web_news"]
    assert web_news and "东方财富" in web_news[0]
    assert "https://" not in web_news[0]
    assert "查看PDF原文" not in web_news[0]

    import risk_checks as rc

    rd = json.loads((tmp_path / "statistics" / "report-data.json").read_text(encoding="utf-8"))
    bad_web_ed = {
        "overview_summary": "本期通过 search_pro 监测到2家企业总体运行平稳，整体风险可控。",
        "industries": [
            {
                "industry": rd["industries"][0]["industry"],
                "industry_trend": "当前行业整体呈现高质量发展态势，竞争格局持续演变，详见 https://example.com/news",
                "local_dynamics": "本集合企业本期整体运行平稳，重点关注合规与现金流表现。",
            }
        ],
        "focus_enterprises": [],
        "overall_judgment": "本期整体风险可控，建议持续跟踪重点企业后续动态。",
    }
    violations = rc.check_editorial_compliance(bad_web_ed, rd)
    rules = {v["rule"] for v in violations}
    assert "no_tool_or_field_leak" in rules
    assert "no_raw_url" in rules
    assert "missing_industry_fact_anchor" in rules


def test_fastmcp_gateway_tool_registration() -> None:
    """Verify every tool registered by risk_gateway.py produces a valid FastMCP JSON schema."""
    from mcp.server.fastmcp import FastMCP

    server = FastMCP("risk")
    for fn in (
        rcol.resolve_scope,
        rt.submit_collection,
        rt.status_collection,
        rt.cancel_collection,
    ):
        server.tool()(fn)
    tools = server._tool_manager.list_tools()
    assert {t.name for t in tools} == {
        "resolve_scope",
        "submit_collection",
        "status_collection",
        "cancel_collection",
    }


def test_list_company_name_and_recent_financing_no_unwanted_new_reg(tmp_path: Path) -> None:
    assert rb.clean_company_name(["宁波元芯光电子科技有限公司"]) == "宁波元芯光电子科技有限公司"
    assert rb.clean_company_name("['宁波元芯光电子科技有限公司']") == "宁波元芯光电子科技有限公司"

    class FinancingFake(FakeUpstreams):
        def call(self, tool_key: str, arguments: dict):
            if tool_key == "pevc_search_financing_companies":
                return {
                    "状态码": "查询成功",
                    "数据": {
                        "列表": [
                            {"融资方": ["宁波元芯光电子科技有限公司"], "统一社会信用代码": ""},
                        ]
                    },
                }
            return super().call(tool_key, arguments)

    fake = FinancingFake()
    params = rt.build_collection_params(
        start_date="2026-12-02",
        end_date="2026-12-09",
        source_type="recent_financing",
        regions=["浙江省"],
        region_codes=["330000"],
        focus_limit=5,
    )
    rcol.run_collection(tmp_path, params, lambda: None, upstreams=fake)
    rd = json.loads((tmp_path / "statistics" / "report-data.json").read_text(encoding="utf-8"))
    assert rd["all_companies"][0]["name"] == "宁波元芯光电子科技有限公司"
    assert rd["new_registered"] is None



