"""分章材料读取与共享派生结构（编辑生成、内容构建、校验共用）。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from insight_collect import (
    CHAPTER_FILES,
    DISPATCH_LOG_FILE,
    MISSING_FILE,
    load_optional_data,
    load_policy_details,
    read_json,
)
from insight_text import scrub_internal_names

CHART_TREE_FILE = "chart_data/chain_tree.json"
META_FILE = "分章材料/meta.json"
TEMPLATE_FILE = "editorial.template.json"
# 取数服务在数据说明里只写中文业务名称，不出现服务代号与工具英文名。
SERVICE_LABELS: dict[str, str] = {
    "NER": "口径解析服务",
    "enterprise": "企业数据服务",
    "industry": "产业数据服务",
    "knowledge": "研报政策舆情服务",
    "entity": "园区与人才服务",
    "finance": "基金数据服务",
}


@dataclass
class Materials:
    """一次采集产出的全部只读材料。"""

    work_dir: Path
    scope: dict[str, Any]
    checks: dict[str, Any]
    deleted: set[str]
    chapters: dict[str, dict[str, Any]]
    tree: dict[str, Any]
    policy_details: dict[str, Any]
    dispatch: dict[str, Any]
    template: dict[str, Any] = field(default_factory=dict)
    optional: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------ 便捷访问
    @property
    def ch01(self) -> dict[str, Any]:
        return self.chapters.get("ch01.json", {})

    @property
    def ch02(self) -> dict[str, Any]:
        return self.chapters.get("ch02.json", {})

    @property
    def ch03(self) -> dict[str, Any]:
        return self.chapters.get("ch03.json", {})

    @property
    def ch04(self) -> dict[str, Any]:
        return self.chapters.get("ch04.json", {})

    @property
    def ch05(self) -> dict[str, Any]:
        return self.chapters.get("ch05.json", {})

    @property
    def coords(self) -> dict[str, Any]:
        return self.ch01.get("basic_coords") or {}

    @property
    def region_name(self) -> str:
        return str(self.scope.get("region_name") or "")

    @property
    def full_region_name(self) -> str:
        return str(self.scope.get("full_region_name") or self.region_name)

    @property
    def industry_name(self) -> str:
        return str(self.scope.get("industry_name") or "")

    @property
    def as_of(self) -> str:
        return str(self.scope.get("as_of") or "")

    @property
    def region_code(self) -> str:
        return str(self.scope.get("region_code") or "")

    def available(self, section: str) -> bool:
        """该小节未被自检标记删除。"""
        return section not in self.deleted


def load_materials(work_dir: Path) -> Materials:
    """读取采集目录；缺文件时按空结构处理，由上层按缺项降级。"""
    chapters: dict[str, dict[str, Any]] = {}
    for name in CHAPTER_FILES:
        path = work_dir / "分章材料" / name
        chapters[name] = read_json(path) if path.is_file() else {}
    checks_path = work_dir / MISSING_FILE
    checks = read_json(checks_path) if checks_path.is_file() else {}
    meta_path = work_dir / META_FILE
    meta = read_json(meta_path) if meta_path.is_file() else {}
    scope = meta.get("scope") or chapters["ch01.json"].get("basic_coords") or {}
    tree_path = work_dir / CHART_TREE_FILE
    tree = read_json(tree_path) if tree_path.is_file() else {}
    dispatch_path = work_dir / DISPATCH_LOG_FILE
    dispatch = read_json(dispatch_path) if dispatch_path.is_file() else {}
    template_path = work_dir / TEMPLATE_FILE
    template = read_json(template_path) if template_path.is_file() else {}
    return Materials(
        work_dir=work_dir,
        scope=dict(scope or {}),
        checks=dict(checks or {}),
        deleted=set(checks.get("deleted_sections") or []),
        chapters=chapters,
        tree=tree if isinstance(tree, dict) else {},
        policy_details=load_policy_details(work_dir),
        dispatch=dict(dispatch or {}),
        template=dict(template or {}),
        optional=load_optional_data(work_dir),
    )


def quality_local_map(materials: Materials) -> dict[str, Any]:
    """十一类优质主体的本地企业数映射。"""
    return {
        str(row.get("name")): row.get("local")
        for row in (materials.ch03.get("quality_entities") or [])
        if isinstance(row, dict)
    }


def metric_definitions(materials: Materials) -> list[tuple[str, Any, str]]:
    """重点指标对标行定义：(指标名, 本地值, 对标字段)。"""
    coords = materials.coords
    quality = quality_local_map(materials)
    innovation = materials.ch03.get("innovation_local") or {}
    return [
        ("产业企业数", coords.get("local_total"), "company_total"),
        ("高新技术企业", quality.get("高新技术企业"), "high_tech"),
        ("专精特新小巨人企业", quality.get("专精特新小巨人"), "little_giant"),
        ("A股上市企业", quality.get("A股上市"), "a_share"),
        ("国家级专利（累计）", innovation.get("专利总量"), "patent_total"),
    ]


def benchmark_peers(materials: Materials, *, limit: int = 4) -> list[dict[str, Any]]:
    peers = [row for row in (materials.ch04.get("benchmark_peers") or []) if isinstance(row, dict)]
    return peers[:limit]


def six_dimensions(materials: Materials) -> list[dict[str, Any]]:
    evaluation = materials.ch04.get("local_evaluation") or {}
    return [row for row in (evaluation.get("six_dims") or []) if isinstance(row, dict)]


def composite_dimension(materials: Materials) -> dict[str, Any]:
    evaluation = materials.ch04.get("local_evaluation") or {}
    composite = evaluation.get("composite")
    return composite if isinstance(composite, dict) else {}


def policies(materials: Materials) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(国家层面, 地方层面) 政策清单。"""
    national = [row for row in (materials.ch02.get("national_policies") or []) if isinstance(row, dict)]
    local = [row for row in (materials.ch02.get("local_policies") or []) if isinstance(row, dict)]
    return national, local


