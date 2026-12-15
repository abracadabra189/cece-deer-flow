import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPTS = ROOT / "skills" / "public" / "industry-insight-report" / "scripts"
FIXTURE = SCRIPTS / "fixtures" / "sample_shanghai_brain.json"
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def _write_data(dirp: Path):
    dirp.mkdir(parents=True, exist_ok=True)
    score = {"dataset": "score", "as_of": "2026-11-19", "source_cmd": "fixture", "fetched_at": "t",
             "unit": "", "rows": [{"total": 90.5, "year": 2025, "grade": "A", "grade_index": 4,
                                   "rank_national": [1, 337], "rank_region": [1, 77],
                                   "dims": [{"name": "产业规模", "score": 91.0, "grade": "A"}]}]}
    cap = {"dataset": "ent_capital", "as_of": "2026-11-19", "source_cmd": "fixture", "fetched_at": "t",
           "unit": "", "rows": [{"name": "100万元以下", "count": 55, "share": 50.0},
                                {"name": "100万~500万元", "count": 45, "share": 50.0}]}
    (dirp / "score.json").write_text(json.dumps(score, ensure_ascii=False), encoding="utf-8")
    (dirp / "ent_capital.json").write_text(json.dumps(cap, ensure_ascii=False), encoding="utf-8")
    chain = {"dataset": "chain", "as_of": "2026-11-19", "source_cmd": "fixture", "fetched_at": "t",
             "unit": "", "rows": [{"blocks": [{"name": "上游", "count": 5, "root": "根层",
                                                "mids": [{"name": "环节", "leaves": ["叶"]}]}]}]}
    trend = {"dataset": "ent_trend", "as_of": "2026-11-19", "source_cmd": "fixture", "fetched_at": "t",
             "unit": "", "rows": [{"year": 2025, "stock": 100, "new_reg": 10},
                                  {"year": 2026, "stock": 110, "new_reg": 10}]}
    (dirp / "chain.json").write_text(json.dumps(chain, ensure_ascii=False), encoding="utf-8")
    (dirp / "ent_trend.json").write_text(json.dumps(trend, ensure_ascii=False), encoding="utf-8")
    (dirp / "data_manifest.json").write_text(json.dumps({"as_of": "2026-11-19", "sources": {}, "limitations": []}), encoding="utf-8")


def _validate(tmp_path: Path, md: Path, *extra):
    return subprocess.run([sys.executable, str(SCRIPTS / "validate_data.py"),
                           "--data-dir", str(tmp_path / "data"), "--md", str(md),
                           "--out", str(tmp_path / "v.json"), *extra],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=ENV)


def test_validate_pass(tmp_path):
    _write_data(tmp_path / "data")
    md = tmp_path / "report.md"
    md.write_text("# t\n综合评分为 90.5 分，企业 55 家，占比 50.00%，排名 1/337。\n", encoding="utf-8")
    r = _validate(tmp_path, md)
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))["passed"]


def test_validate_l3_blocks_fabricated_number(tmp_path):
    _write_data(tmp_path / "data")
    md = tmp_path / "report.md"
    md.write_text("# t\n综合评分为 90.5 分，企业规模达 12345.67 家。\n", encoding="utf-8")
    r = _validate(tmp_path, md)
    rep = json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))
    assert r.returncode == 1 and not rep["passed"]
    assert any(f["level"] == "L3" for f in rep["failures"])


def test_validate_l1_blocks_p0(tmp_path):
    _write_data(tmp_path / "data")
    bad = json.loads((tmp_path / "data" / "score.json").read_text(encoding="utf-8"))
    del bad["as_of"]
    (tmp_path / "data" / "score.json").write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
    md = tmp_path / "report.md"
    md.write_text("# t\n综合评分为 90.5 分。\n", encoding="utf-8")
    r = _validate(tmp_path, md)
    assert r.returncode == 1


def test_canonical_md_link_targets_are_not_report_numbers(tmp_path):
    """渲染器把图存成 figures/figure-12.svg，路径里的序号不是报告数字。"""
    _write_data(tmp_path / "data")
    md = tmp_path / "report.md"
    md.write_text("# t\n![图](figures/figure-12.svg)\n综合评分为 90.5 分。\n", encoding="utf-8")
    r = _validate(tmp_path, md)
    assert r.returncode == 0, r.stdout + r.stderr


def test_canonical_md_numbered_headings_are_ignored(tmp_path):
    """标题行（含渲染器加的 1.1 / 一、）不参与数字回溯。"""
    _write_data(tmp_path / "data")
    md = tmp_path / "report.md"
    md.write_text("# 报告\n## 一、产业评分\n### 1.1 综合评分\n综合评分为 90.5 分。\n", encoding="utf-8")
    r = _validate(tmp_path, md)
    assert r.returncode == 0, r.stdout + r.stderr


def test_exempt_fragments_are_removed_before_l3(tmp_path):
    _write_data(tmp_path / "data")
    md = tmp_path / "report.md"
    md.write_text("# t\n综合评分为 90.5 分。\n> **说明**：口径见第 12345.67 号文。\n", encoding="utf-8")
    assert _validate(tmp_path, md).returncode == 1  # 未豁免时阻断
    exempt = tmp_path / "exemptions.json"
    exempt.write_text(json.dumps({"fragments": ["口径见第 12345.67 号文。"]}, ensure_ascii=False),
                      encoding="utf-8")
    r = _validate(tmp_path, md, "--exempt", str(exempt))
    assert r.returncode == 0, r.stdout + r.stderr
    assert json.loads((tmp_path / "v.json").read_text(encoding="utf-8"))["passed"]
