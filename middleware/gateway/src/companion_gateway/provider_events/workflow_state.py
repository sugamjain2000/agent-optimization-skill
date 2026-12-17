"""Guided Workflow state normalization for untrusted Agent Assist guidance payloads."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, cast

from companion_gateway.events.models import (
    StepState,
    WorkflowStatePayload,
    WorkflowStepPayload,
    WorkflowStepType,
)

_PROFILE_RESOURCE_ID = r"[A-Za-z0-9_.:-]{1,128}"
_PROVIDER_RESOURCE_IN_TEXT = re.compile(
    r"projects/[A-Za-z0-9][A-Za-z0-9._:-]{0,127}/locations/"
    r"[a-z0-9][a-z0-9-]{0,62}/(?:"
    rf"conversationProfiles/{_PROFILE_RESOURCE_ID}|"
    r"(?:conversations|participants|messages|answerRecords|apps|tools)/"
    r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,500})"
)

_VALID_EXECUTION_STATES = frozenset(
    {
        "EXECUTION_STATE_UNSPECIFIED",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "PAUSED",
        "MANUALLY_EXITED",
    }
)
_STEP_PROGRESS_TO_STATE: dict[str, StepState] = {
    "NOT_STARTED": "NOT_STARTED",
    "PENDING": "NOT_STARTED",
    "ACTIVE": "ACTIVE",
    "IN_PROGRESS": "ACTIVE",
    "DONE": "DONE",
    "COMPLETE": "DONE",
    "COMPLETED": "DONE",
    "FAILED": "FAILED",
    "SKIPPED": "SKIPPED",
}
_VALID_STEP_TYPES = frozenset(
    {
        "SYSTEM_ACTION",
        "INFORMATION_COLLECTION",
        "MANUAL_ACTION",
        "INFORMATIONAL_MESSAGE",
        "END_WORKFLOW",
        "STEP_TYPE_UNSPECIFIED",
    }
)


def _mapping(value: object) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def _sequence(value: object) -> Sequence[object]:
    return value if isinstance(value, list) else ()


def _text(value: object, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _PROVIDER_RESOURCE_IN_TEXT.sub("[provider resource]", value.strip())
    return normalized[:maximum] if normalized else None


def normalize_workflow_state(raw_wf: Mapping[str, Any]) -> WorkflowStatePayload | None:
    """Normalize a raw provider workflowState mapping into a bounded WorkflowStatePayload."""
    details = _mapping(raw_wf.get("workflowDetails") or raw_wf.get("workflow_details"))
    if details is None:
        return None
    raw_id = details.get("workflow")
    if not isinstance(raw_id, str) or not raw_id.strip():
        return None
    workflow_id = raw_id.strip().rsplit("/", 1)[-1][:128]
    if not workflow_id:
        return None
    display_name = (
        _text(
            details.get("displayName")
            or details.get("display_name")
            or details.get("workflowTitle")
            or details.get("workflow_title")
            or workflow_id,
            500,
        )
        or workflow_id
    )
    raw_state = raw_wf.get("state")
    execution_state = (
        raw_state
        if isinstance(raw_state, str) and raw_state in _VALID_EXECUTION_STATES
        else "EXECUTION_STATE_UNSPECIFIED"
    )
    raw_exec_id = raw_wf.get("executionId") or raw_wf.get("execution_id")
    run_id = (
        f"{workflow_id}:{raw_exec_id}"[:300]
        if isinstance(raw_exec_id, (str, int))
        and not isinstance(raw_exec_id, bool)
        and str(raw_exec_id)
        else None
    )

    collected_by_step: dict[str, dict[str, str]] = {}
    raw_step_vars = _sequence(raw_wf.get("stepVariables") or raw_wf.get("step_variables"))
    for entry in raw_step_vars[:100]:
        entry_map = _mapping(entry)
        if entry_map is None:
            continue
        sid = _text(entry_map.get("stepId") or entry_map.get("step_id"), 128)
        if not sid:
            continue
        step_dict = collected_by_step.setdefault(sid, {})
        for var_entry in _sequence(entry_map.get("variables"))[:50]:
            var_map = _mapping(var_entry)
            if var_map is None:
                continue
            var_schema = _mapping(var_map.get("variable"))
            vname = _text(var_schema.get("name") if var_schema else None, 80)
            if not vname:
                continue
            val = var_map.get("value")
            if isinstance(val, bool):
                vtext = "true" if val else "false"
            elif isinstance(val, (int, float)):
                vtext = str(val)
            elif isinstance(val, str):
                vtext = val[:200]
            else:
                continue
            step_dict[vname] = vtext

    steps: list[WorkflowStepPayload] = []
    active_step_id: str | None = None
    raw_steps = _sequence(raw_wf.get("steps") or details.get("steps"))
    for step_entry in raw_steps[:100]:
        step_map = _mapping(step_entry)
        if step_map is None:
            continue
        step_details = _mapping(step_map.get("details")) or step_map
        raw_sid = (
            step_details.get("id")
            or step_map.get("stepId")
            or step_map.get("step_id")
            or step_map.get("name")
        )
        step_id = _text(raw_sid, 128)
        if not step_id:
            continue
        step_title = (
            _text(
                step_details.get("title")
                or step_map.get("displayName")
                or step_map.get("display_name")
                or step_id,
                500,
            )
            or step_id
        )
        raw_s_act = step_map.get("suggestedAction")
        if isinstance(raw_s_act, Mapping):
            raw_s_act = raw_s_act.get("guideline")
        subtitle = _text(
            step_details.get("subtitle")
            or step_details.get("description")
            or step_map.get("instruction")
            or raw_s_act,
            4_000,
        )
        s_state = (
            step_map.get("state")
            or step_map.get("stepProgressState")
            or step_map.get("step_progress_state")
        )
        step_state: StepState = (
            _STEP_PROGRESS_TO_STATE.get(s_state.upper(), "NOT_STARTED")
            if isinstance(s_state, str)
            else "NOT_STARTED"
        )
        if step_state == "ACTIVE" and active_step_id is None:
            active_step_id = step_id
        outcome = _text(step_map.get("outcome"), 4_000)

        raw_step_type = (
            step_map.get("stepType")
            or step_map.get("step_type")
            or step_details.get("stepType")
            or step_details.get("step_type")
        )
        inferred_step_type: WorkflowStepType = "STEP_TYPE_UNSPECIFIED"
        if isinstance(raw_step_type, str) and raw_step_type.upper() in _VALID_STEP_TYPES:
            inferred_step_type = cast(WorkflowStepType, raw_step_type.upper())

        msg_cfg = _mapping(
            step_map.get("messageSuggestionConfig")
            or step_map.get("message_suggestion_config")
            or step_details.get("messageSuggestionConfig")
            or step_details.get("message_suggestion_config")
        )

        required_vars: list[str] = []
        for act in _sequence(step_map.get("actions"))[:20]:
            act_map = _mapping(act)
            inner_act = _mapping(act_map.get("action")) if act_map else None
            human_act = (
                _mapping(inner_act.get("humanAgentAction") or inner_act.get("human_agent_action"))
                if inner_act
                else None
            )
            if msg_cfg is None and human_act is not None:
                msg_cfg = _mapping(
                    human_act.get("messageSuggestionConfig")
                    or human_act.get("message_suggestion_config")
                )
            info_coll = (
                _mapping(
                    human_act.get("informationCollectionAction")
                    or human_act.get("information_collection_action")
                )
                if human_act
                else None
            )
            if info_coll:
                if inferred_step_type == "STEP_TYPE_UNSPECIFIED":
                    inferred_step_type = "INFORMATION_COLLECTION"
                if msg_cfg is None:
                    msg_cfg = _mapping(
                        info_coll.get("messageSuggestionConfig")
                        or info_coll.get("message_suggestion_config")
                    )
                for req_var in _sequence(info_coll.get("variables"))[:50]:
                    req_map = _mapping(req_var)
                    rname = _text(req_map.get("name") if req_map else None, 80)
                    if rname and rname not in required_vars:
                        required_vars.append(rname)
            elif inferred_step_type == "STEP_TYPE_UNSPECIFIED" and inner_act is not None:
                if inner_act.get("systemAction") or inner_act.get("system_action"):
                    inferred_step_type = "SYSTEM_ACTION"
                elif inner_act.get("endWorkflowAction") or inner_act.get("end_workflow_action"):
                    inferred_step_type = "END_WORKFLOW"
                elif human_act is not None:
                    if human_act.get("manualAction") or human_act.get("manual_action"):
                        inferred_step_type = "MANUAL_ACTION"
                    elif (
                        human_act.get("informationalMessageAction")
                        or human_act.get("informational_message_action")
                    ):
                        inferred_step_type = "INFORMATIONAL_MESSAGE"

        verbatim = (
            bool(msg_cfg.get("verbatim"))
            if msg_cfg is not None and "verbatim" in msg_cfg
            else bool(step_map.get("verbatim") or step_details.get("verbatim"))
        )
        raw_reply: object = None
        if msg_cfg is not None:
            raw_reply = (
                msg_cfg.get("suggestedMessage")
                or msg_cfg.get("suggested_message")
                or msg_cfg.get("suggestedReply")
                or msg_cfg.get("suggested_reply")
                or msg_cfg.get("text")
            )
        if raw_reply is None:
            raw_reply = (
                step_map.get("suggestedReply")
                or step_map.get("suggested_reply")
                or step_details.get("suggestedReply")
                or step_details.get("suggested_reply")
            )
            if isinstance(raw_reply, Mapping):
                raw_reply = raw_reply.get("text") or raw_reply.get("suggestedMessage")
        suggested_reply = _text(raw_reply, 4_000)
        tool_execution_id = _text(
            step_map.get("toolExecutionId")
            or step_map.get("tool_execution_id")
            or step_details.get("toolExecutionId")
            or step_details.get("tool_execution_id"),
            128,
        )

        steps.append(
            WorkflowStepPayload(
                step_id=step_id,
                step_title=step_title,
                description=subtitle,
                state=step_state,
                step_type=inferred_step_type,
                suggested_reply=suggested_reply,
                verbatim=verbatim,
                tool_execution_id=tool_execution_id,
                outcome=outcome,
                required_variables=required_vars,
                collected_variables=collected_by_step.get(step_id, {}),
            )
        )

    if not steps:
        return None
    if active_step_id is None:
        active_step_id = steps[-1].step_id if execution_state == "COMPLETED" else steps[0].step_id

    return WorkflowStatePayload(
        workflow_id=workflow_id,
        workflow_display_name=display_name,
        execution_state=cast(Any, execution_state),
        active_step_id=active_step_id,
        run_id=run_id,
        steps=steps,
    )
