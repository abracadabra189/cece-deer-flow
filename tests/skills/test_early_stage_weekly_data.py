"""Offline unit and rendering tests for the 6-module early-stage weekly report skill."""

from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = ROOT / "skills/public/cecemate-early-stage-project-weekly"
SCRIPTS = SKILL_DIR / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import render_weekly as rw  # noqa: E402
import weekly_brief as wb  # noqa: E402
import weekly_checks as wc  # noqa: E402


def raw_event(overrides: dict | None = None, **kwargs) -> dict:
    base = {
        "融资方": ["星核芯片有限公司"],
        "投资方": ["启明创投", "不公开的投资者"],
        "融资轮次": "天使轮",
        "融资金额（万元）": "12000",
        "融资日期": "2026-11-25",
        "新华产业": "集成电路设计",
        "所属省": "北京市",
        "所属市": "北京市",
        "所属区": "海淀区",
        "企业简介": "专注高性能集成电路设计研发。",
        "注册资本": "5000万元",
        "成立日期": "2026-03-01",
        "实控人": "参考实控人",
    }
    if overrides:
        base.update(overrides)
    base.update(kwargs)
    return base


def test_classification_rules_and_smart_hardware_fix():
    assert wb.classify("集成电路设计") == "半导体"
    assert wb.classify("量子计算") == "前沿科技"
    assert wb.classify("retail training") == "其他"
    assert wb.classify("AI SaaS") == "人工智能"
    assert wb.classify("摄像头") == "智能硬件"
    assert wb.classify("传感器模组") == "智能硬件"
    assert wb.classify("连锁餐饮服务") == "其他"


def test_field_drift_detection_rejects_missing_core_fields():
    wb.validate_raw_financing_page([raw_event()])
    missing_node = raw_event()
    del missing_node["新华产业"]
    with pytest.raises(ValueError, match="新华产业"):
        wb.validate_raw_financing_page([missing_node])
    missing_amt = raw_event()
    del missing_amt["融资金额（万元）"]
    with pytest.raises(ValueError, match="融资金额"):
        wb.validate_raw_financing_page([missing_amt])


def test_process_financing_dedup_placeholders_amounts_and_tech_only():
    rows = [
        raw_event(),
        raw_event(),  # duplicate same company + date
        raw_event({"融资方": ["餐饮甲有限公司"], "新华产业": "连锁餐饮服务", "融资金额（万元）": "3000"}),
        raw_event({"融资方": ["跨界科技有限公司"], "新华产业": ["现代零售", "集成电路设计"], "融资金额（万元）": "0.00"}),
        raw_event({"融资方": ["超小额有限公司"], "新华产业": "人工智能", "融资金额（万元）": "3"}),
        raw_event({"融资方": ["成熟期有限公司"], "融资轮次": "B轮", "新华产业": "半导体", "融资金额（万元）": "50000"}),
    ]
    scope = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "tech_only": True,
    }
    result = wb.process_financing(rows, scope)
    names = [e["company_name"] for e in result["events"]]
    assert names == ["星核芯片有限公司", "跨界科技有限公司"]
    assert result["events"][0]["city"] == "海淀区"
    assert result["events"][0]["amount_display"] == "1.20 亿元"
    assert result["events"][0]["investors"] == ["启明创投"]
    assert result["events"][1]["amount_wan"] is None
    assert result["events"][1]["amount_display"] == "未披露"

    summary = result["summary"]
    assert summary["placeholder_investors_removed"] == 2
    assert summary["exclusion_counts"]["duplicate"] == 1
    assert summary["exclusion_counts"]["non_tech_excluded"] == 1
    assert summary["exclusion_counts"]["amount_below_minimum"] == 1
    assert summary["exclusion_counts"]["round_not_selected"] == 1
    assert any("14 类科技产业链" in note for note in summary["data_notes"])


