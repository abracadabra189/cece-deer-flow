"""兄弟技能路径与只读模块加载器。

本技能不重复实现采集、图表与渲染：通过兄弟技能的脚本目录复用

- `cecemate-region-industry-monitor/scripts`（九阶段采集、分章材料、自检、禁用词）
- `industry-insight-report/scripts`（本地 MCP 客户端、内置 SVG 图表、数据校验纪律）
- `cecemate-format/scripts`（content.json → MD/HTML/DOCX/PDF 渲染与品牌校验）

所有兄弟模块均以只读方式加载；本模块不会写入兄弟技能目录，也不会在
兄弟目录留下 `__pycache__`。
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any, Iterator, Sequence

SKILL_ROOT = Path(__file__).resolve().parent.parent
SKILLS_PUBLIC = SKILL_ROOT.parent

MONITOR_SKILL = SKILLS_PUBLIC / "cecemate-region-industry-monitor"
INSIGHT_SKILL = SKILLS_PUBLIC / "industry-insight-report"
FORMAT_SKILL = SKILLS_PUBLIC / "cecemate-format"

MONITOR_SCRIPTS = MONITOR_SKILL / "scripts"
INSIGHT_SCRIPTS = INSIGHT_SKILL / "scripts"
FORMAT_SCRIPTS = FORMAT_SKILL / "scripts"

FORMAT_RENDER = FORMAT_SCRIPTS / "render.py"
INSIGHT_THEME = INSIGHT_SKILL / "assets" / "theme.json"

# 兄弟模块以独立名字注册，避免与本技能或测试进程中的同名模块互相覆盖。
SIBLING_MODULE_NAMES = {
    "charts_svg": "insight_sibling_charts_svg",
    "mcp_client": "insight_sibling_mcp_client",
    "validate_data": "insight_sibling_validate_data",
}
_MODULE_LOAD_LOCK = threading.RLock()


class SkillDependencyError(RuntimeError):
    """兄弟技能脚本缺失或不可加载时抛出，调用方据此降级或失败。"""


@contextmanager
def quiet_imports() -> Iterator[None]:
    """导入兄弟脚本时不写字节码，避免在已提交的技能目录里产生 .pyc。"""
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
    """按文件路径加载兄弟脚本，模块名带本技能前缀，避免命名冲突。

    `sys_path` 用于兄弟脚本内部的扁平导入（例如 cecemate-format 的 `utf8_env`），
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
    """加载 `industry-insight-report/scripts/charts_svg.py`。"""
    return load_module("charts_svg", INSIGHT_SCRIPTS / "charts_svg.py")


def load_mcp_client() -> ModuleType:
    """加载 `industry-insight-report/scripts/mcp_client.py`。"""
    return load_module("mcp_client", INSIGHT_SCRIPTS / "mcp_client.py")


def load_validate_data() -> ModuleType:
    """加载 `industry-insight-report/scripts/validate_data.py`。"""
    return load_module("validate_data", INSIGHT_SCRIPTS / "validate_data.py")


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


def sibling_status() -> dict[str, Any]:
    """返回兄弟技能可用性，供回执与校验报告登记。"""
    return {
        "monitor_scripts": MONITOR_SCRIPTS.is_dir(),
        "insight_scripts": INSIGHT_SCRIPTS.is_dir(),
        "format_scripts": FORMAT_SCRIPTS.is_dir(),
        "format_render": FORMAT_RENDER.is_file(),
        "insight_theme": INSIGHT_THEME.is_file(),
    }
