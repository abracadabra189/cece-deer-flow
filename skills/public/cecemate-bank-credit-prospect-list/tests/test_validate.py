#!/usr/bin/env python3
"""Negative-path tests using synthetic data only; no enterprise facts are asserted."""
import copy
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_prospect_excel.py"
BASE = json.loads((ROOT / "tests" / "fixture_synthetic.json").read_text(encoding="utf-8"))


def check(name, mutate, expected):
    data = copy.deepcopy(BASE)
    mutate(data)
    path = ROOT / "tests" / "case_invalid.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--input", str(path), "--check-only"], capture_output=True, text=True)
    try:
        result = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise AssertionError(f"{name}: invalid output {proc.stdout} {proc.stderr}")
    assert proc.returncode != 0, f"{name}: should fail"
    assert expected in result["message"], f"{name}: {result}"
    assert not result["file_generated"], f"{name}: must fail closed"


def valid():
    proc = subprocess.run([sys.executable, str(SCRIPT), "--input", str(ROOT / "tests" / "fixture_synthetic.json"), "--check-only"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["status"] == "valid"
    auto = copy.deepcopy(BASE)
    auto["confirmation"] = {"status": "auto_confirmed", "evidence": "无难以判断的关键条件，按默认规则自动执行"}
    path = ROOT / "tests" / "case_auto_confirm.json"
    path.write_text(json.dumps(auto, ensure_ascii=False), encoding="utf-8")
    proc = subprocess.run([sys.executable, str(SCRIPT), "--input", str(path), "--check-only"], capture_output=True, text=True)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert json.loads(proc.stdout)["status"] == "valid"


def main():
    valid()
    check("缺少确认", lambda d: d.update(confirmation={"status": "pending", "evidence": "-"}), "必须记录用户确认")
    check("无MCP调用日志", lambda d: d.update(call_log=[]), "未调用行业洞察MCP不得生成名单")
    check("测试数据不得正式输出", lambda d: d.update(test_only=False), "不是已核实的行业洞察MCP工具")
    check("重复企业", lambda d: d["companies"].append(copy.deepcopy(d["companies"][0])), "统信码重复")
    check("无效统信码", lambda d: d["companies"][0].update(credit_code="123"), "统信码")
    check("理由超长", lambda d: d["companies"][0].update(reason="长" * 51), "理由必须为1–50")
    check("承诺措辞", lambda d: d["companies"][0].update(reason="该企业可授信"), "承诺性措辞")
    check("全部判A", lambda d: [c.update(priority="A") for c in d["companies"]], "不得无差别全部判A")
    check("追溯不存在", lambda d: d["companies"][0].update(source_refs=[99]), "source_refs")
    check("追溯错企业", lambda d: d["companies"][0].update(source_refs=[1]), "未关联到该企业")
    check("数量不一致", lambda d: d.update(deduplicated_count=1), "候选数>=去重数>=输出数")
    check("无时间时区", lambda d: d.update(retrieved_at="2026-12-01 11:00:00"), "必须含时区")
    check("外币不猜汇率", lambda d: d["companies"][0].update(registered_capital_wan=None, registered_capital_raw="100万美元"), "无法明确换算")
    print(json.dumps({"status": "success", "negative_cases": 13, "synthetic_only": True}, ensure_ascii=False))


if __name__ == "__main__":
    main()
