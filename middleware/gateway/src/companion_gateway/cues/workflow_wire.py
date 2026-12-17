"""Cue-side workflow, coaching, and UIM wire adapters for ``companion_gateway.cues``.

Bridges the shared ``companion_replay.uim_runtime`` protobuf wire builders and
interactive workflow reducer to ``companion_gateway`` SSE event models.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from typing import Any, Literal, cast

from companion_replay.uim_runtime.workflow_state import (
    WorkflowTransitionError,
    incoming_workflow,
    merge_persisted_workflow,
    reduce_replay_workflow_action,
    requested_workflow,
    same_workflow,
)
from companion_replay.uim_runtime.workflow_wire import (
    active_workflow_text,
    authored_workflow_step_text,
    beat_guidance_payload,
    beat_has_push,
    build_wire_tool_calls,
    build_wire_workflow_state,
    compile_replay_beats,
    effective_cue_replies,
    extract_beat_coaching,
    local_tool_confirmation_reply,
    wire_workflow_resource,
    workflow_guidance,
)

from companion_gateway.events.models import (
    StepState,
    WorkflowStatePayload,
    WorkflowStepPayload,
    WorkflowStepType,
)

_VALID_STEP_TYPES: frozenset[str] = frozenset(
    {
        "SYSTEM_ACTION",
        "INFORMATION_COLLECTION",
        "MANUAL_ACTION",
        "INFORMATIONAL_MESSAGE",
        "END_WORKFLOW",
        "STEP_TYPE_UNSPECIFIED",
    }
)

_VALID_STEP_STATES: dict[str, StepState] = {
    "NOT_STARTED": "NOT_STARTED",
    "PENDING": "NOT_STARTED",
    "ACTIVE": "ACTIVE",
    "IN_PROGRESS": "ACTIVE",
    "RUNNING": "ACTIVE",
    "DONE": "DONE",
    "COMPLETE": "DONE",
    "COMPLETED": "DONE",
    "SKIPPED": "SKIPPED",
    "FAILED": "FAILED",
}

_VALID_EXEC_STATES: dict[
    str,
    Literal[
        "EXECUTION_STATE_UNSPECIFIED",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "PAUSED",
        "MANUALLY_EXITED",
    ],
] = {
    "RUNNING": "RUNNING",
    "IN_PROGRESS": "RUNNING",
    "COMPLETED": "COMPLETED",
    "COMPLETE": "COMPLETED",
    "DONE": "COMPLETED",
    "FAILED": "FAILED",
    "PAUSED": "PAUSED",
    "MANUALLY_EXITED": "MANUALLY_EXITED",
    "EXECUTION_STATE_UNSPECIFIED": "EXECUTION_STATE_UNSPECIFIED",
}


def normalize_cue_item(raw: Mapping[str, Any], index: int = 0) -> dict[str, Any]:
    """Normalize flat or Studio-authored cue payloads without dropping tool calls or coaching."""
    cue_id = str(raw.get("cue_id") or raw.get("id") or f"cue_{index + 1}").strip()
    label = str(raw.get("label") or raw.get("title") or cue_id).strip()
    speaker = str(raw.get("speaker") or "caller").strip().lower()
    raw_any_of = raw.get("any_of") or raw.get("keywords") or []
    any_of = [
        str(p).strip()
        for p in (
            raw_any_of
            if isinstance(raw_any_of, Sequence) and not isinstance(raw_any_of, (str, bytes))
            else []
        )
        if str(p).strip()
    ]
    word = str(raw.get("word") or "").strip()
    if word and word not in any_of:
        any_of.insert(0, word)

    coaching_val = (
        copy.deepcopy(dict(raw["agent_coaching"]))
        if isinstance(raw.get("agent_coaching"), Mapping)
        else (
            copy.deepcopy(dict(raw["coach_tip"]))
            if isinstance(raw.get("coach_tip"), Mapping)
            else str(raw.get("agent_coaching") or raw.get("coach_tip") or "").strip()
        )
    )

    out: dict[str, Any] = {
        "cue_id": cue_id,
        "label": label,
        "speaker": speaker if speaker in {"caller", "agent", "reactive", "any"} else "any",
        "any_of": any_of,
        "fire_once": bool(raw.get("fire_once", True)),
        "after_rule_id": str(raw.get("after_rule_id") or "").strip() or None,
        "utterance": str(raw.get("utterance") or raw.get("prompt") or "").strip(),
        "agent_coaching": coaching_val,
        "smart_replies": effective_cue_replies(raw),
        "kb_title": str(raw.get("kb_title") or raw.get("knowledge_title") or "").strip(),
        "kb_snippet": str(raw.get("kb_snippet") or "").strip(),
        "kb_url": str(raw.get("kb_url") or "").strip(),
    }
    if isinstance(raw.get("workflow_state"), Mapping):
        out["workflow_state"] = copy.deepcopy(dict(raw["workflow_state"]))
    elif isinstance(raw.get("workflowState"), Mapping):
        out["workflow_state"] = copy.deepcopy(dict(raw["workflowState"]))
    raw_sw = raw.get("suggested_workflows") or raw.get("suggestedWorkflows")
    if isinstance(raw_sw, Sequence) and not isinstance(raw_sw, (str, bytes)) and raw_sw:
        out["suggested_workflows"] = [
            copy.deepcopy(dict(sw)) for sw in raw_sw if isinstance(sw, Mapping)
        ]
    if isinstance(raw.get("tool_call"), Mapping):
        out["tool_call"] = copy.deepcopy(dict(raw["tool_call"]))
    raw_tcs = raw.get("tool_calls")
    if isinstance(raw_tcs, Sequence) and not isinstance(raw_tcs, (str, bytes)) and raw_tcs:
        out["tool_calls"] = [copy.deepcopy(dict(tc)) for tc in raw_tcs if isinstance(tc, Mapping)]
    return out


def _extract_wire_step_fields(step: Mapping[str, Any]) -> tuple[str | None, str | None, bool, list[str]]:
    description: str | None = None
    suggested_reply: str | None = None
    verbatim = False
    req_vars: list[str] = []

    details = step.get("details")
    if isinstance(details, Mapping) and details.get("subtitle"):
        description = str(details["subtitle"])

    for entry in step.get("actions") or []:
        if not isinstance(entry, Mapping):
            continue
        action = entry.get("action")
        if not isinstance(action, Mapping):
            continue
        sys_act = action.get("systemAction")
        hum_act = action.get("humanAgentAction")
        body: Mapping[str, Any] = {}
        if isinstance(sys_act, Mapping):
            body = sys_act
        elif isinstance(hum_act, Mapping):
            for key in (
                "informationCollectionAction",
                "manualExternalSystemAction",
                "informationalResponseAction",
            ):
                candidate = hum_act.get(key)
                if isinstance(candidate, Mapping):
                    body = candidate
                    break
        disp = body.get("displayDetails")
        if description is None and isinstance(disp, Mapping) and disp.get("content"):
            description = str(disp["content"])
        msg_cfg = body.get("messageSuggestionConfig")
        if isinstance(msg_cfg, Mapping) and msg_cfg.get("content"):
            suggested_reply = str(msg_cfg["content"])
            verbatim = bool(msg_cfg.get("verbatim"))
        for var_decl in body.get("variables") or []:
            if isinstance(var_decl, Mapping) and var_decl.get("name"):
                req_vars.append(str(var_decl["name"]))
    return description, suggested_reply, verbatim, req_vars


def wire_workflow_to_event_payload(
    wire_wf: Mapping[str, Any],
    *,
    raw_wf: Mapping[str, Any] | None = None,
    run_id: str | None = None,
) -> WorkflowStatePayload:
    """Project a UIM wire ``workflowState`` into the React Cockpit ``WorkflowStatePayload``."""
    details = wire_wf.get("workflowDetails")
    details_map: Mapping[str, Any] = details if isinstance(details, Mapping) else {}
    wf_resource = str(details_map.get("workflow") or "sop-workflow")
    wf_slug = wf_resource.rsplit("/", 1)[-1] or "sop-workflow"
    display_name = str(details_map.get("displayName") or wf_slug)

    collected_by_step: dict[str, dict[str, str]] = {}
    for var_entry in wire_wf.get("stepVariables") or []:
        if not isinstance(var_entry, Mapping) or not isinstance(var_entry.get("stepId"), str):
            continue
        sid = var_entry["stepId"]
        collected_by_step[sid] = {
            str((v.get("variable") or {}).get("name")): str(v.get("value", ""))
            for v in (var_entry.get("variables") or [])
            if isinstance(v, Mapping)
            and isinstance(v.get("variable"), Mapping)
            and (v.get("variable") or {}).get("name")
        }

    raw_step_by_id: dict[str, Mapping[str, Any]] = {}
    if isinstance(raw_wf, Mapping):
        for s in raw_wf.get("steps") or []:
            if isinstance(s, Mapping):
                sid = str(s.get("step_id") or s.get("id") or s.get("stepId") or "")
                if sid:
                    raw_step_by_id[sid] = s

    steps_out: list[WorkflowStepPayload] = []
    for idx, step in enumerate(wire_wf.get("steps") or []):
        if not isinstance(step, Mapping):
            continue
        s_details = step.get("details")
        sd_map: Mapping[str, Any] = s_details if isinstance(s_details, Mapping) else {}
        sid = str(sd_map.get("id") or f"step_{idx + 1}")
        title = str(sd_map.get("title") or f"Step {idx + 1}")
        raw_type = str(sd_map.get("type") or "STEP_TYPE_UNSPECIFIED").upper()
        step_type = cast(
            WorkflowStepType,
            raw_type if raw_type in _VALID_STEP_TYPES else "STEP_TYPE_UNSPECIFIED",
        )
        raw_state = str(step.get("state") or "NOT_STARTED").upper()
        state = _VALID_STEP_STATES.get(raw_state, "NOT_STARTED")
        desc, reply, verbatim, req_vars = _extract_wire_step_fields(step)
        authored = raw_step_by_id.get(sid, {})
        if desc is None and authored.get("description"):
            desc = str(authored["description"])
        if reply is None and isinstance(authored.get("suggested_reply"), str):
            reply = authored["suggested_reply"]
        if not verbatim and authored.get("verbatim"):
            verbatim = bool(authored["verbatim"])
        tool_exec_id = (
            str(authored["tool_execution_id"])
            if authored.get("tool_execution_id")
            else None
        )
        outcome_val = str(step["outcome"]) if step.get("outcome") else None
        steps_out.append(
            WorkflowStepPayload(
                step_id=sid,
                step_title=title,
                description=desc,
                state=state,
                step_type=step_type,
                suggested_reply=reply,
                verbatim=verbatim,
                tool_execution_id=tool_exec_id,
                outcome=outcome_val,
                required_variables=req_vars,
                collected_variables=collected_by_step.get(sid, {}),
            )
        )

    exec_raw = str(wire_wf.get("state") or "RUNNING").upper()
    exec_state = _VALID_EXEC_STATES.get(exec_raw, "RUNNING")
    active_step_id = next(
        (s.step_id for s in steps_out if s.state == "ACTIVE"),
        (
            str(raw_wf.get("active_step_id"))
            if isinstance(raw_wf, Mapping) and raw_wf.get("active_step_id")
            else (steps_out[-1].step_id if steps_out and exec_state == "COMPLETED" else (steps_out[0].step_id if steps_out else "step_1"))
        ),
    )
    resolved_run = run_id or str(wire_wf.get("executionId") or "1")
    return WorkflowStatePayload(
        workflow_id=wf_slug,
        workflow_display_name=display_name,
        execution_state=exec_state,
        active_step_id=active_step_id,
        run_id=resolved_run,
        steps=steps_out,
    )


__all__ = [
    "WorkflowTransitionError",
    "active_workflow_text",
    "authored_workflow_step_text",
    "beat_guidance_payload",
    "beat_has_push",
    "build_wire_tool_calls",
    "build_wire_workflow_state",
    "compile_replay_beats",
    "effective_cue_replies",
    "extract_beat_coaching",
    "incoming_workflow",
    "local_tool_confirmation_reply",
    "merge_persisted_workflow",
    "normalize_cue_item",
    "reduce_replay_workflow_action",
    "requested_workflow",
    "same_workflow",
    "wire_workflow_resource",
    "wire_workflow_to_event_payload",
    "workflow_guidance",
]