def opinions(materials: Materials) -> list[dict[str, Any]]:
    rows = [row for row in (materials.ch05.get("company_opinions") or []) if isinstance(row, dict)]
    return sorted(rows, key=lambda row: str(row.get("date") or ""), reverse=True)


def policy_detail(materials: Materials, policy: dict[str, Any]) -> dict[str, Any]:
    """按政策编号取详情；缺失返回空字典。"""
    policy_id = policy.get("policy_id")
    if policy_id in (None, ""):
        return {}
    details = materials.policy_details.get("details") or {}
    entry = details.get(str(policy_id))
    return entry if isinstance(entry, dict) else {}


def missing_modules(materials: Materials) -> list[dict[str, Any]]:
    return [row for row in (materials.checks.get("missing_modules") or []) if isinstance(row, dict)]


def data_limitations(materials: Materials) -> list[str]:
    """数据说明里需要披露的事实性限制（缺项模块 + 取数问题 + 可选补充缺口）。"""
    limits: list[str] = []
    for row in missing_modules(materials):
        module = str(row.get("module") or "").strip()
        reason = str(row.get("reason") or "").strip()
        if module and reason:
            limits.append(f"{module}：{reason}")
        elif module:
            limits.append(module)
    for issue in materials.dispatch.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        reason = str(issue.get("reason") or "").strip()
        if not reason:
            continue
        service = str(issue.get("service") or "").strip()
        limits.append(f"{SERVICE_LABELS.get(service, '数据服务')}：{reason}")
    for issue in materials.policy_details.get("issues") or []:
        if isinstance(issue, dict) and issue.get("reason"):
            limits.append(f"政策明细：{issue['reason']}")
    for issue in materials.optional.get("issues") or []:
        if not isinstance(issue, dict) or not issue.get("reason"):
            continue
        module = str(issue.get("module") or "可选补充数据").strip()
        scope = str(issue.get("district") or issue.get("company") or issue.get("year") or "").strip()
        head = f"{module}（{scope}）" if scope else module
        limits.append(f"{head}：{issue['reason']}")
    seen: set[str] = set()
    unique: list[str] = []
    for item in limits:
        cleaned = scrub_internal_names(item)
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            unique.append(cleaned)
    return unique