def test_deterministic_six_row_relations_anomalies_and_locked_peers():
    scope = {"start_date": "2026-11-23", "end_date": "2026-11-29", "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"]}
    norm = wb.process_financing([raw_event(投资方=["启明创投", "星辰资本"])], scope)
    ev = norm["events"][0]
    raw = norm["raw_events"][0]
    bundle = {
        "basic": {"成立日期": "2026-03-01", "注册资本": "5000万元", "企业简介": "主营高性能芯片设计。"},
        "graphy": {
            "关系列表": [
                {"关系名称": "实际控制人", "关联对象": [{"名称": "张明", "编号": "P001", "类型": "自然人"}]},
                {"关系名称": "对外投资", "关联对象": [{"名称": "星核测试有限公司"}, {"名称": "星核上海有限公司"}]},
                {"关系名称": "融资来源方", "关联对象": [{"名称": "启明创投"}]},
            ]
        },
        "controller_detail": {
            "实际控制人": [
                {"姓名": "张明", "类型": "自然人", "直接持股比例": "12.5%", "控制比例": "62.5%", "持股路径": "张明→星核管理中心→星核芯片"}
            ]
        },
        "shareholders": {
            "列表": [
                {"股东名称": "星核企业管理中心（有限合伙）", "持股比例": "50.0%"},
                {"股东名称": "启明创业投资合伙企业", "持股比例": "20.0%"},
                {"股东名称": "张明", "持股比例": "12.5%"},
                {"股东名称": "李华", "持股比例": "5.0%"},
            ]
        },
        "management": {"列表": [{"姓名": "张明", "职务": "董事长"}, {"姓名": "李华", "职务": "总经理"}]},
        "financing_pages": [
            {
                "列表": [
                    {"融资日期": "2026-11-10", "投资方": ["启明创投"], "出让股权比例": "35%"},
                ]
            }
        ],
        "competitive": {
            "竞品对比列表": [
                {"企业名称": "星核芯片有限公司", "最新轮次": "天使轮", "最新融资金额": "12000"},  # self ignored
                {"企业名称": "同业甲有限公司", "最新轮次": "A轮", "最新融资金额": "10000"},
                {"企业名称": "同业乙有限公司", "最新轮次": "Pre-A轮", "最新融资金额": "5000"},
            ]
        },
        "person_relations": {},
        "person_partners": {},
        "corporate_chains": [],
    }
    facts = wb.extract_company_facts(ev, raw, bundle, "本期披露金额前三")
    assert facts["controller_source"] == "graphy"
    assert facts["controller_name"] == "张明"
    assert "星核企业管理中心（有限合伙）（50.0%）" in facts["relations"]["股东线"]
    assert "直接持股 12.5%" in facts["relations"]["实控人穿透"]
    assert "合计控制比例 62.5%" in facts["relations"]["实控人穿透"]
    assert "星核企业管理中心" in facts["relations"]["员工持股平台"]
    assert "启明创业投资" not in facts["relations"]["员工持股平台"]
    assert "老股东加注：启明创投" in facts["relations"]["投资方线"]
    assert "新进机构：星辰资本" in facts["relations"]["投资方线"]
    assert "张明（董事长）" in facts["relations"]["任职线"]
    assert "对外投资 2 家企业" in facts["relations"]["关联企业"]
    assert [p["name"] for p in facts["peers_locked"]] == ["同业甲有限公司", "同业乙有限公司"]
    assert facts["peers_locked"][0]["amount"] == "1.00 亿元"
    assert any("连续完成两轮融资" in a for a in facts["anomalies"])
    assert any("35%" in a for a in facts["anomalies"])


