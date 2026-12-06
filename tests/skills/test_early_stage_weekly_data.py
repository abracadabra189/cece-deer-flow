"""Offline contract tests for the early-stage weekly data CLI."""

import json
import subprocess
import sys
from pathlib import Path

import pytest


def test_packaged_single_visual_has_complete_offline_assets():
    assets = SCRIPT.parent.parent / "assets" / "visuals"
    assert {path.name for path in assets.iterdir()} == {
        "cover.jpg",
        "header-logo.html",
        "layout.html",
        "common.css",
    }
    assert (assets / "cover.jpg").read_bytes().startswith(b"\xff\xd8")
    css = (assets / "common.css").read_text(encoding="utf8")
    assert 'url("{{cover_src}}")' in css
    shell = (assets / "layout.html").read_text(encoding="utf8")
    assert shell.count("<h1>") == 1
    assert shell.count("{{logo_src}}") == 1
    assert shell.count("{{header_logo}}") == 1
    header_logo = (assets / "header-logo.html").read_text(encoding="utf8")
    assert 'class="brand-mark"' in header_logo and 'class="brand-word"' in header_logo
    assert 'fill="white"' in header_logo
    assert "data-theme=" not in shell
    assert (
        shell.index("</header>")
        < shell.index('class="overview"')
        < shell.index("<main>")
    )
    assert 'class="disclaimer"' in shell
    assert "内容由 AI 生成，请核实重要信息" in shell
    assert "投资理由" not in shell
    assert "2026年第47周" not in shell


SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/public/cecemate-early-stage-project-weekly/scripts/prepare_data.py"
)


def event(**changes):
    row = dict(
        company_name="测试公司",
        event_date="2026-11-25",
        finance_round="天使轮",
        amount_wan=100,
        investors=["机构甲"],
        industry_node="芯片",
        city=None,
        evidence_level="db",
        source_note="",
        event_id=None,
    )
    row.update(changes)
    return row


def test_report_material_has_distinct_candidates_and_both_signal_types(tmp_path):
    rows = [
        event(company_name=name, amount_wan=amount, finance_round=round_name)
        for name, amount, round_name in [
            ("甲", 50000, "A轮"),
            ("甲", 45000, "A+轮"),
            ("乙", 35000, "A轮"),
            ("丙", 30000, "A轮"),
            ("丁", 20000, "天使轮"),
            ("戊", 9000, "天使轮"),
            ("己", 8000, "天使轮"),
        ]
    ]
    result, output, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    rankings = read(output, "rankings.json")
    assert len(rankings["top_projects"]) == 3
    assert [r["company_name"] for r in rankings["featured_projects"]] == list(
        "甲乙丙丁戊"
    )
    summary = read(output, "summary.json")
    signals = {s["kind"]: s for s in summary["sector_signals"]}
    assert signals["industry_node"]["event_count"] == 7
    assert signals["large_angel"]["event_count"] == 1
    assert signals["large_angel"]["amount_wan"] == "20000"
    assert summary["insight_metrics"]["top_three_disclosed_amount_wan"] == "130000"


def test_custom_angel_threshold_preserves_disclosure_and_controller_evidence(tmp_path):
    rows = [
        event(company_name="甲", amount_wan=2000, reported_controller="待核姓名"),
        event(company_name="乙", amount_wan=1999),
        event(company_name="丙", amount_wan=None),
    ]
    result, output, _ = run_cli(
        tmp_path, rows, meta={"scope": {"angel_threshold_wan": 2000}}
    )
    assert result.returncode == 0, result.stderr
    summary = read(output, "summary.json")
    assert summary["angel_threshold_wan"] == "2000"
    assert summary["angel_counts"] == {"large": 1, "small": 1, "undisclosed": 1}
    assert read(output, "events.json")[0]["reported_controller"] == "待核姓名"


def run_cli(tmp_path, rows, meta=None, args=()):
    payload = {"pagination_complete": True, "amount_unit": "万元", "events": rows}
    if meta:
        payload.update(meta)
    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    output = tmp_path / "output"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(source),
            "--output-dir",
            str(output),
            "--start-date",
            "2026-11-23",
            "--end-date",
            "2026-11-29",
            *args,
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return result, output, source


