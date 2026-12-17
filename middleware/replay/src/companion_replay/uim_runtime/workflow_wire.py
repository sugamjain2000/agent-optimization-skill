"""Google UI Modules v1.0 workflow, coaching, and local tool wire builders.

Shared pure-stdlib wire helpers used by ``companion_replay`` and ``companion_gateway.cues``
so both Replay and Live Cue surfaces emit identical protobuf-clean payloads:

1. ``SYSTEM_ACTION`` steps carry only ``cesToolSpec``, ``displayDetails``, and optional
   ``result`` (never ``messageSuggestionConfig``).
2. ``END_WORKFLOW`` terminal steps omit ``actions``.
3. ``COMPLETED`` workflows with closing coaching or replies split into two guidance
   entries ``[wf_guidance, closing_guidance]`` so UIM sanitizers never strip the
   closing guidance card when ``workflowState`` completes.
4. Tool-only completion beats emit ``guidances: []`` with top-level ``toolCalls``
   instead of fabricating blank ``"Coaching"`` guidance cards.
5. Boolean ``verbatim: true`` on workflow steps never synthesizes ``"True"`` as a
   spoken reply when ``suggested_reply`` is absent.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Mapping, Sequence
from typing import Any

_SPEAKERS: dict[str, str] = {
    "caller": "caller",
    "end_user": "caller",
    "customer": "caller",
    "agent": "agent",
    "human_agent": "agent",
    "any": "any",
    "reactive": "reactive",
}

_STEP_STATE_MAP: dict[str, str] = {
    "PENDING": "NOT_STARTED",
    "NOT_STARTED": "NOT_STARTED",
    "IN_PROGRESS": "ACTIVE",
    "RUNNING": "ACTIVE",
    "ACTIVE": "ACTIVE",
    "COMPLETED": "DONE",
    "COMPLETE": "DONE",
    "DONE": "DONE",
    "FAILED": "FAILED",
    "SKIPPED": "SKIPPED",
}

_WORKFLOW_EXEC_STATES: dict[str, str] = {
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


def wire_workflow_resource(wf_id: str, conversation: str) -> str:
    """Resolve a workflow ID to a provider-shaped ``companionAgentWorkflows`` resource."""
    cleaned = wf_id.strip()
    if cleaned.startswith(("projects/", "workflows/")):
        return cleaned
    parent = (
        conversation.rsplit("/conversations/", 1)[0]
        if "/conversations/" in conversation
        else "projects/cymbal-demo/locations/us"
    )
    return f"{parent}/companionAgentWorkflows/{cleaned}"


def active_workflow_text(state: Mapping[str, Any]) -> dict[str, str]:
    """Extract the active step's instruction and reply from a wire ``workflowState``."""
    if str(state.get("state") or "").upper() != "RUNNING":
        return {}
    raw_steps = state.get("steps")
    if not isinstance(raw_steps, Sequence) or isinstance(raw_steps, (str, bytes)):
        return {}
    for step in raw_steps:
        if not isinstance(step, Mapping) or step.get("state") != "ACTIVE":
            continue
        raw_actions = step.get("actions")
        if not isinstance(raw_actions, Sequence) or isinstance(raw_actions, (str, bytes)):
            continue
        for entry in raw_actions:
            if not isinstance(entry, Mapping) or entry.get("state", "ACTIVE") != "ACTIVE":
                continue
            action = entry.get("action")
            if not isinstance(action, Mapping):
                continue
            human = action.get("humanAgentAction")
            system = action.get("systemAction")
            human_map: Mapping[str, Any] = human if isinstance(human, Mapping) else {}
            system_map: Mapping[str, Any] = system if isinstance(system, Mapping) else {}
            body: Mapping[str, Any] = system_map
            for field in (
                "informationCollectionAction",
                "manualExternalSystemAction",
                "informationalResponseAction",
            ):
                candidate = human_map.get(field)
                if isinstance(candidate, Mapping):
                    body = candidate
                    break
            display = body.get("displayDetails")
            config = body.get("messageSuggestionConfig") or human_map.get("messageSuggestionConfig")
            instruction = display.get("content") if isinstance(display, Mapping) else None
            reply = config.get("content") if isinstance(config, Mapping) else None
            out: dict[str, str] = {}
            act_val = instruction if isinstance(instruction, str) else human_map.get("suggestedAction")
            if isinstance(act_val, str) and act_val.strip():
                out["suggestedAction"] = act_val.strip()
            rep_val = reply if isinstance(reply, str) else human_map.get("suggestedReply")
            if isinstance(rep_val, str) and rep_val.strip():
                out["suggestedReply"] = rep_val.strip()
            if out:
                return out
    return {}


