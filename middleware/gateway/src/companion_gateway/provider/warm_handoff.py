"""Warm handoff transcript seeding and HUMAN_ASSIST_STAGE transition helpers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from companion_gateway.provider.tts_tags import strip_tts_inline_tags

if TYPE_CHECKING:
    from companion_gateway.provider.dialogflow import DialogflowClient


@dataclass(frozen=True, slots=True)
class WarmHandoffTurn:
    role: Literal["USER", "AGENT", "END_USER", "AUTOMATED_AGENT"]
    text: str
    timestamp: str | None = None
    language_code: str = "en-US"


@dataclass(frozen=True, slots=True)
class WarmHandoffContext:
    va_turns: list[WarmHandoffTurn] = field(default_factory=list)
    context_references: dict[str, str] = field(default_factory=dict)
    summary: str = ""


def format_consolidated_va_transcript(
    turns: Sequence[WarmHandoffTurn],
    *,
    summary: str = "",
) -> str:
    """Format VA transcript turns (plus optional handoff note) into a consolidated AUTOMATED_AGENT message."""
    lines = ["Virtual Agent Handoff Transcript:"]
    cleaned_summary = strip_tts_inline_tags(summary).strip()
    if cleaned_summary:
        lines.append(f"[Virtual Agent Handoff Note]: {cleaned_summary}")
    for turn in turns:
        text = strip_tts_inline_tags(turn.text).strip()
        if not text:
            continue
        speaker = "Customer" if turn.role in ("USER", "END_USER") else "Virtual Agent"
        lines.append(f"{speaker}: {text}")
    return "\n".join(lines)


def build_warm_handoff_batch_messages(
    turns: Sequence[WarmHandoffTurn],
    *,
    end_user_participant_name: str,
    va_participant_name: str,
    consolidate: bool = True,
    base_time: datetime | None = None,
    summary: str = "",
) -> list[dict[str, Any]]:
    """Build single-message payloads for warm handoff seeding.

    When ``consolidate=True``, collapses all turns (and optional ``summary``) into
    a single ``AUTOMATED_AGENT`` message. When ``consolidate=False``, emits one
    message dict per turn with strictly monotonically increasing ``sendTime``
    timestamps (+2s per turn).
    """
    valid_turns = [
        WarmHandoffTurn(
            role=t.role,
            text=strip_tts_inline_tags(t.text).strip(),
            timestamp=t.timestamp,
        )
        for t in turns
        if strip_tts_inline_tags(t.text).strip()
    ]
    cleaned_summary = strip_tts_inline_tags(summary).strip()
    if not valid_turns and not cleaned_summary:
        return []
    t0 = base_time or (datetime.now(UTC) - timedelta(seconds=2 * len(valid_turns) + 5))
    if consolidate:
        send_time = (
            valid_turns[-1].timestamp
            if valid_turns and valid_turns[-1].timestamp
            else t0.isoformat().replace("+00:00", "Z")
        )
        return [
            {
                "content": format_consolidated_va_transcript(valid_turns, summary=cleaned_summary),
                "languageCode": "en-US",
                "participant": va_participant_name,
                "participantRole": "AUTOMATED_AGENT",
                "sendTime": send_time,
            }
        ]

    messages: list[dict[str, Any]] = []
    offset_idx = 0
    if cleaned_summary:
        messages.append(
            {
                "content": f"[Virtual Agent Handoff Note]: {cleaned_summary}",
                "languageCode": "en-US",
                "participant": va_participant_name,
                "participantRole": "AUTOMATED_AGENT",
                "sendTime": t0.isoformat().replace("+00:00", "Z"),
            }
        )
        offset_idx = 1
    for idx, turn in enumerate(valid_turns):
        is_user = turn.role in ("USER", "END_USER")
        send_time = turn.timestamp or (
            (t0 + timedelta(seconds=2 * (idx + offset_idx))).isoformat().replace("+00:00", "Z")
        )
        messages.append(
            {
                "content": turn.text,
                "languageCode": "en-US",
                "participant": end_user_participant_name if is_user else va_participant_name,
                "participantRole": "END_USER" if is_user else "AUTOMATED_AGENT",
                "sendTime": send_time,
            }
        )
    return messages


async def execute_seed_warm_handoff(
    client: DialogflowClient,
    conversation_name: str,
    handoff: WarmHandoffContext,
    *,
    end_user_participant_name: str,
    human_agent_participant_name: str | None = None,
    va_participant_name: str | None = None,
    consolidate: bool = True,
    base_time: datetime | None = None,
    summary: str = "",
) -> dict[str, Any]:
    """Seed VA transcript + context references and transition to HUMAN_ASSIST_STAGE."""
    client._require_bound_conversation(conversation_name)
    client._require_bound_participant(end_user_participant_name)

    if va_participant_name is None:
        va_created = await client.create_participant(conversation_name, "AUTOMATED_AGENT")
        va_participant_name = str(va_created["name"])
    else:
        client._require_bound_participant(va_participant_name)

    effective_summary = summary or handoff.summary
    messages = build_warm_handoff_batch_messages(
        handoff.va_turns,
        end_user_participant_name=end_user_participant_name,
        va_participant_name=va_participant_name,
        consolidate=consolidate,
        base_time=base_time,
        summary=effective_summary,
    )
    for msg in messages:
        await client._call(
            "POST",
            f"{conversation_name}/messages:batchCreate",
            {
                "requests": [
                    {
                        "parent": conversation_name,
                        "message": msg,
                    }
                ]
            },
        )

    merged_refs = dict(handoff.context_references)
    merged_refs.setdefault("X-CES-Session-Id", conversation_name)
    ctx_payload = {
        key: {
            "contextContents": [
                {
                    "content": str(val),
                    "contentFormat": "PLAIN_TEXT",
                }
            ],
            "updateMode": "OVERWRITE",
        }
        for key, val in merged_refs.items()
        if str(val).strip()
    }
    if ctx_payload and handoff.context_references:
        await client._call(
            "POST",
            f"{conversation_name}:ingestContextReferences",
            {"contextReferences": ctx_payload},
        )

    await client._call(
        "PATCH",
        conversation_name,
        {"conversationStage": "HUMAN_ASSIST_STAGE"},
        params={"updateMask": "conversationStage"},
    )

    if human_agent_participant_name is None:
        ha_created = await client.create_participant(conversation_name, "HUMAN_AGENT")
        human_agent_participant_name = str(ha_created["name"])
    else:
        client._require_bound_participant(human_agent_participant_name)

    analyze_resp = await client._call(
        "POST",
        f"{human_agent_participant_name}:analyzeContent",
        {
            "eventInput": {
                "name": "human_agent_assigned",
                "languageCode": "en-US",
            }
        },
    )
    return {
        "conversation_name": conversation_name,
        "va_participant_name": va_participant_name,
        "human_agent_participant_name": human_agent_participant_name,
        "seeded_messages": len(messages),
        "analyze_response": analyze_resp,
    }


def normalize_warm_handoff_turns(
    va_turns: Sequence[WarmHandoffTurn | Mapping[str, Any]],
) -> list[WarmHandoffTurn]:
    normalized_turns: list[WarmHandoffTurn] = []
    for item in va_turns:
        if isinstance(item, WarmHandoffTurn):
            normalized_turns.append(item)
        elif isinstance(item, Mapping):
            raw_role = str(item.get("role") or "USER").upper()
            role: Literal["USER", "AGENT", "END_USER", "AUTOMATED_AGENT"] = (
                "USER"
                if raw_role in {"USER", "END_USER", "CUSTOMER", "CALLER"}
                else "AGENT"
            )
            text = strip_tts_inline_tags(str(item.get("text") or item.get("content") or "")).strip()
            if text:
                normalized_turns.append(
                    WarmHandoffTurn(
                        role=role,
                        text=text,
                        timestamp=str(item["timestamp"]) if item.get("timestamp") else None,
                        language_code=str(item.get("language_code") or item.get("languageCode") or "en-US"),
                    )
                )
    return normalized_turns


__all__ = [
    "WarmHandoffContext",
    "WarmHandoffTurn",
    "build_warm_handoff_batch_messages",
    "execute_seed_warm_handoff",
    "format_consolidated_va_transcript",
    "normalize_warm_handoff_turns",
]
