import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parents[2]
    / "skills/public/cecemate-region-industry-monitor/scripts/report_data.py"
)
spec = importlib.util.spec_from_file_location("region_report_data", SCRIPT)
report_data = importlib.util.module_from_spec(spec)
spec.loader.exec_module(report_data)


def manifest(queries):
    return {
        "scope": {
            "region_name": "Shanghai",
            "region_code": "310000",
            "industry_name": "IC",
            "industry_code": "verified",
            "industry_type": "SELECTED",
            "as_of": "2026-12-01",
        },
        "queries": queries,
    }


def query(result):
    return {
        "tool": "industry_get_industry_policy_list",
        "arguments": {"industry_code": "verified"},
        "result": result,
    }


def test_policy_missing_optional_fields_and_deduplication(tmp_path):
    row = {"政策标题": "Policy", "发布时间": "2026-01-01", "发布机构": "Issuer"}
    result = {"状态码": "查询成功", "数据": {"政策列表": [row, row]}}
    wrapped = [{"type": "text", "text": json.dumps(result)}]
    report_data.import_results(tmp_path, manifest([query(wrapped)]))
    data = report_data.read_json(tmp_path / report_data.DATA)
    policies = data["modules"]["policy"][0]["data"]["policies"]
    assert len(policies) == 1
    assert policies[0]["document_number"] is None
    assert policies[0]["url"] is None


def test_success_is_reused_and_deleted_view_is_rebuilt(tmp_path):
    entry = query({"状态码": "查询成功", "数据": {"政策列表": []}})
    report_data.import_results(tmp_path, manifest([entry]))
    (tmp_path / report_data.DATA).unlink()
    report_data.import_results(
        tmp_path, manifest([dict(entry, source="does-not-exist.json")])
    )
    assert len(report_data.read_json(tmp_path / report_data.RECORDS)["queries"]) == 1
    assert (tmp_path / report_data.DATA).is_file()


def test_failed_query_can_be_retried_and_scope_cannot_be_mixed(tmp_path):
    entry = query({"unexpected": "shape"})
    assert report_data.import_results(tmp_path, manifest([entry]))["issues"]
    fixed = query({"状态码": "查询成功", "数据": {"政策列表": []}})
    assert not report_data.import_results(tmp_path, manifest([fixed]))["issues"]
    other = manifest([fixed])
    other["scope"]["region_code"] = "different"
    with pytest.raises(ValueError, match="范围"):
        report_data.import_results(tmp_path, other)


def test_companies_use_nested_business_without_inventing_missing_fields(tmp_path):
    entry = {
        "tool": "enterprise_find_companies",
        "arguments": {"region_codes": ["310000"]},
        "result": {
            "状态码": "查询成功",
            "数据": {
                "总数": 2,
                "列表": [
                    {
                        "企业名称": "Example",
                        "工商信息": {"注册资本": "0万元", "成立日期": "2020-01-01"},
                    }
                ],
            },
        },
    }
    report_data.import_results(tmp_path, manifest([entry]))
    company = report_data.read_json(tmp_path / report_data.DATA)["modules"][
        "companies"
    ][0]["data"]["companies"][0]
    assert company["registered_capital"] == "0万元"
    assert company["qualifications"] is None


def test_tree_keeps_all_nodes_and_paths(tmp_path):
    entry = {
        "tool": "industry_get_industry_chain_tree",
        "arguments": {"root_code": "verified"},
        "result": {
            "数据": {
                "产业树": {
                    "节点名称": "root",
                    "产业编码": "verified",
                    "下级节点": [
                        {"节点名称": "leaf", "产业编码": "child", "企业数量": 0}
                    ],
                }
            }
        },
    }
    report_data.import_results(tmp_path, manifest([entry]))
    nodes = report_data.read_json(tmp_path / report_data.DATA)["modules"]["chain"][0][
        "data"
    ]["nodes"]
    assert len(nodes) == 2
    assert nodes[1]["path"] == ["root", "leaf"]
    assert nodes[1]["企业数量"] == 0