def authored_workflow_step_text(raw_wf: Mapping[str, Any], *, closing: bool = False) -> dict[str, str]:
    """Extract authored step instruction/reply from raw ``workflow_state``."""
    raw_steps = raw_wf.get("steps")
    if not isinstance(raw_steps, Sequence) or isinstance(raw_steps, (str, bytes)):
        return {}
    steps = [s for s in raw_steps if isinstance(s, Mapping)]
    if not steps:
        return {}
    if closing:
        end_steps = [
            s
            for s in steps
            if str(s.get("step_type") or s.get("stepType") or "").strip().upper() == "END_WORKFLOW"
        ]
        done_steps = [
            s
            for s in reversed(steps)
            if _STEP_STATE_MAP.get(str(s.get("state") or "").strip().upper(), "") == "DONE"
        ]
        candidates: list[Mapping[str, Any]] = [*reversed(end_steps), *done_steps]
    else:
        candidates = [
            s
            for s in steps
            if _STEP_STATE_MAP.get(str(s.get("state") or "").strip().upper(), "") == "ACTIVE"
        ]

    action_text = ""
    reply_text = ""
    for step in candidates:
        if not action_text:
            raw_act = (
                step.get("instruction")
                or step.get("suggested_action")
                or step.get("suggestedAction")
                or (step.get("description") if not closing else "")
            )
            if isinstance(raw_act, str) and raw_act.strip():
                action_text = raw_act.strip()
        if not reply_text:
            raw_rep = step.get("suggested_reply") or step.get("suggestedReply")
            if not isinstance(raw_rep, str):
                msg_cfg = step.get("messageSuggestionConfig") or step.get("message_suggestion_config")
                if isinstance(msg_cfg, Mapping):
                    raw_rep = msg_cfg.get("suggestedMessage") or msg_cfg.get("content")
            if isinstance(raw_rep, str) and raw_rep.strip():
                reply_text = raw_rep.strip()
        if action_text and reply_text:
            break
    out: dict[str, str] = {}
    if action_text:
        out["suggestedAction"] = action_text
    if reply_text:
        out["suggestedReply"] = reply_text
    return out


def extract_beat_coaching(beat: Mapping[str, Any]) -> tuple[str, str, str]:
    """Extract ``(title, action_text, reply_text)`` from string or dict coaching fields."""
    raw_coaching = (
        beat.get("coach_tip")
        if beat.get("coach_tip") is not None
        else (
            beat.get("agent_coaching")
            if beat.get("agent_coaching") is not None
            else beat.get("guidance")
        )
    )
    if isinstance(raw_coaching, Mapping):
        title = str(raw_coaching.get("title") or "").strip()
        instr = raw_coaching.get("instructions")
        if isinstance(instr, Sequence) and not isinstance(instr, (str, bytes)):
            text = "\n".join(f"- {str(x).strip()}" for x in instr if str(x).strip())
        elif isinstance(instr, str) and instr.strip():
            text = instr.strip()
        else:
            text = str(
                raw_coaching.get("suggested_action")
                or raw_coaching.get("suggestedAction")
                or raw_coaching.get("instruction")
                or raw_coaching.get("guidance")
                or ""
            ).strip()
        raw_rep = raw_coaching.get("suggested_reply") or raw_coaching.get("suggestedReply")
        reply = raw_rep.strip() if isinstance(raw_rep, str) else ""
        return title, text, reply
    if isinstance(raw_coaching, str):
        top_rep = beat.get("suggested_reply") or beat.get("suggestedReply")
        reply_str = top_rep.strip() if isinstance(top_rep, str) else ""
        return "", raw_coaching.strip(), reply_str
    top_act = beat.get("suggested_action") or beat.get("suggestedAction")
    top_rep = beat.get("suggested_reply") or beat.get("suggestedReply")
    return (
        "",
        top_act.strip() if isinstance(top_act, str) else "",
        top_rep.strip() if isinstance(top_rep, str) else "",
    )


