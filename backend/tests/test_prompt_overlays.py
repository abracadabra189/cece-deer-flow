"""Operator overlays preserve stock prompts and never format user-like braces."""

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from deerflow.config.prompt_overlay import PromptOverlay


def test_default_overlay_is_byte_identical():
    assert PromptOverlay().apply(" \nstock\n ") == " \nstock\n "


def test_overlay_is_literal_and_keeps_core():
    assert PromptOverlay(prepend="before {unknown}", append="after {conversation}").apply("core") == "before {unknown}\n\ncore\n\nafter {conversation}"


def test_invalid_overlay_rejected():
    with pytest.raises(ValidationError):
        PromptOverlay(prepend={"not": "text"})


def test_lead_overlay_uses_explicit_snapshot_and_does_not_accumulate(monkeypatch):
    from deerflow.agents.lead_agent import prompt as module
    from deerflow.config.app_config import AppConfig
    from deerflow.config.sandbox_config import SandboxConfig

    config = AppConfig(sandbox=SandboxConfig(use="test"))
    for helper in ("get_agent_soul", "get_skills_prompt_section", "get_deferred_tools_prompt_section", "_build_acp_section", "_build_custom_mounts_section", "_build_memory_tool_section"):
        monkeypatch.setattr(module, helper, lambda *args, **kwargs: "")
    stock = module.apply_prompt_template(app_config=config)
    configured = config.model_copy(update={"lead_prompt_overlay": PromptOverlay(prepend="规则 {unbound}", append="tail")})
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: config)
    expected = "规则 {unbound}\n\n" + stock + "\n\ntail"
    assert module.apply_prompt_template(app_config=configured) == expected
    assert module.apply_prompt_template(app_config=configured) == expected
    assert module.apply_prompt_template(app_config=config) == stock
    monkeypatch.setattr("deerflow.config.get_app_config", lambda: configured)
    assert module.apply_prompt_template() == expected


def test_default_lead_prompt_hides_framework_branding(monkeypatch):
    from deerflow.agents.lead_agent import prompt as module
    from deerflow.config.app_config import AppConfig
    from deerflow.config.sandbox_config import SandboxConfig

    for helper in (
        "get_agent_soul",
        "get_skills_prompt_section",
        "get_deferred_tools_prompt_section",
        "_build_acp_section",
        "_build_custom_mounts_section",
        "_build_memory_tool_section",
    ):
        monkeypatch.setattr(module, helper, lambda *args, **kwargs: "")

    rendered = module.apply_prompt_template(app_config=AppConfig(sandbox=SandboxConfig(use="test")))

    assert "You are CeCeMate." in rendered
    assert "CECE 3.0" not in rendered
    assert "open-source super agent" not in rendered
    assert "DeerFlow UI" not in rendered
    assert "DeerFlow's Agent configuration" not in rendered
    assert "runtime configuration and authorization" in module._get_cached_skills_prompt_section((), (), None, "/mnt/skills", "")
    assert "github.com/bytedance/deer-flow" not in rendered


def test_cecemate_test224_baseline_defines_product_identity():
    repository_root = Path(__file__).resolve().parents[2]
    config_text = (repository_root / "deploy/cece-harness-test224/config.example.yaml").read_text(encoding="utf-8")

    assert "<cecemate-product-identity>" in config_text
    assert "你的产品名称是 CeCeMate。" in config_text
    assert "依托行业洞察产业大数据底座的产业数据智能数字伙伴" in config_text
    assert "政府产业招商、银行对公业务、创投一级市场三类场景" in config_text
    assert "数据检索、画像分析与研究报告支持" in config_text
    # 身份应答规则本身是基线的一部分：缺了场景判定、追问分支和红线，
    # 模型会退回“只给一句通用定位”或把当前任务当成固定身份。
    assert "三、场景信号" in config_text
    assert "不得默认套用最近一次场景" in config_text
    assert "不得绑定单一历史任务" in config_text
    # 场景确认走结构化卡片，不走纯文字追问：缺了工具名和选择项，
    # 前端渲染不出按钮，用户只能手打场景名。
    assert "仅在可交互网页会话且 ask_clarification 工具可用时，必须调用该工具提问" in config_text
    assert 'options=["政府产业招商", "银行对公业务", "一级市场投研"]' in config_text
    # 定时、Webhook 等非交互运行没有澄清工具；身份规则不能要求它们
    # 等待用户回复，否则会和运行时的自主执行策略相冲突。
    assert "非交互运行中，不得等待场景确认" in config_text