def test_editorial_input_hard_bounded_to_16kb():
    rows = [
        raw_event(
            {
                "融资方": [f"测试科技{i}有限公司"],
                "融资金额（万元）": str(10000 + i * 500),
                "企业简介": "人工智能与集成电路核心研发企业" * 60,
            }
        )
        for i in range(10)
    ]
    scope = {"start_date": "2026-11-23", "end_date": "2026-11-29", "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"]}
    norm = wb.process_financing(rows, scope)
    selected = wb.rank_candidate_pool(norm["events"], norm["rankings"], norm["raw_events"], Decimal(10000))[:10]
    artifacts = wb.build_report_artifacts(
        normalized=norm,
        selected_projects=selected,
        project_limit=10,
        company_bundles={},
        fund_bundles=[],
        failed_calls=[],
        substituted_notes=[],
        mode="standard",
    )
    raw_bytes = json.dumps(artifacts["editorial_input"], ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(raw_bytes) <= 16 * 1024


def test_weekly_checks_catches_redlines_with_exact_field_paths():
    notes = {
        "projects": [
            {
                "company_name": "测试甲",
                "team_note": "团队深耕行业解决方案多年。",
                "facts": "所属行业增速较快，来源 get_company_graphy，金额 0 元。",
                "observation": "建议关注后续进展。",
                "peer_comparisons": {"同业甲": "每组独立表头对比。"},
                "peer_gap": "",
            }
        ],
        "signals": [{"title": "版块三信号", "industries": ["半导体"], "summary": "单笔 0.00 万元。"}],
        "insights": [],
        "checks": [],
    }
    violations = wc.check_editorial_compliance(notes, [{"input_index": 0, "industry_chain": "半导体与制造"}], "<html><body>ok</body></html>")
    rules = {(v["field"], v["rule"]) for v in violations}
    assert ("projects[0].team_note", "no_hangye_misuse") not in rules  # 行业解决方案 whitelisted
    assert ("projects[0].facts", "no_hangye_misuse") in rules
    assert ("projects[0].facts", "no_tool_or_field_leak") in rules
    assert ("projects[0].facts", "no_zero_yuan") in rules
    assert ("projects[0].observation", "no_investment_advice") in rules
    assert ("projects[0].peer_comparisons.同业甲", "no_section_numbers_or_layout") in rules
    assert ("signals[0].title", "no_section_numbers_or_layout") in rules
    assert ("events[0].industry_chain", "no_merged_chain_name") in rules
    assert "projects[0].observation" in wc.format_violations(violations)


def test_render_weekly_preserves_brand_visuals_and_delivers_next_action(tmp_path):
    scope = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "tech_only": True,
    }
    norm = wb.process_financing(
        [
            raw_event(),
            raw_event(
                {
                    "融资方": ["星图视觉科技有限公司"],
                    "投资方": ["北京新一代人工智能科技产业投资基金合伙企业"],
                    "融资金额（万元）": "1000",
                    "新华产业": "AI SaaS",
                }
            ),
        ],
        scope,
    )
    selected = wb.rank_candidate_pool(norm["events"], norm["rankings"], norm["raw_events"], Decimal(10000))[:1]
    bundle = {
        "basic": {"成立日期": "2026-03-01", "注册资本": "5000万元", "企业简介": "专注高性能集成电路设计。"},
        "graphy": {"关系列表": [{"关系名称": "实际控制人", "关联对象": [{"名称": "张明", "编号": "P001", "类型": "自然人"}]}]},
        "controller_detail": {"实际控制人": [{"姓名": "张明", "类型": "自然人", "直接持股比例": "40%", "控制比例": "65%", "持股路径": "张明→星核合伙→目标公司"}]},
        "shareholders": {"列表": [{"股东名称": "张明", "持股比例": "40%"}, {"股东名称": "星核合伙企业", "持股比例": "25%"}]},
        "management": {"列表": [{"姓名": "张明", "职务": "董事长"}]},
        "financing_pages": [],
        "competitive": {"竞品对比列表": [{"企业名称": "同业甲有限公司", "最新轮次": "A轮", "最新融资金额": "10000"}]},
        "person_relations": {},
        "person_partners": {},
        "corporate_chains": [],
    }
    artifacts = wb.build_report_artifacts(
        normalized=norm,
        selected_projects=selected,
        project_limit=5,
        company_bundles={"星核芯片有限公司": bundle},
        fund_bundles=[],
        failed_calls=[],
        substituted_notes=[],
        mode="standard",
    )
    stats = tmp_path / "statistics"
    stats.mkdir()
    (stats / "report-data.json").write_text(json.dumps(artifacts["report_data"], ensure_ascii=False), encoding="utf8")

    # 1. Quick mode (no editorial)
    quick_html = tmp_path / "quick.html"
    quick_receipt = rw.render(stats, quick_html, receipt_dir=tmp_path / "cache-q")
    assert quick_receipt["status"] == "ready"
    assert "present_files(filepaths=" in quick_receipt["next_action"]
    assert not re.search(r"(?<!\d)0(?:\.0+)?\s*(?:万|亿)?元", quick_html.read_text(encoding="utf8"))

    # 2. Standard incremental editorial mode
    editorial_path = tmp_path / "editorial.json"
    editorial_path.write_text(
        json.dumps(
            {
                "node_choices": {},
                "projects": [
                    {
                        "company_name": "星核芯片有限公司",
                        "team_note": "核心研发团队具备多年流片经验。",
                        "facts": "本期完成 1.20 亿元大天使轮融资，归属半导体产业链。",
                        "observation": "实控人股权集中度较高，后续关注首颗芯片量产进展。",
                        "peer_comparisons": {"同业甲有限公司": "同属集成电路设计，轮次靠后。"},
                        "peer_gap": "竞品库仅匹配 1 家同赛道披露样本。",
                    }
                ],
                "signals": [
                    {
                        "title": "半导体大天使轮单笔破亿",
                        "industries": ["半导体", "集成电路设计"],
                        "summary": "本期覆盖 {{metric:coverage}}，单笔金额集中于硬科技核心节点。",
                    }
                ],
                "insights": ["芯片早期单笔抬升：现象：{{metric:disclosed}}。解读：资本向核心算力芯片集聚。线索：跟踪量产节奏。"],
                "checks": ["1. 已核查星核芯片有限公司工商与图谱实控穿透信息。"],
                "project_gap": "",
            },
            ensure_ascii=False,
        ),
        encoding="utf8",
    )
    full_html = tmp_path / "weekly.html"
    cmd = [
        sys.executable,
        str(SCRIPTS / "render_weekly.py"),
        str(stats),
        str(full_html),
        "--editorial",
        str(editorial_path),
        "--receipt-dir",
        str(tmp_path / "cache-f"),
    ]
    proc = subprocess.run(cmd, capture_output=True, encoding="utf8")
    assert proc.returncode == 0, proc.stderr
    receipt = json.loads(proc.stdout)
    assert receipt["status"] == "ready"
    assert "present_files(filepaths=" in receipt["next_action"]

    html = full_html.read_text(encoding="utf8")
    assert "本期融资情况速览" in html
    industry_groups = re.findall(
        r'<div class="industry-group"><h3 class="group">.*?</h3>'
        r'<div class="tbl-wrap"><table class="tbl wk">',
        html,
    )
    assert len(industry_groups) == 2
    assert html.index("融资 TOP10 产业") < html.index("数据说明") < html.index("本期融资情况速览")
    assert "hero-wave-near 6s linear infinite" in html
    assert "hero-wave-far 6s linear -3s infinite" in html
    assert "prefers-reduced-motion: no-preference" in html
    assert "14 类科技赛道" in html
    assert "口径：左为产业链分类，右为信源原始产业节点。" in html
    assert "直接持股 40%" in html and "合计控制比例 65%" in html
    assert html.index("投资理由") < html.index("同业对比")
    assert 'class="sig-tags"' in html
    assert html.index("已核查说明") < html.index("统计口径") < html.index("数据截至")
    assert not re.search(r"(?<!\d)0(?:\.0+)?\s*(?:万|亿)?元", html)