def read(output, name):
    return json.loads((output / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("rows", [[], [event(company_name="<测试公司>")]])
def test_dashboard_cli_returns_small_receipt_and_validated_html(tmp_path, rows):
    result, stats, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    page = tmp_path / "weekly.html"
    command = [sys.executable, str(SCRIPT.with_name("render_weekly.py")), str(stats), str(page)]
    result = subprocess.run(command, capture_output=True, encoding="utf8")
    assert result.returncode == 0, result.stderr
    assert len(result.stdout) < 1024
    receipt = json.loads(result.stdout)
    assert receipt["events"] == len(rows)
    html = page.read_text(encoding="utf8")
    assert "brand-mark" in html and "brand-word" in html and "{{" not in html
    assert "&lt;测试公司&gt;" in html if rows else "本期无符合口径的记录" in html
    (stats / "progress.json").write_text('{"status":"pending"}', encoding="utf8")
    failed = subprocess.run(command, capture_output=True, encoding="utf8")
    assert failed.returncode != 0
    assert page.read_text(encoding="utf8") == html


def test_multi_node_events_have_one_amount_assignment_and_separate_alerts(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from render_weekly import render

    labels = ["集成电路设计", "图形处理器", "图形处理器"]
    rows = [
        event(company_name="甲", raw_industry_labels=labels, company_profile="主营图形处理器", amount_wan=50000),
        event(company_name="乙", raw_industry_labels=labels, amount_wan=200000, finance_round="A轮"),
    ]
    result, stats, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    assert [r["industry_node"] for r in read(stats, "events.json")] == ["图形处理器", None]
    assert len(read(stats, "summary.json")["amount_alerts"]) == 2
    page = tmp_path / "review.html"
    notes = tmp_path / "notes.json"
    notes.write_text(json.dumps({"projects": [], "signals": [], "checks": [], "insights": [],
        "node_choices": {"1": {"company_name": "乙", "node": "图形处理器", "evidence": "项目资料核验"}}}), encoding="utf8")
    render(stats, page, notes)
    html = page.read_text(encoding="utf8")
    assert "<td>图形处理器</td><td>25.00 亿元</td>" in html and "待核节点 0 起" in html
    assert 'class="tbl top10"' in html and 'class="count">2 起' in html
    assert 'class="rank medal m1"' in html and 'style="width:100.00%"' in html and "<meter" not in html


def test_standard_metrics_and_frozen_company_scope(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from report_data import create_brief
    from render_weekly import render

    amounts = [50000, 10000, 9000, 4000, 2000, 1000, 1000, 800, 500, None, None, None, None]
    rows = [event(company_name=f"企业{i}", amount_wan=value) for i, value in enumerate(amounts)]
    rows[11].update(registered_capital="0.5亿元", established_date="2025-11-25")
    result, stats, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    create_brief(stats, 5)
    brief = read(stats, "brief.json")
    assert len(brief["projects"]) == 5 and brief["projects"][0]["company_name"] == "企业0"
    assert brief["projects"][1]["company_name"] == "企业11" and "成立" in brief["projects"][1]["reason"]
    assert "8 起披露，合计 2.83 亿元，单笔均值 0.35375 亿元" in brief["metrics"]["after_top1"]
    assert "未披露 4 起" in brief["metrics"]["coverage"]
    assert len(read(stats, "requests.json")) == 35
    notes = read(stats, "editorial.template.json")
    for p in notes["projects"]:
        p.update(financing="已核实本轮", team="团队未披露", facts="融资已核实", observation="跟踪后续轮次",
                 peer_gap="已核验同行字段，未找到同口径样本")
        p["relations"] = dict.fromkeys(p["relations"], "未披露")
    notes["insights"] = ["{{metric:after_top1}}。头部项目显著影响披露总额。"]
    file = tmp_path / "editorial.json"
    out = tmp_path / "standard.html"
    def run():
        file.write_text(json.dumps(notes), encoding="utf8")
        return render(stats, out, file)
    assert run()["projects"] == 5
    assert brief["metrics"]["after_top1"] in out.read_text(encoding="utf8")
    notes["insights"] = ["单笔均值约0.24亿元"]
    with pytest.raises(ValueError, match="均值"):
        run()
    notes["insights"] = ["{{metric:unknown}}"]
    with pytest.raises(ValueError, match="引用不存在"):
        run()
    notes["insights"] = []
    notes["projects"][0]["company_name"] = "企业12"
    with pytest.raises(ValueError, match="核验名单"):
        run()
    create_brief(stats, 8)
    assert len(read(stats, "brief.json")["projects"]) == 8


def test_node_review_stays_bounded_and_rejects_outside_choices(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from report_data import create_brief
    from render_weekly import render

    rows = [event(company_name=f"项目{i:02}", amount_wan=200-i,
                  raw_industry_labels=["芯片", "电池"]) for i in range(30)]
    result, stats, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    create_brief(stats, 5)
    brief = read(stats, "brief.json")
    assert [r["input_index"] for r in brief["node_review"]] == list(range(15))
    notes = {"node_choices": {"29": {"company_name": "项目29", "node": "芯片", "evidence": "资料"}},
             "projects": [], "checks": [], "signals": [], "insights": []}
    file = tmp_path / "editorial.json"
    file.write_text(json.dumps(notes), encoding="utf8")
    with pytest.raises(ValueError, match="清单外"):
        render(stats, tmp_path / "report.html", file)


def test_weekly_checker_rejects_missing_header_brand_layers(tmp_path):
    result, stats, _ = run_cli(tmp_path, [])
    assert result.returncode == 0, result.stderr
    page = tmp_path / "weekly.html"
    subprocess.run([sys.executable, str(SCRIPT.with_name("render_weekly.py")), str(stats), str(page)], check=True)
    source = page.read_text(encoding="utf8")
    checker = SCRIPT.parents[2] / "cecemate-format/scripts/check_web_required.py"
    for missing, issue in [
        ('class="brand-mark"', "W-LOGO"), ('class="brand-word"', "W-LOGO"),
        ('class="hero-dots"', "W-COVER"), ('.hero-dots{', "W-COVER"),
        ('class="hero-bg"', "W-COVER"), ('<radialGradient', "W-COVER"),
    ]:
        assert missing in source
        page.write_text(source.replace(missing, "removed"), encoding="utf8")
        result = subprocess.run([sys.executable, str(checker), str(page), "--weekly-header"],
                                capture_output=True, encoding="utf8")
        assert result.returncode != 0 and issue in result.stderr


def test_full_weekly_uses_verified_editorial_after_standard_dashboard(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    from render_weekly import render

    result, stats, _ = run_cli(tmp_path, [event()])
    assert result.returncode == 0, result.stderr
    page = tmp_path / "weekly.html"
    render(stats, page)
    editorial = tmp_path / "editorial.json"
    project = {
        "company_name": "测试公司", "financing": "本轮融资", "tags": ["芯片"], "team": "待核",
        "relations": {"股东线": "核查用例"}, "facts": "融资已核实", "observation": "资料有限",
        "peers": [],
    }
    notes = {"projects": [project], "signals": [], "insights": [], "checks": ["资料范围"]}
    editorial.write_text(json.dumps(notes), encoding="utf8")
    assert render(stats, page, editorial)["status"] == "ready"
    assert "核查用例" in page.read_text(encoding="utf8")
    notes["projects"][0]["company_name"] = "范围外主体"
    editorial.write_text(json.dumps(notes), encoding="utf8")
    with pytest.raises(ValueError, match="重点项目"):
        render(stats, page, editorial)


@pytest.mark.parametrize("marker", [None, False, "true", 1])
def test_requires_explicit_pagination_completion(tmp_path, marker):
    result, output, _ = run_cli(tmp_path, [event()], {"pagination_complete": marker})
    assert result.returncode != 0
    assert "pagination_complete" in result.stderr
    assert not (output / "summary.json").exists()
    assert read(output, "progress.json")["status"] == "failed"


def test_dedup_decimal_disclosure_rankings_and_audit(tmp_path):
    rows = [
        event(
            event_id="x",
            amount_wan=0.1,
            investors=["不公开的投资者", "机构甲", "机构甲"],
        ),
        event(event_id="x", amount_wan=999),
        event(company_name="乙", amount_wan=0.2),
        event(company_name="丙", amount_wan=10000),
        event(company_name="丁", amount_wan=0),
        event(company_name="戊", amount_wan=None),
        event(finance_round="B轮"),
        event(event_date="2026-11-22"),
        event(company_name="丙", amount_wan=10000, investors=["机构甲"]),
        event(company_name="丙", amount_wan=20000),
    ]
    result, output, source = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    summary = read(output, "summary.json")
    assert summary["event_count"] == 4
    assert summary["disclosed_amount_wan"] == "30000"
    assert summary["undisclosed_count"] == 2
    assert summary["company_count"] == 3
    assert summary["industry_node_count"] == 1
    assert summary["input_count"] == 10
    assert summary["excluded_count"] == 6
    assert summary["placeholder_investors_removed"] == 0
    assert summary["exclusion_counts"] == {
        "duplicate": 2,
        "round_not_selected": 1,
        "outside_period": 1,
        "amount_below_minimum": 2,
    }
    assert sum(x["event_count"] for x in summary["industry_chains"]) == 4
    events = read(output, "events.json")
    assert events[0]["investors"] == ["机构甲"]
    assert events[0]["amount_review_required"] is False
    assert events[1]["angel_size"] == "undisclosed"
    assert events[0]["amount_display"] == "1.00 亿元"
    rankings = read(output, "rankings.json")
    assert len(rankings["top_projects"]) == 2  # sub-5 amounts excluded
    assert rankings["industry_nodes"][0]["amount_wan"] == "30000"
    assert (output / "raw/input.json").read_bytes() == source.read_bytes()
    assert len(read(output, "excluded.json")) == 6
    assert read(output, "progress.json")["status"] == "complete"


@pytest.mark.parametrize(
    "changes",
    [
        dict(amount_wan=True),
        dict(amount_wan="100万元"),
        dict(amount_wan=-1),
        dict(event_date="2026-02-30"),
        dict(investors="机构甲"),
        dict(company_name=123),
        dict(evidence_level="verified"),
        dict(industry_chain=["芯片"]),
    ],
)
def test_invalid_records_are_audited_and_block_conclusions(tmp_path, changes):
    row = event(**changes)
    result, output, _ = run_cli(tmp_path, [row])
    assert result.returncode != 0
    assert not (output / "summary.json").exists()
    assert read(output, "excluded.json")[0]["raw_record"] == row
    assert read(output, "excluded.json")[0]["reason"] == "invalid_record"


def test_all_undisclosed_is_valid_not_field_drift(tmp_path):
    result, output, _ = run_cli(tmp_path, [event(amount_wan=None)])
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["disclosed_amount_wan"] is None
    assert read(output, "summary.json")["undisclosed_count"] == 1
    rankings = read(output, "rankings.json")
    assert rankings["top_projects"] == []
    assert rankings["industry_nodes"] == []
    assert rankings["featured_projects"][0]["amount_wan"] is None


def test_round_override_and_boundary_classification(tmp_path):
    result, output, _ = run_cli(
        tmp_path,
        [event(finance_round="种子轮"), event(amount_wan=9999)],
        args=("--rounds", "种子轮", "天使轮"),
    )
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["rounds_overridden"] is True
    assert read(output, "events.json")[1]["angel_size"] == "small"


def test_ascii_boundaries_and_raw_industry_preserved(tmp_path):
    result, output, _ = run_cli(
        tmp_path,
        [
            event(industry_node="retail training"),
            event(company_name="乙", industry_node="AI SaaS"),
        ],
    )
    assert result.returncode == 0, result.stderr
    events = read(output, "events.json")
    assert [r["industry_chain"] for r in events] == ["其他", "人工智能"]
    assert events[0]["industry_node"] == "retail training"
    assert read(output, "summary.json")["data_notes"]


def test_wrong_amount_unit_rejected(tmp_path):
    result, output, _ = run_cli(tmp_path, [event()], {"amount_unit": "元"})
    assert result.returncode != 0
    assert not (output / "summary.json").exists()


def test_missing_pagination_marker_is_rejected(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(
        json.dumps({"amount_unit": "万元", "events": [event()]}), encoding="utf-8"
    )
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(source),
            "--output-dir",
            str(tmp_path / "out"),
        ],
        capture_output=True,
    )
    assert result.returncode != 0
    assert b"pagination_complete" in result.stderr


def test_missing_amount_key_is_invalid_not_undisclosed(tmp_path):
    row = event()
    del row["amount_wan"]
    result, output, _ = run_cli(tmp_path, [row])
    assert result.returncode != 0
    assert "amount_wan" in result.stderr
    assert read(output, "excluded.json")[0]["raw_record"] == row


@pytest.mark.parametrize("value", [None, "", 0])
def test_undisclosed_values_never_become_zero_amounts(tmp_path, value):
    result, output, _ = run_cli(tmp_path, [event(amount_wan=value)])
    assert result.returncode == 0, result.stderr
    row = read(output, "events.json")[0]
    assert row["amount_wan"] is None
    assert row["amount_display"] == "未披露"
    assert read(output, "summary.json")["industry_chains"][0]["amount_wan"] is None


def test_fallback_key_includes_round_amount_and_sorted_investors(tmp_path):
    rows = [
        event(investors=["乙", "甲"]),
        event(investors=["甲", "乙", "未公开"]),
        event(finance_round="A轮"),
        event(amount_wan=101),
        event(investors=["丙"]),
    ]
    result, output, _ = run_cli(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["event_count"] == 4
    assert read(output, "summary.json")["exclusion_counts"] == {"duplicate": 1}


def test_id_takes_precedence_over_fallback_and_evidence_is_preserved(tmp_path):
    result, output, _ = run_cli(
        tmp_path,
        [event(event_id="one", evidence_level="inferred"), event(event_id="two")],
    )
    assert result.returncode == 0, result.stderr
    rows = read(output, "events.json")
    assert len(rows) == 2
    assert rows[0]["evidence_level"] == "inferred"


def test_empty_completed_result_is_valid(tmp_path):
    result, output, _ = run_cli(tmp_path, [])
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["event_count"] == 0


def test_default_week_uses_iso_week_year_and_explicit_scope_wins(tmp_path):
    source = tmp_path / "input.json"
    source.write_text(
        json.dumps({"pagination_complete": True, "amount_unit": "万元", "events": []}),
        encoding="utf-8",
    )
    output = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(source),
            "--output-dir",
            str(output),
            "--as-of",
            "2021-01-04",
        ],
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    summary = read(output, "summary.json")
    assert (summary["start_date"], summary["end_date"], summary["iso_week"]) == (
        "2020-12-28",
        "2021-01-03",
        "2020-W53",
    )
    result, output, _ = run_cli(
        tmp_path,
        [event()],
        {"start_date": "2020-01-01", "end_date": "2020-01-02", "rounds": ["B轮"]},
        args=("--rounds", "天使轮"),
    )
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["event_count"] == 1


def test_existing_progress_and_raw_files_are_not_overwritten(tmp_path):
    result, output, source = run_cli(tmp_path, [event()])
    assert result.returncode == 0, result.stderr
    before = {p.name: p.read_bytes() for p in output.glob("*.json")}
    again = subprocess.run(
        [sys.executable, str(SCRIPT), str(source), "--output-dir", str(output)],
        capture_output=True,
    )
    assert again.returncode != 0
    assert before == {p.name: p.read_bytes() for p in output.glob("*.json")}


@pytest.mark.parametrize(
    "field,empty",
    [
        ("industry_node", ""),
        ("investors", []),
        ("industry_node", None),
        ("investors", None),
    ],
)
def test_explicit_undisclosed_columns_record_coverage(tmp_path, field, empty):
    result, output, _ = run_cli(tmp_path, [event(**{field: empty})])
    assert result.returncode == 0, result.stderr
    assert read(output, "summary.json")["field_coverage"][field] == 0


def test_invalid_date_range_fails_with_progress(tmp_path):
    result, output, _ = run_cli(tmp_path, [], args=("--start-date", "2026-12-01"))
    assert result.returncode != 0
    assert read(output, "progress.json")["status"] == "failed"


def test_json_decimal_digits_survive_without_float_roundtrip(tmp_path):
    source = tmp_path / "exact.json"
    payload = {"pagination_complete": True, "amount_unit": "万元", "events": [event()]}
    text = json.dumps(payload).replace(
        '"amount_wan": 100', '"amount_wan": 100.12345678901234567890123456789'
    )
    source.write_text(text, encoding="utf-8")
    output = tmp_path / "out"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            str(source),
            "--output-dir",
            str(output),
            "--start-date",
            "2026-11-23",
            "--end-date",
            "2026-11-29",
        ],
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert (
        read(output, "summary.json")["disclosed_amount_wan"]
        == "100.12345678901234567890123456789"
    )


def test_explicit_chain_is_preserved_and_does_not_replace_source_node(tmp_path):
    result, output, _ = run_cli(
        tmp_path, [event(industry_node="芯片", industry_chain="前沿科技")]
    )
    assert result.returncode == 0, result.stderr
    row = read(output, "events.json")[0]
    assert row["industry_node"] == "芯片"
    assert row["industry_chain"] == "前沿科技"
