#!/usr/bin/env python3
"""AA-scoped validator and linter for Companion workflows, cue bundles, and replay packs.

Enforces error codes ``LINT-E003, E004, E005, E008`` and warning codes
``LINT-W003..W007, W009..W016`` across Private GA / graph workflows, YAML Cue
Bundles, Studio cue arrays, and replay ``frames.json`` / ``beats[]``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

VALID_STEP_TYPES = frozenset(
    {"SYSTEM_ACTION", "INFORMATION_COLLECTION", "MANUAL_ACTION", "INFORMATIONAL_MESSAGE", "END_WORKFLOW", "STEP_TYPE_UNSPECIFIED"}
)
VALID_WORKFLOW_STATES = frozenset(
    {"RUNNING", "IN_PROGRESS", "COMPLETED", "COMPLETE", "DONE", "FAILED", "PAUSED", "MANUALLY_EXITED", "EXECUTION_STATE_UNSPECIFIED"}
)
VALID_STEP_STATES = frozenset(
    {"NOT_STARTED", "PENDING", "ACTIVE", "IN_PROGRESS", "RUNNING", "DONE", "COMPLETE", "COMPLETED", "SKIPPED", "FAILED"}
)
GENERIC_CUE_WORDS = frozenset({"the", "and", "yes", "no", "ok", "hi", "hey", "hello", "help", "please", "thanks"})
SNAKE_TOOL_RE = re.compile(r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b")


@dataclass(frozen=True)
class LintIssue:
    code: str
    severity: str  # "error" | "warning"
    path: str
    message: str
    suggestion: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def _err(code: str, path: str, message: str, suggestion: str = "") -> LintIssue:
    return LintIssue(code=code, severity="error", path=path, message=message, suggestion=suggestion)


def _warn(code: str, path: str, message: str, suggestion: str = "") -> LintIssue:
    return LintIssue(code=code, severity="warning", path=path, message=message, suggestion=suggestion)


def _wf_slug(value: str) -> str:
    cleaned = value.strip()
    return cleaned.rsplit("/", 1)[-1] if "/" in cleaned else cleaned


def _first_str(obj: Mapping[str, Any], *keys: str) -> str:
    for key in keys:
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def _seq_maps(val: Any) -> list[Mapping[str, Any]]:
    if isinstance(val, Sequence) and not isinstance(val, (str, bytes)):
        return [item for item in val if isinstance(item, Mapping)]
    return []


def _step_id(step: Mapping[str, Any], fallback_idx: int) -> str:
    details = step.get("details")
    if isinstance(details, Mapping) and details.get("id"):
        return str(details["id"]).strip()
    return _first_str(step, "id", "step_id", "stepId", "name") or f"step_{fallback_idx}"


def validate_companion_workflow_spec(
    wf: Mapping[str, Any], *, path_prefix: str = "companionWorkflow"
) -> list[LintIssue]:
    """Validate a CompanionAgentWorkflow spec (graph-branched, sequential Private GA, or checklist)."""
    issues: list[LintIssue] = []
    wf_name = _first_str(wf, "workflow_id", "workflowId", "id", "name")
    if not wf_name:
        issues.append(_err("LINT-E008", path_prefix, "Workflow specification is missing name/workflowId."))
    if not _first_str(wf, "displayName", "display_name"):
        issues.append(_err("LINT-E008", f"{path_prefix}.displayName", "Workflow specification is missing displayName."))

    steps = _seq_maps(wf.get("steps"))
    if not steps:
        issues.append(_err("LINT-E008", f"{path_prefix}.steps", "Workflow specification must define at least one step."))
        return issues

    step_ids: list[str] = []
    seen_ids: set[str] = set()
    step_types: dict[str, str] = {}
    branches_by_id: dict[str, list[str]] = {}
    has_graph = bool(_first_str(wf, "startStepId", "start_step_id"))

    for idx, step in enumerate(steps):
        sid = _step_id(step, idx + 1)
        spath = f"{path_prefix}.steps[{idx}]"
        if sid in seen_ids:
            issues.append(_err("LINT-E008", spath, f"Duplicate workflow step id {sid!r}."))
        seen_ids.add(sid)
        step_ids.append(sid)

        stype = _first_str(step, "stepType", "step_type", "type").upper()
        if stype and stype not in VALID_STEP_TYPES:
            issues.append(_err("LINT-E008", f"{spath}.stepType", f"Unsupported workflow stepType {stype!r} on step {sid!r}."))
        step_types[sid] = stype

        if stype == "SYSTEM_ACTION":
            sys_cfg = step.get("systemActionConfig") or step.get("system_action_config")
            ces_tool = _first_str(sys_cfg, "cesTool", "ces_tool") if isinstance(sys_cfg, Mapping) else _first_str(step, "tool_name", "toolName")
            if not ces_tool:
                issues.append(_err("LINT-E008", f"{spath}.systemActionConfig", f"SYSTEM_ACTION step {sid!r} is missing systemActionConfig.cesTool."))
            if step.get("messageSuggestionConfig") or step.get("message_suggestion_config"):
                issues.append(_err("LINT-E008", f"{spath}.messageSuggestionConfig", f"SYSTEM_ACTION step {sid!r} must not carry messageSuggestionConfig."))

        if stype == "END_WORKFLOW" and (step.get("systemActionConfig") or step.get("messageSuggestionConfig") or step.get("actions")):
            issues.append(_err("LINT-E008", spath, f"END_WORKFLOW step {sid!r} must not declare actions or message/tool configs."))

        raw_branches = step.get("branches") or step.get("nextSteps") or step.get("next_steps")
        if isinstance(raw_branches, Sequence) and not isinstance(raw_branches, (str, bytes)):
            has_graph = True
            targets = [
                br.strip()
                if isinstance(br, str)
                else _first_str(br, "targetStepId", "target_step_id", "nextStepId", "stepId")
                for br in raw_branches
                if isinstance(br, (str, Mapping))
            ]
            branches_by_id[sid] = [t for t in targets if t]

    trig = wf.get("workflowTriggerConfig") or wf.get("workflow_trigger_config")
    if (
        ("workflowTriggerConfig" in wf or any(step_types.values()))
        and "/companionAgentWorkflows/" in _first_str(wf, "name")
        and (not isinstance(trig, Mapping) or not _first_str(trig, "triggerInstruction"))
    ):
        issues.append(_warn("LINT-W010", f"{path_prefix}.workflowTriggerConfig", f"Workflow {wf_name!r} has no triggerInstruction."))

    if has_graph:
        start_id = _first_str(wf, "startStepId", "start_step_id") or step_ids[0]
        if start_id not in seen_ids:
            issues.append(_err("LINT-E008", f"{path_prefix}.startStepId", f"startStepId {start_id!r} does not exist in steps."))
            return issues
        end_ids = {sid for sid, st in step_types.items() if st == "END_WORKFLOW"}
        if not end_ids:
            issues.append(_err("LINT-E008", f"{path_prefix}.steps", f"Graph workflow {wf_name!r} has no END_WORKFLOW terminal step."))
        for sid in step_ids:
            targets = branches_by_id.get(sid, [])
            if sid in end_ids and targets:
                issues.append(_err("LINT-E008", f"{path_prefix}.steps[{sid}].branches", f"END_WORKFLOW step {sid!r} cannot have outgoing branches."))
            elif sid not in end_ids and not targets:
                issues.append(_err("LINT-E008", f"{path_prefix}.steps[{sid}].branches", f"Non-terminal step {sid!r} has no outgoing branches."))
            for tgt in targets:
                if tgt not in seen_ids:
                    issues.append(_err("LINT-E008", f"{path_prefix}.steps[{sid}].branches", f"Step {sid!r} branches to unknown target step {tgt!r}."))
        reachable: set[str] = set()
        queue: deque[str] = deque([start_id])
        while queue:
            cur = queue.popleft()
            if cur not in reachable:
                reachable.add(cur)
                queue.extend(nxt for nxt in branches_by_id.get(cur, []) if nxt in seen_ids and nxt not in reachable)
        unreachable = [sid for sid in step_ids if sid not in reachable]
        if unreachable:
            issues.append(_err("LINT-E008", f"{path_prefix}.steps", f"Unreachable workflow steps from {start_id!r}: {unreachable}."))
    else:
        for idx, sid in enumerate(step_ids[:-1]):
            if step_types.get(sid) == "END_WORKFLOW":
                issues.append(_err("LINT-E008", f"{path_prefix}.steps[{idx}]", f"END_WORKFLOW step {sid!r} appears before the end of sequential steps."))
    return issues


def validate_companion_agent_workflow_attachment(
    companion_agent: Mapping[str, Any],
    companion_workflows: Sequence[Mapping[str, Any]],
    *,
    path_prefix: str = "companionAgent",
) -> list[LintIssue]:
    """Verify every workflow attached to a Companion agent exists in companion_workflows."""
    known = {_wf_slug(_first_str(w, "workflow_id", "workflowId", "id", "name")) for w in companion_workflows if isinstance(w, Mapping)} - {""}
    raw_refs = companion_agent.get("workflowIds") or companion_agent.get("workflow_ids") or companion_agent.get("workflows") or []
    if not isinstance(raw_refs, Sequence) or isinstance(raw_refs, (str, bytes)):
        return []
    issues: list[LintIssue] = []
    for idx, ref in enumerate(raw_refs):
        ref_str = ref if isinstance(ref, str) else (_first_str(ref, "workflow", "id") if isinstance(ref, Mapping) else "")
        slug = _wf_slug(ref_str)
        if slug and slug not in known:
            issues.append(_err("LINT-E008", f"{path_prefix}.workflows[{idx}]", f"Companion agent references unknown workflow {ref_str!r}."))
    return issues


def _known_workflow_step_map(companion_workflows: Sequence[Mapping[str, Any]] | None) -> dict[str, set[str]] | None:
    if companion_workflows is None:
        return None
    out: dict[str, set[str]] = {}
    for wf in companion_workflows:
        if isinstance(wf, Mapping):
            slug = _wf_slug(_first_str(wf, "workflow_id", "workflowId", "id", "name"))
            if slug:
                out[slug] = {_step_id(s, idx + 1) for idx, s in enumerate(_seq_maps(wf.get("steps")))}
    return out


def validate_replay_workflow_cues(
    items: Sequence[Mapping[str, Any]],
    companion_workflows: Sequence[Mapping[str, Any]] | None = None,
    *,
    path_prefix: str = "items",
) -> list[LintIssue]:
    """Validate workflow_state and suggested_workflows payloads on cues or replay beats."""
    issues: list[LintIssue] = []
    wf_map = _known_workflow_step_map(companion_workflows)
    for idx, item in enumerate(items):
        if not isinstance(item, Mapping):
            continue
        ipath = f"{path_prefix}[{idx}]"
        wf_state = item.get("workflow_state") or item.get("workflowState")
        if isinstance(wf_state, Mapping) and wf_state:
            details = wf_state.get("workflowDetails")
            raw_id = _first_str(wf_state, "workflow_id", "workflowId") or (_first_str(details, "workflow") if isinstance(details, Mapping) else "")
            slug = _wf_slug(raw_id)
            if not slug:
                issues.append(_err("LINT-E008", f"{ipath}.workflow_state", "workflow_state is missing workflow_id."))
            elif wf_map is not None and slug not in wf_map:
                issues.append(_err("LINT-E008", f"{ipath}.workflow_state.workflow_id", f"workflow_state references unknown workflow {raw_id!r}."))
            exec_state = (_first_str(wf_state, "execution_state", "executionState", "state") or "RUNNING").upper()
            if exec_state not in VALID_WORKFLOW_STATES:
                issues.append(_err("LINT-E008", f"{ipath}.workflow_state.execution_state", f"Invalid workflow execution state {exec_state!r}."))
            steps = _seq_maps(wf_state.get("steps"))
            if not steps:
                issues.append(_err("LINT-E008", f"{ipath}.workflow_state.steps", "workflow_state must include at least one step."))
            else:
                known_steps = wf_map.get(slug) if (wf_map is not None and slug in wf_map) else None
                for s_idx, step in enumerate(steps):
                    sid = _step_id(step, s_idx + 1)
                    st = (_first_str(step, "state") or "NOT_STARTED").upper()
                    if st not in VALID_STEP_STATES:
                        issues.append(_err("LINT-E008", f"{ipath}.workflow_state.steps[{s_idx}].state", f"Invalid workflow step state {st!r} on step {sid!r}."))
                    if known_steps is not None and sid not in known_steps:
                        issues.append(_err("LINT-E008", f"{ipath}.workflow_state.steps[{s_idx}].step_id", f"Step {sid!r} is not declared on workflow {slug!r}."))
        for sw_idx, sw in enumerate(_seq_maps(item.get("suggested_workflows") or item.get("suggestedWorkflows"))):
            wid = _wf_slug(_first_str(sw, "workflow", "workflow_id", "workflowId"))
            if wf_map is not None and wid and wid not in wf_map:
                issues.append(_err("LINT-E008", f"{ipath}.suggested_workflows[{sw_idx}]", f"suggested_workflows references unknown workflow {wid!r}."))
    return issues


def _extract_workflow_from_cue_entry(entry: Mapping[str, Any]) -> tuple[str, str] | None:
    wf_state = entry.get("workflow_state") or entry.get("workflowState")
    if isinstance(wf_state, Mapping) and wf_state:
        details = wf_state.get("workflowDetails")
        wid = _wf_slug(_first_str(wf_state, "workflow_id", "workflowId") or (_first_str(details, "workflow") if isinstance(details, Mapping) else ""))
        state = (_first_str(wf_state, "execution_state", "executionState", "state") or "RUNNING").upper()
        if wid:
            return wid, state
    for emit_item in _seq_maps(entry.get("emit")):
        if emit_item.get("kind") == "workflow.update" and isinstance(emit_item.get("payload"), Mapping):
            payload = emit_item["payload"]
            wid = _wf_slug(_first_str(payload, "workflow_id"))
            if wid:
                return wid, (_first_str(payload, "execution_state") or "RUNNING").upper()
    return None


def cue_workflow_interruptions(cues: Sequence[Mapping[str, Any]]) -> list[tuple[int, str, str]]:
    """Return ``(index, cue_id, workflow_id)`` for non-reactive cues interrupting a RUNNING workflow."""
    wf_positions: dict[str, list[tuple[int, str]]] = {}
    for idx, cue in enumerate(cues):
        if isinstance(cue, Mapping):
            found = _extract_workflow_from_cue_entry(cue)
            if found is not None:
                wf_positions.setdefault(found[0], []).append((idx, found[1]))

    interruptions: list[tuple[int, str, str]] = []
    for wf_id, positions in wf_positions.items():
        if len(positions) < 2:
            continue
        for idx in range(positions[0][0] + 1, positions[-1][0]):
            cue = cues[idx]
            if not isinstance(cue, Mapping):
                continue
            match = cue.get("match")
            speaker = (_first_str(match, "speaker") if isinstance(match, Mapping) else _first_str(cue, "speaker")).lower()
            if speaker == "reactive" or _extract_workflow_from_cue_entry(cue) is not None:
                continue
            prev_states = [st for pos, st in positions if pos < idx]
            if prev_states and prev_states[-1] in {"RUNNING", "IN_PROGRESS"}:
                interruptions.append((idx, _first_str(cue, "id", "cue_id") or f"cue_{idx + 1}", wf_id))
    return interruptions


def _check_coaching_and_replies(item: Mapping[str, Any], *, path: str) -> list[LintIssue]:
    issues: list[LintIssue] = []
    coaching = item.get("agent_coaching") or item.get("coach_tip") or item.get("suggested_action")
    coaching_text = _first_str(coaching, "suggested_action", "instruction", "guidance") if isinstance(coaching, Mapping) else (coaching if isinstance(coaching, str) else "")
    coaching_reply = _first_str(coaching, "suggested_reply") if isinstance(coaching, Mapping) else ""
    if coaching_text and SNAKE_TOOL_RE.search(coaching_text):
        issues.append(_warn("LINT-W013", path, f"Operator coaching text leaks snake_case identifier(s): {SNAKE_TOOL_RE.findall(coaching_text)}."))

    wf_state = item.get("workflow_state") or item.get("workflowState")
    if not isinstance(wf_state, Mapping) or not wf_state:
        return issues
    exec_state = (_first_str(wf_state, "execution_state", "executionState", "state") or "RUNNING").upper()
    steps = _seq_maps(wf_state.get("steps"))
    raw_replies = item.get("smart_replies")
    has_top_reply = bool(
        coaching_reply
        or _first_str(item, "suggested_reply")
        or (isinstance(raw_replies, Sequence) and not isinstance(raw_replies, (str, bytes)) and any(str(r).strip() for r in raw_replies))
    )
    if exec_state in {"RUNNING", "IN_PROGRESS"}:
        for s in steps:
            if (_first_str(s, "state").upper() in {"ACTIVE", "IN_PROGRESS", "RUNNING"}) and (
                _first_str(s, "step_type", "stepType").upper() not in {"SYSTEM_ACTION", "MANUAL_ACTION", "END_WORKFLOW"}
                and not _first_str(s, "suggested_reply", "suggestedReply")
                and not has_top_reply
                and "utterance" in item
            ):
                issues.append(_warn("LINT-W014", f"{path}.workflow_state", "RUNNING workflow step has no suggested_reply or smart_replies."))
    elif exec_state in {"COMPLETED", "COMPLETE", "DONE"}:
        has_end = any(_first_str(s, "step_type", "stepType").upper() == "END_WORKFLOW" for s in steps)
        done_reply = any(bool(_first_str(s, "suggested_reply", "suggestedReply")) for s in steps)
        if has_end and not (coaching_text.strip() or has_top_reply or done_reply):
            issues.append(_warn("LINT-W015", f"{path}.workflow_state", "COMPLETED workflow with END_WORKFLOW step has no closing coaching or reply."))
    return issues


def validate_cues(
    cues_or_bundle: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    companion_workflows: Sequence[Mapping[str, Any]] | None = None,
    *,
    path_prefix: str = "cues",
) -> list[LintIssue]:
    """Validate either a YAML ``CueBundle`` dict (``rules[]``) or a flat Studio ``cues[]`` list."""
    is_bundle = isinstance(cues_or_bundle, Mapping)
    items = _seq_maps(cues_or_bundle.get("rules")) if isinstance(cues_or_bundle, Mapping) else _seq_maps(cues_or_bundle)
    if not items:
        return [_warn("LINT-W003", path_prefix, "Cue collection defines zero rules.")]

    issues: list[LintIssue] = []
    seen_ids: set[str] = set()
    declared_ids = {_first_str(r, "id", "cue_id") for r in items} - {""}
    prev_title = ""

    for idx, rule in enumerate(items):
        rpath = f"{path_prefix}.rules[{idx}]" if is_bundle else f"{path_prefix}[{idx}]"
        rid = _first_str(rule, "id", "cue_id")
        if not rid:
            issues.append(_err("LINT-E003", rpath, "Cue rule is missing id/cue_id."))
        elif rid in seen_ids:
            issues.append(_err("LINT-E003", rpath, f"Duplicate cue rule id {rid!r}."))
        seen_ids.add(rid)

        match = rule.get("match") if isinstance(rule.get("match"), Mapping) else rule
        match_map = match if isinstance(match, Mapping) else {}
        word = _first_str(match_map, "word")
        raw_any = match_map.get("any_of")
        any_of = [str(p).strip() for p in raw_any if str(p).strip()] if isinstance(raw_any, Sequence) and not isinstance(raw_any, (str, bytes)) else []
        after_id = _first_str(match_map, "after_rule_id")

        if after_id and (after_id == rid or after_id not in declared_ids):
            issues.append(_err("LINT-E003", f"{rpath}.after_rule_id", f"Cue {rid!r} references invalid after_rule_id {after_id!r}."))
        if not word and not any_of:
            issues.append(_err("LINT-E004", f"{rpath}.match", f"Cue {rid or idx!r} has no trigger word or any_of pattern."))
        if word:
            if " " in word:
                issues.append(_err("LINT-E004", f"{rpath}.match.word", f"Cue {rid!r} word {word!r} contains whitespace."))
            elif len(word) <= 2 or word.lower() in GENERIC_CUE_WORDS:
                issues.append(_warn("LINT-W009", f"{rpath}.match.word", f"Cue {rid!r} uses overly generic trigger word {word!r}."))
        for pat_idx, pat in enumerate(any_of):
            try:
                re.compile(pat, re.IGNORECASE)
            except re.error as exc:
                issues.append(_err("LINT-E004", f"{rpath}.match.any_of[{pat_idx}]", f"Invalid regex {pat!r} on cue {rid!r}: {exc}."))

        if "emit" in rule:
            emits = _seq_maps(rule.get("emit"))
            if not emits:
                issues.append(_warn("LINT-W004", f"{rpath}.emit", f"Cue {rid!r} emits no events."))
            for e_idx, emit_item in enumerate(emits):
                kind = _first_str(emit_item, "kind")
                payload = emit_item.get("payload")
                if not isinstance(payload, Mapping) or not payload:
                    issues.append(_warn("LINT-W004", f"{rpath}.emit[{e_idx}]", f"Cue {rid!r} emit[{e_idx}] ({kind}) has an empty payload."))
                    continue
                if kind == "workflow.update":
                    issues.extend(validate_replay_workflow_cues([{"workflow_state": payload}], companion_workflows, path_prefix=f"{rpath}.emit[{e_idx}]"))
                if kind == "guidance.upsert":
                    title = _first_str(payload, "title")
                    if title and title == prev_title:
                        issues.append(_warn("LINT-W007", f"{rpath}.emit[{e_idx}].title", f"Consecutive cues emit duplicate guidance title {title!r}."))
                    if title:
                        prev_title = title
                    issues.extend(_check_coaching_and_replies(payload, path=f"{rpath}.emit[{e_idx}]"))
        else:
            if not any(bool(rule.get(k)) for k in ("agent_coaching", "coach_tip", "smart_replies", "kb_title", "knowledge_title", "workflow_state", "suggested_workflows", "tool_call", "tool_calls")):
                issues.append(_warn("LINT-W004", rpath, f"Cue {rid!r} carries no Companion guidance, workflow, knowledge, or tool surface."))
            issues.extend(validate_replay_workflow_cues([rule], companion_workflows, path_prefix=rpath))
            issues.extend(_check_coaching_and_replies(rule, path=rpath))

    for int_idx, cid, wf_id in cue_workflow_interruptions(items):
        issues.append(_warn("LINT-W011", f"{path_prefix}[{int_idx}]", f"Non-workflow cue {cid!r} fires while workflow {wf_id!r} is RUNNING."))
    return issues


def validate_replay_beats(
    frames_or_beats: Mapping[str, Any] | Sequence[Mapping[str, Any]],
    companion_workflows: Sequence[Mapping[str, Any]] | None = None,
    *,
    checklist: Mapping[str, Any] | None = None,
    path_prefix: str = "replay",
) -> list[LintIssue]:
    """Validate an authored ``frames.json`` (``ClickThru`` v2) or Studio ``beats[]`` sequence."""
    beats = _seq_maps(frames_or_beats.get("beats")) if isinstance(frames_or_beats, Mapping) else _seq_maps(frames_or_beats)
    if not beats:
        return [_err("LINT-E005", f"{path_prefix}.beats", "Replay defines zero beats.")]

    issues: list[LintIssue] = []
    checklist_steps: set[str] | None = None
    if isinstance(checklist, Mapping):
        issues.extend(validate_companion_workflow_spec(checklist, path_prefix=f"{path_prefix}.checklist"))
        checklist_steps = {_step_id(s, idx + 1) for idx, s in enumerate(_seq_maps(checklist.get("steps")))}

    caller_turns = agent_turns = surface_count = 0
    prev_title = ""
    pending_confirm_refs: dict[str, int] = {}

    for idx, beat in enumerate(beats):
        bpath = f"{path_prefix}.beats[{idx}]"
        speaker = (_first_str(beat, "speaker") or "caller").lower()
        utterance = _first_str(beat, "utterance")
        has_caller = bool(_first_str(beat, "caller") or (utterance and speaker in {"caller", "customer", "end_user"}))
        has_agent = bool(_first_str(beat, "agent", "agent_reply") or (utterance and speaker in {"agent", "human_agent"}))
        if has_caller and not has_agent and "utterance" in beat:
            wf_s = beat.get("workflow_state") or beat.get("workflowState")
            if beat.get("smart_replies") or beat.get("suggested_reply") or (
                isinstance(wf_s, Mapping) and any(bool(_first_str(s, "suggested_reply", "suggestedReply")) for s in _seq_maps(wf_s.get("steps")))
            ):
                has_agent = True
        caller_turns += int(has_caller)
        agent_turns += int(has_agent)

        if any(
            beat.get(k) is not None
            for k in ("guidance", "checklist", "tool", "summary", "smartReplies", "smart_replies", "ask", "agent_coaching", "coach_tip", "workflow_state", "workflowState", "tool_call", "tool_calls", "kb_title", "knowledge_title")
        ):
            surface_count += 1

        cl_move = beat.get("checklist")
        if isinstance(cl_move, Mapping):
            step_ref = _first_str(cl_move, "step")
            if checklist_steps is not None and step_ref and step_ref not in checklist_steps:
                issues.append(_err("LINT-E008", f"{bpath}.checklist.step", f"Checklist move references unknown step {step_ref!r}."))

        g_obj = beat.get("guidance") or beat.get("agent_coaching")
        g_title = _first_str(g_obj, "title") if isinstance(g_obj, Mapping) else ""
        if g_title and g_title == prev_title:
            issues.append(_warn("LINT-W007", f"{bpath}.guidance.title", f"Consecutive replay beats repeat guidance title {g_title!r}."))
        if g_title:
            prev_title = g_title

        tool_obj = beat.get("tool")
        if isinstance(tool_obj, Mapping):
            ref = _first_str(tool_obj, "ref", "name") or f"tool_{idx}"
            tstate = _first_str(tool_obj, "state").lower()
            if tstate == "needs-confirmation":
                pending_confirm_refs[ref] = idx
            elif tstate in {"completed", "failed"}:
                pending_confirm_refs.pop(ref, None)

        studio_tcs = ([beat["tool_call"]] if isinstance(beat.get("tool_call"), Mapping) else []) + _seq_maps(beat.get("tool_calls"))
        for tc in studio_tcs:
            ref = _first_str(tc, "answer_record", "answerRecord", "action", "tool_name") or f"tool_{idx}"
            tstate = (_first_str(tc, "state") or "NEEDS_CONFIRMATION").upper()
            has_res = any(k in tc for k in ("result", "tool_call_result", "toolCallResult"))
            if tstate == "NEEDS_CONFIRMATION" and not has_res:
                pending_confirm_refs[ref] = idx
            elif tstate in {"COMPLETED", "COMPLETE", "FAILED", "LOADED"} or has_res:
                pending_confirm_refs.pop(ref, None)

        issues.extend(validate_replay_workflow_cues([beat], companion_workflows, path_prefix=bpath))
        issues.extend(_check_coaching_and_replies(beat, path=bpath))

    if caller_turns == 0 and agent_turns == 0 and surface_count == 0:
        issues.append(_err("LINT-E005", f"{path_prefix}.beats", "Replay contains neither spoken turns nor Companion surface deliveries."))
    elif caller_turns >= 2 and agent_turns == 0:
        issues.append(_warn("LINT-W005", f"{path_prefix}.beats", "Replay has multiple caller turns but zero agent responses."))
    if surface_count == 0:
        issues.append(_warn("LINT-W006", f"{path_prefix}.beats", "Replay exercises zero Companion surfaces."))
    for ref, open_idx in pending_confirm_refs.items():
        issues.append(_warn("LINT-W016", f"{path_prefix}.beats[{open_idx}].tool", f"Tool confirmation gate {ref!r} has no resolved outcome beat."))
    return issues


def lint_aa_config(config: Mapping[str, Any]) -> list[LintIssue]:
    """Run all AA-scoped validators and lint checks against an in-memory build config dict."""
    issues: list[LintIssue] = []
    workflows = _seq_maps(config.get("companionWorkflows") or config.get("companion_workflows"))
    for idx, wf in enumerate(workflows):
        issues.extend(validate_companion_workflow_spec(wf, path_prefix=f"companionWorkflows[{idx}]"))

    comp_agent = config.get("companionAgent") or config.get("companion_agent")
    if isinstance(comp_agent, Mapping):
        issues.extend(validate_companion_agent_workflow_attachment(comp_agent, workflows))

    wf_filter = workflows if workflows else None
    cues = config.get("cues") or config.get("cueBundle") or config.get("cue_bundle")
    cues_list: list[Mapping[str, Any]] = []
    if isinstance(cues, Mapping):
        issues.extend(validate_cues(cues, wf_filter, path_prefix="cueBundle"))
        cues_list = _seq_maps(cues.get("rules"))
    elif isinstance(cues, Sequence) and not isinstance(cues, (str, bytes)):
        cues_list = _seq_maps(cues)
        issues.extend(validate_cues(cues_list, wf_filter, path_prefix="cues"))

    beats = config.get("beats") or config.get("replay")
    beats_list: list[Mapping[str, Any]] = []
    if isinstance(beats, Mapping):
        issues.extend(validate_replay_beats(beats, wf_filter, path_prefix="replay"))
        beats_list = _seq_maps(beats.get("beats"))
    elif isinstance(beats, Sequence) and not isinstance(beats, (str, bytes)):
        beats_list = _seq_maps(beats)
        issues.extend(validate_replay_beats(beats_list, wf_filter, path_prefix="beats"))

    if workflows and (cues_list or beats_list):
        has_confirm = any(
            isinstance(it.get("tool_call"), Mapping)
            or bool(it.get("tool_calls"))
            or bool(it.get("tool"))
            or any(ei.get("kind") == "tool.execution" for ei in _seq_maps(it.get("emit")))
            for it in (*cues_list, *beats_list)
        )
        for idx, wf in enumerate(workflows):
            if any(
                isinstance((s.get("systemActionConfig") or s.get("system_action_config")), Mapping)
                and _first_str((s.get("systemActionConfig") or s.get("system_action_config")), "confirmationRequirement").upper() == "REQUIRED"  # type: ignore[arg-type]
                and not has_confirm
                for s in _seq_maps(wf.get("steps"))
            ):
                issues.append(_warn("LINT-W012", f"companionWorkflows[{idx}]", "Workflow requires tool confirmation (REQUIRED) but no tool confirmation cue/beat is authored."))
    return issues


def lint_demo_build_tree(repo_root: Path) -> list[LintIssue]:
    """Scan ``demo-build/`` and builtin cue bundles under ``repo_root``."""
    issues: list[LintIssue] = []
    demo_root = repo_root / "demo-build"
    if demo_root.is_dir():
        for wf_path in sorted(demo_root.glob("brands/*/workflows/*.json")):
            data = json.loads(wf_path.read_text(encoding="utf-8"))
            if isinstance(data, Mapping):
                issues.extend(validate_companion_workflow_spec(data, path_prefix=str(wf_path.relative_to(repo_root))))
        for cue_path in sorted(demo_root.rglob("cue-bundles/*.yaml")):
            if not cue_path.name.startswith("_"):
                loaded = yaml.safe_load(cue_path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    issues.extend(validate_cues(loaded, path_prefix=str(cue_path.relative_to(repo_root))))
        for frames_path in sorted(demo_root.rglob("companion-replay/*/frames.json")):
            frames_data = json.loads(frames_path.read_text(encoding="utf-8"))
            checklist_path = frames_path.parent / "checklist.json"
            checklist_data = json.loads(checklist_path.read_text(encoding="utf-8")) if checklist_path.is_file() else None
            if isinstance(frames_data, Mapping):
                issues.extend(
                    validate_replay_beats(
                        frames_data,
                        checklist=checklist_data if isinstance(checklist_data, Mapping) else None,
                        path_prefix=str(frames_path.relative_to(repo_root)),
                    )
                )

    builtin_dir = repo_root / "middleware/gateway/src/companion_gateway/cues/bundles"
    if builtin_dir.is_dir():
        for cue_path in sorted(builtin_dir.glob("*.yaml")):
            if not cue_path.name.startswith("_"):
                loaded = yaml.safe_load(cue_path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    issues.extend(validate_cues(loaded, path_prefix=str(cue_path.relative_to(repo_root))))
    return issues


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--strict-warnings", action="store_true")
    args = parser.parse_args(list(argv) if argv is not None else None)

    issues = lint_demo_build_tree(args.root.resolve())
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    for issue in issues:
        print(f"[{'ERROR' if issue.severity == 'error' else 'WARN'}] {issue.code} {issue.path}: {issue.message}")
    print(f"lint_demo_build: checked {args.root.name} — {len(errors)} error(s), {len(warnings)} warning(s).")
    return 1 if errors or (args.strict_warnings and warnings) else 0


if __name__ == "__main__":
    sys.exit(main())
