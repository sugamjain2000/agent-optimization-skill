"""Internal BiDi-to-provider-ingress adapter.

BiDi responses are already inside the authenticated, call-bound media path;
they are deliberately not represented as Pub/Sub push DTOs. This adapter adds
only server-owned correlation and stable internal delivery identity before the
accepted normalizer and durable commit service.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Literal

from companion_gateway.events.models import Speaker
from companion_gateway.media.provider_stream import NormalizedBidiResponse
from companion_gateway.provider_events.application import ProviderEventApplication
from companion_gateway.provider_events.models import InternalBidiProviderDelivery

_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_CONVERSATION = re.compile(
    rf"^projects/{_SEGMENT}/locations/[a-z0-9][a-z0-9-]{{0,62}}/conversations/{_SEGMENT}$"
)
_MESSAGE_TAIL = re.compile(rf"^{_SEGMENT}$")
_MAX_RESPONSE_BYTES = 1_048_576
_MAX_DEPTH = 32
_MAX_NODES = 20_000
_MAX_KEY_LENGTH = 1_024


class BidiProviderResponseError(RuntimeError):
    """Typed, redacted rejection of an internal provider response."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"provider BiDi response error: {code}")


def _canonical(value: object) -> str:
    try:
        encoded = json.dumps(
            value,
            allow_nan=False,
            ensure_ascii=True,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise BidiProviderResponseError("BIDI_PROVIDER_RESPONSE_INVALID") from None
    if len(encoded.encode("utf-8")) > _MAX_RESPONSE_BYTES:
        raise BidiProviderResponseError("BIDI_PROVIDER_RESPONSE_TOO_LARGE")
    return encoded


def _validate_shape(value: dict[str, Any]) -> None:
    pending: list[tuple[object, int]] = [(value, 1)]
    nodes = 0
    while pending:
        current, depth = pending.pop()
        nodes += 1
        if nodes > _MAX_NODES or depth > _MAX_DEPTH:
            raise BidiProviderResponseError("BIDI_PROVIDER_RESPONSE_INVALID")
        if isinstance(current, dict):
            if any(not isinstance(key, str) or len(key) > _MAX_KEY_LENGTH for key in current):
                raise BidiProviderResponseError("BIDI_PROVIDER_RESPONSE_INVALID")
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)


def _bounded(value: dict[str, Any]) -> tuple[dict[str, Any], str]:
    _validate_shape(value)
    canonical = _canonical(value)
    detached = json.loads(canonical)
    assert isinstance(detached, dict)
    return detached, canonical


def _delivery(
    *,
    kind: Literal["conversation", "suggestion"],
    payload: dict[str, Any],
    canonical: str,
) -> InternalBidiProviderDelivery:
    digest = hashlib.sha256(f"{kind}\0{canonical}".encode()).hexdigest()[:48]
    return InternalBidiProviderDelivery(
        kind=kind,
        delivery_id=f"bidi-{kind}-{digest}",
        payload=payload,
    )


class BidiProviderEventAdapter:
    """Route one call-bound BiDi response into the shared durable services."""

    def __init__(self, *, application: ProviderEventApplication) -> None:
        self.application = application

    async def ingest(
        self,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        participant_role: Literal["caller", "agent"],
        response: NormalizedBidiResponse,
    ) -> str | None:
        if _CONVERSATION.fullmatch(provider_conversation_name) is None:
            raise BidiProviderResponseError("BIDI_PROVIDER_RESOURCE_MISMATCH")

        conversation_delivery: InternalBidiProviderDelivery | None = None
        if response.message is not None:
            message, _message_canonical = _bounded(response.message)
            name = message.get("name")
            prefix = f"{provider_conversation_name}/messages/"
            tail = name[len(prefix) :] if isinstance(name, str) and name.startswith(prefix) else ""
            if not tail or _MESSAGE_TAIL.fullmatch(tail) is None or name != f"{prefix}{tail}":
                raise BidiProviderResponseError("BIDI_PROVIDER_RESOURCE_MISMATCH")
            payload = {
                "conversation": provider_conversation_name,
                "type": "NEW_MESSAGE",
                "message": message,
            }
            conversation_delivery = _delivery(
                kind="conversation",
                payload=payload,
                canonical=_canonical(payload),
            )

        suggestion_delivery: InternalBidiProviderDelivery | None = None
        if response.suggestion_payload is not None:
            suggestion, _suggestion_canonical = _bounded(response.suggestion_payload)
            supplied_conversation = suggestion.get("conversation")
            if supplied_conversation not in {None, provider_conversation_name}:
                raise BidiProviderResponseError("BIDI_PROVIDER_RESOURCE_MISMATCH")
            payload = {**suggestion, "conversation": provider_conversation_name}
            suggestion_delivery = _delivery(
                kind="suggestion",
                payload=payload,
                canonical=_canonical(payload),
            )

        recognition = response.recognition
        transcript_message_id: str | None = None
        if recognition is not None:
            text = recognition.text.strip()
            if not text or len(text) > 4_000:
                raise BidiProviderResponseError("BIDI_PROVIDER_RESPONSE_INVALID")
            if recognition.is_final:
                author_role: Speaker = "end_user" if participant_role == "caller" else "human_agent"
                transcript_message_id = await self.application.ingest_bidi_transcript(
                    application_conversation_id=application_conversation_id,
                    provider_conversation_name=provider_conversation_name,
                    author_role=author_role,
                    text=text,
                    stream_generation=recognition.stream_generation,
                    call_end_sample_index=recognition.call_end_sample_index,
                    overlap_replayed=recognition.from_rotation_overlap,
                )

        if conversation_delivery is not None:
            await self.application.ingest_bidi(
                conversation_delivery,
                application_conversation_id=application_conversation_id,
            )
        if suggestion_delivery is not None:
            await self.application.ingest_bidi(
                suggestion_delivery,
                application_conversation_id=application_conversation_id,
            )
        return transcript_message_id


__all__ = ["BidiProviderEventAdapter", "BidiProviderResponseError"]