def test_skill_md_preserves_display_description_and_core_rules():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf8")
    assert "display_description: 监测国内早期科技融资，核查重点公司及股权关系，输出品牌 HTML 周报" in text
    assert "weekly_resolve_scope" in text
    assert "tech_only=True" in text
    assert "editorial-input.json" in text
    assert "present_files(filepaths=" in text


def test_industry_code_never_appears_in_rendered_html_or_passes_checks(tmp_path):
    scope = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "industry_code": "XHICC005006",
        "industry_type": "SELECTED",
    }
    norm = wb.process_financing([raw_event()], scope)
    selected = wb.rank_candidate_pool(norm["events"], norm["rankings"], norm["raw_events"], Decimal(10000))[:1]
    artifacts = wb.build_report_artifacts(
        normalized=norm,
        selected_projects=selected,
        project_limit=5,
        company_bundles={},
        fund_bundles=[],
        failed_calls=[],
        substituted_notes=[],
        mode="quick",
    )
    stats = tmp_path / "statistics"
    stats.mkdir()
    (stats / "report-data.json").write_text(json.dumps(artifacts["report_data"], ensure_ascii=False), encoding="utf8")

    out_html = tmp_path / "no-code.html"
    receipt = rw.render(stats, out_html, receipt_dir=tmp_path / "rcache")
    assert receipt["status"] == "ready"
    html = out_html.read_text(encoding="utf8")
    assert "XHICC005006" not in html
    assert "industry_code" not in html

    # Compliance checker rejects both literal industry_code and XHICC/xh_ codes.
    v_ed = wc.check_editorial_compliance(
        {"insights": ["本赛道编码 XHICC005006 与 xh_005007003006 活跃。"], "checks": ["按 industry_code 筛选"]},
        [],
        "<html><body>ok</body></html>",
    )
    rules = {(v["field"], v["rule"]) for v in v_ed}
    assert ("insights[0]", "no_industry_code") in rules
    assert ("checks[0]", "no_industry_code") in rules
    assert ("checks[0]", "no_tool_or_field_leak") in rules

    v_html = wc.check_editorial_compliance(None, [], "<html><body><span>XHICC005006</span></body></html>")
    assert any(v["field"] == "rendered_html" and v["rule"] == "no_industry_code" for v in v_html)