def effective_cue_replies(cue: Mapping[str, Any]) -> list[str]:
    """Resolve spoken human-agent replies with deterministic fallback.

    Order:
    1. Explicit ``smart_replies`` non-empty strings.
    2. Dict ``agent_coaching.suggested_reply`` or top-level ``suggested_reply``.
    3. Active workflow step ``suggested_reply`` when ``RUNNING``, or closing
       step ``suggested_reply`` when ``COMPLETED`` (never boolean ``verbatim``).
    """
    raw_replies = cue.get("smart_replies")
    if isinstance(raw_replies, Sequence) and not isinstance(raw_replies, (str, bytes)):
        top = [r.strip() for r in raw_replies if isinstance(r, str) and r.strip()]
        if top:
            return top
    _, _, coaching_reply = extract_beat_coaching(cue)
    if coaching_reply:
        return [coaching_reply]
    raw_wf = cue.get("workflow_state") or cue.get("workflowState")
    if isinstance(raw_wf, Mapping) and raw_wf:
        wf_state = _WORKFLOW_EXEC_STATES.get(
            str(
                raw_wf.get("state")
                or raw_wf.get("execution_state")
                or raw_wf.get("executionState")
                or "RUNNING"
            )
            .strip()
            .upper(),
            "RUNNING",
        )
        step_rep = authored_workflow_step_text(raw_wf, closing=(wf_state == "COMPLETED")).get(
            "suggestedReply", ""
        )
        if step_rep:
            return [step_rep]
    return []


