"""Provider responses → ``companion_event_v1`` payloads.

Written against wire truth observed live on 2026-08-27 (see
docs/guides/aa-companion-profile-runner.md): ``analyzeContent`` responses carry
``humanAgentSuggestionResults[].generateCompanionSuggestionsResponse``
with ``companionSuggestion.guidances[]`` — guidance rows are
``{suggestedReply?: str, suggestedAction?: str, instructionSource?}``.
Tool call info and reactive answers were not observed synchronously;
their handling mirrors the kit reducer's proto-verified normalization
(``normalizeToolExecution``) defensively.

DLP: resource names reduce to opaque tails, every string is bounded by
the payload models, and raw provider JSON never leaves this module —
``result_preview`` is the only projection of tool content.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from companion_gateway.events.models import (
    CompanionEventPayload,
    CompanionMessageEventPayload,
    InstructionSourcePayload,
    KnowledgeSourcePayload,
    ProactiveGuidanceEventPayload,
    SuggestedActionPayload,
    SuggestedReplyPayload,
    TextPart,
    ToolExecutionEventPayload,
    ToolExecutionRecordPayload,
)

_PREVIEW_LIMIT = 2_000


def opaque_tail(resource_name: str) -> str:
    """The last path segment of a provider resource name — the only part
    that ever leaves the server."""
    return resource_name.rsplit("/", 1)[-1] if resource_name else ""


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _content_id(instruction_name: str) -> str:
    """Stable identity for a guidance instruction so re-emissions across
    turns upsert (latest state wins) instead of duplicating."""
    digest = hashlib.sha256(instruction_name.encode()).hexdigest()[:16]
    return f"ins_{digest}"


def _normalize_guidance(row: dict[str, Any], guidance_id: str) -> ProactiveGuidanceEventPayload:
    source = row.get("instructionSource") or {}
    display_name = str(source.get("displayName") or "Guidance")
    reply_text = str(row.get("suggestedReply") or "").strip()
    action_text = str(row.get("suggestedAction") or "").strip()

    knowledge = [
        KnowledgeSourcePayload(
            title=_clip(str(item.get("title") or item.get("knowledgeArticleTitle") or "Source"), 500),
            uri=item.get("uri") or item.get("knowledgeArticleUrl"),
            snippets=[
                _clip(str(snippet), 8_000)
                for snippet in (
                    item.get("snippets")
                    or ([item["knowledgeSnippet"]] if item.get("knowledgeSnippet") else [])
                )
            ][:20],
        )
        for item in (row.get("knowledgeSources") or [])[:50]
    ]

    return ProactiveGuidanceEventPayload(
        guidance_id=guidance_id,
        content_id=_content_id(display_name),
        title=_clip(display_name, 500),
        suggested_reply=SuggestedReplyPayload(text=_clip(reply_text, 4_000)) if reply_text else None,
        suggested_action=(
            SuggestedActionPayload(guideline=_clip(action_text, 8_000), state="ACTIVE")
            if action_text
            else None
        ),
        instruction_source=InstructionSourcePayload(
            condition=source.get("condition"),
            actions=[
                _clip(str(action.get("description") or ""), 4_000)
                for action in (source.get("actions") or [])
                if action.get("description")
            ][:50],
            playbook_name=_clip(display_name, 500),
        ),
        knowledge_sources=knowledge,
        tool_executions=[
            record
            for info in (row.get("toolCallInfo") or [])[:20]
            if (record := normalize_tool_call(info)) is not None
        ],
    )


def normalize_tool_call(info: dict[str, Any]) -> ToolExecutionRecordPayload | None:
    """Server-side mirror of the kit reducer's ``normalizeToolExecution``
    (A1 semantics): typed error → FAILED, error-shaped content → FAILED,
    clean content → COMPLETED with a bounded text-only preview."""
    tool_call = info.get("toolCall") or {}
    result = info.get("toolCallResult")
    if not tool_call and not result:
        return None

    execution_id = str(tool_call.get("executionId") or tool_call.get("id") or "")
    if not execution_id:
        digest = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()[:16]
        execution_id = f"call_{digest}"
    tool = opaque_tail(str(tool_call.get("tool") or ""))
    action = str(tool_call.get("action") or "")
    display_name = str(tool_call.get("displayName") or "") or (
        f"{tool}:{action}" if tool and action else tool or action or "execute"
    )

    base: dict[str, Any] = {
        "execution_id": _clip(execution_id, 128),
        "display_name": _clip(display_name, 500),
        "tool": _clip(tool, 200),
        "action": _clip(action, 200),
    }

    if result is None:
        return ToolExecutionRecordPayload(**base, state="TRIGGERED")

    error = result.get("error")
    if error:
        message = error.get("message") if isinstance(error, dict) else str(error)
        retryable = error.get("retryable") is True if isinstance(error, dict) else None
        return ToolExecutionRecordPayload(
            **base,
            state="FAILED",
            error=_clip(str(message or "Tool execution error"), 500),
            retryable=retryable,
        )

    content = result.get("content", result.get("rawContent"))
    parsed = content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except ValueError:
            parsed = content
    if isinstance(parsed, dict):
        status_error = str(parsed.get("status", "")).upper() in {"ERROR", "FAILED"}
        message = parsed.get("errorMessage") or parsed.get("error")
        if status_error or (isinstance(message, str) and message.strip()):
            return ToolExecutionRecordPayload(
                **base,
                state="FAILED",
                error=_clip(str(message or parsed.get("message") or "Downstream tool execution error"), 500),
                retryable=parsed.get("retryable") is True,
            )

    text = parsed if isinstance(parsed, str) else json.dumps(parsed)
    return ToolExecutionRecordPayload(
        **base,
        state="COMPLETED",
        result_preview=_clip(text, _PREVIEW_LIMIT),
        truncated=len(text) > _PREVIEW_LIMIT,
    )


def normalize_analyze_response(response: dict[str, Any]) -> list[CompanionEventPayload]:
    """Every assist payload carried by one ``analyzeContent`` response, in
    emission order. The transcript turn itself is the controller's job —
    it exists whether or not the provider answered."""
    payloads: list[CompanionEventPayload] = []
    for result in response.get("humanAgentSuggestionResults") or []:
        companion = result.get("generateCompanionSuggestionsResponse")
        if not companion:
            continue
        answer_record = opaque_tail(str(companion.get("answerRecord") or ""))
        suggestion = companion.get("companionSuggestion") or {}

        for index, row in enumerate((suggestion.get("guidances") or [])[:50]):
            guidance_id = f"g_{answer_record or 'live'}_{index}"
            payloads.append(_normalize_guidance(row, guidance_id))

        for info in (suggestion.get("toolCallInfo") or [])[:20]:
            record = normalize_tool_call(info)
            if record is not None:
                payloads.append(ToolExecutionEventPayload(execution=record))

        reactive = companion.get("reactiveResponse") or suggestion.get("reactiveResponse")
        if reactive and reactive.get("response"):
            payloads.append(
                CompanionMessageEventPayload(
                    message_id=_clip(str(reactive.get("inquiryId") or f"ans_{answer_record or 'live'}"), 128),
                    parts=[TextPart(text=_clip(str(reactive["response"]), 16_000))],
                )
            )
    return payloads
