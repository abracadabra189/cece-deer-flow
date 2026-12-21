"""Regression tests for the CeCeMate format skill (content.json -> MD/HTML/DOCX/PDF)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "skills" / "public" / "cecemate-format"
SCRIPTS = SKILL / "scripts"
CONFIG = SKILL / "brand-config.json"
LOGO = SKILL / "assets" / "logo.png"
TEMPLATE = SKILL / "templates" / "doc.docx"
ONE_PIXEL_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"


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


def _skip_without_toc_update(result: subprocess.CompletedProcess[str]) -> None:
    """Skip when LibreOffice / UNO Python cannot update the table of contents."""
    message = (result.stderr or "") + (result.stdout or "")
    if result.returncode != 0 and ("LibreOffice" in message or "UNO" in message):
        pytest.skip("目录页码更新需要 LibreOffice 与 UNO Python")


def _copy_zip(source: Path, target: Path, replacements: dict[str, bytes]) -> None:
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(target, "w") as dst:
        for info in src.infolist():
            dst.writestr(info, replacements.get(info.filename, src.read(info.filename)))


def test_brand_config_and_logo_hash_match() -> None:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    assert config["assets"]["logo"]["sha256"] == hashlib.sha256(LOGO.read_bytes()).hexdigest()
    assert config["assets"]["logo"]["width"] == 2529
    assert config["assets"]["logo"]["height"] == 480
    assert set(config["cover_pairs"]) == {f"pair-{i:02d}" for i in range(1, 9)}
    for name in config["cover_pairs"]:
        for side in ("front", "back"):
            data = (SKILL / "assets" / "covers" / name / f"{side}.png").read_bytes()
            assert data.startswith(b"\x89PNG\r\n\x1a\n")
            assert tuple(int.from_bytes(data[i:i + 4], "big") for i in (16, 20)) == (2488, 3519)


@pytest.mark.parametrize(
    ("period", "expected"),
    [
        ("2026-11-01 至 2026-11-30", "2026年11月"),
        ("2028-02-01–2028-02-29", "2028年2月"),
        ("2026-12-08 至 2026-12-15", "2026年12月"),
        ("2026-11-23–2026-11-29", "2026年11月"),
        ("2026-12-28 至 2027-01-03", "2027年1月"),
        ("2026年12月28日至2027年1月3日", "2027年1月"),
        ("2026-09", "2026年9月"),
        ("最近一周", "2026年11月"),
        ("", "2026年11月"),
    ],
)
def test_cover_date_always_displays_year_and_month(monkeypatch, period, expected):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from covers import cover_date

    assert cover_date({"period": period, "date": "2026-11-18"}) == expected


def test_cover_uses_reporting_month_without_changing_the_observation_period(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from covers import cover_date

    period = "2026-12-01 至 2026-12-15"
    meta = {"title": "江苏省生物制造产业新成立企业风险监控月报", "period": period, "date": "2027-01-02"}
    assert cover_date(meta) == "2026年12月"
    assert meta["period"] == period
    assert cover_date({**meta, "title": "企业风险简报"}) == "2026年12月"
    assert cover_date({**meta, "period": "2026-12-20 至 2027-01-02"}) == "2027年1月"
    assert cover_date({**meta, "cover_month": "2026-11"}) == "2026年11月"
    with pytest.raises(ValueError, match="meta.cover_month"):
        cover_date({**meta, "cover_month": "2026-13"})
    with pytest.raises(ValueError, match="meta.cover_month"):
        cover_date({"period": "最近一周", "date": "待定"})


def test_all_cover_pairs_keep_figma_type_and_wrap_report_titles(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    from covers import ART_SCALE, fit_text, select_pair

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    reference = "徐汇区重点行业企业\n动态监测分析月报"
    title = "上海市类脑智能产业企业月度风险监测报告"
    for key in config["cover_pairs"]:
        pair = select_pair({}, config, key)
        assert pair.title.font == "Alimama ShuHeiTi"
        assert pair.date.font == "Roboto Medium"
        lines, size = fit_text(reference, pair.title, 3)
        assert lines == reference.splitlines()
        assert size == 64 * ART_SCALE
        lines, size = fit_text("2026年11月", pair.date, 1)
        assert lines == ["2026年11月"]
        assert size == 32 * ART_SCALE
        lines, _ = fit_text(title, pair.title, 3)
        assert "".join(lines) == title
        assert any("企业" in line for line in lines)


@pytest.mark.parametrize("installed", ["Alimama ShuHeiTi\n", ""])
def test_word_cover_uses_a_known_font_when_design_font_is_absent(monkeypatch, installed):
    pytest.importorskip("docx")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import docx_covers

    monkeypatch.setattr(docx_covers, "check_output", lambda *args, **kwargs: installed)
    assert docx_covers._cover_font.__wrapped__("Alimama ShuHeiTi") == (
        "Alimama ShuHeiTi" if installed else "Noto Sans CJK SC"
    )


def test_word_cover_font_probe_failure_keeps_the_configured_font(monkeypatch):
    pytest.importorskip("docx")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import docx_covers

    def fail(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "fc-list")

    monkeypatch.setattr(docx_covers, "check_output", fail)
    assert docx_covers._cover_font.__wrapped__("Alimama ShuHeiTi") == "Alimama ShuHeiTi"


def test_word_cover_supports_templates_without_a_font_table(monkeypatch):
    pytest.importorskip("docx")
    from docx import Document
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    monkeypatch.syspath_prepend(str(SCRIPTS))
    from covers import select_pair
    from docx_covers import apply_front

    doc = Document(TEMPLATE)
    font_table = next(rel for rel in doc.part.rels.values() if rel.reltype == RT.FONT_TABLE)
    doc.part.drop_rel(font_table.rId)
    with pytest.raises(KeyError):
        doc.part.part_related_by(RT.FONT_TABLE)

    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    meta = {"title": "封面测试", "date": "2026-11-18"}
    apply_front(doc, select_pair(meta, config, "pair-01"), meta)
    assert doc.paragraphs[1].text == meta["title"]
    assert doc.paragraphs[0]._p.xpath(".//wp:docPr/@descr") == ["cecemate-date:2026年11月"]


def test_skill_entrypoint_is_discoverable() -> None:
    content = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert "name: cecemate-format" in content
    assert "display_name: CeCeMate产物视觉规范" in content
    assert "references/content-schema.md" in content


def test_doc_template_passes_required_check() -> None:
    result = _run(
        SKILL / "scripts" / "check_doc_required.py",
        TEMPLATE,
        "--allow-placeholders",
    )
    assert result.returncode == 0, result.stderr
    assert "通过" in result.stdout


def test_doc_cover_has_no_header_and_header_name_is_right_aligned() -> None:
    pytest.importorskip("docx")
    from docx import Document
    from docx.enum.text import WD_TAB_ALIGNMENT

    document = Document(TEMPLATE)
    cover_header = "".join(paragraph.text for paragraph in document.sections[0].header.paragraphs)
    assert cover_header.strip() == ""

    header = document.sections[1].header.paragraphs[0]
    assert "{{DOC_NAME}}" in header.text
    assert any(tab.alignment == WD_TAB_ALIGNMENT.RIGHT and abs(tab.position.cm - 17.18) < 0.05 for tab in header.paragraph_format.tab_stops)


def test_doc_checker_rejects_missing_disclaimer(tmp_path: Path) -> None:
    target = tmp_path / "missing-disclaimer.docx"
    with zipfile.ZipFile(TEMPLATE) as archive:
        document = archive.read("word/document.xml")
    document = document.replace("内容由 AI 生成，请核实重要信息".encode(), "普通正文".encode())
    _copy_zip(TEMPLATE, target, {"word/document.xml": document})

    result = _run(SKILL / "scripts" / "check_doc_required.py", target)
    assert result.returncode == 1
    assert "D-DISCLAIMER" in result.stderr


def test_doc_checker_ignores_non_logo_layout_issues(tmp_path: Path) -> None:
    target = tmp_path / "bad-layout.docx"
    with zipfile.ZipFile(TEMPLATE) as archive:
        document = archive.read("word/document.xml")
    document = document.replace(b'w:top="1361"', b'w:top="567"')
    document = document.replace(b'w:left="1083"', b'w:left="567"')
    _copy_zip(TEMPLATE, target, {"word/document.xml": document})

    result = _run(
        SKILL / "scripts" / "check_doc_required.py",
        target,
        "--allow-placeholders",
    )
    assert result.returncode == 0, result.stderr


def test_doc_checker_rejects_blank_page_from_consecutive_breaks(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    from docx import Document

    document = Document(TEMPLATE)
    placeholder = next(p for p in document.paragraphs if "{{CONTENT_PLACEHOLDER}}" in p.text)
    page_break = document.add_page_break()
    placeholder._p.addprevious(page_break._p)
    target = tmp_path / "blank-page.docx"
    document.save(target)

    result = _run(
        SKILL / "scripts" / "check_doc_required.py",
        target,
        "--allow-placeholders",
    )
    assert result.returncode == 1
    assert "D-BLANK-PAGE" in result.stderr


def test_doc_checker_rejects_stretched_logo(tmp_path: Path) -> None:
    target = tmp_path / "stretched-logo.docx"
    with zipfile.ZipFile(TEMPLATE) as archive:
        document = archive.read("word/document.xml")
    document = document.replace(b'cx="2086425"', b'cx="300000"', 1)
    _copy_zip(TEMPLATE, target, {"word/document.xml": document})

    result = _run(
        SKILL / "scripts" / "check_doc_required.py",
        target,
        "--allow-placeholders",
    )
    assert result.returncode == 1
    assert "D-LOGO-ASPECT" in result.stderr


def test_doc_checker_rejects_external_image(tmp_path: Path) -> None:
    target = tmp_path / "external-image.docx"
    with zipfile.ZipFile(TEMPLATE) as archive:
        rels = archive.read("word/_rels/document.xml.rels")
    rels = rels.replace(
        b"</Relationships>",
        b'<Relationship Id="rIdExt" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="https://example.com/x.png" TargetMode="External"/></Relationships>',
    )
    _copy_zip(TEMPLATE, target, {"word/_rels/document.xml.rels": rels})

    result = _run(
        SKILL / "scripts" / "check_doc_required.py",
        target,
        "--allow-placeholders",
    )
    assert result.returncode == 1
    assert "D-EXTERNAL" in result.stderr


def test_doc_checker_rejects_tampered_logo(tmp_path: Path) -> None:
    target = tmp_path / "tampered-logo.docx"
    with zipfile.ZipFile(TEMPLATE) as archive:
        names = [name for name in archive.namelist() if name.startswith("word/media/")]
    _copy_zip(TEMPLATE, target, {name: ONE_PIXEL_PNG for name in names})

    result = _run(SKILL / "scripts" / "check_doc_required.py", target)
    assert result.returncode == 1
    assert "D-LOGO" in result.stderr


def _content_payload() -> dict:
    return {
        "meta": {
            "title": "行业洞察人工智能企业风险研究报告",
            "date": "2026-11-18",
            "period": "2026-10-20 至 2026-11-12",
            "scope": "企业风险数据",
            "author": "CeCeMate 自动生成",
        },
        "blocks": [
            {"type": "heading", "level": 1, "text": "整体表现"},
            {"type": "paragraph", "text": "正文段落。"},
            {
                "type": "table",
                "caption": "表 1　经济核心指标情况",
                "source": "数据来源：行业洞察中台",
                "columns": [
                    {"label": "指标", "align": "left", "width_cm": 8},
                    {"label": "本期", "align": "right", "width_cm": 9},
                ],
                "rows": [["融资额（万元）", "18,426.6"]],
            },
            {
                "type": "data_note",
                "source": "测试数据",
                "scope": "全量",
                "period": "2026 年",
                "limitations": ["样本有限"],
            },
        ],
    }


def test_output_names_follow_title(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["meta"]["title"] = "我的报告"
    del payload["meta"]["period"]
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    pytest.importorskip("docx")
    docx = _run(SKILL / "scripts" / "render_docx.py", content, "--out", out)
    assert docx.returncode == 0, docx.stderr
    from docx import Document

    assert Document(out / "我的报告.docx").paragraphs[0]._p.xpath(".//wp:docPr/@descr") == ["cecemate-date:2026年11月"]


def test_legacy_config_cannot_shorten_word_notice(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    from docx import Document

    short = "内容由 AI 生成，请核实重要信息"
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    config["doc"]["disclaimer"]["text"] = short
    legacy = tmp_path / "legacy.json"
    legacy.write_text(json.dumps(config), encoding="utf-8")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload()), encoding="utf-8")
    for fmt in ("docx", "md"):
        result = _run(SCRIPTS / f"render_{fmt}.py", content, "--out", tmp_path, "--config", legacy)
        assert result.returncode == 0, result.stderr
    path = next(tmp_path.glob("*.docx"))
    doc = Document(path)
    notice = next(p for p in doc.paragraphs if p.text.startswith(short))
    assert notice.text.endswith("据此操作风险自担。")
    notice.text = short
    doc.save(path)
    result = _run(SCRIPTS / "check_doc_required.py", path, "--config", legacy)
    assert result.returncode != 0 and "D-DISCLAIMER" in result.stderr


def test_render_defaults_to_docx_only(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = _content_payload()
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SKILL / "scripts" / "render.py", content, "--out", out)
    assert result.returncode == 0, result.stderr
    path = out / "行业洞察人工智能企业风险研究报告.docx"
    from docx import Document

    doc = Document(path)
    text = "\n".join(paragraph.text for paragraph in doc.paragraphs)
    assert "行业洞察人工智能企业风险研究报告" in text.replace("\n", "")
    assert doc.paragraphs[0]._p.xpath(".//wp:docPr/@descr") == ["cecemate-date:2026年11月"]
    assert not doc.paragraphs[1]._p.xpath("./w:pPr/w:framePr")
    for paragraph in (doc.sections[0].header.paragraphs[0], doc.paragraphs[-1]):
        assert paragraph._p.xpath(".//wp:anchor/@behindDoc") == ["1"]
        assert paragraph._p.xpath(".//*[local-name()='imagedata']/@r:id") == paragraph._p.xpath(".//a:blip/@r:embed")
    assert text.rstrip().endswith("内容由 AI 生成，请核实重要信息。内容由 CeCeMate 智能体生成，可能存在遗漏、滞后或理解偏差；不构成决策依据，据此操作风险自担。")
    assert text.count("内容由 AI 生成，请核实重要信息") == 1
    notice = next(p for p in doc.paragraphs if p.text.startswith("内容由 AI"))
    assert notice.paragraph_format.keep_together
    assert not notice._p.xpath("./w:pPr/w:shd | ./w:pPr/w:pBdr")
    assert notice._p.xpath(".//wp:docPr/@descr") == ["cecemate-notice:background"]
    assert notice._p.xpath(".//wp:positionV/@relativeFrom") == ["line"]
    assert notice._p.xpath(".//wp:anchor/@behindDoc") == ["1"]
    assert notice._p.xpath(".//*[local-name()='imagedata']/@r:id") == notice._p.xpath(".//a:blip/@r:embed")
    from io import BytesIO
    from PIL import Image

    image_id = notice._p.xpath(".//a:blip/@r:embed")[0]
    with Image.open(BytesIO(doc.part.related_parts[image_id].blob)) as image:
        assert image.size == (706 * 4, 60 * 4)
        assert image.getpixel((0, 0)) == (255, 255, 255)
        assert image.getpixel((6 * 4, 0)) == (241, 248, 255)
    assert "中国经济信息社上海总部" not in text
    assert not (out / "行业洞察人工智能企业风险研究报告.html").exists()
    assert not (out / "行业洞察人工智能企业风险研究报告.pdf").exists()


def test_render_orchestrator_rejects_unknown_format(tmp_path: Path) -> None:
    payload = _content_payload()
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SKILL / "scripts" / "render.py", content, "--out", out, "--formats", "xlsx")
    assert result.returncode == 1
    assert "xlsx" in result.stderr.lower()
    assert not out.exists()


@pytest.mark.parametrize(("formats", "extensions"), [
    ("pdf", [".pdf"]),
    ("docx", [".docx", ".pdf"]),
    ("docx,pdf", [".docx", ".pdf"]),
])
def test_explicit_document_delivery(tmp_path: Path, formats: str, extensions: list[str]) -> None:
    pytest.importorskip("weasyprint")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", formats)
    assert result.returncode == 0, result.stderr
    assert [Path(line).suffix for line in result.stdout.splitlines()] == extensions
    assert sorted(p.suffix for p in out.iterdir() if p.suffix in {".docx", ".pdf"}) == extensions


def test_render_orchestrator_renders_requested_formats(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = _content_payload()
    payload["meta"]["title"] = "多格式验证"
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,html,docx")
    assert result.returncode == 0, result.stderr
    for suffix in ("md", "html", "docx"):
        assert (out / f"多格式验证.{suffix}").is_file()
    assert (out / "多格式验证.pdf").is_file()


def test_web_responsive_css(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    html = (out / "行业洞察人工智能企业风险研究报告.html").read_text(encoding="utf-8")
    assert "@media (max-width: 480px)" in html
    assert "min-width: 680px" in html
    assert "overflow-x: auto" in html
    assert "flex-wrap: wrap" in html


def test_web_preflight_allows_pages_without_data_note(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"] = [block for block in payload["blocks"] if block.get("type") != "data_note"]
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    result = _run(SKILL / "scripts" / "content_blocks.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr


def test_web_preflight_allows_a_single_metric_when_the_content_calls_for_it(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"].insert(1, {"type": "metrics", "items": [{"label": "唯一指标", "value": "1"}]})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    result = _run(SKILL / "scripts" / "content_blocks.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr


def test_web_modules_render(tmp_path: Path) -> None:
    shutil.copyfile(SKILL / "examples" / "figures" / "chart.svg", tmp_path / "chart.svg")
    payload = {
        "meta": {"title": "Web 组件测试", "date": "2026-11-24"},
        "blocks": [
            {
                "type": "hero",
                "title": "产业风险简报",
                "lead": "一句话导语。",
                "chips": ["报告编号：A-1", "更新时间：2026-11-24", "口径：测试"],
                "tags": [{"text": "信息", "tone": "info"}],
            },
            {
                "type": "metrics",
                "items": [
                    {"label": "成交额", "value": "18,426", "unit": "万元", "change": "↑ 23.8%", "tone": "success"},
                    {"label": "退款率", "value": "3.6", "unit": "%", "change": "↓ 0.9pct", "tone": "danger"},
                ],
            },
            {
                "type": "chart_row",
                "primary": {"src": "chart.svg", "caption": "图 1　趋势", "source": "来源：测试"},
                "secondary": {"src": "chart.svg", "caption": "图 2　结构", "source": "来源：测试"},
            },
            {
                "type": "conclusion",
                "title": "综合研判",
                "paragraphs": ["判断正文。"],
                "findings": ["发现一", "发现二", "发现三"],
            },
            {
                "type": "matrix",
                "items": [
                    {"title": "主体 A", "status": "风险", "tone": "danger", "text": "说明。"},
                    {"title": "主体 B", "status": "关注", "tone": "warning", "text": "说明。"},
                    {"title": "主体 C", "status": "达标", "tone": "success", "text": "说明。"},
                    {"title": "主体 D", "status": "待办", "tone": "todo", "text": "说明。"},
                ],
            },
            {
                "type": "timeline",
                "items": [
                    {"date": "2026-11-21", "title": "事件一", "text": "说明。"},
                    {"date": "2026-11-22", "title": "事件二", "text": "说明。"},
                    {"date": "2026-11-23", "title": "事件三", "text": "说明。"},
                    {"date": "2026-11-24", "title": "事件四", "text": "说明。"},
                ],
            },
            {"type": "data_note", "source": "测试数据", "scope": "全量", "period": "2026 年", "limitations": ["样本有限"]},
            {"type": "callout", "tone": "warning", "text": "需要复核。"},
            {"type": "actions", "items": [{"label": "下载", "href": "#", "variant": "primary"}]},
        ],
    }
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SKILL / "scripts" / "content_blocks.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    html = (tmp_path / "out" / "Web 组件测试.html").read_text(encoding="utf-8")
    for class_name in ("hero", "metrics", "chart-row", "conclusion-grid", "matrix-grid", "timeline", "data-note", "callout-warning", "actions"):
        assert class_name in html


def test_web_toc_renders_anchor_links(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"].insert(0, {"type": "toc", "title": "目录"})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SKILL / "scripts" / "content_blocks.py", content, "--out", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    html = (tmp_path / "out" / "行业洞察人工智能企业风险研究报告.html").read_text(encoding="utf-8")
    assert '<nav class="toc"' in html
    assert 'href="#sec-1"' in html
    assert "整体表现" in html


def _draft(tmp_path: Path, body: str, style: str = "") -> Path:
    draft = tmp_path / "report.html"
    draft.write_text(
        f'<!doctype html><html lang="zh-CN"><head><title>区域对比</title><style>{style}</style></head>'
        f"<body><main>{body}</main></body></html>", encoding="utf-8"
    )
    return draft


def test_designed_report_is_offline_and_recheckable(tmp_path: Path) -> None:
    (tmp_path / "plot.png").write_bytes(ONE_PIXEL_PNG)
    (tmp_path / "plot.svg").write_text('<svg viewBox="0 0 10 10"><circle r="3"/></svg>', encoding="utf-8")
    rows = [{"name": f"<a>{i}</a>", "score": i} for i in range(500)]
    (tmp_path / "rows.json").write_text(json.dumps(rows), encoding="utf-8")
    draft = _draft(
        tmp_path,
        '<nav><a href="#panel">对比</a></nav><article id="panel"><h1>区域对比</h1>'
        '<img src="plot.png"><img src="plot.svg"></article>'
        '<div data-cece-table="rows.json" data-columns="name,score"></div>',
        "h1, p {color:var(--blue-800)} @media (max-width:720px){article{display:block}}",
    )
    out = tmp_path / "out"
    result = _run(SCRIPTS / "render.py", draft, "--out", out, "--formats", "html")
    assert result.returncode == 0, result.stderr
    page = out / "区域对比.html"
    assert Path(result.stdout.strip()) == page
    source = page.read_text(encoding="utf-8")
    assert source.count("data:image/png;base64,") == 3
    assert source.count("内容由 AI 生成，请核实重要信息") == 1
    assert 'viewBox="0 0 10 10"' in source and ".cece-report h1" in source
    assert "rows.json" not in source and "plot.png" not in source
    assert source.count("<tr>") == 501 and "&lt;a&gt;499&lt;/a&gt;" in source
    assert "sha256-" in source and "default-src 'none'" in source
    assert '<base href="">' in source
    receipt = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    assert receipt["artifacts"]["html"]["table_rows"] == [500]
    check = (SCRIPTS / "check_artifact.py", draft, "--out", out)
    assert _run(*check).returncode == 0
    page.write_text(source.replace("499&lt;", "999&lt;"), encoding="utf-8")
    assert _run(*check).returncode != 0


@pytest.mark.parametrize("markup", [
    '<script>alert(1)</script>', '<img src="../escape.png">', '<iframe src="https://example.org"></iframe>',
    '<a href="#missing">目录</a>', '<a href="https://example.org">链接</a>',
    '<svg onload="alert(1)"></svg>', '<svg><foreignObject></foreignObject></svg>',
    '<p style="background:url(https://example.org)">正文</p>',
    '<div data-cece-table="data.json" data-columns="missing"></div>',
])
def test_draft_rejects_invalid_input_before_delivery(tmp_path: Path, markup: str) -> None:
    (tmp_path / "data.json").write_text('[{"name":"sample"}]', encoding="utf-8")
    draft = _draft(tmp_path, "<h1>测试</h1>" + markup)
    out = tmp_path / "out"
    result = _run(SCRIPTS / "render.py", draft, "--out", out, "--skip-check")
    assert result.returncode and result.stderr and not result.stdout
    assert not list(out.glob("*.html"))


@pytest.mark.parametrize("style", [
    '@import "https://example.org/fonts.css";',
    'section{background:image-set("other.png" 1x)}',
    'body{background:url(https://example.org/plot.png)}',
])
def test_designed_report_rejects_css_resources(tmp_path: Path, style: str) -> None:
    draft = _draft(tmp_path, "<h1>区域对比</h1>", style)
    result = _run(SCRIPTS / "render.py", draft, "--out", tmp_path / "out")
    assert result.returncode != 0 and not result.stdout


def test_designed_report_detects_overflow_when_browser_available(tmp_path: Path) -> None:
    draft = _draft(tmp_path, "<p>对比</p>", "p{width:9000px}")
    out = tmp_path / "out"
    result = _run(SCRIPTS / "render.py", draft, "--out", out)
    receipt = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    if receipt["layout"] != "checked":
        pytest.skip("未安装可用的 Playwright Chromium")
    assert result.returncode != 0 and "横向溢出" in result.stderr
    assert not list(out.glob("*.html"))


def test_web_checker_rejects_missing_footer_logo(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "行业洞察人工智能企业风险研究报告.html"
    html = page.read_text(encoding="utf-8")
    html = re.sub(r'<img class="footer-logo"[^>]*>', "", html)
    page.write_text(html, encoding="utf-8")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 1
    assert "W-LOGO" in result.stderr


def test_web_checker_ignores_non_logo_disclaimer_issues(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "行业洞察人工智能企业风险研究报告.html"
    html = page.read_text(encoding="utf-8")
    html = html.replace("</head>", '<meta name="viewport" content="maximum-scale=1"></head>')
    page.write_text(html, encoding="utf-8")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 0, result.stderr


def test_web_checker_does_not_make_external_resources_or_placeholders_hard_failures(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "行业洞察人工智能企业风险研究报告.html"
    html = page.read_text(encoding="utf-8")
    html = html.replace("</body>", '<iframe src="https://example.com/x"></iframe>{{TITLE}}</body>')
    page.write_text(html, encoding="utf-8")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 0, result.stderr


def test_web_checker_does_not_reject_disclaimer_text_repeated_in_footer(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "行业洞察人工智能企业风险研究报告.html"
    html = page.read_text(encoding="utf-8")
    html = html.replace("</footer>", "<span>内容由 AI 生成，请核实重要信息</span></footer>")
    page.write_text(html, encoding="utf-8")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 0, result.stderr


def test_web_checker_reports_missing_brand_requirements_for_non_utf8_html(tmp_path: Path) -> None:
    page = tmp_path / "broken.html"
    page.write_bytes(b"\xff\xfe")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 1
    assert "W-PACKAGE" not in result.stderr
    assert "W-LOGO" in result.stderr
    assert "W-DISCLAIMER" in result.stderr


def test_web_checker_rejects_tampered_logo(tmp_path: Path) -> None:
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "行业洞察人工智能企业风险研究报告.html"
    html = page.read_text(encoding="utf-8")
    replacement = "data:image/png;base64," + base64.b64encode(ONE_PIXEL_PNG).decode("ascii")
    html = re.sub(r'src="data:image/png;base64,[^"]+"', f'src="{replacement}"', html)
    page.write_text(html, encoding="utf-8")

    result = _run(SKILL / "scripts" / "check_web_required.py", page)
    assert result.returncode == 1
    assert "W-LOGO-HASH" in result.stderr


def test_docx_renderer_requires_table_widths(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = _content_payload()
    for column in payload["blocks"][2]["columns"]:
        column.pop("width_cm", None)
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SKILL / "scripts" / "render_docx.py", content, "--out", tmp_path / "out")
    assert result.returncode == 1
    assert "width_cm" in result.stderr


def test_docx_without_toc_removes_template_toc_page(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "render_docx.py", content, "--out", out).returncode == 0
    with zipfile.ZipFile(out / "行业洞察人工智能企业风险研究报告.docx") as archive:
        document = archive.read("word/document.xml").decode("utf-8")
    assert "TOC \\o" not in document


def test_docx_summary_is_unnumbered_and_body_chapters_flow(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    from docx import Document
    from docx.oxml.ns import qn

    content = tmp_path / "content.json"
    content.write_text(
        json.dumps(
            {
                "meta": {"title": "分页测试", "date": "2026-11-24"},
                "blocks": [
                    {"type": "heading", "level": 1, "text": "摘要", "numbered": False},
                    {"type": "paragraph", "text": "摘要。"},
                    {"type": "heading", "level": 1, "text": "第一章"},
                    {"type": "paragraph", "text": "正文。"},
                    {"type": "heading", "level": 1, "text": "第二章"},
                    {"type": "paragraph", "text": "正文。"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    assert _run(SKILL / "scripts" / "render_docx.py", content, "--out", out).returncode == 0

    document = Document(out / "分页测试.docx")
    page_breaks = sum(1 for paragraph in document.paragraphs if any(br.attrib.get(qn("w:type")) == "page" for br in paragraph._p.findall(f".//{qn('w:br')}")))
    assert page_breaks == 0
    assert len(document.sections) == 4
    assert not document.sections[1].footer.paragraphs[0].text
    assert document.sections[1]._sectPr.find(qn("w:pgNumType")) is None
    assert document.sections[2]._sectPr.find(qn("w:pgNumType")).get(qn("w:start")) == "1"
    assert document.sections[-1]._sectPr.find(qn("w:pgNumType")) is None
    assert not document.sections[-1].footer.paragraphs[0].text
    assert next(p for p in document.paragraphs if p.text == "摘要").style.name == "TOC Heading"


def test_docx_unnumbered_heading_does_not_consume_chapter_number(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = tmp_path / "content.json"
    content.write_text(
        json.dumps(
            {
                "meta": {"title": "测试报告", "date": "2026-11-18"},
                "blocks": [
                    {"type": "heading", "level": 1, "text": "摘要", "numbered": False},
                    {"type": "paragraph", "text": "摘要正文。"},
                    {"type": "heading", "level": 1, "text": "整体表现"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    result = _run(SKILL / "scripts" / "render_docx.py", content, "--out", out)
    assert result.returncode == 0, result.stderr

    from docx import Document

    texts = [paragraph.text for paragraph in Document(out / "测试报告.docx").paragraphs]
    assert "摘要" in texts
    assert "一、整体表现" in texts


def test_docx_renderer_round_trip(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    pytest.importorskip("fitz")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "docout"

    result = _run(SKILL / "scripts" / "render_docx.py", content, "--out", out)
    assert result.returncode == 0, result.stderr
    document = out / "行业洞察人工智能企业风险研究报告.docx"
    assert document.is_file()
    from docx import Document

    texts = [paragraph.text for paragraph in Document(document).paragraphs]
    assert "一、整体表现" in texts
    assert not any("{{CONTENT_PLACEHOLDER}}" in text for text in texts)

    check = _run(SKILL / "scripts" / "check_doc_required.py", document)
    assert check.returncode == 0, check.stderr


def test_docx_toc_is_updated_before_delivery(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    payload = _content_payload()
    payload["meta"]["title"] = "目录分页验证"
    payload["blocks"].insert(0, {"type": "toc", "title": "目录"})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render_docx.py", content, "--out", out)
    _skip_without_toc_update(result)
    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(out / f"{payload['meta']['title']}.docx") as archive:
        document = archive.read("word/document.xml").decode("utf-8")
        settings = archive.read("word/settings.xml").decode("utf-8")
    assert "TOC" in document
    assert "TOC " not in document.split("</w:sectPr>", 1)[0]
    assert "_Toc" in document
    from docx import Document

    rendered = Document(out / f"{payload['meta']['title']}.docx")
    toc = rendered._element.xpath("//w:sdtContent/w:tbl")
    assert len(toc) == 1
    row = toc[0].tr_lst[0]
    label, leader, page = row.tc_lst
    anchor = label.xpath(".//w:hyperlink/@w:anchor")[0]
    assert anchor in rendered._element.xpath("//w:bookmarkStart/@w:name")
    assert leader.xpath(".//w:pBdr/w:bottom/@w:val") == ["dotted"]
    assert page.xpath(".//w:jc/@w:val") == ["right"]
    assert page.xpath(".//w:t/text()") == ["1"]
    assert f"PAGEREF {anchor}" in page.xpath(".//w:instrText/text()")[0]
    header = rendered.sections[1].header.tables[0]
    assert header.cell(0, 0)._tc.xpath(".//w:drawing")
    assert header.cell(0, 1).text == payload["meta"]["title"]
    assert header.cell(0, 1)._tc.xpath(".//w:jc/@w:val") == ["right"]
    assert "右键更新目录" not in document
    assert "updateFields" in settings


def test_docx_toc_reports_the_update_dependency(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    if shutil.which("soffice") or shutil.which("libreoffice"):
        pytest.skip("已安装 LibreOffice，依赖缺失分支不适用")
    payload = _content_payload()
    payload["blocks"].insert(0, {"type": "toc", "title": "目录"})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "render_docx.py", content, "--out", tmp_path / "out")
    assert result.returncode == 1
    assert "LibreOffice" in result.stderr
    assert "缺少" in result.stderr
    assert not (tmp_path / "out" / "行业洞察人工智能企业风险研究报告.docx").exists()


def test_pdf_renderer_round_trip(tmp_path: Path) -> None:
    pytest.importorskip("weasyprint")
    pytest.importorskip("fitz")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(_content_payload(), ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "pdfout"

    legacy = tmp_path / "legacy.json"
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    config["doc"]["disclaimer"]["text"] = "内容由 AI 生成，请核实重要信息"
    legacy.write_text(json.dumps(config), encoding="utf-8")
    result = _run(SKILL / "scripts" / "render_pdf.py", content, "--out", out, "--config", legacy)
    assert result.returncode == 0, result.stderr
    pdf = out / "行业洞察人工智能企业风险研究报告.pdf"
    assert pdf.is_file()

    check = _run(SKILL / "scripts" / "check_pdf_required.py", pdf)
    assert check.returncode == 0, check.stderr
    import fitz

    with fitz.open(pdf) as document:
        assert document.metadata["keywords"].startswith("cecemate-cover:pair-")
        assert any("Roboto" in font[3] for font in document[0].get_fonts())
        notice = "内容由 AI 生成，请核实重要信息。内容由 CeCeMate 智能体生成，可能存在遗漏、滞后或理解偏差；不构成决策依据，据此操作风险自担。"
        assert "".join(notice.split()) in "".join(document[-2].get_text().split())
        assert not document[-1].get_text().strip()

    assert _run(SCRIPTS / "render_docx.py", content, "--out", out).returncode == 0
    result = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "docx,pdf")
    assert result.returncode == 0, result.stderr
    artifacts = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))["artifacts"]
    assert artifacts["docx"]["cover_pair"] == artifacts["pdf"]["cover_pair"]


def _numbered_payload(with_toc: bool = False) -> dict:
    blocks: list[dict] = [
        {"type": "heading", "level": 1, "text": "摘要", "numbered": False},
        {"type": "paragraph", "text": "摘要正文。"},
    ]
    if with_toc:
        blocks.append({"type": "toc", "title": "目录"})
    blocks.extend(
        [
            {"type": "heading", "level": 1, "text": "整体表现"},
            {"type": "heading", "level": 2, "text": "核心指标"},
            {
                "type": "table",
                "caption": "表 1　核心指标",
                "source": "数据来源：测试",
                "columns": [
                    {"label": "指标", "align": "left", "width_cm": 8},
                    {"label": "本期", "align": "right", "width_cm": 9},
                ],
                "rows": [["融资额", "18,426.6"]],
            },
            {
                "type": "figure",
                "src": "figures/chart.svg",
                "caption": "图 1　趋势",
                "source": "数据来源：测试",
            },
            {"type": "page_break"},
            {"type": "heading", "level": 1, "text": "结论", "numbered": False},
            {"type": "callout", "tone": "warning", "text": "需要复核。"},
            {
                "type": "data_note",
                "source": "测试数据",
                "scope": "全量",
                "period": "2026 年",
                "limitations": ["样本有限"],
            },
        ]
    )
    return {"meta": {"title": "编号一致性", "date": "2026-11-18", "numbering": "chapter"}, "blocks": blocks}


def _write_numbered_content(tmp_path: Path, with_toc: bool = False) -> Path:
    (tmp_path / "figures").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(
        SKILL / "examples" / "figures" / "chart.svg", tmp_path / "figures" / "chart.svg"
    )
    content = tmp_path / "content.json"
    content.write_text(
        json.dumps(_numbered_payload(with_toc), ensure_ascii=False), encoding="utf-8"
    )
    return content


def test_render_md_follows_document_numbering(tmp_path: Path) -> None:
    content = _write_numbered_content(tmp_path, with_toc=True)
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render_md.py", content, "--out", out)
    assert result.returncode == 0, result.stderr
    markdown = (out / "编号一致性.md").read_text(encoding="utf-8")

    assert markdown.startswith("# 编号一致性\n")
    assert "## 摘要" in markdown
    assert "## 一、整体表现" in markdown
    assert "### 1.1 核心指标" in markdown
    assert "## 结论" in markdown
    assert "二、结论" not in markdown
    assert "**目录**\n\n- 一、整体表现\n  - 1.1 核心指标" in markdown
    assert "| 指标 | 本期 |" in markdown
    assert "| --- | ---: |" in markdown
    assert "![图 1　趋势](figures/figure-01.svg)" in markdown
    assert (out / "figures" / "figure-01.svg").is_file()
    assert "<!-- pagebreak -->" in markdown
    assert "> **提示**：需要复核。" in markdown
    assert "> 来源：测试数据" in markdown
    assert markdown.rstrip().endswith("内容由 AI 生成，请核实重要信息")


def test_render_md_escapes_table_cells_and_is_deterministic(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["meta"]["title"] = "转义验证"
    payload["blocks"] = [
        {
            "type": "table",
            "caption": "表 1　转义",
            "source": "数据来源：测试",
            "columns": [
                {"label": "指标|列", "align": "left", "width_cm": 8},
                {"label": "本期", "align": "right", "width_cm": 9},
            ],
            "rows": [["含|竖线", "第一行\n第二行"]],
        }
    ]
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    first = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "one")
    second = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "two")
    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    one = (tmp_path / "one" / "转义验证.md").read_text(encoding="utf-8")
    two = (tmp_path / "two" / "转义验证.md").read_text(encoding="utf-8")
    assert one == two
    assert "| 指标\\|列 | 本期 |" in one
    assert "| 含\\|竖线 | 第一行<br>第二行 |" in one


def test_render_md_rejects_unknown_block(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"].append({"type": "mystery"})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "out")
    assert result.returncode == 1
    assert "mystery" in result.stderr


def test_render_md_rejects_missing_figure(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"].append(
        {"type": "figure", "src": "figures/missing.svg", "caption": "图 1", "source": "来源"}
    )
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "render_md.py", content, "--out", tmp_path / "out")
    assert result.returncode == 1
    assert "图形不存在" in result.stderr


def test_html_applies_the_same_numbering_as_docx(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = _write_numbered_content(tmp_path)
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "html,docx", "--skip-check")
    assert result.returncode == 0, result.stderr

    page = (out / "编号一致性.html").read_text(encoding="utf-8")
    assert '<h1 id="sec-1">摘要</h1>' in page
    assert '<h1 id="sec-2">一、整体表现</h1>' in page
    assert '<h2 id="sec-3">1.1 核心指标</h2>' in page
    assert '<h1 id="sec-4">结论</h1>' in page
    assert "@media (max-width: 480px)" in page
    assert "overflow-x: auto" in page

    from docx import Document

    texts = [paragraph.text for paragraph in Document(out / "编号一致性.docx").paragraphs]
    for expected in ("摘要", "一、整体表现", "1.1 核心指标", "结论"):
        assert expected in texts


def test_docx_parity_counts_libreoffice_contents_heading() -> None:
    import importlib.util

    scripts = str(SCRIPTS)
    sys.path.insert(0, scripts)
    try:
        spec = importlib.util.spec_from_file_location("cecemate_check_artifact", SCRIPTS / "check_artifact.py")
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        sys.path.remove(scripts)
    assert "ContentsHeading" in module.DOCX_HEADING_STYLES


def test_check_artifact_accepts_a_consistent_multi_format_delivery(tmp_path: Path) -> None:
    pytest.importorskip("docx")
    content = _write_numbered_content(tmp_path)
    out = tmp_path / "out"

    receipt = tmp_path / "review" / "artifact_check.json"
    render = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md,html,docx", "--check-report", receipt)
    assert render.returncode == 0, render.stderr

    assert not (out / "artifact_check.json").exists()
    report = json.loads(receipt.read_text(encoding="utf-8"))
    assert report["ok"] is True
    assert report["expected"]["headings"] == 4
    assert report["expected"]["tables"] == 1
    assert report["expected"]["figures"] == 1
    for fmt in ("md", "html", "docx"):
        assert report["artifacts"][fmt]["counts"] == {"headings": 4, "tables": 1, "figures": 1}
        assert report["artifacts"][fmt]["title_found"] is True


def test_render_returns_checker_failure_without_printing_a_delivery_path(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["blocks"].append({"type": "paragraph", "text": "{{template_placeholder}}"})
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "out"

    result = _run(SCRIPTS / "render.py", content, "--out", out, "--formats", "md")

    assert result.returncode == 1
    assert "A-PLACEHOLDER" in result.stderr
    assert not result.stdout.strip()
    report = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    assert report["ok"] is False


def test_check_artifact_reports_missing_artifact(tmp_path: Path) -> None:
    content = _write_numbered_content(tmp_path)
    out = tmp_path / "out"
    assert _run(SCRIPTS / "render_md.py", content, "--out", out).returncode == 0

    result = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "md,docx")
    assert result.returncode == 1
    assert "A-FILE" in result.stderr
    report = json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert report["artifacts"]["docx"]["exists"] is False


def test_check_artifact_reports_schema_essentials(tmp_path: Path) -> None:
    payload = _content_payload()
    payload["meta"].pop("date")
    content = tmp_path / "content.json"
    content.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    result = _run(SCRIPTS / "check_artifact.py", content, "--out", tmp_path / "out", "--formats", "md")
    assert result.returncode == 1
    assert "A-SCHEMA-DATE" in result.stderr


def test_check_artifact_reports_parity_and_placeholder_drift(tmp_path: Path) -> None:
    content = _write_numbered_content(tmp_path, with_toc=True)
    out = tmp_path / "out"
    assert _run(SCRIPTS / "render_md.py", content, "--out", out).returncode == 0
    page = out / "编号一致性.md"
    page.write_text(
        page.read_text(encoding="utf-8")
        .replace("  - 1.1 核心指标\n", "")
        .replace("### 1.1 核心指标\n\n", "")
        + "\n{{CONTENT}}\n",
        encoding="utf-8",
    )

    result = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "md")
    assert result.returncode == 1
    assert "A-PARITY-HEADINGS" in result.stderr
    assert "A-PLACEHOLDER" in result.stderr


def test_check_artifact_reports_remote_html_resources(tmp_path: Path) -> None:
    content = _write_numbered_content(tmp_path)
    out = tmp_path / "out"
    assert _run(SCRIPTS / "content_blocks.py", content, "--out", out).returncode == 0
    page = out / "编号一致性.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "</head>",
            '<script src="https://example.com/x.js"></script>'
            '<link rel="stylesheet" href="theme.css"></head>',
        ),
        encoding="utf-8",
    )

    result = _run(SCRIPTS / "check_artifact.py", content, "--out", out, "--formats", "html")
    assert result.returncode == 1
    assert "A-REMOTE-HTML" in result.stderr
    assert "A-HTML-SELF" in result.stderr


def test_check_artifact_rejects_unknown_format(tmp_path: Path) -> None:
    content = _write_numbered_content(tmp_path)
    result = _run(SCRIPTS / "check_artifact.py", content, "--out", tmp_path / "out", "--formats", "pptx")
    assert result.returncode == 1
    assert "pptx" in result.stderr