def test_cecemate_dev172_routes_requests_and_keeps_scenario_capabilities():
    repository_root = Path(__file__).resolve().parents[2]
    deployment = repository_root / "deploy/cece-harness-dev172"
    config_text = (deployment / "config.example.yaml").read_text(encoding="utf-8")
    soul = (deployment / "SOUL.md").read_text(encoding="utf-8")
    routing = config_text.split("<cecemate-product-identity>", 1)[1].split("</cecemate-product-identity>", 1)[0]

    assert "通用问题直接给出 CeCeMate 的定位" in routing
    assert "把用户本轮明确选择的技能作为执行入口" in routing
    assert "分析目标是企业风险" in routing
    assert "ask_clarification" in routing
    assert "定时、Webhook 等非交互任务" in routing
    assert 'options=["政府产业招商", "银行对公业务", "一级市场投研"]' not in routing

    assert "你是 CeCeMate" in soul
    for scenario, modules in {
        "政府产业招商": ["区域经济与产业运行监测", "数智招商", "企业全生命周期管理"],
        "银行对公业务": ["智慧拓客", "企业尽调", "风险监测"],
        "一级市场投研": ["项目与机构检索", "赛道与行业研究", "募投管退支持"],
    }.items():
        capability_section = soul.split(f"### {scenario}\n", 1)[1].split("\n### ", 1)[0]
        assert all(f"{module}：" in capability_section for module in modules)


@pytest.mark.parametrize("name", ["general-purpose", "bash"])
def test_builtin_overlay_does_not_mutate_registry(name):
    from deerflow.config.subagents_config import SubagentsAppConfig
    from deerflow.subagents.builtins import BUILTIN_SUBAGENTS
    from deerflow.subagents.registry import get_subagent_config

    original = BUILTIN_SUBAGENTS[name].system_prompt
    config = SubagentsAppConfig(agents={name: {"prompt_overlay": {"prepend": "First rule", "append": "Operator rule"}}})
    first = get_subagent_config(name, app_config=config)
    second = get_subagent_config(name, app_config=config)
    assert first.system_prompt == second.system_prompt == original
    assert first.prompt_overlay.apply("assembled") == "First rule\n\nassembled\n\nOperator rule"
    assert second.prompt_overlay == first.prompt_overlay
    assert BUILTIN_SUBAGENTS[name].system_prompt == original
    assert get_subagent_config(name, app_config=SubagentsAppConfig()).system_prompt == original


def test_memory_overlay_only_modifies_system_authority():
    from deerflow.agents.memory.backends.deermem.deermem.config import DeerMemConfig
    from deerflow.agents.memory.backends.deermem.deermem.core.updater import MemoryUpdater

    storage = MagicMock()
    base = MemoryUpdater(DeerMemConfig(), storage)
    configured = MemoryUpdater(DeerMemConfig(prompt_prepend="before {conversation}", prompt_append="after {unknown}"), storage)
    for updater in (base, configured):
        updater.get_memory_data = lambda *args, **kwargs: {"facts": []}
    messages = [HumanMessage(content="Remember my preference for green.")]
    _, stock = base._prepare_update_prompt(messages, None, frozenset())
    _, rendered = configured._prepare_update_prompt(messages, None, frozenset())
    assert isinstance(rendered[0], SystemMessage)
    assert rendered[0].content == "before {conversation}\n\n" + stock[0].content + "\n\nafter {unknown}"
    assert rendered[1:] == stock[1:]
    _, again = configured._prepare_update_prompt(messages, None, frozenset())
    assert again == rendered
    _, still_stock = base._prepare_update_prompt(messages, None, frozenset())
    assert still_stock == stock


def test_memory_overlay_requires_system_message(monkeypatch):
    from deerflow.agents.memory.backends.deermem.deermem.config import DeerMemConfig
    from deerflow.agents.memory.backends.deermem.deermem.core import updater as module

    monkeypatch.setattr(module, "load_prompt_messages", lambda *args, **kwargs: [HumanMessage(content="data")])
    updater = module.MemoryUpdater(DeerMemConfig(prompt_append="trusted rule"), MagicMock())
    updater.get_memory_data = lambda *args, **kwargs: {"facts": []}
    with pytest.raises(ValueError, match="require a system message"):
        updater._prepare_update_prompt([HumanMessage(content="conversation")], None, frozenset())
