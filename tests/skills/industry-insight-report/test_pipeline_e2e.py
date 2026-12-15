import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / "skills" / "public" / "industry-insight-report" / "scripts"
CECEMATE_RENDER = ROOT / "skills" / "public" / "cecemate-format" / "scripts" / "render.py"
FIXTURE = SCRIPTS / "fixtures" / "sample_shanghai_brain.json"
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
TITLE = "上海市类脑智能产业洞察报告"


def _renderer_formats():
    """cecemate-format 的 render.py 声明支持的格式；未支持 md/html 时本套件无法跑通。"""
    if not CECEMATE_RENDER.is_file():
        return set()
    source = CECEMATE_RENDER.read_text(encoding="utf-8")
    match = re.search(r"FORMATS\s*=\s*\(([^)]*)\)", source)
    return set(re.findall(r'"([a-z0-9]+)"', match.group(1))) if match else set()


pytestmark = pytest.mark.skipif(
    not {"md", "html", "docx", "pdf"} <= _renderer_formats(),
    reason="cecemate-format 的 render.py 尚未支持 --formats md,html,docx,pdf")

PDF_ENGINE = importlib.util.find_spec("weasyprint") is not None


def _run(out: Path):
    return subprocess.run([sys.executable, str(SCRIPTS / "run_report.py"),
                           "--industry-code", "BRAINLIKE", "--region-code", "310000",
                           "--fixture", str(FIXTURE), "--out", str(out)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=600, env=ENV)


def _artifact(out: Path, ext: str) -> Path:
    return out / f"{TITLE}.{ext}"


def test_e2e_fixture_pipeline(tmp_path):
    out = tmp_path / "run"
    r = _run(out)
    assert r.returncode == 0, r.stdout + r.stderr

    content = json.loads((out / "artifact" / "content.json").read_text(encoding="utf-8"))
    assert content["schema"] == "cecemate-content/v1"
    assert content["meta"]["filename"] == TITLE
    kinds = [b["type"] for b in content["blocks"]]
    assert {"heading", "paragraph", "table", "figure", "data_note"} <= set(kinds)
    assert (out / "artifact" / "figures").is_dir()
    assert (out / "artifact" / "exemptions.json").is_file()

    # S3.5 针对 cecemate 渲染出的规范 MD
    assert json.loads((out / "validation_report.json").read_text(encoding="utf-8"))["passed"]
    progress = json.loads((out / "progress.json").read_text(encoding="utf-8"))
    assert progress["S3.5"]["status"] == "passed"
    assert progress["S3.5"]["md"] == f"{TITLE}.md"
    assert progress["S4"]["status"] == "passed"

    gate = json.loads((out / "artifact_gate.json").read_text(encoding="utf-8"))
    assert gate["check"]["present"] and gate["check"]["passed"]
    assert gate["status"] in ("passed", "degraded")
    assert json.loads((out / "artifact_check.json").read_text(encoding="utf-8"))["ok"]

    for ext in ("md", "html", "docx"):
        assert _artifact(out, ext).is_file(), ext
    if PDF_ENGINE:
        assert gate["status"] == "passed"
        assert _artifact(out, "pdf").is_file()
    else:
        assert gate["status"] == "degraded"
        assert any("pdf" in item for item in gate["limitations"])
        assert not _artifact(out, "pdf").exists()

    # 旧的第二套 HTML/PDF 实现已下线
    assert not (out / "check_report.json").exists()
    assert not (out / "pdf_check.json").exists()
    md = _artifact(out, "md").read_text(encoding="utf-8")
    assert "## 一、产业评分" in md and "### 1.1 综合评分" in md
    assert "exempt-start" not in md and "focus-start" not in md and "[[" not in md


def test_rerun_is_idempotent(tmp_path):
    out = tmp_path / "run"
    assert _run(out).returncode == 0
    tracked = [_artifact(out, "md"), _artifact(out, "html"), out / "artifact" / "content.json"]
    before = [p.read_bytes() for p in tracked]
    assert _run(out).returncode == 0
    assert [p.read_bytes() for p in tracked] == before
    progress = json.loads((out / "progress.json").read_text(encoding="utf-8"))
    assert progress["S5"]["status"] in ("passed", "degraded")
    assert progress["S3.5"]["status"] == "passed"
