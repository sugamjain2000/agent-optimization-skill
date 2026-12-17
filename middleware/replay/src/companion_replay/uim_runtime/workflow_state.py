"""Pure interactive workflow step reducer shared by Replay and Live Cues.

Handles both explicit operator/React controls (``start_workflow``, ``complete_step``,
``skip_step``, ``revert_step``, ``edit_variables``, ``exit_workflow``) and Google UI
Modules ``companionSuggestionInput.workflowState`` step/variable overrides, plus
cross-cue ``stepVariables`` persistence when later cues advance the same workflow.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any


class WorkflowTransitionError(ValueError):
    """Raised when an interactive workflow action violates step ordering or ownership."""


def incoming_workflow(action_input: Mapping[str, Any]) -> dict[str, Any] | None:
    """Extract a UIM ``workflowState`` override from an ``:analyzeContent`` request."""
    companion = action_input.get("companionSuggestionInput") or action_input.get(
        "companion_suggestion_input"
    )
    container: Mapping[str, Any] = companion if isinstance(companion, Mapping) else action_input
    value = container.get("workflowState") or container.get("workflow_state")
    return copy.deepcopy(dict(value)) if isinstance(value, Mapping) else None


def requested_workflow(action_input: Mapping[str, Any]) -> str:
    """Return the target workflow identifier named by ``action_input``, if any."""
    incoming = incoming_workflow(action_input) or {}
    details = incoming.get("workflowDetails") or incoming.get("workflow_details")
    if details is not None and not isinstance(details, Mapping):
        raise WorkflowTransitionError("Workflow details must be an object")
    details_map: Mapping[str, Any] = details if isinstance(details, Mapping) else {}
    return str(
        action_input.get("workflow_id")
        or action_input.get("workflowId")
        or details_map.get("workflow")
        or ""
    ).strip()


def same_workflow(requested: str, current: str) -> bool:
    """Match either full resource paths or short workflow slugs."""
    if not requested or not current:
        return True
    if requested == current:
        return True
    return requested.rsplit("/", 1)[-1] == current.rsplit("/", 1)[-1]


def _next_execution_id(current: Any) -> int | str:
    if isinstance(current, int):
        return current + 1
    text = str(current or "").strip()
    if text.isdigit():
        return int(text) + 1
    if ":" in text and text.rsplit(":", 1)[-1].isdigit():
        prefix, tail = text.rsplit(":", 1)
        return f"{prefix}:{int(tail) + 1}"
    return f"{text or 'exec'}:2"


def _merge_variables(wf: dict[str, Any], step_id: str, variables: Mapping[str, Any]) -> None:
    entries = wf.setdefault("stepVariables", [])
    if not isinstance(entries, list):
        entries = []
        wf["stepVariables"] = entries
    entry = next(
        (item for item in entries if isinstance(item, dict) and item.get("stepId") == step_id),
        None,
    )
    if entry is None:
        entry = {"stepId": step_id, "variables": []}
        entries.append(entry)
    existing_vars = entry.get("variables")
    var_list = existing_vars if isinstance(existing_vars, list) else []
    values: dict[str, dict[str, Any]] = {
        str((item.get("variable") or {}).get("name")): item
        for item in var_list
        if isinstance(item, dict)
        and isinstance(item.get("variable"), Mapping)
        and (item.get("variable") or {}).get("name")
    }
    for key, val in variables.items():
        name = str(key)
        values[name] = {"variable": {"name": name}, "value": str(val)}
    entry["variables"] = list(values.values())


def _set_step_state(step: dict[str, Any], state: str) -> None:
    step["state"] = state
    step.pop("outcome", None)
    step.pop("error", None)
    for entry in step.get("actions") or []:
        if isinstance(entry, dict):
            entry["state"] = state
            entry.pop("outcome", None)
            entry.pop("error", None)
            if state == "DONE":
                entry["outcome"] = "SUCCESS"
    if state == "DONE":
        step["outcome"] = "SUCCESS"
    else:
        step["outcome"] = "OUTCOME_UNSPECIFIED"


def _activate(wf: dict[str, Any], index: int) -> None:
    step = wf["steps"][index]
    ending = str((step.get("details") or {}).get("type") or "").upper() == "END_WORKFLOW"
    _set_step_state(step, "DONE" if ending else "ACTIVE")
    wf["state"] = "COMPLETED" if ending else "RUNNING"


def _apply_override(wf: dict[str, Any], incoming: Mapping[str, Any]) -> dict[str, Any]:
    """Translate UIM ``workflowState`` step/variable overrides into validated transitions."""
    candidate: dict[str, Any] = {"workflow_state": wf}
    current: dict[str, dict[str, Any]] = {
        str(step["details"]["id"]): step
        for step in wf.get("steps", [])
        if isinstance(step, dict) and isinstance(step.get("details"), Mapping)
    }

    def apply(
        act: str,
        step_id: str = "",
        variables: Mapping[str, Any] | None = None,
    ) -> None:
        reduce_replay_workflow_action(
            candidate,
            {"action": act, "step_id": step_id, "variables": dict(variables or {})},
        )

    if str(incoming.get("state") or "").upper() == "MANUALLY_EXITED":
        apply("exit_workflow")
        return dict(candidate["workflow_state"])

    overrides = incoming.get("steps")
    if overrides is not None and not isinstance(overrides, list):
        raise WorkflowTransitionError("Workflow step overrides must be a list")
    override_list = overrides if isinstance(overrides, list) else []

    states: dict[str, str] = {}
    for step in override_list:
        details = step.get("details") if isinstance(step, Mapping) else None
        step_id = details.get("id") if isinstance(details, Mapping) else None
        raw_state = step.get("state") if isinstance(step, Mapping) else None
        if not isinstance(step_id, str) or step_id not in current or not isinstance(raw_state, str):
            raise WorkflowTransitionError("The workflow step override is no longer available")
        norm_state = raw_state.strip().upper()
        if norm_state not in {"DONE", "ACTIVE", "NOT_STARTED", "SKIPPED"} and (
            norm_state != current[step_id]["state"]
        ):
            raise WorkflowTransitionError("This workflow step change is unsupported")
        if step_id in states:
            raise WorkflowTransitionError("Each workflow step accepts one override")
        states[step_id] = norm_state

    done = [sid for sid, st in states.items() if st == "DONE" and current[sid]["state"] != "DONE"]
    skipped = [
        sid for sid, st in states.items() if st == "SKIPPED" and current[sid]["state"] != "SKIPPED"
    ]
    reverted = [
        sid
        for sid, st in states.items()
        if st == "ACTIVE" and current[sid]["state"] in {"DONE", "SKIPPED"}
    ]
    if len(done) + len(skipped) + len(reverted) > 1:
        raise WorkflowTransitionError("Apply one workflow step transition at a time")

    if reverted:
        apply("revert_step", reverted[0])

    raw_var_entries = incoming.get("stepVariables") or incoming.get("step_variables")
    if raw_var_entries is not None and not isinstance(raw_var_entries, list):
        raise WorkflowTransitionError("Workflow variable overrides must be a list")
    for entry in raw_var_entries or []:
        sid = (entry.get("stepId") or entry.get("step_id")) if isinstance(entry, Mapping) else None
        raw_vars = entry.get("variables") if isinstance(entry, Mapping) else None
        if not isinstance(sid, str) or sid not in current or not isinstance(raw_vars, list):
            raise WorkflowTransitionError("The workflow variable override is no longer available")
        if current[sid]["state"] in {"DONE", "SKIPPED"} and not reverted:
            continue
        variables: dict[str, Any] = {}
        for item in raw_vars:
            schema = item.get("variable") if isinstance(item, Mapping) else None
            name = schema.get("name") if isinstance(schema, Mapping) else None
            if not isinstance(name, str) or not name:
                raise WorkflowTransitionError("Workflow variables need a name")
            variables[name] = item.get("value", "") if isinstance(item, Mapping) else ""
        if variables:
            apply("edit_variables", sid, variables)

    if done:
        apply("complete_step", done[0])
    elif skipped:
        apply("skip_step", skipped[0])
    elif (
        not override_list
        and not raw_var_entries
        and str(incoming.get("state") or "").upper() == "RUNNING"
    ):
        apply("start_workflow")
    elif any(st == "ACTIVE" and current[sid]["state"] == "NOT_STARTED" for sid, st in states.items()):
        raise WorkflowTransitionError("A future workflow step cannot be activated")

    return dict(candidate["workflow_state"])


def reduce_replay_workflow_action(
    session: dict[str, Any],
    action_input: Mapping[str, Any],
) -> dict[str, Any]:
    """Deterministically advance, skip, revert, edit variables, start, or exit a workflow."""
    raw_wf = session.get("workflow_state")
    wf: dict[str, Any] = copy.deepcopy(dict(raw_wf)) if isinstance(raw_wf, Mapping) else {}
    details = wf.setdefault("workflowDetails", {})
    steps = wf.setdefault("steps", [])
    step_vars = wf.setdefault("stepVariables", [])
    if (
        not isinstance(details, dict)
        or not isinstance(steps, list)
        or not isinstance(step_vars, list)
        or any(
            not isinstance(step, dict)
            or not isinstance(step.get("details"), Mapping)
            or not isinstance(step["details"].get("id"), str)
            for step in steps
        )
    ):
        raise WorkflowTransitionError("The workflow needs an updated step definition")

    incoming_wf = incoming_workflow(action_input)
    action = str(action_input.get("action") or "").strip().lower()
    target_step_id = str(action_input.get("step_id") or action_input.get("stepId") or "").strip()
    wf_id = requested_workflow(action_input)
    current_id = str(details.get("workflow") or "")
    if wf_id and current_id and not same_workflow(wf_id, current_id):
        raise WorkflowTransitionError("This action belongs to a different workflow")
    if wf_id and not details.get("workflow"):
        details["workflow"] = wf_id
        details.setdefault("displayName", wf_id.rsplit("/", 1)[-1])

    if incoming_wf is not None:
        execution_id = incoming_wf.get("executionId", incoming_wf.get("execution_id"))
        current_exec = wf.get("executionId") or 1
        if execution_id is not None and str(execution_id) != str(current_exec):
            raise WorkflowTransitionError("This action belongs to an earlier workflow execution")
        wf = _apply_override(wf, incoming_wf)
        session["workflow_state"] = wf
        return wf

    if action == "start_workflow":
        if wf.get("state") == "RUNNING":
            return wf
        if wf.get("state") in {"COMPLETED", "MANUALLY_EXITED", "FAILED"}:
            wf["executionId"] = _next_execution_id(wf.get("executionId"))
            step_vars.clear()
        wf["state"] = "RUNNING"
        for step in steps:
            _set_step_state(step, "NOT_STARTED")
        if steps:
            _activate(wf, 0)
    elif action == "exit_workflow":
        wf["state"] = "MANUALLY_EXITED"
    elif action == "edit_variables" and target_step_id:
        if wf.get("state") != "RUNNING" or not any(
            s.get("state") == "ACTIVE" and (s.get("details") or {}).get("id") == target_step_id
            for s in steps
        ):
            raise WorkflowTransitionError("Only the active workflow step accepts variable edits")
        variables = action_input.get("variables")
        if isinstance(variables, Mapping) and variables:
            _merge_variables(wf, target_step_id, variables)
    elif action in {"complete_step", "skip_step"}:
        active_idx = next(
            (
                idx
                for idx, s in enumerate(steps)
                if (target_step_id and (s.get("details") or {}).get("id") == target_step_id)
                or (not target_step_id and s.get("state") == "ACTIVE")
            ),
            None,
        )
        if active_idx is None:
            raise WorkflowTransitionError("The workflow step is no longer available")
        terminal_state = "DONE" if action == "complete_step" else "SKIPPED"
        if steps[active_idx].get("state") == terminal_state:
            return wf
        if wf.get("state") != "RUNNING" or steps[active_idx].get("state") != "ACTIVE":
            raise WorkflowTransitionError("Only the active workflow step can be advanced")
        variables = action_input.get("variables")
        if isinstance(variables, Mapping) and variables:
            _merge_variables(wf, str(steps[active_idx]["details"]["id"]), variables)
        _set_step_state(steps[active_idx], terminal_state)
        if active_idx + 1 < len(steps):
            _activate(wf, active_idx + 1)
        else:
            wf["state"] = "COMPLETED"
    elif action == "revert_step":
        if wf.get("state") not in {"RUNNING", "COMPLETED"}:
            raise WorkflowTransitionError("This workflow no longer accepts step changes")
        if target_step_id:
            revert_idx = next(
                (
                    idx
                    for idx, s in enumerate(steps)
                    if (s.get("details") or {}).get("id") == target_step_id
                ),
                None,
            )
        else:
            done_indices = [
                idx for idx, s in enumerate(steps) if s.get("state") in {"DONE", "SKIPPED"}
            ]
            revert_idx = done_indices[-1] if done_indices else None
        if revert_idx is None or steps[revert_idx].get("state") not in {
            "DONE",
            "SKIPPED",
            "ACTIVE",
        }:
            raise WorkflowTransitionError("Only a completed step can be revisited")
        for idx, step in enumerate(steps):
            if idx < revert_idx:
                if step.get("state") not in {"DONE", "SKIPPED"}:
                    _set_step_state(step, "DONE")
            elif idx == revert_idx:
                _set_step_state(step, "ACTIVE")
            else:
                _set_step_state(step, "NOT_STARTED")
        wf["state"] = "RUNNING"
    else:
        raise WorkflowTransitionError(f"Unsupported workflow action: {action or '<empty>'}")

    session["workflow_state"] = wf
    return wf


def merge_persisted_workflow(
    previous_wf: Mapping[str, Any] | None,
    next_wf: Mapping[str, Any],
) -> dict[str, Any]:
    """Carry forward collected ``stepVariables`` across cues for the same workflow run."""
    merged = copy.deepcopy(dict(next_wf))
    if not isinstance(previous_wf, Mapping) or not previous_wf:
        return merged
    prev_details = previous_wf.get("workflowDetails")
    next_details = merged.get("workflowDetails")
    if not isinstance(prev_details, Mapping) or not isinstance(next_details, Mapping):
        return merged
    if not same_workflow(
        str(prev_details.get("workflow") or ""),
        str(next_details.get("workflow") or ""),
    ):
        return merged
    prev_exec = previous_wf.get("executionId")
    next_exec = merged.get("executionId")
    if prev_exec is not None and next_exec is not None and str(prev_exec) != str(next_exec):
        return merged

    prev_vars = previous_wf.get("stepVariables")
    if not isinstance(prev_vars, list) or not prev_vars:
        return merged

    # Preserve earlier interactive variable edits unless overwritten by the incoming cue.
    explicit_next: dict[str, dict[str, Any]] = {}
    for entry in merged.get("stepVariables") or []:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("stepId"), str):
            continue
        sid = entry["stepId"]
        explicit_next[sid] = {
            str((v.get("variable") or {}).get("name")): v.get("value", "")
            for v in (entry.get("variables") or [])
            if isinstance(v, Mapping)
            and isinstance(v.get("variable"), Mapping)
            and (v.get("variable") or {}).get("name")
        }

    for prev_entry in prev_vars:
        if not isinstance(prev_entry, Mapping) or not isinstance(prev_entry.get("stepId"), str):
            continue
        sid = prev_entry["stepId"]
        prev_map = {
            str((v.get("variable") or {}).get("name")): v.get("value", "")
            for v in (prev_entry.get("variables") or [])
            if isinstance(v, Mapping)
            and isinstance(v.get("variable"), Mapping)
            and (v.get("variable") or {}).get("name")
        }
        if prev_map:
            _merge_variables(merged, sid, prev_map)
        if sid in explicit_next and explicit_next[sid]:
            _merge_variables(merged, sid, explicit_next[sid])
    return merged


__all__ = [
    "WorkflowTransitionError",
    "incoming_workflow",
    "merge_persisted_workflow",
    "reduce_replay_workflow_action",
    "requested_workflow",
    "same_workflow",
]
