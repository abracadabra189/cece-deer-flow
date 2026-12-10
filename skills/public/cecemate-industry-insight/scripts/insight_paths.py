"""依赖路径与只读模块加载器。

制品生成与图表、口径、词典、校验常量已完整移植到本技能内部（`vendor/`），
使用本技能时不再依赖 `cecemate-format` 与 `industry-insight-report`：

- `vendor/cecemate-format`（content.json → MD/HTML/DOCX/PDF 渲染与品牌校验，
  含模板、Logo、brand-config 与 check_* 校验器）
- `vendor/industry-insight-report`（本地 MCP 客户端、内置 SVG 图表、数据校验纪律、
  确定性关键词词典与集中度/分位数口径，含主题与产业框架数据）

唯一保留的外部依赖是监测技能 `cecemate-region-industry-monitor/scripts`
（九阶段采集、分章材料、自检与禁用词），仍以只读方式复用。

所有模块均以只读方式加载；本模块不会写入被依赖目录，也不会在其中留下 `__pycache__`。
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator, Sequence

SKILL_ROOT = Path(__file__).resolve().parent.parent
SKILLS_PUBLIC = SKILL_ROOT.parent
VENDOR_ROOT = SKILL_ROOT / "vendor"

# 内部移植副本：制品生成与品牌校验、图表与口径词典。
FORMAT_SKILL = VENDOR_ROOT / "cecemate-format"
INSIGHT_SKILL = VENDOR_ROOT / "industry-insight-report"
# 外部依赖：采集、分章材料、自检与禁用词仍复用监测技能。
MONITOR_SKILL = SKILLS_PUBLIC / "cecemate-region-industry-monitor"

MONITOR_SCRIPTS = MONITOR_SKILL / "scripts"
INSIGHT_SCRIPTS = INSIGHT_SKILL / "scripts"
FORMAT_SCRIPTS = FORMAT_SKILL / "scripts"

FORMAT_RENDER = FORMAT_SCRIPTS / "render.py"
INSIGHT_THEME = INSIGHT_SKILL / "assets" / "theme.json"
INSIGHT_FRAMEWORK = INSIGHT_SKILL / "references" / "frameworks" / "industry_focus.json"

# 移植模块以独立名字注册，避免与本技能或测试进程中的同名模块互相覆盖。
SIBLING_MODULE_NAMES = {
    "charts_svg": "insight_sibling_charts_svg",
    "mcp_client": "insight_sibling_mcp_client",
    "validate_data": "insight_sibling_validate_data",
    "normalize_mcp": "insight_sibling_normalize_mcp",
}
_MODULE_LOAD_LOCK = threading.RLock()


class SkillDependencyError(RuntimeError):
    """依赖脚本缺失或不可加载时抛出，调用方据此降级或失败。"""


@contextmanager
def quiet_imports() -> Iterator[None]:
    """导入依赖脚本时不写字节码，避免在技能目录里产生 .pyc。"""
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        yield
    finally:
        sys.dont_write_bytecode = previous


def _require_file(path: Path, what: str) -> Path:
    if not path.is_file():
        raise SkillDependencyError(f"缺少依赖文件：{what}（{path}）")
    return path


def load_module(
    module_name: str,
    path: Path,
    *,
    sys_path: Sequence[Path] | None = None,
) -> ModuleType:
    """按文件路径加载依赖脚本，模块名带本技能前缀，避免命名冲突。

    `sys_path` 用于移植脚本内部的扁平导入（例如渲染器的 `utf8_env`），
    只在执行期间临时挂载。
    """
    _require_file(path, module_name)
    registered = SIBLING_MODULE_NAMES.get(module_name, module_name)
    with _MODULE_LOAD_LOCK:
        cached = sys.modules.get(registered)
        if cached is not None and getattr(cached, "__file__", None) == str(path):
            return cached
        spec = importlib.util.spec_from_file_location(registered, path)
        if spec is None or spec.loader is None:  # pragma: no cover - 路径已校验
            raise SkillDependencyError(f"无法加载模块：{path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[registered] = module
        extra = [str(item) for item in (sys_path or []) if str(item) not in sys.path]
        sys.path[:0] = extra
        try:
            with quiet_imports():
                spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(registered, None)
            raise
        finally:
            for item in extra:
                if item in sys.path:
                    sys.path.remove(item)
        return module


def load_charts_svg() -> ModuleType:
    """加载内部移植副本 `vendor/industry-insight-report/scripts/charts_svg.py`。"""
    return load_module("charts_svg", INSIGHT_SCRIPTS / "charts_svg.py")


def load_mcp_client() -> ModuleType:
    """加载内部移植副本 `vendor/industry-insight-report/scripts/mcp_client.py`。"""
    return load_module("mcp_client", INSIGHT_SCRIPTS / "mcp_client.py")


def load_validate_data() -> ModuleType:
    """加载内部移植副本 `vendor/industry-insight-report/scripts/validate_data.py`。"""
    return load_module("validate_data", INSIGHT_SCRIPTS / "validate_data.py")


def load_normalize_mcp() -> ModuleType:
    """加载内部移植副本 `vendor/industry-insight-report/scripts/normalize_mcp.py`。

    只取其中的确定性口径：专利名称关键词词典（`extract_terms`）、政策主题词表
    （`POLICY_KEYWORDS`）与 CAGR / 分位区间 / 集中度算法，避免在本技能里复制
    第二套算法。该脚本只依赖标准库，加载无副作用。
    """
    return load_module("normalize_mcp", INSIGHT_SCRIPTS / "normalize_mcp.py")


def load_framework_focus(industry_code: str, industry_name: str) -> dict[str, Any]:
    """读取 `industry_focus.json` 并按产业解析重点分析方向与产业定位。

    解析顺序与移植前 `run_report.py` 的 S1 保持一致：
    节点编码 → 节点名称包含匹配 → 分类分析方向标题匹配。命中不到时返回空结构，
    由上层按「未采集到权威分类」如实说明，不臆造定位。
    """
    if not INSIGHT_FRAMEWORK.is_file():
        return {}
    try:
        registry = json.loads(INSIGHT_FRAMEWORK.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:  # pragma: no cover - 框架文件损坏时按缺失处理
        raise SkillDependencyError(f"重点分析方向框架不可读：{exc}") from exc
    if not isinstance(registry, dict):
        return {}

    nodes = registry.get("nodes") or {}
    node: dict[str, Any] | None = None
    code = str(industry_code or "").strip()
    name = str(industry_name or "").strip()
    if code and isinstance(nodes, dict):
        candidate = nodes.get(code)
        if isinstance(candidate, dict):
            node = dict(candidate, code=code)
    if node is None and name and isinstance(nodes, dict):
        matches = [
            dict(value, code=key)
            for key, value in nodes.items()
            if isinstance(value, dict)
            and str(value.get("name") or "")
            and (str(value.get("name")) in name or name in str(value.get("name")))
        ]
        if matches:
            node = max(matches, key=lambda item: len(str(item.get("name") or "")))

    categories = registry.get("categories") or {}
    focus_id = str((node or {}).get("category") or "").strip()
    if not focus_id and name and isinstance(categories, dict):
        for key, value in categories.items():
            if not isinstance(value, dict):
                continue
            if any(
                str(item.get("title") or "") in name
                for item in (value.get("analysis_focus") or [])
                if isinstance(item, dict)
            ):
                focus_id = key
                break
    if not focus_id or focus_id not in categories:
        return {}
    focus = categories[focus_id]
    positioning = (registry.get("positioning") or {}).get(focus_id) or {}
    special = (registry.get("node_focus") or {}).get(str((node or {}).get("name") or "")) or []
    items = [row for row in (focus.get("analysis_focus") or []) if isinstance(row, dict)]
    if special:
        items = [
            {
                "title": "产业专属关注",
                "questions": [str(item) for item in special],
                "metrics": [],
                "charts": [],
            }
        ] + items
    return {
        "category_id": focus_id,
        "category_name": str(focus.get("name") or ""),
        "node_code": str((node or {}).get("code") or code),
        "node_name": str((node or {}).get("name") or name),
        "positioning": dict(positioning) if isinstance(positioning, dict) else {},
        "analysis_focus": items,
        "watch_risks": [str(item) for item in (focus.get("watch_risks") or [])],
        "sources": [row for row in (registry.get("sources") or []) if isinstance(row, dict)],
        "updated": str(registry.get("updated") or ""),
    }


def require_monitor() -> dict[str, ModuleType]:
    """把监测技能脚本目录挂到 sys.path 并导入采集链路模块。

    监测脚本内部使用扁平导入（`from report_data import ...`），因此只能通过
    sys.path 复用，不能用 importlib 单文件加载。
    """
    if not MONITOR_SCRIPTS.is_dir():
        raise SkillDependencyError(
            f"缺少依赖技能目录：{MONITOR_SCRIPTS}（需要 cecemate-region-industry-monitor）"
        )
    path = str(MONITOR_SCRIPTS)
    if path not in sys.path:
        sys.path.insert(0, path)
    names = ("report_data", "region_brief", "region_checks", "region_client", "region_collection")
    modules: dict[str, ModuleType] = {}
    with quiet_imports():
        for name in names:
            try:
                modules[name] = __import__(name)
            except ImportError as exc:  # pragma: no cover - 目录完整时不会触发
                raise SkillDependencyError(f"无法导入监测脚本 {name}：{exc}") from exc
    return modules


def load_monitor_compliance_words() -> tuple[str, ...]:
    """读取监测技能的禁用词表（唯一口径来源），失败时抛出依赖错误。"""
    require_monitor()
    with quiet_imports():
        try:
            render_region = __import__("render_region")
        except ImportError as exc:  # pragma: no cover
            raise SkillDependencyError(f"无法导入监测渲染器常量：{exc}") from exc
    words = tuple(getattr(render_region, "FORBIDDEN_WORDS", ())) + tuple(
        getattr(render_region, "FORBIDDEN_PERIOD_WORDS", ())
    )
    if not words:  # pragma: no cover - 常量缺失视为依赖异常
        raise SkillDependencyError("监测技能未提供禁用词表")
    return words


def dependency_status() -> dict[str, Any]:
    """返回依赖可用性（内部移植副本 + 监测技能），供回执与校验报告登记。"""
    return {
        "monitor_scripts": MONITOR_SCRIPTS.is_dir(),
        "insight_scripts": INSIGHT_SCRIPTS.is_dir(),
        "format_scripts": FORMAT_SCRIPTS.is_dir(),
        "format_render": FORMAT_RENDER.is_file(),
        "insight_theme": INSIGHT_THEME.is_file(),
        "insight_framework": INSIGHT_FRAMEWORK.is_file(),
    }


# 兼容旧调用名：移植后只有监测技能仍是外部依赖。
sibling_status = dependency_status