def build_wire_workflow_state(raw_wf: Mapping[str, Any], conversation: str) -> dict[str, Any]:
    """Compile authored ``workflow_state`` into protobuf-clean Google UIM ``workflowState``."""
    if "workflowDetails" in raw_wf and isinstance(raw_wf.get("workflowDetails"), Mapping):
        return copy.deepcopy(dict(raw_wf))

    wf_id = str(
        raw_wf.get("workflow_id")
        or raw_wf.get("workflowId")
        or raw_wf.get("workflow")
        or "wf-1"
    ).strip()
    wf_res = wire_workflow_resource(wf_id, conversation)
    display_name = str(
        raw_wf.get("display_name")
        or raw_wf.get("workflow_display_name")
        or raw_wf.get("displayName")
        or raw_wf.get("workflowDisplayName")
        or raw_wf.get("workflowTitle")
        or raw_wf.get("workflow_title")
        or wf_id
    ).strip()

    steps_out: list[dict[str, Any]] = []
    step_vars_out: list[dict[str, Any]] = []
    raw_steps = raw_wf.get("steps")
    step_items = (
        raw_steps
        if isinstance(raw_steps, Sequence) and not isinstance(raw_steps, (str, bytes))
        else []
    )

    for step in step_items:
        if not isinstance(step, Mapping):
            continue
        if "details" in step and isinstance(step.get("details"), Mapping):
            steps_out.append(copy.deepcopy(dict(step)))
            continue
        sid = str(
            step.get("id")
            or step.get("step_id")
            or step.get("stepId")
            or f"step_{len(steps_out) + 1}"
        )
        details: dict[str, Any] = {
            "id": sid,
            "title": str(
                step.get("title") or step.get("step_title") or step.get("stepTitle") or sid
            ),
        }
        raw_step_type = step.get("step_type") or step.get("stepType")
        step_type = str(raw_step_type).strip().upper() if raw_step_type else ""
        if step_type and step_type != "STEP_TYPE_UNSPECIFIED":
            details["type"] = step_type
        if step.get("subtitle") or step.get("description"):
            details["subtitle"] = str(step.get("subtitle") or step.get("description") or "")

        raw_step_state = str(step.get("state") or "NOT_STARTED").strip().upper()
        norm_step_state = _STEP_STATE_MAP.get(raw_step_state, raw_step_state)
        step_entry: dict[str, Any] = {"details": details, "state": norm_step_state}
        if step.get("outcome"):
            step_entry["outcome"] = str(step["outcome"])

        instruction = str(
            step.get("instruction")
            or step.get("suggested_action")
            or step.get("suggestedAction")
            or (step.get("description") if norm_step_state == "ACTIVE" else "")
            or ""
        ).strip()
        raw_reply = step.get("suggested_reply") or step.get("suggestedReply")
        reply = raw_reply.strip() if isinstance(raw_reply, str) else ""
        raw_req_vars = step.get("required_variables") or step.get("requiredVariables") or []
        req_vars = [
            str(v).strip()
            for v in (
                raw_req_vars
                if isinstance(raw_req_vars, Sequence)
                and not isinstance(raw_req_vars, (str, bytes))
                else []
            )
            if str(v).strip()
        ]

        if step_type != "END_WORKFLOW":
            display_details: dict[str, Any] = {
                "content": instruction,
                "enableMarkdown": True,
            }
            if step_type == "SYSTEM_ACTION":
                sys_payload: dict[str, Any] = {
                    "cesToolSpec": {
                        "cesTool": str(step.get("tool_name") or step.get("toolName") or ""),
                        "confirmationRequirement": (
                            "REQUIRED"
                            if (
                                step.get("confirmation_required")
                                or step.get("confirmationRequired")
                            )
                            else "NOT_REQUIRED"
                        ),
                    },
                    "displayDetails": display_details,
                }
                if isinstance(step.get("result"), Mapping):
                    sys_payload["result"] = dict(step["result"])
                action_obj: dict[str, Any] = {"systemAction": sys_payload}
            else:
                body: dict[str, Any] = {"displayDetails": display_details}
                if req_vars:
                    body["variables"] = [{"name": name, "stringType": {}} for name in req_vars]
                field = (
                    "informationCollectionAction"
                    if req_vars or step_type == "INFORMATION_COLLECTION"
                    else (
                        "manualExternalSystemAction"
                        if step_type == "MANUAL_ACTION"
                        else "informationalResponseAction"
                    )
                )
                if reply and field != "manualExternalSystemAction":
                    body["messageSuggestionConfig"] = {
                        "content": reply,
                        "verbatim": bool(step.get("verbatim")),
                    }
                action_obj = {"humanAgentAction": {field: body}}

            if instruction or reply or req_vars or step_type == "SYSTEM_ACTION":
                step_entry["actions"] = [{"action": action_obj, "state": norm_step_state}]
            else:
                step_entry["actions"] = []

        if norm_step_state == "DONE":
            step_entry["outcome"] = str(step.get("outcome") or "SUCCESS")
            for act_entry in step_entry.get("actions", []):
                if isinstance(act_entry, dict):
                    act_entry["outcome"] = "SUCCESS"

        steps_out.append(step_entry)
        collected = (
            step.get("collected_variables")
            or step.get("collectedVariables")
            or step.get("stepVariables")
        )
        if isinstance(collected, Mapping) and collected:
            step_vars_out.append(
                {
                    "stepId": sid,
                    "variables": [
                        {"variable": {"name": str(k)}, "value": str(v)}
                        for k, v in collected.items()
                    ],
                }
            )

    raw_exec_state = str(
        raw_wf.get("state")
        or raw_wf.get("execution_state")
        or raw_wf.get("executionState")
        or "RUNNING"
    ).strip().upper()
    exec_state = _WORKFLOW_EXEC_STATES.get(raw_exec_state, "RUNNING")
    exec_id = (
        raw_wf.get("execution_id")
        or raw_wf.get("executionId")
        or raw_wf.get("run_id")
        or raw_wf.get("runId")
        or 1
    )

    wire: dict[str, Any] = {
        "workflowDetails": {
            "workflow": wf_res,
            "displayName": display_name,
            "description": str(raw_wf.get("description") or ""),
        },
        "executionId": exec_id,
        "state": exec_state,
        "steps": steps_out,
    }
    existing_vars = raw_wf.get("stepVariables")
    if step_vars_out:
        wire["stepVariables"] = step_vars_out
    elif isinstance(existing_vars, list) and existing_vars:
        wire["stepVariables"] = copy.deepcopy(existing_vars)
    return wire


def workflow_guidance(state: Mapping[str, Any]) -> dict[str, Any]:
    """Wrap a wire ``workflowState`` in a UIM guidance object with co-located ``suggestedWorkflows``."""
    state_dict = copy.deepcopy(dict(state))
    details = state_dict.get("workflowDetails")
    details_map: Mapping[str, Any] = details if isinstance(details, Mapping) else {}
    return {
        "workflowState": state_dict,
        "suggestedWorkflows": [
            {
                "workflow": str(details_map.get("workflow") or ""),
                "displayName": str(details_map.get("displayName") or ""),
                "description": str(details_map.get("description") or ""),
            }
        ],
        **active_workflow_text(state_dict),
    }


