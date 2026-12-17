"""Pure, framework-agnostic sanitizer for Google Agent Assist UIM payloads.

Enforces the reverse-engineered ``v1/companion_agent.js`` wire invariants across
both live Pub/Sub ``human-agent-assistant-event`` deliveries and synchronous
``:analyzeContent`` HTTP responses:

1. Mutually exclusive view slot (``xz() = tH() || Ll()``):
   In Google's compiled UIM bundle, ``<companion-agent-next-best-action-container>``
   (``tH()``) takes strict rendering precedence over ``<companion-agent-active-workflow>``
   (``Ll()``). When a workflow is actively ``RUNNING``, redundant re-fired opener
   guidance cards must be dropped so ``Ll()`` remains mounted, while genuine mid-call
   topic pivots or HITL confirmation gates (``state == "NEEDS_CONFIRMATION"``) are
   allowed to render via ``tH()``.
2. Blank white card elimination (UIM-26):
   Guidance entries whose ``toolCalls`` contain no ``NEEDS_CONFIRMATION`` gate and
   that carry no ``suggestedAction``, ``suggestedReply``, knowledge sources, or
   ``workflowState`` render as blank white cards in UIM and must be stripped.
3. Background tool execution history consolidation (UIM-69):
   Completed/background ``toolCalls`` from stripped empty guidance entries are
   harvested and consolidated onto the final surviving guidance card.
4. ``suggestedWorkflows`` metadata co-location:
   ``workflowState`` entries require ``suggestedWorkflows: [{"workflow": ..., "displayName": ...}]``
   on the same guidance object for ``Ll()`` to resolve the stepper header title.
5. Byte-for-byte passthrough when unchanged:
   When sanitization and active workflow injection produce no semantic change,
   the original ``bytes | str | dict`` payload is returned untouched.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from typing import Any, overload

DEFAULT_WORKFLOW_OPENER_TITLES: frozenset[str] = frozenset(
    {
        "Card Decline: Initial Assessment",
        "Review Claim Documentation",
        "Agent Assist guidance",
    }
)

_TOOL_ID = r"\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b"
_USING_TOOLS_PHRASE = re.compile(
    rf",?\s*\b(?:using|via|by\s+calling|with)\s+(?:the\s+)?{_TOOL_ID}"
    rf"(?:\s*(?:,|and|or)\s*{_TOOL_ID})*(?:\s+tools?)?",
    re.IGNORECASE,
)
_SNAKE_TOOL_RE = re.compile(_TOOL_ID)


def _scrub_suggested_action(text: str) -> str:
    """Replace raw snake_case tool names in LLM suggestedAction text with human labels."""
    if not text or "_" not in text:
        return text
    cleaned = _USING_TOOLS_PHRASE.sub("", text)
    cleaned = _SNAKE_TOOL_RE.sub(lambda m: m.group(0).replace("_", " ").title(), cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    cleaned = re.sub(r"\s+([.,;:])", r"\1", cleaned)
    return cleaned


def _tool_call_state(tc: Mapping[str, Any]) -> str:
    raw_info = tc.get("toolCallInfo")
    info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else tc
    raw_tc = info.get("toolCall")
    tool_call: Mapping[str, Any] = raw_tc if isinstance(raw_tc, Mapping) else info
    return str(tool_call.get("state") or tc.get("state") or "").upper()


def _tool_call_action(tc: Mapping[str, Any]) -> str:
    raw_info = tc.get("toolCallInfo")
    info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else tc
    raw_tc = info.get("toolCall")
    tool_call: Mapping[str, Any] = raw_tc if isinstance(raw_tc, Mapping) else info
    action = str(tool_call.get("action") or tc.get("action") or "").strip()
    if action:
        return action
    tool = str(tool_call.get("tool") or tc.get("tool") or "").strip()
    return tool.rsplit("/", 1)[-1] if tool else ""


def _has_hitl_tool_result(tc: Mapping[str, Any]) -> bool:
    """True when a toolCall carries an actionable toolCallResult payload.

    In ``v1/companion_agent.js``, proactive tool cards filter by ``rG``
    (``toolCall.state === 'NEEDS_CONFIRMATION'``) while ``sU(toolCallResult, state)``
    checks ``toolCallResult`` first to transition the card banner to ``LOADED``
    ("Success"). Pure grounding-only background lookups stay non-confirm.
    """

    raw_info = tc.get("toolCallInfo")
    info: Mapping[str, Any] = raw_info if isinstance(raw_info, Mapping) else tc
    raw_res = info.get("toolCallResult")
    if not isinstance(raw_res, Mapping):
        raw_res = tc.get("toolCallResult") if isinstance(tc.get("toolCallResult"), Mapping) else {}
    return bool(
        raw_res
        and (
            raw_res.get("content") is not None
            or raw_res.get("error") is not None
            or raw_res.get("action")
            or raw_res.get("cesTool")
        )
    )


def _ensure_tool_call_display_name(tc: Mapping[str, Any]) -> dict[str, Any]:
    """Ensure toolCall carries toolDisplayName (UIM-80) and promote HITL results to NEEDS_CONFIRMATION."""
    copy = dict(tc)
    action = _tool_call_action(tc)
    has_hitl_res = _has_hitl_tool_result(tc) and bool(action)
    fallback_name = action.replace("_", " ").replace("-", " ").title() if action else ""
    if not fallback_name and not has_hitl_res:
        return copy

    raw_info = copy.get("toolCallInfo")
    if isinstance(raw_info, Mapping):
        info = dict(raw_info)
        raw_tc = info.get("toolCall")
        if isinstance(raw_tc, Mapping):
            tool_call = dict(raw_tc)
            if has_hitl_res:
                tool_call["state"] = "NEEDS_CONFIRMATION"
            if fallback_name:
                cur = str(tool_call.get("toolDisplayName") or "").strip()
                if not cur or "_" in cur or "/" in cur:
                    tool_call["toolDisplayName"] = fallback_name
                if not str(tool_call.get("displayName") or "").strip():
                    tool_call["displayName"] = fallback_name
            info["toolCall"] = tool_call
        if fallback_name and not str(info.get("toolDisplayName") or "").strip():
            info["toolDisplayName"] = fallback_name
        copy["toolCallInfo"] = info
    elif has_hitl_res:
        copy["state"] = "NEEDS_CONFIRMATION"
    if fallback_name:
        if not str(copy.get("toolDisplayName") or "").strip():
            copy["toolDisplayName"] = fallback_name
        if not str(copy.get("displayName") or "").strip():
            copy["displayName"] = fallback_name
    return copy


def _extract_tool_grounding_chunks(raw_tools: list[Any]) -> list[dict[str, Any]]:
    """Collect groundingChunks from toolCalls[*].toolCallInfo.toolCallResult.groundingMetadata."""
    chunks: list[dict[str, Any]] = []
    for tc in raw_tools:
        if not isinstance(tc, Mapping):
            continue
        info = tc.get("toolCallInfo")
        res = info.get("toolCallResult") if isinstance(info, Mapping) else None
        if not isinstance(res, Mapping):
            res = tc.get("toolCallResult") if isinstance(tc.get("toolCallResult"), Mapping) else None
        if not isinstance(res, Mapping):
            continue
        gm = res.get("groundingMetadata")
        if not isinstance(gm, Mapping):
            continue
        raw_chunks = gm.get("groundingChunks")
        if not isinstance(raw_chunks, list):
            continue
        for chunk in raw_chunks:
            if isinstance(chunk, Mapping) and dict(chunk) not in chunks:
                chunks.append(dict(chunk))
    return chunks


def _is_workflow_state_active(wf_state: Any) -> bool:
    if not isinstance(wf_state, Mapping) or not wf_state:
        return False
    if str(wf_state.get("state") or "").upper() == "RUNNING":
        return True
    wf_exec = wf_state.get("workflowExecution")
    if isinstance(wf_exec, Mapping):
        if str(wf_exec.get("state") or "").upper() == "RUNNING":
            return True
    details = wf_state.get("workflowDetails")
    steps = details.get("steps") if isinstance(details, Mapping) else None
    if not isinstance(steps, list):
        steps = wf_state.get("steps")
    if not isinstance(steps, list) and isinstance(wf_exec, Mapping):
        steps = wf_exec.get("stepExecutions")
    if isinstance(steps, list):
        return any(
            isinstance(s, Mapping)
            and str(s.get("stepProgressState") or s.get("state") or "").upper()
            in {"IN_PROGRESS", "COMPLETE", "COMPLETED", "ACTIVE", "DONE"}
            for s in steps
        )
    return False


def _ensure_suggested_workflows(g_copy: dict[str, Any]) -> None:
    wf_state = g_copy.get("workflowState")
    if not isinstance(wf_state, Mapping) or not wf_state:
        return
    details = wf_state.get("workflowDetails")
    details_map: Mapping[str, Any] = details if isinstance(details, Mapping) else {}
    wf_id = str(
        details_map.get("workflow")
        or wf_state.get("workflow")
        or wf_state.get("id")
        or "active-workflow"
    )
    wf_title = str(
        details_map.get("workflowTitle")
        or details_map.get("displayName")
        or wf_state.get("title")
        or wf_id.rsplit("/", 1)[-1].replace("-", " ").replace("_", " ").title()
    )
    existing_sw = g_copy.get("suggestedWorkflows")
    if not isinstance(existing_sw, list) or not existing_sw:
        g_copy["suggestedWorkflows"] = [{"workflow": wf_id, "displayName": wf_title}]


def _guidance_title(g: Mapping[str, Any]) -> str:
    title = g.get("displayTitle") or g.get("title")
    if isinstance(title, str) and title.strip():
        return title.strip()
    inst = g.get("instructionSource")
    if isinstance(inst, Mapping):
        pb = inst.get("displayName") or inst.get("title")
        if isinstance(pb, str) and pb.strip():
            return pb.strip()
    return ""


def _guidance_has_text(g: Mapping[str, Any]) -> bool:
    sa = g.get("suggestedAction")
    if isinstance(sa, str) and sa.strip():
        return True
    if isinstance(sa, Mapping) and str(sa.get("guideline") or "").strip():
        return True
    sr = g.get("suggestedReply")
    if isinstance(sr, str) and sr.strip():
        return True
    if isinstance(sr, Mapping) and str(sr.get("text") or "").strip():
        return True
    if (
        g.get("knowledgeSources")
        or g.get("sources")
        or g.get("suggestedQueriesAndAnswers")
        or g.get("groundingMetadata")
    ):
        return True
    return False


def _active_workflow_titles(
    active_guidances: list[dict[str, Any]],
    extra_titles: AbstractSet[str],
) -> set[str]:
    titles = set(extra_titles)
    for entry in active_guidances:
        if not isinstance(entry, Mapping):
            continue
        wf_state = entry.get("workflowState") or entry.get("workflow_state")
        if isinstance(wf_state, Mapping):
            details = wf_state.get("workflowDetails")
            if isinstance(details, Mapping):
                display_name = details.get("displayName") or details.get("workflowTitle")
                if isinstance(display_name, str) and display_name.strip():
                    titles.add(display_name.strip())
        for suggested in entry.get("suggestedWorkflows") or entry.get("suggested_workflows") or ():
            if isinstance(suggested, Mapping):
                display_name = suggested.get("displayName")
                if isinstance(display_name, str) and display_name.strip():
                    titles.add(display_name.strip())
    return titles


def _clean_companion_guidances(
    existing: list[Any],
    active_guidances: list[dict[str, Any]],
    *,
    preserve_on_topic_pivot: bool,
    workflow_opener_titles: AbstractSet[str] = DEFAULT_WORKFLOW_OPENER_TITLES,
) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    history_tools: list[dict[str, Any]] = []
    fallback_tool_cards: list[dict[str, Any]] = []
    has_confirm_gate = False

    for item in existing:
        if not isinstance(item, Mapping):
            continue
        g_copy = dict(item)
        if "workflow_state" in g_copy and "workflowState" not in g_copy:
            g_copy["workflowState"] = g_copy.pop("workflow_state")
        if "suggested_workflows" in g_copy and "suggestedWorkflows" not in g_copy:
            g_copy["suggestedWorkflows"] = g_copy.pop("suggested_workflows")

        raw_tools = g_copy.get("toolCalls") or []
        normalized_tools = [
            _ensure_tool_call_display_name(tc)
            for tc in raw_tools
            if isinstance(tc, Mapping)
        ]
        confirm_tools: list[dict[str, Any]] = [
            tc for tc in normalized_tools if _tool_call_state(tc) == "NEEDS_CONFIRMATION"
        ]
        non_confirm_tools: list[dict[str, Any]] = [
            tc for tc in normalized_tools if _tool_call_state(tc) != "NEEDS_CONFIRMATION"
        ]
        if confirm_tools:
            has_confirm_gate = True
        if non_confirm_tools:
            history_tools.extend(non_confirm_tools)

        grounding_chunks = (
            _extract_tool_grounding_chunks(raw_tools) if isinstance(raw_tools, list) else []
        )
        if grounding_chunks:
            gm = g_copy.get("groundingMetadata")
            gm_dict = dict(gm) if isinstance(gm, Mapping) else {}
            existing_chunks = list(gm_dict.get("groundingChunks") or [])
            for chunk in grounding_chunks:
                if chunk not in existing_chunks:
                    existing_chunks.append(chunk)
            gm_dict["groundingChunks"] = existing_chunks
            g_copy["groundingMetadata"] = gm_dict

        wf_state = g_copy.get("workflowState")
        if _is_workflow_state_active(wf_state):
            g_copy.pop("suggestedAction", None)
            g_copy.pop("suggestedReply", None)
            _ensure_suggested_workflows(g_copy)

        sa = g_copy.get("suggestedAction")
        if isinstance(sa, Mapping) and "guideline" in sa:
            sa = sa["guideline"]
            g_copy["suggestedAction"] = sa
        if isinstance(sa, str) and sa.strip():
            g_copy["suggestedAction"] = _scrub_suggested_action(sa)

        sr = g_copy.get("suggestedReply")
        if isinstance(sr, Mapping) and "text" in sr:
            g_copy["suggestedReply"] = sr["text"]

        has_wf = bool(g_copy.get("workflowState")) or bool(g_copy.get("suggestedWorkflows"))
        has_txt = _guidance_has_text(g_copy)
        is_tool_only = bool(raw_tools) and not confirm_tools
        is_generic_empty = _guidance_title(g_copy) in {"", "Agent Assist guidance"}
        if not (has_wf or has_txt or confirm_tools) and (is_tool_only or is_generic_empty):
            if is_tool_only:
                tool_card = dict(g_copy)
                tool_card.setdefault("workflowState", {})
                tool_card["toolCalls"] = non_confirm_tools
                fallback_tool_cards.append(tool_card)
            # Drop empty / background-tool-only guidance that renders as a blank card in UIM
            continue

        if confirm_tools:
            g_copy["toolCalls"] = confirm_tools
        elif "toolCalls" in g_copy:
            g_copy.pop("toolCalls", None)
        candidates.append(g_copy)

    # Deduplicate identical cards within the same delivery payload
    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str, bool]] = set()
    for g in reversed(candidates):
        key = (
            _guidance_title(g),
            json.dumps(g.get("suggestedAction"), sort_keys=True) if g.get("suggestedAction") else "",
            json.dumps(g.get("suggestedReply"), sort_keys=True) if g.get("suggestedReply") else "",
            bool(g.get("workflowState")),
        )
        if key not in seen_keys:
            seen_keys.add(key)
            deduped.append(g)
    deduped.reverse()

    opener_titles = _active_workflow_titles(active_guidances, workflow_opener_titles)
    for g in deduped:
        if _is_workflow_state_active(g.get("workflowState")):
            opener_titles.update(_active_workflow_titles([g], frozenset()))

    has_active_wf_in_deduped = any(
        _is_workflow_state_active(g.get("workflowState")) for g in deduped
    )
    has_topic_pivot = any(
        _guidance_has_text(g)
        and _guidance_title(g)
        and _guidance_title(g) not in opener_titles
        for g in deduped
    )
    if active_guidances or has_topic_pivot or has_active_wf_in_deduped:
        # In Google UIM (v1/companion_agent.js), xz() = tH() || Ll() renders
        # text cards (tH) ahead of the active workflow stepper (Ll). When a
        # workflow is already RUNNING or when a distinct topic-pivot guidance
        # card arrives alongside a re-fired workflow opener card, drop the
        # redundant opener text card from UIM's guidances array so neither the
        # stepper nor the topic-pivot guidance card is masked.
        suppressible_titles = opener_titles - {"Agent Assist guidance"}
        deduped = [
            g
            for g in deduped
            if _guidance_title(g) not in suppressible_titles or bool(g.get("workflowState"))
        ]

    has_workflow_state = any(
        isinstance(g, Mapping) and bool(g.get("workflowState")) for g in deduped
    )
    if not has_workflow_state and active_guidances:
        if preserve_on_topic_pivot or not (has_topic_pivot or has_confirm_gate):
            deduped.extend(active_guidances)

    if deduped and history_tools:
        last_tools = list(deduped[-1].get("toolCalls") or [])
        seen_tool_records = {
            json.dumps(tc, sort_keys=True) for tc in last_tools if isinstance(tc, Mapping)
        }
        for htc in history_tools:
            dumped = json.dumps(htc, sort_keys=True)
            if dumped not in seen_tool_records:
                last_tools.append(htc)
                seen_tool_records.add(dumped)
        deduped[-1]["toolCalls"] = last_tools
    elif not deduped and fallback_tool_cards:
        return fallback_tool_cards

    return deduped


def _hoist_reactive_grounding(cs: dict[str, Any], raw_guidances: list[Any]) -> bool:
    """Propagate groundingChunks from toolCalls onto reactiveResponse when present."""
    rr = cs.get("reactiveResponse")
    if not isinstance(rr, dict):
        return False
    all_chunks: list[dict[str, Any]] = []
    rr_tools = rr.get("toolCalls")
    if isinstance(rr_tools, list):
        for chunk in _extract_tool_grounding_chunks(rr_tools):
            if chunk not in all_chunks:
                all_chunks.append(chunk)
    cs_tools = cs.get("toolCalls")
    if isinstance(cs_tools, list):
        for chunk in _extract_tool_grounding_chunks(cs_tools):
            if chunk not in all_chunks:
                all_chunks.append(chunk)
    for item in raw_guidances:
        if not isinstance(item, Mapping):
            continue
        raw_tools = item.get("toolCalls")
        if isinstance(raw_tools, list):
            for chunk in _extract_tool_grounding_chunks(raw_tools):
                if chunk not in all_chunks:
                    all_chunks.append(chunk)
    if not all_chunks:
        return False
    gm = rr.get("groundingMetadata")
    gm_dict = dict(gm) if isinstance(gm, Mapping) else {}
    existing = list(gm_dict.get("groundingChunks") or [])
    changed = False
    for chunk in all_chunks:
        if chunk not in existing:
            existing.append(chunk)
            changed = True
    if changed:
        gm_dict["groundingChunks"] = existing
        rr["groundingMetadata"] = gm_dict
    return changed


@overload
def inject_active_workflow_guidances(
    payload: bytes,
    active_guidances: list[dict[str, Any]] | None = None,
    *,
    preserve_on_topic_pivot: bool = True,
    workflow_opener_titles: AbstractSet[str] = DEFAULT_WORKFLOW_OPENER_TITLES,
) -> bytes: ...


@overload
def inject_active_workflow_guidances(
    payload: str,
    active_guidances: list[dict[str, Any]] | None = None,
    *,
    preserve_on_topic_pivot: bool = True,
    workflow_opener_titles: AbstractSet[str] = DEFAULT_WORKFLOW_OPENER_TITLES,
) -> str: ...


@overload
def inject_active_workflow_guidances(
    payload: dict[str, Any],
    active_guidances: list[dict[str, Any]] | None = None,
    *,
    preserve_on_topic_pivot: bool = True,
    workflow_opener_titles: AbstractSet[str] = DEFAULT_WORKFLOW_OPENER_TITLES,
) -> dict[str, Any]: ...


def inject_active_workflow_guidances(
    payload: bytes | str | dict[str, Any],
    active_guidances: list[dict[str, Any]] | None = None,
    *,
    preserve_on_topic_pivot: bool = True,
    workflow_opener_titles: AbstractSet[str] = DEFAULT_WORKFLOW_OPENER_TITLES,
) -> bytes | str | dict[str, Any]:
    """Sanitize UIM guidance cards and inject active workflow guidances when appropriate.

    Drops empty/tool-only cards that render as blank white cards in UIM, attaches
    completed background tool history to the final surviving card (UIM-69),
    deduplicates identical cards, and injects active ``workflowState`` entries.
    """
    resolved_active = active_guidances or []
    try:
        if isinstance(payload, (bytes, str)):
            parsed = json.loads(payload)
        elif isinstance(payload, dict):
            parsed = payload
        else:
            return payload

        if not isinstance(parsed, dict):
            return payload

        changed = False
        for key in ("suggestionResults", "humanAgentSuggestionResults"):
            results = parsed.get(key)
            if not isinstance(results, list):
                continue
            for item in results:
                if not isinstance(item, Mapping):
                    continue
                resp = item.get("generateCompanionSuggestionsResponse")
                if not isinstance(resp, Mapping):
                    continue
                cs = resp.get("companionSuggestion")
                if not isinstance(cs, dict):
                    continue
                existing = cs.get("guidances")
                if not isinstance(existing, list):
                    existing = []
                if _hoist_reactive_grounding(cs, existing):
                    changed = True
                cleaned = _clean_companion_guidances(
                    existing,
                    resolved_active,
                    preserve_on_topic_pivot=preserve_on_topic_pivot,
                    workflow_opener_titles=workflow_opener_titles,
                )
                if cleaned != existing:
                    cs["guidances"] = cleaned
                    changed = True

        if not changed:
            return payload
        if isinstance(payload, bytes):
            return json.dumps(parsed).encode()
        if isinstance(payload, str):
            return json.dumps(parsed)
        return parsed
    except Exception:
        return payload


def sanitize_companion_payload(payload: bytes) -> bytes:
    """Sanitize a raw Dialogflow Companion payload without injecting shadow workflow state."""
    cleaned = inject_active_workflow_guidances(payload, [], preserve_on_topic_pivot=True)
    if isinstance(cleaned, bytes):
        return cleaned
    if isinstance(cleaned, str):
        return cleaned.encode()
    return json.dumps(cleaned).encode()


def prepare_uim_relay_data(raw_data: bytes | str) -> str:
    """Normalize Pub/Sub or synchronous Companion JSON for Google UIM."""
    text = raw_data.decode("utf-8") if isinstance(raw_data, bytes) else raw_data
    cleaned = inject_active_workflow_guidances(text, [], preserve_on_topic_pivot=True)
    return cleaned if isinstance(cleaned, str) else json.dumps(cleaned)


__all__ = [
    "DEFAULT_WORKFLOW_OPENER_TITLES",
    "_clean_companion_guidances",
    "_scrub_suggested_action",
    "inject_active_workflow_guidances",
    "prepare_uim_relay_data",
    "sanitize_companion_payload",
]
