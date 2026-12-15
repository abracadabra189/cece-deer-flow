"""Apply operator-selected skill tool limits to binding and ToolNode execution."""

import json
from collections.abc import Mapping
from pathlib import PurePosixPath

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from deerflow.agents.middlewares.skill_context import read_skill_entry_metadata
from deerflow.config.skills_config import SKILL_TASK_NOTIFICATION, SkillToolPolicy
from deerflow.skills.slash import parse_slash_skill_reference
from deerflow.utils.messages import get_original_user_content_text, is_real_user_message


def resolve_skill_tool_limits(state, policies):
    """Return the required and allowed names for the current operator policy."""
    scope = (state or {}).get("skill_tool_policy")
    if not isinstance(scope, Mapping) or not scope.get("skills"):
        return None
    required = set()
    allowed = None
    for name in scope["skills"]:
        rule = policies.get(name)
        phase = scope.get("phase")
        if rule and phase == "initial":
            required.update(rule.required_tools)
            names = set(rule.required_tools) | set(rule.allowed_tools)
        elif rule and phase == "completed":
            required.update(rule.notification_required_tools)
            names = set(rule.notification_tools) | set(rule.notification_required_tools)
        else:
            names = set()
        allowed = names if allowed is None else allowed & names
    return required, allowed or set()


class SkillToolPolicyMiddleware(AgentMiddleware):
    def __init__(self, policies: dict[str, SkillToolPolicy]):
        self.policies = policies

    def release_policy_parameters(self):
        return {name: rule.model_dump(mode="json") for name, rule in self.policies.items()}

    def before_model(self, state, runtime):
        # Save the current turn's selected rules before summarization can
        # remove its HumanMessage or the ToolMessage that loaded a SKILL.md.
        previous = state.get("skill_tool_policy")
        current = previous if isinstance(previous, dict) else {}
        messages = list(state.get("messages") or ())
        names = set()
        target = None
        target_index = -1
        phase = "initial"
        for idx in range(len(messages) - 1, -1, -1):
            message = messages[idx]
            if isinstance(message, ToolMessage):
                entry = read_skill_entry_metadata(message.additional_kwargs)
                if entry and message.status != "error":
                    names.add(PurePosixPath(entry["path"]).parent.name)
            elif isinstance(message, HumanMessage):
                marker = message.additional_kwargs.get(SKILL_TASK_NOTIFICATION)
                if marker is None and not is_real_user_message(message):
                    continue
                target = message
                target_index = idx
                if marker is not None:
                    phase = "completed" if marker == "completed" else "status"
                refs = target.additional_kwargs.get("skill_references")
                if isinstance(refs, list) and refs:
                    names.update(name for name in refs if isinstance(name, str))
                elif phase == "initial":
                    reference = parse_slash_skill_reference(get_original_user_content_text(target.content, target.additional_kwargs))
                    if reference:
                        names.add(reference.name)
                break
        prior_ids = {tid for tid in current.get("prior_turn_ids", ()) if isinstance(tid, str) and tid}
        cur_turn_id = current.get("turn_id")
        is_stale_prior_turn = target is not None and target.id is not None and target.id in prior_ids
        if target is None or target.id == cur_turn_id or is_stale_prior_turn:
            names.update(name for name in current.get("skills", ()) if isinstance(name, str))
            phase = current.get("phase", phase)
            effective_turn_id = cur_turn_id if (target is None or is_stale_prior_turn) else target.id
        else:
            if isinstance(cur_turn_id, str) and cur_turn_id:
                prior_ids.add(cur_turn_id)
            if target_index > 0:
                for earlier in messages[:target_index]:
                    if isinstance(earlier, HumanMessage) and isinstance(earlier.id, str) and earlier.id:
                        prior_ids.add(earlier.id)
            effective_turn_id = target.id
        # A durable notification carries its original rule names. If an
        # operator removed a rule while the job ran, deliver it without tools.
        if phase == "initial":
            names.intersection_update(self.policies)
        scope = (
            {
                "skills": sorted(names),
                "phase": phase,
                "turn_id": effective_turn_id,
                "prior_turn_ids": sorted(prior_ids),
            }
            if names
            else None
        )
        return {"skill_tool_policy": scope} if scope != previous else None

    async def abefore_model(self, state, runtime):
        return self.before_model(state, runtime)

    def _prepare(self, request):
        limits = resolve_skill_tool_limits(request.state, self.policies)
        if limits is None:
            return request
        required, allowed = limits
        active = [tool for tool in request.tools if getattr(tool, "name", None) in allowed]
        missing = required.difference(tool.name for tool in active)
        if missing:
            return AIMessage(content=f"Required skill tools are unavailable: {', '.join(sorted(missing))}. Check the configured tools and this agent's permissions, then retry.")
        scope = request.state["skill_tool_policy"]
        if scope.get("phase") != "initial":
            return request.override(tools=active)
        task_names = {self.policies[name].notification_task for name in scope["skills"] if name in self.policies}
        for message in reversed(request.state.get("messages", [])):
            if isinstance(message, HumanMessage) and is_real_user_message(message):
                break
            if not isinstance(message, ToolMessage) or message.name not in required or message.status == "error" or not isinstance(message.content, str):
                continue
            try:
                receipt = json.loads(message.content)
            except ValueError:
                continue
            if isinstance(receipt, dict) and receipt.get("status") == "submitted" and receipt.get("task_name") in task_names and receipt.get("task_id"):
                return AIMessage(
                    content="已提交后台取数任务。取数完成后会在当前会话继续处理。",
                    additional_kwargs={
                        "background_task_submission": {
                            "task_id": receipt["task_id"],
                            "task_name": receipt["task_name"],
                        }
                    },
                )
        return request.override(tools=active)

    def wrap_model_call(self, request, handler):
        prepared = self._prepare(request)
        return prepared if isinstance(prepared, AIMessage) else handler(prepared)

    async def awrap_model_call(self, request, handler):
        prepared = self._prepare(request)
        return prepared if isinstance(prepared, AIMessage) else await handler(prepared)

    def _deny(self, request):
        limits = resolve_skill_tool_limits(request.state, self.policies)
        if limits is None:
            return None
        required, allowed = limits
        name = request.tool_call["name"]
        if name in allowed and required <= {tool.name for tool in request.runtime.tools} & allowed:
            return None
        if not allowed:
            return ToolMessage(
                content="No tools are permitted during a failed or cancelled background task notification. Do not call any more tools; reply directly to the user explaining the task error.",
                name=name,
                tool_call_id=request.tool_call["id"],
                status="error",
            )
        return ToolMessage(content="This tool is unavailable under the selected skill's tool policy.", name=name, tool_call_id=request.tool_call["id"], status="error")

    def wrap_tool_call(self, request, handler):
        return self._deny(request) or handler(request)

    async def awrap_tool_call(self, request, handler):
        return self._deny(request) or await handler(request)