def build_wire_tool_calls(beat: Mapping[str, Any], conversation: str) -> list[dict[str, Any]]:
    """Build UIM ``toolCalls`` entries from ``tool_call`` or ``tool_calls`` on a beat/cue."""
    raw_tool_calls: list[Mapping[str, Any]] = []
    single = beat.get("tool_call")
    if isinstance(single, Mapping):
        raw_tool_calls.append(single)
    many = beat.get("tool_calls")
    if isinstance(many, Sequence) and not isinstance(many, (str, bytes)):
        raw_tool_calls.extend(tc for tc in many if isinstance(tc, Mapping))

    wire_tool_calls: list[dict[str, Any]] = []
    for tc in raw_tool_calls:
        if "toolCall" in tc or "toolCallResult" in tc or "toolCallInfo" in tc:
            wire_tool_calls.append(copy.deepcopy(dict(tc)))
            continue
        raw_action = str(tc.get("action") or tc.get("tool_name") or tc.get("toolName") or "").strip()
        action_slug = raw_action.rsplit("/", 1)[-1] if "/" in raw_action else raw_action
        display_name = str(
            tc.get("tool_display_name")
            or tc.get("toolDisplayName")
            or tc.get("display_name")
            or tc.get("displayName")
            or action_slug.replace("_", " ").replace("-", " ").title()
        ).strip()
        answer_rec = str(
            tc.get("answer_record")
            or tc.get("answerRecord")
            or f"{conversation}/answerRecords/local-tool-{action_slug}"
        ).strip()
        raw_inputs = (
            tc.get("action_input")
            or tc.get("actionInput")
            or tc.get("inputParameters")
            or tc.get("input_parameters")
            or tc.get("parameters")
            or tc.get("args")
            or {}
        )
        input_params = (
            {
                str(k): (json.dumps(v) if isinstance(v, (dict, list)) else v)
                for k, v in raw_inputs.items()
            }
            if isinstance(raw_inputs, Mapping)
            else {}
        )
        raw_state = str(tc.get("state") or "NEEDS_CONFIRMATION").strip().upper()
        raw_result = (
            tc.get("result")
            if "result" in tc
            else (
                tc.get("tool_call_result")
                if "tool_call_result" in tc
                else tc.get("toolCallResult")
            )
        )
        is_complete = raw_state in {"COMPLETE", "COMPLETED", "LOADED"} or raw_result is not None
        wire_tc_inner: dict[str, Any] = {
            "tool": f"tools/{action_slug}" if action_slug else "",
            "action": raw_action,
            "toolDisplayName": display_name,
            "state": "NEEDS_CONFIRMATION" if raw_state == "NEEDS_CONFIRMATION" else (
                "COMPLETED" if is_complete else raw_state
            ),
            "inputParameters": input_params,
            "answerRecord": answer_rec,
        }
        info: dict[str, Any] = {"toolCall": wire_tc_inner}
        wire_entry: dict[str, Any] = {
            "toolCall": wire_tc_inner,
            "toolCallInfo": info,
            "answerRecord": answer_rec,
        }
        if is_complete:
            result_payload = raw_result if raw_result is not None else {"status": "SUCCESS"}
            content_str = (
                result_payload if isinstance(result_payload, str) else json.dumps(result_payload)
            )
            res_obj = {
                "action": raw_action,
                "content": content_str,
                "rawContent": content_str,
                "answerRecord": answer_rec,
            }
            wire_entry["toolCallResult"] = res_obj
            info["toolCallResult"] = res_obj
        wire_tool_calls.append(wire_entry)
    return wire_tool_calls


def _attach_kb(target: dict[str, Any], title: str, snippet: str, uri: str) -> None:
    if title or snippet or uri:
        source: dict[str, str] = {"knowledgeArticleTitle": title, "knowledgeSnippet": snippet}
        context: dict[str, str] = {"title": title, "text": snippet}
        if uri:
            source["knowledgeArticleUrl"] = uri
            context["uri"] = uri
        target["knowledgeSources"] = [source]
        target["groundingMetadata"] = {"groundingChunks": [{"retrievedContext": context}]}


