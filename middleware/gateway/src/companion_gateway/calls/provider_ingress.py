"""Commit-time call-state policy for authenticated provider delivery."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from pydantic import ValidationError

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.events.models import CompanionStatusEventPayload, SummaryEventPayload
from companion_gateway.runtime.documents import DocumentTransaction
from companion_gateway.runtime.firestore_events import EventAppend

ProviderIngressDisposition = Literal["accept", "retry_later", "drop_terminal"]

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SAFE_CALL_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}$")


class ProviderCallStatePending(RuntimeError):
    """The provider delivery must retry after call readiness is durable."""

    retryable = True
    receipt_written = False

    def __init__(self) -> None:
        super().__init__("provider call state is not ready")


class ProviderCallStateConflict(RuntimeError):
    """Durable call state is absent, malformed, or internally inconsistent."""

    retryable = True
    receipt_written = False

    def __init__(self) -> None:
        super().__init__("provider call state is invalid")


class ProviderIngressCallPolicy:
    """Classify one normalized delivery from call state in its write transaction.

    The application conversation identity comes from the mutually validated
    provider binding. Provider payloads and browser input cannot select the
    call document. Reading that document in the receipt/event transaction
    makes a concurrent terminal write contend and forces one serialized winner.
    """

    def __init__(self, *, namespace: str) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid provider call-policy namespace")
        self._lifecycle_root = f"namespaces/{namespace}/components/callLifecycle"
        self._calls_root = f"{self._lifecycle_root}/calls"

    def classify(
        self,
        transaction: DocumentTransaction,
        *,
        application_conversation_id: str,
        expected_provider_binding: ProviderBindingRecord,
        events: Sequence[EventAppend],
    ) -> ProviderIngressDisposition:
        if _SAFE_CALL_ID.fullmatch(application_conversation_id) is None:
            raise ProviderCallStateConflict()
        value = transaction.get(f"{self._calls_root}/{application_conversation_id}")
        if value is None:
            raise ProviderCallStatePending()
        try:
            call = CallRecord.model_validate(value)
        except (TypeError, ValueError, ValidationError):
            raise ProviderCallStateConflict() from None
        if call.id != application_conversation_id:
            raise ProviderCallStateConflict()

        if call.state in {"declined", "expired", "failed"} or (
            call.terminal_intent is not None and call.state != "complete"
        ):
            return "drop_terminal"
        if call.state == "complete":
            if (
                call.terminal_intent is not None
                and call.terminal_intent.reason == "end"
                and events
                and all(self._is_post_call_summary(event) for event in events)
            ):
                self._require_provider_binding(call, expected_provider_binding)
                return "accept"
            return "drop_terminal"
        if (
            call.terminal_intent is None
            and call.provider_setup_state == "ready"
            and call.state in {"connecting", "active", "reconnecting"}
        ):
            self._require_provider_binding(call, expected_provider_binding)
            room_value = transaction.get(f"{self._lifecycle_root}/state/room")
            presence_value = transaction.get(f"{self._lifecycle_root}/state/agentPresence")
            try:
                room = RoomLifecycleRecord.model_validate(room_value)
            except (TypeError, ValueError, ValidationError):
                raise ProviderCallStateConflict() from None
            if (
                room.active_call_id != call.id
                or room.room_slug != call.room_slug
                or room.room_generation != call.room_generation
            ):
                raise ProviderCallStateConflict()
            if call.owner_kind == "paired":
                try:
                    presence = AgentPresenceRecord.model_validate(presence_value)
                except (TypeError, ValueError, ValidationError):
                    raise ProviderCallStateConflict() from None
                if (
                    presence.agent_session_id != call.agent_session_id
                    or presence.room_slug != call.room_slug
                    or presence.room_generation != call.room_generation
                    or presence.state != "active"
                    or presence.reserved_call_id != call.id
                ):
                    raise ProviderCallStateConflict()
            return "accept"
        return "retry_later"

    @staticmethod
    def _require_provider_binding(
        call: CallRecord,
        expected: ProviderBindingRecord,
    ) -> None:
        if call.provider_setup_state != "ready" or call.provider_binding != expected:
            raise ProviderCallStateConflict()

    @staticmethod
    def _is_post_call_summary(event: EventAppend) -> bool:
        payload = event.payload
        return isinstance(payload, SummaryEventPayload) or (
            isinstance(payload, CompanionStatusEventPayload) and payload.stage == "summary"
        )


__all__ = [
    "ProviderCallStateConflict",
    "ProviderCallStatePending",
    "ProviderIngressCallPolicy",
    "ProviderIngressDisposition",
]
