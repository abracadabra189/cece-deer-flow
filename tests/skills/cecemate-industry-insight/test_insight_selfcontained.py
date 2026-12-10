"""自包含性：制品生成与图表、口径、词典已内部化，只保留监测技能一个外部依赖。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import insight_paths

SKILL_ROOT = insight_paths.SKILL_ROOT


def test_vendored_dependencies_live_inside_the_skill() -> None:
    for path in (
        insight_paths.FORMAT_SCRIPTS,
        insight_paths.INSIGHT_SCRIPTS,
        insight_paths.FORMAT_RENDER,
        insight_paths.INSIGHT_THEME,
        insight_paths.INSIGHT_FRAMEWORK,
    ):
        assert path.exists(), path
        assert SKILL_ROOT in path.parents, path


def test_vendored_artifact_pipeline_is_complete() -> None:
    format_root = insight_paths.FORMAT_SKILL
    for rel in (
        "brand-config.json",
        "assets/logo.png",
        "templates/web.html",
        "templates/print.html",
        "templates/doc.docx",
        "scripts/render.py",
        "scripts/render_md.py",
        "scripts/render_docx.py",
        "scripts/render_pdf.py",
        "scripts/content_blocks.py",
        "scripts/numbering.py",
        "scripts/naming.py",
        "scripts/utf8_env.py",
        "scripts/update_docx_fields.py",
        "scripts/check_artifact.py",
        "scripts/check_doc_required.py",
        "scripts/check_web_required.py",
        "scripts/check_pdf_required.py",
    ):
        assert (format_root / rel).is_file(), rel

    insight_root = insight_paths.INSIGHT_SKILL
    for rel in (
        "scripts/charts_svg.py",
        "scripts/mcp_client.py",
        "scripts/normalize_mcp.py",
        "scripts/validate_data.py",
        "assets/theme.json",
        "references/frameworks/industry_focus.json",
    ):
        assert (insight_root / rel).is_file(), rel


def test_only_the_monitor_skill_stays_external() -> None:
    assert insight_paths.MONITOR_SCRIPTS.is_dir()
    assert SKILL_ROOT not in insight_paths.MONITOR_SCRIPTS.parents
    status = insight_paths.dependency_status()
    assert all(status.values()), status


def test_scripts_do_not_reference_the_vendored_siblings() -> None:
    banned = ("skills/public/cecemate-format", "skills/public/industry-insight-report")
    for path in sorted((SKILL_ROOT / "scripts").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for token in banned:
            assert token not in text, f"{path.name} 仍引用外部技能路径：{token}"


def test_skill_resolves_its_own_pipeline_without_the_siblings(tmp_path: Path) -> None:
    """把技能目录单独复制到临时位置，确认渲染与图表依赖仍可解析。"""
    standalone = tmp_path / "skills" / "public" / "cecemate-industry-insight"
    shutil.copytree(SKILL_ROOT, standalone, ignore=shutil.ignore_patterns("__pycache__"))

    code = (
        "import json, sys; sys.path.insert(0, sys.argv[1]);"
        "import insight_paths as p;"
        "print(json.dumps({"
        "'format_render': p.FORMAT_RENDER.is_file(),"
        "'format_scripts': p.FORMAT_SCRIPTS.is_dir(),"
        "'insight_scripts': p.INSIGHT_SCRIPTS.is_dir(),"
        "'theme': p.INSIGHT_THEME.is_file(),"
        "'framework': p.INSIGHT_FRAMEWORK.is_file(),"
        "'monitor_scripts': p.MONITOR_SCRIPTS.is_dir(),"
        "'inside': str(p.SKILL_ROOT) in str(p.FORMAT_RENDER),"
        "}))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code, str(standalone / "scripts")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr

    payload = json.loads(result.stdout.strip().splitlines()[-1])
    assert payload["format_render"] is True
    assert payload["format_scripts"] is True
    assert payload["insight_scripts"] is True
    assert payload["theme"] is True
    assert payload["framework"] is True
    assert payload["inside"] is True
    # 监测技能按需求保留为外部依赖，单独复制时不可用。
    assert payload["monitor_scripts"] is False
