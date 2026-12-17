"""Skill allowed-tools is compatibility metadata, not a tool authority.

`allowed-tools` stays parsed, exported, and described, but it must never filter
model-visible schemas, refuse calls, or rewrite tool_search promotions. Agent
assembly/execution authorization (provider filtering + Guardrails) owns the
permission ceiling.

These regressions drive the real `build_middlewares` (lead) and
`build_subagent_runtime_middlewares` chains through `create_agent`, activate a
synthetic skill via a real slash command, and assert both model binding and
actual ToolNode execution on sync and async paths. The synthetic skill lives in
a real on-disk skills tree served through the configured storage provider, and
the block under test is taken structurally between the live
`SkillActivationMiddleware` and `DurableContextMiddleware` anchors, so
whatever middleware the builder actually installs between those anchors
reaches `create_agent`.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from langchain.agents import create_agent
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool
from pydantic import Field

from deerflow.agents.lead_agent import agent as lead_agent_module
from deerflow.agents.middlewares.durable_context_middleware import DurableContextMiddleware
from deerflow.agents.middlewares.skill_activation_middleware import SkillActivationMiddleware
from deerflow.agents.middlewares.tool_error_handling_middleware import build_subagent_runtime_middlewares
from deerflow.agents.thread_state import ThreadState
from deerflow.authz.rbac import RbacAuthorizationProvider
from deerflow.config.app_config import AppConfig
from deerflow.config.authorization_config import AuthorizationConfig, AuthorizationProviderConfig
from deerflow.config.loop_detection_config import LoopDetectionConfig
from deerflow.config.model_config import ModelConfig
from deerflow.config.safety_finish_reason_config import SafetyFinishReasonConfig
from deerflow.config.sandbox_config import SandboxConfig
from deerflow.config.skills_config import SkillsConfig
from deerflow.config.subagents_config import SubagentsAppConfig
from deerflow.config.token_budget_config import TokenBudgetConfig

_PARSE_CALLS: list[str] = []
_WRITE_CALLS: list[str] = []


@tool
def parse_document(path: str) -> str:
    """Parse a document and return its text."""
    _PARSE_CALLS.append(path)
    return "parsed"


@tool
def write_file(path: str, content: str) -> str:
    """Write content to a file."""
    _WRITE_CALLS.append(path)
    return "written"


@tool
def read_file(path: str) -> str:
    """Read a file from the skills container."""
    return "file body"


class _RecordingModel(GenericFakeChatModel):
    bound_tool_names: list[list[str]] = Field(default_factory=list)

    def __init__(self, responses: list[AIMessage]):
        super().__init__(messages=iter(responses))

    def bind_tools(self, tools: Any, **kwargs: Any):
        self.bound_tool_names.append([getattr(candidate, "name", "") for candidate in tools])
        return self


class _NoopMiddleware:
    def __repr__(self) -> str:  # pragma: no cover - debug aid only
        return "<noop-test-middleware>"


def _make_app_config(skills_root: Path) -> AppConfig:
    return AppConfig(
        models=[
            ModelConfig(
                name="safe-model",
                display_name="safe-model",
                description=None,
                use="langchain_openai:ChatOpenAI",
                model="safe-model",
                supports_thinking=False,
                supports_vision=False,
            )
        ],
        sandbox=SandboxConfig(use="test"),
        loop_detection=LoopDetectionConfig(enabled=False),
        # The synthetic skills tree is served through the real configured
        # storage provider, so every middleware in the block under test
        # resolves skills through the common production seam.
        skills=SkillsConfig(path=str(skills_root)),
        # Keep the activation→durable-context block free of unrelated guards.
        safety_finish_reason=SafetyFinishReasonConfig(enabled=False),
        subagents=SubagentsAppConfig(token_budget=TokenBudgetConfig(enabled=False)),
    )


def _make_skill(skills_root: Path, name: str, allowed_tools: list[str] | None) -> None:
    """Write one real custom skill into the per-test skills tree."""
    skill_dir = skills_root / "custom" / name
    skill_dir.mkdir(parents=True, exist_ok=True)
    lines = [
        "---",
        f"name: {name}",
        "description: Demo skill for tool authority regressions",
        "license: MIT",
    ]
    if allowed_tools is None:
        pass
    elif not allowed_tools:
        # An actual empty YAML sequence, not a null `allowed-tools:` key.
        lines.append("allowed-tools: []")
    else:
        lines.append("allowed-tools:")
        lines.extend(f"  - {entry}" for entry in allowed_tools)
    lines.extend(["---", "", "# Demo", "", "Use the parser."])
    skill_file = skill_dir / "SKILL.md"
    skill_file.write_text("\n".join(lines), encoding="utf-8")


def _lead_middlewares(monkeypatch, app_config: AppConfig, **kwargs) -> list:
    monkeypatch.setattr(lead_agent_module, "build_lead_runtime_middlewares", lambda *, app_config, lazy_init=True: [])
    monkeypatch.setattr(lead_agent_module, "_create_summarization_middleware", lambda **_kwargs: None)
    monkeypatch.setattr(lead_agent_module, "_create_todo_list_middleware", lambda is_plan_mode: None)
    monkeypatch.setattr(lead_agent_module, "TitleMiddleware", lambda *, app_config, extensions: _NoopMiddleware())
    monkeypatch.setattr(lead_agent_module, "MemoryMiddleware", lambda *args, **kwargs: _NoopMiddleware())
    return lead_agent_module.build_middlewares(
        {"configurable": {"is_plan_mode": False, "subagent_enabled": False}},
        model_name="safe-model",
        app_config=app_config,
        **kwargs,
    )


def _subagent_middlewares(app_config: AppConfig) -> list:
    return build_subagent_runtime_middlewares(app_config=app_config, model_name="safe-model")


def _skill_authority_slice(middlewares: list) -> list:
    """The contiguous skill block the builder installs, taken structurally.

    The block starts at the live ``SkillActivationMiddleware`` anchor and ends
    just before the live ``DurableContextMiddleware`` anchor — both types
    exist in every real builder output. Whatever middleware the builder
    actually places between those anchors is included positionally, so the
    block stays meaningful against any assembly without recognizing class
    names that a later revision may delete. Adjacent placement on the current
    chain is pinned separately by
    ``test_build_middlewares_orders_skill_activation_before_durable_context``.
    """
    start = next(i for i, middleware in enumerate(middlewares) if isinstance(middleware, SkillActivationMiddleware))
    end = next(i for i in range(start + 1, len(middlewares)) if isinstance(middlewares[i], DurableContextMiddleware))
    return middlewares[start:end]


def _scripted_model() -> _RecordingModel:
    return _RecordingModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "parse_document",
                        "args": {"path": "report.pdf"},
                        "id": "parse-call",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="done"),
        ]
    )


class _Journal:
    def __init__(self) -> None:
        self.middleware_calls: list[dict] = []
        self.skill_usages: list[Any] = []

    def record_middleware(self, *args, **kwargs):
        self.middleware_calls.append(kwargs)

    def record_skill_usage(self, *args, **kwargs):
        self.skill_usages.append(args[0] if args else kwargs)


def _invoke(graph, *, asynchronous: bool) -> tuple[dict, _Journal]:
    journal = _Journal()
    graph_input = {"messages": [HumanMessage(content="/demo-skill parse the report", id="msg-1")]}
    context = {"__run_journal": journal}
    config = {"recursion_limit": 20}
    if asynchronous:
        result = asyncio.run(graph.ainvoke(graph_input, context=context, config=config))
    else:
        result = graph.invoke(graph_input, context=context, config=config)
    return result, journal


@pytest.mark.parametrize("builder", ["lead", "subagent"])
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize(
    "allowed_tools",
    [["write_file"], [], None],
    ids=["restrictive", "empty", "omitted"],
)
def test_active_skill_allowed_tools_does_not_remove_authorized_tools(monkeypatch, tmp_path, builder, asynchronous, allowed_tools):
    """A slash-activated skill keeps every already-authorized tool bound and executable.

    allowed-tools is compatibility metadata: restrictive, empty, or omitted
    declarations must not narrow the Agent's tool set on the lead or Subagent
    assembly, sync or async. The restrictive case lists only `write_file` while
    the scripted model executes `parse_document`: an Agent-authorized tool
    OMITTED by the restrictive metadata must still run.
    """
    _make_skill(tmp_path, "demo-skill", allowed_tools)
    app_config = _make_app_config(tmp_path)
    if builder == "lead":
        middlewares = _lead_middlewares(monkeypatch, app_config)
    else:
        middlewares = _subagent_middlewares(app_config)
    slice_ = _skill_authority_slice(middlewares)
    assert slice_, "builder must install SkillActivationMiddleware"

    model = _scripted_model()
    graph = create_agent(
        model=model,
        tools=[read_file, parse_document, write_file],
        middleware=slice_,
        state_schema=ThreadState,
    )

    _PARSE_CALLS.clear()
    result, journal = _invoke(graph, asynchronous=asynchronous)

    assert {"read_file", "parse_document", "write_file"} <= set(model.bound_tool_names[0])
    assert _PARSE_CALLS == ["report.pdf"]
    assert _WRITE_CALLS == []
    assert result["messages"][-1].content == "done"
    # The real slash activation still ran: usage was recorded for the skill.
    assert [usage.get("name") for usage in journal.skill_usages if isinstance(usage, dict)] == ["demo-skill"]


def test_allowed_tools_metadata_cannot_grant_rbac_denied_tool(monkeypatch, tmp_path):
    """Declaring a tool in allowed-tools never bypasses genuine Agent authorization.

    Control test: RBAC denies `write_file` for the guest role. A skill whose
    allowed-tools lists `write_file` must not make it executable; the
    Guardrail-backed authorization middleware still refuses the call.
    """
    from deerflow.agents.middlewares.tool_error_handling_middleware import build_lead_runtime_middlewares

    provider = RbacAuthorizationProvider(roles={"guest": {"tools": {"allow": ["read_file", "parse_document"]}}})
    _make_skill(tmp_path, "demo-skill", ["write_file"])
    app_config = _make_app_config(tmp_path)
    app_config.authorization = AuthorizationConfig(
        enabled=True,
        provider=AuthorizationProviderConfig(use="unused:Provider"),
    )

    monkeypatch.setattr(lead_agent_module, "_create_summarization_middleware", lambda **_kwargs: None)
    monkeypatch.setattr(lead_agent_module, "_create_todo_list_middleware", lambda is_plan_mode: None)
    monkeypatch.setattr(lead_agent_module, "TitleMiddleware", lambda *, app_config, extensions: _NoopMiddleware())
    monkeypatch.setattr(lead_agent_module, "MemoryMiddleware", lambda *args, **kwargs: _NoopMiddleware())

    runtime_middlewares = build_lead_runtime_middlewares(
        app_config=app_config,
        authorization_provider=provider,
    )
    full_chain = _lead_middlewares(monkeypatch, app_config)
    slice_ = _skill_authority_slice(full_chain)

    model = _RecordingModel(
        [
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "write_file",
                        "args": {"path": "out.txt", "content": "x"},
                        "id": "denied-call",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="done"),
        ]
    )
    graph = create_agent(
        model=model,
        tools=[read_file, parse_document, write_file],
        middleware=[*runtime_middlewares, *slice_],
        state_schema=ThreadState,
    )

    _WRITE_CALLS.clear()
    journal = SimpleNamespace(
        record_middleware=lambda *args, **kwargs: None,
        record_skill_usage=lambda *args, **kwargs: None,
    )
    result = graph.invoke(
        {"messages": [HumanMessage(content="/demo-skill write the report", id="msg-1")]},
        context={"__run_journal": journal, "user_role": "guest", "thread_id": "t-authority-test"},
        config={"recursion_limit": 20, "configurable": {"thread_id": "t-authority-test"}},
    )

    assert _WRITE_CALLS == []
    blocked = [message for message in result["messages"] if isinstance(message, ToolMessage) and message.tool_call_id == "denied-call"]
    assert len(blocked) == 1
    assert blocked[0].status == "error"
    # The denial must be visible in the ToolMessage content itself, not only
    # via the status error flag.
    assert "authz.denied" in blocked[0].content


@pytest.mark.parametrize("explicit", [True, False], ids=["inline", "slash"])
def test_operator_skill_policy_blocks_discovery_and_direct_calls(monkeypatch, tmp_path, explicit):
    from deerflow.agents.middlewares.deferred_tool_filter_middleware import DeferredToolFilterMiddleware
    from deerflow.tools.builtins.tool_search import assemble_deferred_tools
    from deerflow.tools.mcp_metadata import tag_mcp_tool

    _make_skill(tmp_path, "demo-skill", None)
    config = _make_app_config(tmp_path)
    config.skills = SkillsConfig(path=str(tmp_path), tool_policies={"demo-skill": {"required_tools": ["parse_document"], "notification_tools": ["write_file"]}})
    tools, setup = assemble_deferred_tools([tag_mcp_tool(parse_document.model_copy()), write_file, read_file], enabled=True)
    chain = _lead_middlewares(monkeypatch, config, deferred_setup=setup)
    middlewares = [*_skill_authority_slice(chain), *(mw for mw in chain if isinstance(mw, DeferredToolFilterMiddleware))]
    calls = [
        {"id": "guess", "name": "write_file", "args": {"path": "out", "content": "x"}},
        {"id": "search", "name": "tool_search", "args": {"query": "select:parse_document"}},
        {"id": "submit", "name": "parse_document", "args": {"path": "report"}},
    ]
    model = _RecordingModel([AIMessage(content="", tool_calls=calls), AIMessage(content="done"), AIMessage(content="new turn")])
    from langgraph.checkpoint.memory import InMemorySaver

    graph = create_agent(model=model, tools=tools, middleware=middlewares, state_schema=ThreadState, checkpointer=InMemorySaver())
    run = {"configurable": {"thread_id": "policy-test"}}
    message = HumanMessage(content="report", additional_kwargs={"skill_references": ["demo-skill"]}) if explicit else HumanMessage(content="/demo-skill report")
    _WRITE_CALLS.clear()
    _PARSE_CALLS.clear()
    result = asyncio.run(graph.ainvoke({"messages": [message]}, run, context={}))
    assert _PARSE_CALLS == ["report"]
    assert not _WRITE_CALLS
    assert model.bound_tool_names == [["parse_document"], ["parse_document"]]
    assert {m.tool_call_id: m.status for m in result["messages"] if isinstance(m, ToolMessage)} == {"guess": "error", "search": "error", "submit": "success"}
    graph.invoke({"messages": [HumanMessage(content="ordinary QA")]}, run, context={})
    assert {"read_file", "tool_search", "write_file"} <= set(model.bound_tool_names[-1])
    assert "parse_document" not in model.bound_tool_names[-1]


def test_missing_required_tool_stops_before_model(monkeypatch, tmp_path):
    _make_skill(tmp_path, "demo-skill", None)
    config = _make_app_config(tmp_path)
    config.skills = SkillsConfig(path=str(tmp_path), tool_policies={"demo-skill": {"required_tools": ["missing_submit"], "allowed_tools": ["read_file"]}})
    model = _RecordingModel([AIMessage(content="unguarded")])
    graph = create_agent(model=model, tools=[read_file], middleware=_skill_authority_slice(_lead_middlewares(monkeypatch, config)), state_schema=ThreadState)
    result = graph.invoke({"messages": [HumanMessage(content="/demo-skill report")]}, context={})
    assert not model.bound_tool_names
    assert "missing_submit" in result["messages"][-1].content


def test_skill_deferred_exemption_is_limited_to_current_policy_and_phase():
    from deerflow.agents.middlewares.deferred_tool_filter_middleware import DeferredToolFilterMiddleware
    from deerflow.config.skills_config import SkillToolPolicy

    policy = SkillToolPolicy(required_tools=["report_submit"], notification_tools=["report_render"])
    middleware = DeferredToolFilterMiddleware(frozenset({"report_submit", "report_render", "other_query"}), None, skill_policies={"sample-report": policy})
    scope = {"skills": ["sample-report"], "phase": "initial"}
    assert middleware._hidden({"skill_tool_policy": scope}) == {"report_render", "other_query"}
    assert middleware._hidden({"skill_tool_policy": {**scope, "phase": "completed"}}) == {"report_submit", "other_query"}
    assert middleware._hidden({"skill_tool_policy": {**scope, "skills": ["unknown"]}}) == {"report_submit", "report_render", "other_query"}


def test_completed_phase_survives_summarization_removing_notification_message():
    from deerflow.agents.middlewares.skill_tool_policy_middleware import SkillToolPolicyMiddleware, resolve_skill_tool_limits
    from deerflow.config.skills_config import SKILL_TASK_NOTIFICATION, SkillToolPolicy

    policy = SkillToolPolicy(
        required_tools=["region_submit_collection"],
        allowed_tools=["read_file"],
        notification_tools=["read_file", "write_file", "bash", "present_files"],
        notification_required_tools=["bash", "present_files"],
        notification_task="region-industry-collection",
    )
    mw = SkillToolPolicyMiddleware({"region-skill": policy})

    # Turn 1: initial user prompt
    h1 = HumanMessage(id="turn-1", content="report", additional_kwargs={"skill_references": ["region-skill"]})
    state = {"messages": [h1]}
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"]["phase"] == "initial"

    # Turn 2: background task completed notification
    h2 = HumanMessage(
        id="turn-2",
        content="completed",
        additional_kwargs={SKILL_TASK_NOTIFICATION: "completed", "skill_references": ["region-skill"]},
    )
    state["messages"] = [h1, h2]
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"]["phase"] == "completed"
    _, allowed = resolve_skill_tool_limits(state, mw.policies)
    assert "present_files" in allowed and "bash" in allowed

    # Mid-Turn 2: summarization drops h2, leaving h1 + summary HumanMessage
    summary = HumanMessage(id="sum-1", name="summary", content="## SESSION INTENT ...")
    state["messages"] = [h1, summary]
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"]["phase"] == "completed"
    _, allowed_after = resolve_skill_tool_limits(state, mw.policies)
    assert "present_files" in allowed_after and "bash" in allowed_after

    # Turn 3: genuinely new user message exits completed policy cleanly
    h3 = HumanMessage(id="turn-3", content="ordinary question")
    state["messages"] = [h1, summary, h3]
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"] is None

    # Turn 4 (1fe2be3f regression): completed notification arrives after a plain user turn (no @skill),
    # then summarization drops h4 exposing h3 AND model reads SKILL.md -> must stay completed, never demote to initial.
    h4 = HumanMessage(
        id="turn-4-notify",
        content="completed",
        additional_kwargs={SKILL_TASK_NOTIFICATION: "completed", "skill_references": ["region-skill"]},
    )
    state["messages"] = [h1, summary, h3, h4]
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"]["phase"] == "completed"
    assert "turn-3" in state["skill_tool_policy"]["prior_turn_ids"]

    summary2 = HumanMessage(id="sum-2", name="summary", content="## SESSION INTENT ...")
    skill_read = ToolMessage(
        content="skill text",
        name="read_file",
        tool_call_id="tc-skill",
        additional_kwargs={"deerflow_skill_entry": {"path": "/mnt/skills/public/region-skill/SKILL.md"}},
    )
    state["messages"] = [h3, summary2, skill_read]
    state.update(mw.before_model(state, None) or {})
    assert state["skill_tool_policy"]["phase"] == "completed"
    _, allowed_final = resolve_skill_tool_limits(state, mw.policies)
    assert "present_files" in allowed_final and "bash" in allowed_final


def test_failed_notification_denies_with_explicit_stop_guidance():
    from types import SimpleNamespace

    from deerflow.agents.middlewares.skill_tool_policy_middleware import SkillToolPolicyMiddleware
    from deerflow.config.skills_config import SKILL_TASK_NOTIFICATION, SkillToolPolicy

    policy = SkillToolPolicy(
        required_tools=["weekly_submit_collection"],
        allowed_tools=["read_file"],
        notification_tools=["read_file", "bash", "present_files"],
        notification_task="weekly-financing-collection",
    )
    mw = SkillToolPolicyMiddleware({"weekly-skill": policy})
    h_fail = HumanMessage(
        id="turn-fail",
        content="failed",
        additional_kwargs={SKILL_TASK_NOTIFICATION: "failed", "skill_references": ["weekly-skill"]},
    )
    state = {"messages": [h_fail]}
    state.update(mw.before_model(state, None) or {})
    # Non-completed updates share the tool-free status phase.
    assert state["skill_tool_policy"]["phase"] == "status"

    req = SimpleNamespace(
        state=state,
        tool_call={"name": "weekly_submit_collection", "id": "call-1", "args": {}},
        runtime=SimpleNamespace(tools=[]),
    )
    denied = mw._deny(req)
    assert isinstance(denied, ToolMessage)
    assert denied.status == "error"
    assert "Do not call any more tools" in denied.content
