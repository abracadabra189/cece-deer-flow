"""端到端流水线：CLI 编排、制品渲染降级与真实兄弟渲染器冒烟。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import _insight_helpers as helpers

TITLE = "上海市集成电路产业洞察报告"


def base_args(tmp_path: Path, fixture: Path, out: Path) -> list[str]:
    return [
        "--region",
        "上海市",
        "--industry",
        "集成电路",
        "--region-code",
        "310000",
        "--industry-code",
        "XHICC005006",
        "--as-of",
        "2026-12-07",
        "--fixture",
        str(fixture),
        "--out",
        str(out),
    ]


def test_cli_runs_every_stage_and_renders_four_artifacts(tmp_path: Path) -> None:
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    renderer = helpers.write_stub_renderer(tmp_path / "render.py")
    out = tmp_path / "out"

    result = helpers.run_cli(
        base_args(tmp_path, fixture, out) + ["--renderer", str(renderer), "--skip-brand-checks"]
    )
    assert result.returncode == 0, result.stdout + result.stderr

    payload = json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["title"] == TITLE
    for fmt in ("md", "html", "docx", "pdf"):
        assert Path(payload["artifacts"][fmt]).is_file()
        assert Path(payload["artifacts"][fmt]).name == f"{TITLE}.{fmt}"

    validation = json.loads(Path(payload["validation"]).read_text(encoding="utf-8"))
    assert validation["passed"] is True

    check = json.loads(Path(payload["artifact_check"]).read_text(encoding="utf-8"))
    assert check["status"] == "ok"
    assert check["formats"] == ["md", "html", "docx", "pdf"]
    assert check["unavailable_formats"] == []

    progress = json.loads((out / "work" / "progress.json").read_text(encoding="utf-8"))
    assert progress["S1_scope"]["status"] == "passed"
    assert progress["S2_collect"]["status"] == "passed"
    assert progress["S3_editorial"]["status"] == "passed"
    assert progress["S4_content"]["status"] == "passed"
    assert progress["S5_validation"]["status"] == "passed"
    assert progress["S6_render"]["status"] == "ok"

    content = json.loads((out / "work" / "content" / "content.json").read_text(encoding="utf-8"))
    assert [b["text"] for b in content["blocks"] if b["type"] == "heading" and b["level"] == 1] == [
        "执行摘要",
        "区域产业概况",
        "产业政策",
        "产业活跃度监测",
        "区域对标分析",
        "重点企业动向",
        "结论与建议",
        "附录：方法论与数据口径",
    ]


def test_cli_degrades_when_the_renderer_lacks_a_format(tmp_path: Path) -> None:
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    renderer = helpers.write_stub_renderer(tmp_path / "render.py", formats=("docx", "pdf"))
    out = tmp_path / "out"

    result = helpers.run_cli(
        base_args(tmp_path, fixture, out) + ["--renderer", str(renderer), "--skip-brand-checks"]
    )
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["status"] == "degraded"
    assert payload["unavailable_formats"] == ["md", "html"]
    assert any(issue["format"] == "md" for issue in payload["issues"])
    assert (out / f"{TITLE}.docx").is_file()
    assert not (out / f"{TITLE}.md").exists()


def test_cli_fails_when_the_renderer_crashes(tmp_path: Path) -> None:
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    renderer = helpers.write_failing_renderer(tmp_path / "render.py")
    out = tmp_path / "out"

    result = helpers.run_cli(
        base_args(tmp_path, fixture, out) + ["--renderer", str(renderer), "--skip-brand-checks"]
    )
    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["status"] == "failed"
    assert "渲染或品牌校验未通过" in result.stderr


def test_cli_exits_two_when_the_scope_needs_clarification(tmp_path: Path) -> None:
    spec = helpers.fixture_spec()
    spec["responses"]["search_region_by_name"] = {
        "response": {
            "状态码": "查询成功",
            "数据": {
                "树": [
                    {"名称": "朝阳区", "代码": "110105", "等级": "区县级"},
                    {"名称": "朝阳区", "代码": "220104", "等级": "区县级"},
                ]
            },
        }
    }
    fixture = helpers.write_fixture(tmp_path / "fixture.json", spec)
    out = tmp_path / "out"

    result = helpers.run_cli(
        [
            "--region",
            "朝阳区",
            "--industry",
            "集成电路",
            "--fixture",
            str(fixture),
            "--out",
            str(out),
        ]
    )
    assert result.returncode == 2
    payload = json.loads(result.stdout)
    assert payload["status"] == "needs_clarification"
    assert len(payload["inspection"]["region"]["candidates"]) == 2
    assert not (out / f"{TITLE}.md").exists()


def test_cli_builds_without_rendering(tmp_path: Path) -> None:
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    out = tmp_path / "out"

    result = helpers.run_cli(base_args(tmp_path, fixture, out) + ["--skip-render"])
    assert result.returncode == 0, result.stdout + result.stderr
    payload = json.loads(result.stdout)
    assert payload["rendered"] is False
    assert Path(payload["content"]).is_file()
    assert not (out / "artifact_check.json").exists()


def test_rerun_is_idempotent(tmp_path: Path) -> None:
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    renderer = helpers.write_stub_renderer(tmp_path / "render.py")
    out = tmp_path / "out"
    args = base_args(tmp_path, fixture, out) + ["--renderer", str(renderer), "--skip-brand-checks"]

    for _ in range(2):
        result = helpers.run_cli(args)
        assert result.returncode == 0, result.stdout + result.stderr

    records = json.loads((out / "work" / "取数记录.json").read_text(encoding="utf-8"))
    ids = [record["id"] for record in records["queries"]]
    assert len(ids) == len(set(ids))  # 重跑不会重复落取数记录


def test_real_internal_renderer_produces_checked_artifacts(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    pytest.importorskip("fitz")
    fixture = helpers.write_fixture(tmp_path / "fixture.json")
    out = tmp_path / "out"
    formats = ["md", "html", "docx"]
    try:  # PDF 依赖 WeasyPrint，缺失时只请求其余格式
        import weasyprint  # noqa: F401

        formats.append("pdf")
    except ImportError:
        pass

    result = helpers.run_cli(base_args(tmp_path, fixture, out) + ["--formats", ",".join(formats)])
    assert result.returncode == 0, result.stdout + result.stderr

    payload = json.loads(result.stdout)
    assert payload["status"] == "ok", payload["issues"]
    assert payload["unavailable_formats"] == []
    check = json.loads(Path(payload["artifact_check"]).read_text(encoding="utf-8"))
    assert check["passed"] is True
    assert check["checker"] == "check_artifact.py"
    for fmt in formats:
        assert (out / f"{TITLE}.{fmt}").is_file()
    assert check["expected"]["tables"] >= 15
    assert check["expected"]["figures"] >= 10
