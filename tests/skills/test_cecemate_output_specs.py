"""Output-spec tests for the CeCeMate deterministic artifact engine.

`content.json` is the only source of truth: Markdown, HTML, DOCX and PDF are
rendered from it by `scripts/render.py`, share one heading-numbering rule, and
are validated together by `scripts/check_artifact.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "public" / "cecemate-format"
SCRIPTS = SKILL / "scripts"
CHART = SKILL / "examples" / "figures" / "chart.svg"


def _run(script: Path, *args: object) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(script), *(str(arg) for arg in args)],
        text=True,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def _workspace(tmp_path: Path, payload: dict) -> Path:
    workspace = tmp_path / "workspace"
    (workspace / "figures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(CHART, workspace / "figures" / "chart.svg")
    content = workspace / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return content


def _web_blocks_payload() -> dict:
    return {
        "meta": {"title": "组件全格式", "date": "2026-11-24"},
        "blocks": [
            {
                "type": "hero",
                "title": "产业风险简报",
                "lead": "一句话导语。",
                "chips": ["报告编号：A-1", "更新时间：2026-11-24"],
                "tags": [{"text": "信息", "tone": "info"}],
            },
            {
                "type": "metrics",
                "items": [
                    {
                        "label": "成交额",
                        "value": "18,426",
                        "unit": "万元",
                        "change": "↑ 23.8%",
                        "tone": "success",
                    }
                ],
            },
            {
                "type": "chart_row",
                "primary": {"src": "figures/chart.svg", "caption": "图 1　趋势", "source": "来源：测试"},
                "secondary": {"src": "figures/chart.svg", "caption": "图 2　结构", "source": "来源：测试"},
            },
            {
                "type": "conclusion",
                "title": "综合研判",
                "paragraphs": ["判断正文。"],
                "findings": ["发现一", "发现二"],
            },
            {"type": "matrix", "items": [{"title": "主体 A", "status": "风险", "text": "说明。"}]},
            {"type": "timeline", "items": [{"date": "2026-11-21", "title": "事件一", "text": "说明。"}]},
            {"type": "tags", "items": [{"text": "关注", "tone": "warning"}]},
            {
                "type": "data_note",
                "source": "测试数据",
                "scope": "全量",
                "period": "2026 年",
                "limitations": ["样本有限"],
            },
            {"type": "callout", "tone": "warning", "text": "需要复核。"},
            {"type": "actions", "items": [{"label": "下载", "href": "#", "variant": "primary"}]},
        ],
    }


def test_output_name_prefers_meta_filename_then_title(tmp_path: Path) -> None:
    payload = {"meta": {"title": "报告标题", "filename": "自定义名称", "date": "2026-11-18"}, "blocks": [
        {"type": "paragraph", "text": "正文。"}
    ]}
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    assert (tmp_path / "out" / "自定义名称.md").is_file()
    assert not (tmp_path / "out" / "报告标题.md").exists()


def test_output_name_sanitizes_illegal_and_reserved_names(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(
        json.dumps(
            {
                "meta": {"title": "报告:2026/Q3?", "date": "2026-11-18"},
                "blocks": [{"type": "paragraph", "text": "正文。"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "illegal").returncode == 0
    assert (tmp_path / "illegal" / "报告-2026-Q3-.md").is_file()

    content.write_text(
        json.dumps(
            {
                "meta": {"title": "标题", "filename": "CON", "date": "2026-11-18"},
                "blocks": [{"type": "paragraph", "text": "正文。"}],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    assert _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "reserved").returncode == 0
    assert (tmp_path / "reserved" / "文档.md").is_file()


def test_render_adapter_produces_title_named_files(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = _workspace(tmp_path, _web_blocks_payload())
    out = tmp_path / "outputs" / "组件全格式"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,html,docx")
    assert result.returncode == 0, result.stderr
    for suffix in ("md", "html", "docx"):
        assert (out / f"组件全格式.{suffix}").is_file()
    assert not (out / "组件全格式.pdf").exists()


def test_figures_resolve_relative_to_content_json(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = _workspace(tmp_path, _web_blocks_payload())
    out = tmp_path / "outputs"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,docx", "--skip-check")
    assert result.returncode == 0, result.stderr

    markdown = (out / "组件全格式.md").read_text(encoding="utf-8")
    assert "![图 1　趋势](figures/figure-01.svg)" in markdown
    assert "![图 2　结构](figures/figure-02.svg)" in markdown
    assert (out / "figures" / "figure-01.svg").is_file()
    assert (out / "figures" / "figure-02.svg").is_file()
    assert any(path.suffix == ".png" for path in (out / "figures").iterdir())


def test_web_only_blocks_render_in_every_format(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = _workspace(tmp_path, _web_blocks_payload())
    out = tmp_path / "outputs"

    render = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,html,docx")
    assert render.returncode == 0, render.stderr

    markdown = (out / "组件全格式.md").read_text(encoding="utf-8")
    for fragment in ("**产业风险简报**", "一句话导语。", "- 成交额：18,426 万元（↑ 23.8%）", "标签：信息"):
        assert fragment in markdown

    page = (out / "组件全格式.html").read_text(encoding="utf-8")
    for class_name in ("hero", "metrics", "chart-row", "conclusion-grid", "matrix-grid", "timeline"):
        assert class_name in page

    from docx import Document

    texts = [paragraph.text for paragraph in Document(out / "组件全格式.docx").paragraphs]
    for fragment in ("产业风险简报", "一句话导语。", "成交额：18,426 万元（↑ 23.8%）", "标签：信息"):
        assert any(fragment in text for text in texts)

    check = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "md,html,docx")
    assert check.returncode == 0, check.stderr
    report = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    assert report["expected"]["figures"] == 2
    for fmt in ("md", "html", "docx"):
        assert report["artifacts"][fmt]["counts"]["figures"] == 2


def test_markdown_keeps_source_text_verbatim(tmp_path: Path) -> None:
    payload = {
        "meta": {"title": "原文保真", "date": "2026-11-18"},
        "blocks": [
            {"type": "paragraph", "text": "成交额 **18,426.6 万元**，同比增长 23.8%。"},
            {"type": "list", "ordered": True, "items": ["第一项", "第二项"]},
            {"type": "paragraph", "text": "第二段。"},
        ],
    }
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    markdown = (tmp_path / "out" / "原文保真.md").read_text(encoding="utf-8")
    assert "成交额 **18,426.6 万元**，同比增长 23.8%。" in markdown
    assert "1. 第一项\n2. 第二项" in markdown
    assert "第二段。" in markdown


def test_article_numbering_mode_is_shared(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = {
        "meta": {"title": "条款编号", "date": "2026-11-18", "numbering": "article"},
        "blocks": [
            {"type": "heading", "level": 1, "text": "定义"},
            {"type": "heading", "level": 2, "text": "术语"},
            {"type": "heading", "level": 1, "text": "义务"},
        ],
    }
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,html,docx", "--skip-check")
    assert result.returncode == 0, result.stderr

    markdown = (out / "条款编号.md").read_text(encoding="utf-8")
    page = (out / "条款编号.html").read_text(encoding="utf-8")
    from docx import Document

    texts = [paragraph.text for paragraph in Document(out / "条款编号.docx").paragraphs]
    for rendered in ("第一条　定义", "1.1 术语", "第二条　义务"):
        assert rendered in markdown
        assert rendered in page
        assert rendered in texts


def test_check_artifact_fails_and_reports_when_a_format_is_missing(tmp_path: Path) -> None:
    content = _workspace(tmp_path, _web_blocks_payload())
    out = tmp_path / "outputs"

    result = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "md,html")
    assert result.returncode == 1
    assert "A-FILE" in result.stderr
    report = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert {issue.split("：")[0] for issue in report["issues"]} == {"A-FILE"}


def test_render_rejects_unknown_block_in_every_format(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = {
        "meta": {"title": "未知块", "date": "2026-11-18"},
        "blocks": [{"type": "mystery"}],
    }
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    for script in ("render_md.py", "content_blocks.py", "render_docx.py"):
        result = _run(SCRIPTS / script, content, "--out", tmp_path / "out")
        assert result.returncode == 1
        assert "mystery" in result.stderr