def test_multilabel_tag_strips_code_suffixes_and_selects_tech_node(tmp_path):
    rows = [
        raw_event(
            {
                "融资方": ["隆基乐叶光伏科技有限公司"],
                "新华产业": ["现代服务业", "光伏组件（xh_010007001001002004004）", "光伏装备（shsjj_080103）"],
                "融资金额（万元）": "240000",
            }
        ),
        raw_event(
            {
                "融资方": ["安徽冰启生命科技有限公司"],
                "新华产业": "基础软件开发（xh1_30000355）",
                "融资金额（万元）": "5000",
            }
        ),
        raw_event(
            {
                "融资方": ["杭州亦立医药有限公司"],
                "新华产业": "生物技术推广服务（xh2_713060102）",
                "融资金额（万元）": "40000",
            }
        ),
    ]
    scope = {
        "start_date": "2026-11-23",
        "end_date": "2026-11-29",
        "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
        "regions": ["上海市", "北京市"],
    }
    norm = wb.process_financing(rows, scope)
    assert norm["events"][0]["industry_node"] == "光伏组件"
    assert norm["events"][0]["industry_chain"] == "新能源"
    assert norm["events"][1]["industry_node"] == "基础软件开发"
    assert norm["events"][2]["industry_node"] == "生物技术推广服务"
    for ev in norm["events"]:
        assert "xh" not in (ev["industry_node"] or "").lower()

    # Compliance checker catches numbered xh1_/xh2_ prefixes in both editorial and HTML.
    v_num = wc.check_editorial_compliance(
        {"insights": ["涉及基础软件开发（xh1_30000355）与生物技术（xh2_713060102）。"]},
        [],
        "<html><body><td>生物技术推广服务（xh2_713060102）</td></body></html>",
    )
    assert any(v["field"] == "insights[0]" and v["rule"] == "no_industry_code" for v in v_num)
    v_num_html = wc.check_editorial_compliance(
        None, [], "<html><body><td>集成电路制造（xh1_30000555）</td></body></html>"
    )
    assert any(v["field"] == "rendered_html" and v["rule"] == "no_industry_code" for v in v_num_html)

    selected = wb.rank_candidate_pool(norm["events"], norm["rankings"], norm["raw_events"], Decimal(10000))[:1]
    artifacts = wb.build_report_artifacts(
        normalized=norm,
        selected_projects=selected,
        project_limit=5,
        company_bundles={},
        fund_bundles=[],
        failed_calls=[],
        substituted_notes=[],
        mode="quick",
    )
    # Simulate an older report-data.json that still carries an uncleaned xh2_ suffix; render_weekly must sanitize it.
    artifacts["report_data"]["events"][2]["industry_node"] = "生物技术推广服务（xh2_713060102）"
    stats = tmp_path / "statistics"
    stats.mkdir()
    (stats / "report-data.json").write_text(json.dumps(artifacts["report_data"], ensure_ascii=False), encoding="utf8")
    out_html = tmp_path / "multi-region.html"
    receipt = rw.render(stats, out_html, receipt_dir=tmp_path / "rcache")
    assert receipt["status"] == "ready"
    html = out_html.read_text(encoding="utf8")
    assert "上海市、北京市" in html
    assert "xh_010007" not in html
    assert "xh1_30000355" not in html
    assert "xh2_713060102" not in html


