import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / "skills" / "public" / "industry-insight-report" / "scripts"
FIXTURE = SCRIPTS / "fixtures" / "sample_shanghai_brain.json"


def _run(out: Path):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, str(SCRIPTS / "run_report.py"),
                           "--industry-code", "BRAINLIKE", "--region-code", "310000",
                           "--fixture", str(FIXTURE), "--out", str(out)],
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=300, env=env)


def test_e2e_fixture_pipeline(tmp_path):
    out = tmp_path / "run"
    r = _run(out)
    assert r.returncode == 0, r.stdout + r.stderr
    md_files = list(out.glob("*.md"))
    html_files = list(out.glob("*.html"))
    assert md_files and html_files, "title-named artifacts missing"
    assert any("产业洞察报告" in p.name for p in md_files + html_files)
    assert json.loads((out / "validation_report.json").read_text(encoding="utf-8"))["passed"]
    assert json.loads((out / "check_report.json").read_text(encoding="utf-8"))["passed"]
    prog = json.loads((out / "progress.json").read_text(encoding="utf-8"))
    assert prog["S3.5"]["status"] == "passed" and prog["S4.5"]["status"] == "passed"
    assert prog["S5"]["status"] in ("passed", "degraded")


def test_rerun_is_idempotent(tmp_path):
    out = tmp_path / "run"
    for _ in range(2):
        r = _run(out)
        assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((out / "progress.json").read_text(encoding="utf-8"))["S5"]["status"] in ("passed", "degraded")