def beat_has_push(beat: Mapping[str, Any]) -> bool:
    """Return True when a beat or cue carries any Companion surface push."""
    raw_push = beat.get("push")
    if isinstance(raw_push, Mapping) and raw_push:
        return True
    coaching_title, coaching_text, _ = extract_beat_coaching(beat)
    has_replies = bool(effective_cue_replies(beat))
    has_kb = any(
        str(beat.get(k) or "").strip()
        for k in ("knowledge_title", "kb_title", "kb_snippet", "kb_url")
    )
    raw_wf_state = beat.get("workflow_state") or beat.get("workflowState")
    raw_sugg_wfs = beat.get("suggested_workflows") or beat.get("suggestedWorkflows")
    has_wf = (isinstance(raw_wf_state, Mapping) and bool(raw_wf_state)) or (
        isinstance(raw_sugg_wfs, Sequence)
        and not isinstance(raw_sugg_wfs, (str, bytes))
        and bool(raw_sugg_wfs)
    )
    has_tools = isinstance(beat.get("tool_call"), Mapping) or (
        isinstance(beat.get("tool_calls"), Sequence)
        and not isinstance(beat.get("tool_calls"), (str, bytes))
        and bool(beat.get("tool_calls"))
    )
    return bool(coaching_title or coaching_text or has_replies or has_kb or has_wf or has_tools)