def test_render_weekly_out_dir_generates_distinct_filenames_and_titles(tmp_path):
    cases = [
        (
            {
                "start_date": "2026-12-03",
                "end_date": "2026-12-09",
                "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
                "tech_only": True,
            },
            "2026-12-05",
            "早期科技项目融资周报",
            "早期科技项目融资周报_2026-12-03至2026-12-09.html",
        ),
        (
            {
                "start_date": "2026-11-10",
                "end_date": "2026-12-09",
                "rounds": ["天使轮"],
                "tech_only": True,
            },
            "2026-12-05",
            "早期科技项目天使轮融资月度盘点",
            "早期科技项目天使轮融资月度盘点_2026-11-10至2026-12-09.html",
        ),
        (
            {
                "start_date": "2026-11-09",
                "end_date": "2026-12-09",
                "rounds": ["天使轮", "Pre-A轮", "A轮", "A+轮"],
                "tech_only": False,
            },
            "2026-12-05",
            "早期项目融资月度盘点",
            "早期项目融资月度盘点_2026-11-09至2026-12-09.html",
        ),
    ]
    out_dir = tmp_path / "outputs"
    produced_names = set()
    for idx, (scope, ev_date, expected_title, expected_name) in enumerate(cases):
        norm = wb.process_financing([raw_event({"融资日期": ev_date})], scope)
        selected = wb.rank_candidate_pool(norm["events"], norm["rankings"], norm["raw_events"], Decimal(10000))[:1]
        artifacts = wb.build_report_artifacts(
            normalized=norm,
            selected_projects=selected,
            project_limit=5,
            company_bundles={},
            fund_bundles=[],
            failed_calls=[],
            substituted_notes=[],
            mode="quick",
        )
        stats = tmp_path / f"stats-{idx}"
        stats.mkdir()
        (stats / "report-data.json").write_text(json.dumps(artifacts["report_data"], ensure_ascii=False), encoding="utf8")
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPTS / "render_weekly.py"),
                str(stats),
                "--out-dir",
                str(out_dir),
                "--receipt-dir",
                str(tmp_path / f"rcache-{idx}"),
            ],
            capture_output=True,
            encoding="utf8",
        )
        assert proc.returncode == 0, proc.stderr
        receipt = json.loads(proc.stdout)
        assert receipt["status"] == "ready"
        assert receipt["title"] == expected_title
        assert len(receipt["files"]) == 1
        out_path = Path(receipt["files"][0])
        assert out_path.is_file()
        assert out_path.name == expected_name
        assert f"<title>{expected_title}</title>" in out_path.read_text(encoding="utf8")
        produced_names.add(out_path.name)
    assert len(produced_names) == 3


def test_collect_editorial_errors_batches_all_failures_in_one_pass():
    facts = {
        "period": "2026-11-30（周一）至 2026-12-06（周日）",
        "disclosed": "本期29起披露，合计87.02亿元，单笔均值3.00亿元，中位数0.50亿元",
    }
    events = [{"company_name": "示例科技", "investors": ["红杉中国"]}]
    proj_by_name = {"示例科技": {"company_name": "示例科技", "input_index": 0}}
    bad_notes = {
        "projects": [
            {"company_name": "示例科技", "facts": "完成A轮融资。", "observation": "切入跨行业客户拓展。"}
        ],
        "signals": [{"title": "信号", "summary": "本期单笔均值 3.00 亿元"}],
        "insights": [{"title": "对象错误", "现象": "写成了dict"}],
        "checks": [],
    }
    errs = rw._collect_editorial_errors(bad_notes, facts, events, proj_by_name)
    joined = "\n".join(errs)
    assert len(errs) >= 3
    assert "signals[0].summary" in joined
    assert "insights[0] 的条目须为文本" in joined
    assert "no_hangye_misuse" in joined