def beat_guidance_payload(
    beat: Mapping[str, Any],
    conversation: str,
    *,
    answer_record: str | None = None,
) -> dict[str, Any]:
    """Compile a beat or cue into a UIM ``generateCompanionSuggestionsResponse`` envelope."""
    raw_push = beat.get("push")
    if isinstance(raw_push, Mapping) and raw_push:
        if raw_push.get("kind") == "suggestions" and isinstance(raw_push.get("payload"), Mapping):
            return copy.deepcopy(dict(raw_push["payload"]))
        if "suggestionResults" in raw_push or "results" in raw_push or "guidance" in raw_push:
            return copy.deepcopy(dict(raw_push))

    coaching_title, coaching_text, coaching_reply = extract_beat_coaching(beat)
    replies = beat.get("smart_replies")
    first_reply = coaching_reply or (
        replies[0].strip()
        if isinstance(replies, Sequence)
        and not isinstance(replies, (str, bytes))
        and replies
        and isinstance(replies[0], str)
        and replies[0].strip()
        else ""
    )
    title = str(beat.get("knowledge_title") or beat.get("kb_title") or "")
    snippet = str(beat.get("kb_snippet") or "")
    uri = str(beat.get("kb_url") or "")
    raw_sugg_wfs = beat.get("suggested_workflows") or beat.get("suggestedWorkflows") or []
    raw_wf_state = beat.get("workflow_state") or beat.get("workflowState")
    wire_tool_calls = build_wire_tool_calls(beat, conversation)

    is_tool_only_completion = (
        bool(wire_tool_calls)
        and all("toolCallResult" in tc for tc in wire_tool_calls)
        and not (coaching_title or coaching_text or first_reply or title.strip() or snippet.strip())
        and not (
            isinstance(raw_sugg_wfs, Sequence)
            and not isinstance(raw_sugg_wfs, (str, bytes))
            and raw_sugg_wfs
        )
        and not (isinstance(raw_wf_state, Mapping) and raw_wf_state)
    )
    knowledge_only = not coaching_text and not coaching_title and bool(title.strip() or snippet.strip())
    display_name = coaching_title or (
        title
        if knowledge_only and title
        else str(beat.get("label") or beat.get("title") or "Coaching")
    )

    guidance: dict[str, Any] = {}
    extra_guidances: list[dict[str, Any]] = []
    if not is_tool_only_completion:
        guidance["instructionSource"] = {"displayName": display_name}
        act_str = snippet if knowledge_only else coaching_text
        if act_str:
            guidance["suggestedAction"] = act_str
        if first_reply:
            guidance["suggestedReply"] = first_reply

    sugg_wfs: list[dict[str, Any]] = []
    if isinstance(raw_sugg_wfs, Sequence) and not isinstance(raw_sugg_wfs, (str, bytes)):
        for sw in raw_sugg_wfs:
            if not isinstance(sw, Mapping):
                continue
            wid = str(
                sw.get("workflow") or sw.get("workflow_id") or sw.get("workflowId") or ""
            ).strip()
            if not wid:
                continue
            sugg_wfs.append(
                {
                    "workflow": wire_workflow_resource(wid, conversation),
                    "displayName": str(
                        sw.get("displayName")
                        or sw.get("display_name")
                        or sw.get("workflowTitle")
                        or sw.get("workflow_title")
                        or wid
                    ).strip(),
                    "description": str(sw.get("description") or ""),
                }
            )

    if isinstance(raw_wf_state, Mapping) and raw_wf_state:
        wire_wf = build_wire_workflow_state(raw_wf_state, conversation)
        guidance["workflowState"] = wire_wf
        wf_details = wire_wf.get("workflowDetails") or {}
        wf_res = str(wf_details.get("workflow") or "").strip()
        wf_title = str(wf_details.get("displayName") or wf_res.rsplit("/", 1)[-1]).strip()
        if wf_res and not any(sw.get("workflow") == wf_res for sw in sugg_wfs):
            sugg_wfs.insert(0, {"workflow": wf_res, "displayName": wf_title})

        if wire_wf.get("state") == "RUNNING":
            wf_text = active_workflow_text(wire_wf)
            raw_text = authored_workflow_step_text(raw_wf_state, closing=False)
            act_text = (
                wf_text.get("suggestedAction")
                or raw_text.get("suggestedAction")
                or str(guidance.get("suggestedAction") or "").strip()
            )
            rep_text = wf_text.get("suggestedReply") or raw_text.get("suggestedReply") or first_reply
            guidance.pop("suggestedAction", None)
            guidance.pop("suggestedReply", None)
            if act_text:
                guidance["suggestedAction"] = act_text
            if rep_text:
                guidance["suggestedReply"] = rep_text
            _attach_kb(guidance, title, snippet, uri)
        elif wire_wf.get("state") == "COMPLETED":
            raw_closing = authored_workflow_step_text(raw_wf_state, closing=True)
            close_act = str(guidance.get("suggestedAction") or "").strip() or raw_closing.get(
                "suggestedAction", ""
            )
            close_rep = first_reply or raw_closing.get("suggestedReply", "")
            guidance.pop("suggestedAction", None)
            guidance.pop("suggestedReply", None)
            if close_act or close_rep or title or snippet or uri:
                closing_g: dict[str, Any] = {"instructionSource": {"displayName": display_name}}
                if close_act:
                    closing_g["suggestedAction"] = close_act
                if close_rep:
                    closing_g["suggestedReply"] = close_rep
                _attach_kb(closing_g, title, snippet, uri)
                extra_guidances.append(closing_g)
        else:
            _attach_kb(guidance, title, snippet, uri)
    else:
        _attach_kb(guidance, title, snippet, uri)

    if sugg_wfs:
        guidance["suggestedWorkflows"] = sugg_wfs

    companion_suggestion: dict[str, Any] = {
        "guidances": [] if is_tool_only_completion else [guidance, *extra_guidances]
    }
    if wire_tool_calls:
        companion_suggestion["toolCalls"] = wire_tool_calls
        if not is_tool_only_completion:
            guidance["toolCalls"] = wire_tool_calls

    gen_resp: dict[str, Any] = {
        "suggestionIndex": 0,
        "companionSuggestion": companion_suggestion,
    }
    if answer_record:
        gen_resp["answerRecord"] = answer_record
    return {
        "conversation": conversation,
        "participant": f"{conversation}/participants/customer",
        "suggestionResults": [{"generateCompanionSuggestionsResponse": gen_resp}],
    }


def _next_is_explicit_agent_turn(items: Sequence[Mapping[str, Any]], idx: int) -> bool:
    if idx + 1 >= len(items):
        return False
    nxt = items[idx + 1]
    if str(nxt.get("caller") or "").strip():
        return False
    return _SPEAKERS.get(str(nxt.get("speaker") or "").strip().lower(), "") == "agent"


def compile_replay_beats(
    beats: Sequence[Mapping[str, Any]],
    conversation: str = "{conversation}",
) -> list[dict[str, Any]]:
    """Compile authored ``beats[]`` into UIM wire ``steps[]`` with spoken workflow replies."""
    steps: list[dict[str, Any]] = [
        {
            "at_ms": 0,
            "push": {
                "kind": "lifecycle",
                "payload": {"type": "CONVERSATION_STARTED", "conversation": conversation},
            },
        }
    ]
    beat_list = [b for b in beats if isinstance(b, Mapping)]
    for idx, beat in enumerate(beat_list):
        base_ms = idx * 1800 + 300
        beat_label = (
            str(beat.get("label") or beat.get("title") or beat.get("beat") or f"Beat {idx + 1}")
            .replace("Cue: ", "")
            .strip()
        )
        caller_text = str(beat.get("caller") or "").strip()
        agent_text = str(beat.get("agent_reply") or "").strip()
        utterance_text = str(beat.get("utterance") or beat.get("customer_utterance") or "").strip()
        speaker = _SPEAKERS.get(str(beat.get("speaker") or "caller").strip().lower(), "caller")
        if not caller_text and not agent_text and utterance_text:
            if speaker == "agent":
                agent_text = utterance_text
            else:
                caller_text = utterance_text
                resolved_replies = effective_cue_replies(beat)
                if resolved_replies and not _next_is_explicit_agent_turn(beat_list, idx):
                    agent_text = resolved_replies[0]
        beat_steps: list[dict[str, Any]] = []
        if caller_text:
            beat_steps.append(
                {"at_ms": base_ms, "transcript": {"role": "end_user", "text": caller_text}}
            )
        if beat_has_push(beat):
            beat_steps.append(
                {
                    "at_ms": base_ms + 600,
                    "push": {
                        "kind": "suggestions",
                        "payload": beat_guidance_payload(beat, conversation),
                    },
                }
            )
        if agent_text:
            beat_steps.append(
                {
                    "at_ms": base_ms + 1200,
                    "transcript": {"role": "human_agent", "text": agent_text},
                }
            )
        if beat_steps:
            beat_steps[0]["beat"] = beat_label
            steps.extend(beat_steps)
    return steps


def local_tool_confirmation_reply(
    parsed: Mapping[str, Any],
    *,
    allow_any_record: bool = False,
) -> dict[str, Any] | None:
    """Resolve synthetic ``/answerRecords/local-tool-*`` UIM confirmations locally."""
    sugg_in = parsed.get("suggestionInput") or parsed.get("suggestion_input")
    if not isinstance(sugg_in, Mapping):
        return None
    action_type = str(sugg_in.get("action") or "CONFIRM").strip().upper()
    if action_type not in {"CONFIRM", "APPROVE", "REVISE", "CANCEL", "REJECT"}:
        return None
    answer_rec = str(sugg_in.get("answerRecord") or sugg_in.get("answer_record") or "").strip()
    if "/answerRecords/local-tool-" in answer_rec:
        action_slug = answer_rec.rsplit("/answerRecords/local-tool-", 1)[-1] or "tool"
    elif allow_any_record and "/answerRecords/" in answer_rec:
        action_slug = answer_rec.rsplit("/answerRecords/", 1)[-1] or "tool"
    else:
        return None

    raw_params = sugg_in.get("parameters")
    params = (
        {str(k): v for k, v in raw_params.items() if str(k) != "X-CES-Session-Id"}
        if isinstance(raw_params, Mapping)
        else {}
    )
    cancelled = action_type in {"CANCEL", "REJECT"}
    result_body: dict[str, Any] = (
        {"status": "CANCELLED"} if cancelled else {"status": "SUCCESS", **params}
    )
    wire_tc: dict[str, Any] = {
        "toolCall": {
            "tool": f"tools/{action_slug}",
            "action": action_slug,
            "toolDisplayName": action_slug.replace("_", " ").replace("-", " ").title(),
            "state": "NEEDS_CONFIRMATION",
            "inputParameters": params,
            "answerRecord": answer_rec,
        },
        "toolCallResult": {
            "action": action_slug,
            "content": json.dumps(result_body),
            "rawContent": json.dumps(result_body),
            "answerRecord": answer_rec,
        },
        "answerRecord": answer_rec,
    }
    return {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "answerRecord": answer_rec,
                    "suggestionIndex": 0,
                    "companionSuggestion": {
                        "toolCalls": [wire_tc],
                        "guidances": [
                            {"toolCalls": [{"toolCallInfo": wire_tc}], "workflowState": {}}
                        ],
                    },
                }
            }
        ]
    }


__all__ = [
    "active_workflow_text",
    "authored_workflow_step_text",
    "beat_guidance_payload",
    "beat_has_push",
    "build_wire_tool_calls",
    "build_wire_workflow_state",
    "compile_replay_beats",
    "effective_cue_replies",
    "extract_beat_coaching",
    "local_tool_confirmation_reply",
    "wire_workflow_resource",
    "workflow_guidance",
]
