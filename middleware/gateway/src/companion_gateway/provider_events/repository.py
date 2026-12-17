"""Durable provider binding, correlation, and receipt transactions.

This module deliberately stops before provider normalization.  It accepts
already-normalized event appends, proves their provider identities against the
configured deployment, and commits the receipt and Agent-only browser events
in one document transaction.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol, cast

from companion_gateway.calls.models import ProviderBindingRecord
from companion_gateway.calls.provider_ingress import (
    ProviderCallStatePending,
    ProviderIngressCallPolicy,
)
from companion_gateway.events.models import (
    CompanionMessageEventPayload,
    CompanionStatusEventPayload,
    HumanMessageEventPayload,
    OperationUpdateEventPayload,
    SummaryEventPayload,
    ToolExecutionState,
)
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.models import (
    PROVIDER_INQUIRY_FAILURE_MESSAGE,
    DecodedProviderEvent,
    InternalBidiProviderDelivery,
    bidi_transcript_delivery_id,
    bidi_transcript_id,
)
from companion_gateway.provider_events.normalizer import ToolGateRecord
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"
_PROFILE_SEGMENT = r"(?!\.{1,2}$)[A-Za-z0-9_.:-]{1,128}"
_PROJECT = r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}"
_LOCATION = r"[a-z0-9][a-z0-9-]{0,62}"
_PROFILE_RE = re.compile(
    rf"^projects/(?P<project>{_PROJECT})/locations/(?P<location>{_LOCATION})/"
    rf"conversationProfiles/(?P<resource>{_PROFILE_SEGMENT})$"
)
_CONVERSATION_RE = re.compile(
    rf"^projects/(?P<project>{_PROJECT})/locations/(?P<location>{_LOCATION})/"
    rf"conversations/(?P<resource>{_SEGMENT})$"
)
_PARTICIPANT_RE = re.compile(
    rf"^(?P<conversation>projects/(?P<project>{_PROJECT})/locations/"
    rf"(?P<location>{_LOCATION})/conversations/(?P<conversation_id>{_SEGMENT}))/"
    rf"participants/(?P<resource>{_SEGMENT})$"
)
_MESSAGE_RE = re.compile(
    rf"^(?P<conversation>projects/(?P<project>{_PROJECT})/locations/"
    rf"(?P<location>{_LOCATION})/conversations/(?P<conversation_id>{_SEGMENT}))/"
    rf"messages/(?P<resource>{_SEGMENT})$"
)
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SAFE_OPERATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}$")

_BINDING_SCHEMA = "provider_binding_v1"
_MESSAGE_CORRELATION_SCHEMA = "provider_message_correlation_v2"
_TOOL_GATE_ANSWER_RECORD_SCHEMA = "provider_tool_gate_answer_record_v1"
_MAX_TOOL_GATE_RECORDS = 200
_MAX_TOOL_GATE_ANSWER_RECORD_LENGTH = 4_000
_RECEIPT_SCHEMA = "provider_event_receipt_v3"
_BIDI_TRANSCRIPT_INDEX_SCHEMA = "provider_bidi_transcript_index_v2"
_PENDING_DELIVERY_SCHEMA = "provider_pending_delivery_v1"
_SEMANTIC_DEDUP_SCHEMA = "provider_semantic_dedup_v1"
_EVENT_BATCH_LIMIT = 200
_BIDI_TRANSCRIPT_INDEX_LIMIT = 32
_BIDI_OVERLAP_DEDUP_SAMPLES = 320
# REQ 20: an authenticated delivery that still cannot be correlated after
# this window is acknowledged once, with a persisted terminal disposition.
_CORRELATION_WINDOW = timedelta(seconds=120)
# Per-conversation semantic-content index; evicts oldest-first like the tool
# gate record index so a long call cannot grow an unbounded document.
_MAX_SEMANTIC_DIGESTS = 512
# Payload fields that legitimately change across an identical-content
# redelivery (or a second generation timestamp) and therefore never take part
# in semantic identity. Everything else — ids, text, state — does.
_VOLATILE_PAYLOAD_KEYS = frozenset({"timestamp", "executedAt", "occurredAt"})

Clock = Callable[[], datetime]


def _clock() -> datetime:
    return datetime.now(tz=UTC)
_BINDING_FIELDS = frozenset(
    {
        "schema_version",
        "application_conversation_id",
        "provider_conversation_id",
        "provider_conversation_name",
        "provider_conversation_digest",
        "conversation_profile_name",
        "conversation_profile_digest",
        "agent_participant_id",
        "agent_participant_name",
        "caller_participant_id",
        "caller_participant_name",
    }
)


class ProviderCorrelationError(RuntimeError):
    """Privacy-safe durable-correlation failure."""

    retryable = False
    receipt_written = False

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(f"provider correlation error: {code}")


class ProviderCorrelationPending(ProviderCorrelationError):
    """A provider delivery must be retried after its index becomes durable."""

    retryable = True

    def __init__(self) -> None:
        super().__init__("PROVIDER_CORRELATION_PENDING")


class ProviderCorrelationConflict(ProviderCorrelationError):
    """A stable provider identity was reused for different content."""


@dataclass(frozen=True, slots=True)
class RegisteredProviderBinding:
    """Safe binding metadata; raw provider resources never leave the store."""

    application_conversation_id: str
    provider_conversation_digest: str
    conversation_profile_digest: str


@dataclass(frozen=True, slots=True)
class ProviderMessageCorrelation:
    """Safe reactive identity resolved from one exact provider message."""

    application_conversation_id: str
    provider_message_digest: str
    operation_id: str | None
    inquiry_id: str | None
    # Terminal operation disposition already emitted for this message's
    # operation, if any. Set durably on the correlation document the moment a
    # terminal ``operation.update`` commits so a redelivered duplicate — or a
    # stale provider error arriving after a successful answer — cannot emit a
    # second terminal transition. ``None`` means the operation is still open.
    resolution: Literal["completed", "failed"] | None = None


@dataclass(frozen=True, slots=True)
class ProviderEventCommitResult:
    """Committed browser records plus safe correlation for later broadcast."""

    records: tuple[StoredEventRecord, ...]
    duplicate: bool
    outcome: Literal["events", "no_op", "expired"]
    application_conversation_id: str | None
    operation_id: str | None
    inquiry_id: str | None
    transcript_message_id: str | None = None


@dataclass(frozen=True, slots=True)
class BidiTranscriptDedup:
    """Bounded evidence for one final transcript crossing a stream rotation."""

    author_role: Literal["end_user", "human_agent"]
    content_digest: str
    stream_generation: int
    call_end_sample_index: int
    overlap_replayed: bool


class KitProviderEventPlan(Protocol):
    events: tuple[EventAppend, ...]

    def apply(
        self,
        transaction: DocumentTransaction,
        records: tuple[StoredEventRecord, ...],
    ) -> None: ...


class KitProviderEventCorrelator(Protocol):
    def prepare_provider_events(
        self,
        transaction: DocumentTransaction,
        *,
        conversation_id: str,
        events: Sequence[EventAppend],
    ) -> Any: ...


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _safe_segment(value: str) -> str:
    if value in {".", ".."} or _SAFE_SEGMENT.fullmatch(value) is None:
        raise ValueError("identifier must be a safe path segment of at most 128 characters")
    return value


def _safe_operation_id(value: str, *, label: str) -> str:
    if _SAFE_OPERATION_ID.fullmatch(value) is None:
        raise ValueError(f"{label} identifier must contain 8 to 128 safe characters")
    return value


def _canonical_json_digest(value: object) -> str:
    try:
        canonical = json.dumps(
            value,
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    except (TypeError, ValueError, RecursionError):
        raise ValueError("provider event payload is not canonical JSON") from None
    return _digest(canonical)


def _stable_publish_time(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = f"{value[:-1]}+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        raise ValueError("provider event publish time is invalid") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("provider event publish time must include a timezone")
    return parsed.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _delivery_identity(event: DecodedProviderEvent | InternalBidiProviderDelivery) -> str:
    return event.message_id if isinstance(event, DecodedProviderEvent) else event.delivery_id


def _strip_volatile(value: object) -> object:
    """Project a payload for identity: volatile stamps become ``None``."""

    if isinstance(value, dict):
        return {
            key: (None if key in _VOLATILE_PAYLOAD_KEYS else _strip_volatile(item))
            for key, item in cast(dict[str, object], value).items()
        }
    if isinstance(value, list):
        return [_strip_volatile(item) for item in cast(list[object], value)]
    return value


def _canonical_event_digest(
    event: DecodedProviderEvent | InternalBidiProviderDelivery,
) -> str:
    if isinstance(event, InternalBidiProviderDelivery):
        return _canonical_json_digest(
            {
                "purpose": event.purpose,
                "kind": event.kind,
                "delivery_id": event.delivery_id,
                "payload": event.payload,
            }
        )
    return _canonical_json_digest(
        {
            "kind": event.kind,
            "message_id": event.message_id,
            "publish_time": _stable_publish_time(event.publish_time),
            "subscription": event.subscription,
            "attributes": event.attributes,
            "payload": event.payload,
        }
    )


class ProviderEventRepository:
    """Document-backed provider identity and atomic event receipt store."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        project_id: str,
        location_id: str,
        kit_events: KitProviderEventCorrelator | None = None,
        clock: Clock = _clock,
    ) -> None:
        self._backend = backend
        self._namespace = _safe_segment(namespace)
        if re.fullmatch(_PROJECT, project_id) is None or re.fullmatch(_LOCATION, location_id) is None:
            raise ValueError("provider resource configuration is invalid")
        self._project_id = project_id
        self._location_id = location_id
        self._root = f"namespaces/{self._namespace}"
        self._call_policy = ProviderIngressCallPolicy(namespace=self._namespace)
        self._kit_events = kit_events
        self._clock = clock

    def register_binding(
        self,
        *,
        application_conversation_id: str,
        conversation_profile_name: str,
        binding: ProviderBinding,
    ) -> RegisteredProviderBinding:
        """Register or reconcile the one-to-one provider conversation mapping."""

        application_id = _safe_segment(application_conversation_id)
        self._require_resource(conversation_profile_name, _PROFILE_RE)
        conversation_match = self._require_resource(binding.conversation_name, _CONVERSATION_RE)
        if conversation_match.group("resource") != binding.conversation_id:
            raise ValueError("provider resource identity is inconsistent")
        self._require_child_resource(
            binding.agent_participant_name,
            _PARTICIPANT_RE,
            binding.conversation_name,
            binding.agent_participant_id,
        )
        self._require_child_resource(
            binding.caller_participant_name,
            _PARTICIPANT_RE,
            binding.conversation_name,
            binding.caller_participant_id,
        )

        provider_digest = _digest(binding.conversation_name)
        profile_digest = _digest(conversation_profile_name)
        expected: Document = {
            "schema_version": _BINDING_SCHEMA,
            "application_conversation_id": application_id,
            "provider_conversation_id": binding.conversation_id,
            "provider_conversation_name": binding.conversation_name,
            "provider_conversation_digest": provider_digest,
            "conversation_profile_name": conversation_profile_name,
            "conversation_profile_digest": profile_digest,
            "agent_participant_id": binding.agent_participant_id,
            "agent_participant_name": binding.agent_participant_name,
            "caller_participant_id": binding.caller_participant_id,
            "caller_participant_name": binding.caller_participant_name,
        }
        provider_path = self._provider_binding_path(provider_digest)
        application_path = self._application_binding_path(application_id)

        def register(transaction: DocumentTransaction) -> None:
            provider_value = transaction.get(provider_path)
            application_value = transaction.get(application_path)
            if (provider_value is not None and provider_value != expected) or (
                application_value is not None and application_value != expected
            ):
                raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
            transaction.set(provider_path, expected)
            transaction.set(application_path, expected)

        self._backend.run_transaction(register)
        return RegisteredProviderBinding(
            application_conversation_id=application_id,
            provider_conversation_digest=provider_digest,
            conversation_profile_digest=profile_digest,
        )

    def resolve_binding(self, application_conversation_id: str) -> ProviderBinding:
        """Resolve one server-owned provider binding for an internal adapter.

        Raw resources remain inside backend composition and are never part of
        a browser request or response.
        """

        application_id = _safe_segment(application_conversation_id)

        def resolve(transaction: DocumentTransaction) -> ProviderBinding:
            application_value = transaction.get(self._application_binding_path(application_id))
            if application_value is None:
                raise ProviderCorrelationPending()
            provider_name = application_value.get("provider_conversation_name")
            if not isinstance(provider_name, str):
                raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
            provider_value = transaction.get(self._provider_binding_path(_digest(provider_name)))
            self._require_binding_documents(
                provider_value,
                application_value,
                application_id=application_id,
                provider_conversation_name=provider_name,
            )
            assert provider_value is not None
            return ProviderBinding(
                conversation_id=self._stored_string(provider_value, "provider_conversation_id"),
                conversation_name=provider_name,
                agent_participant_id=self._stored_string(provider_value, "agent_participant_id"),
                agent_participant_name=self._stored_string(provider_value, "agent_participant_name"),
                caller_participant_id=self._stored_string(provider_value, "caller_participant_id"),
                caller_participant_name=self._stored_string(provider_value, "caller_participant_name"),
            )

        return self._backend.run_transaction(resolve)

    def register_message_correlation(
        self,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        provider_message_name: str,
        operation_id: str | None,
        inquiry_id: str | None,
        resolution: Literal["completed", "failed"] | None = None,
        preserve_existing: bool = False,
    ) -> ProviderMessageCorrelation:
        """Bind one provider message to an optional reactive operation.

        Ordinary human messages deliberately have neither an operation nor an
        inquiry. A reactive inquiry always belongs to an exact operation.
        ``resolution`` records a terminal operation disposition already
        decided at registration time — the inline-error path registers
        ``"failed"`` so the pushed twin of that error can never re-fail or
        resurrect the operation.
        """

        application_id = _safe_segment(application_conversation_id)
        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        self._require_child_resource(
            provider_message_name,
            _MESSAGE_RE,
            provider_conversation_name,
        )
        if operation_id is None and inquiry_id is not None:
            raise ValueError("inquiry requires an operation")
        if resolution is not None and operation_id is None:
            raise ValueError("a terminal resolution requires an operation")
        if resolution not in {None, "completed", "failed"}:
            raise ValueError("message correlation resolution is invalid")
        operation = _safe_operation_id(operation_id, label="operation") if operation_id is not None else None
        inquiry = _safe_operation_id(inquiry_id, label="inquiry") if inquiry_id is not None else None
        provider_digest = _digest(provider_conversation_name)
        message_digest = _digest(provider_message_name)
        expected: Document = {
            "schema_version": _MESSAGE_CORRELATION_SCHEMA,
            "application_conversation_id": application_id,
            "provider_conversation_name": provider_conversation_name,
            "provider_message_name": provider_message_name,
            "provider_message_digest": message_digest,
            "operation_id": operation,
            "inquiry_id": inquiry,
            "resolution": resolution,
        }
        message_path = self._message_correlation_path(message_digest)

        def register(transaction: DocumentTransaction) -> ProviderMessageCorrelation:
            provider_binding = transaction.get(self._provider_binding_path(provider_digest))
            application_binding = transaction.get(self._application_binding_path(application_id))
            existing = transaction.get(message_path)
            self._require_binding_documents(
                provider_binding,
                application_binding,
                application_id=application_id,
                provider_conversation_name=provider_conversation_name,
            )
            if existing is not None:
                if preserve_existing:
                    resolved = self._read_message_correlation(
                        existing,
                        application_id=application_id,
                        provider_conversation_name=provider_conversation_name,
                        provider_message_name=provider_message_name,
                        provider_message_digest=message_digest,
                    )
                    assert resolved is not None
                    return resolved
                stored_resolution = existing.get("resolution")
                if (
                    {key: value for key, value in existing.items() if key != "resolution"}
                    != {key: value for key, value in expected.items() if key != "resolution"}
                    or stored_resolution not in {None, "completed", "failed"}
                    or (
                        stored_resolution is not None
                        and resolution is not None
                        and stored_resolution != resolution
                    )
                ):
                    raise ProviderCorrelationConflict("PROVIDER_MESSAGE_CORRELATION_CONFLICT")
                # Terminal resolution is monotonic: a stored terminal
                # disposition survives a plain re-registration, and a new one
                # is recorded only where none existed.
                merged = {
                    **existing,
                    "resolution": resolution if resolution is not None else stored_resolution,
                }
                if merged != existing:
                    transaction.set(message_path, merged)
                resolved = self._read_message_correlation(
                    merged,
                    application_id=application_id,
                    provider_conversation_name=provider_conversation_name,
                    provider_message_name=provider_message_name,
                    provider_message_digest=message_digest,
                )
                assert resolved is not None
                return resolved
            transaction.set(message_path, expected)
            return ProviderMessageCorrelation(
                application_conversation_id=application_id,
                provider_message_digest=message_digest,
                operation_id=operation,
                inquiry_id=inquiry,
                resolution=resolution,
            )

        return self._backend.run_transaction(register)

    def register_tool_gate_answer_records(
        self,
        *,
        provider_conversation_name: str,
        answer_records: Mapping[str, ToolGateRecord],
    ) -> None:
        """Persist execution_id -> ToolGateRecord for the kit gate (C6).

        Keyed by the same digest the browser is handed as
        ``ToolExecutionRecordPayload.execution_id``, scoped to the call bound
        to this provider conversation. Never read by anything that forwards
        to a browser response.
        """

        if not answer_records:
            return
        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        provider_digest = _digest(provider_conversation_name)

        def register(transaction: DocumentTransaction) -> None:
            provider_value = transaction.get(self._provider_binding_path(provider_digest))
            application_id = self._application_id_from_binding(
                provider_value,
                provider_conversation_name=provider_conversation_name,
            )
            path = self._tool_gate_path(application_id)
            existing = transaction.get(path)
            records: dict[str, dict[str, Any]] = {}
            if existing is not None and existing.get("schema_version") == _TOOL_GATE_ANSWER_RECORD_SCHEMA:
                stored = existing.get("records")
                if isinstance(stored, dict):
                    records = {
                        key: value
                        for key, value in stored.items()
                        if isinstance(key, str) and isinstance(value, dict)
                    }
            for execution_id, record in answer_records.items():
                if (
                    not isinstance(execution_id, str)
                    or not 1 <= len(execution_id) <= 128
                    or not record.answer_record
                    or len(record.answer_record) > _MAX_TOOL_GATE_ANSWER_RECORD_LENGTH
                ):
                    raise ValueError("invalid tool gate answer record")
                existing_record = records.get(execution_id)
                if existing_record is not None:
                    existing_state = existing_record.get("state")
                    if existing_state in {"COMPLETED", "FAILED", "CANCELLED"}:
                        continue
                    if existing_state == "RUNNING" and record.state in {"NEEDS_CONFIRMATION", "TRIGGERED"}:
                        continue
                    if existing_state == "TRIGGERED" and record.state == "NEEDS_CONFIRMATION":
                        continue
                records[execution_id] = {
                    "answer_record": record.answer_record,
                    "display_name": record.display_name,
                    "tool": record.tool,
                    "action": record.action,
                    "state": record.state,
                    "input_parameters": {
                        key: value
                        for key, value in record.input_parameters.items()
                        if isinstance(key, str) and isinstance(value, str)
                    },
                }
            if len(records) > _MAX_TOOL_GATE_RECORDS:
                # Oldest-first eviction keeps this bounded across a long call
                # without an unbounded per-call document.
                overflow = len(records) - _MAX_TOOL_GATE_RECORDS
                for stale_key in list(records)[:overflow]:
                    del records[stale_key]
            transaction.set(
                path,
                {"schema_version": _TOOL_GATE_ANSWER_RECORD_SCHEMA, "records": records},
            )

        self._backend.run_transaction(register)

    def resolve_tool_gate_answer_record(
        self,
        *,
        application_conversation_id: str,
        execution_id: str,
    ) -> ToolGateRecord | None:
        """Look up one tool_call_id's provider identity, scoped to the call."""

        application_id = _safe_segment(application_conversation_id)
        path = self._tool_gate_path(application_id)

        def resolve(transaction: DocumentTransaction) -> ToolGateRecord | None:
            value = transaction.get(path)
            if value is None or value.get("schema_version") != _TOOL_GATE_ANSWER_RECORD_SCHEMA:
                return None
            records = value.get("records")
            if not isinstance(records, dict):
                return None
            stored = records.get(execution_id)
            if not isinstance(stored, dict):
                return None
            answer_record = stored.get("answer_record")
            if not isinstance(answer_record, str) or not answer_record:
                return None
            display_name = stored.get("display_name")
            tool = stored.get("tool")
            action = stored.get("action")
            raw_parameters = stored.get("input_parameters")
            input_parameters = (
                {
                    key: value
                    for key, value in raw_parameters.items()
                    if isinstance(key, str) and isinstance(value, str)
                }
                if isinstance(raw_parameters, dict)
                else {}
            )
            return ToolGateRecord(
                answer_record=answer_record,
                display_name=display_name if isinstance(display_name, str) else "Companion tool",
                tool=tool if isinstance(tool, str) else "",
                action=action if isinstance(action, str) else "",
                input_parameters=input_parameters,
                state=(
                    cast(ToolExecutionState, stored["state"])
                    if stored.get("state")
                    in {"TRIGGERED", "RUNNING", "NEEDS_CONFIRMATION", "COMPLETED", "FAILED", "CANCELLED"}
                    else None
                ),
            )

        return self._backend.run_transaction(resolve)

    def commit(
        self,
        event: DecodedProviderEvent,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
        events: Sequence[EventAppend],
    ) -> ProviderEventCommitResult:
        """Atomically persist one provider receipt and its normalized events.

        A missing exact binding or latest-message correlation raises before the
        receipt write, allowing Pub/Sub to retry without losing the delivery.
        """

        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        if latest_message_name is not None:
            self._require_child_resource(
                latest_message_name,
                _MESSAGE_RE,
                provider_conversation_name,
            )
        pending = tuple(events)
        if not 1 <= len(pending) <= _EVENT_BATCH_LIMIT:
            raise ValueError(f"event batch must contain between 1 and {_EVENT_BATCH_LIMIT} entries")

        return self._commit(
            event,
            provider_conversation_name=provider_conversation_name,
            latest_message_name=latest_message_name,
            events=pending,
        )

    def commit_no_op(
        self,
        event: DecodedProviderEvent,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
    ) -> ProviderEventCommitResult:
        """Persist a correlated receipt that deliberately emitted no events.

        This is separate from :meth:`commit` so an empty event list cannot be
        mistaken for an interrupted append. The receipt records the explicit
        no-op outcome and an empty sequence list.
        """

        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        if latest_message_name is not None:
            self._require_child_resource(
                latest_message_name,
                _MESSAGE_RE,
                provider_conversation_name,
            )
        return self._commit(
            event,
            provider_conversation_name=provider_conversation_name,
            latest_message_name=latest_message_name,
            events=(),
        )

    def commit_ingress(
        self,
        event: DecodedProviderEvent,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
        events: Sequence[EventAppend],
    ) -> ProviderEventCommitResult:
        """Commit provider ingress with durable call state in the transaction."""

        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        if latest_message_name is not None:
            self._require_child_resource(
                latest_message_name,
                _MESSAGE_RE,
                provider_conversation_name,
            )
        pending = tuple(events)
        if not 1 <= len(pending) <= _EVENT_BATCH_LIMIT:
            raise ValueError(f"event batch must contain between 1 and {_EVENT_BATCH_LIMIT} entries")
        return self._commit(
            event,
            provider_conversation_name=provider_conversation_name,
            latest_message_name=latest_message_name,
            events=pending,
            enforce_call_policy=True,
        )

    def commit_ingress_no_op(
        self,
        event: DecodedProviderEvent,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
    ) -> ProviderEventCommitResult:
        """Commit a normalized no-op under the same durable call policy."""

        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        if latest_message_name is not None:
            self._require_child_resource(
                latest_message_name,
                _MESSAGE_RE,
                provider_conversation_name,
            )
        return self._commit(
            event,
            provider_conversation_name=provider_conversation_name,
            latest_message_name=latest_message_name,
            events=(),
            enforce_call_policy=True,
        )

    def commit_internal_bidi(
        self,
        event: InternalBidiProviderDelivery,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        latest_message_name: str | None,
        events: Sequence[EventAppend],
        transcript_dedup: BidiTranscriptDedup | None = None,
    ) -> ProviderEventCommitResult:
        """Commit one server-derived BiDi assistance delivery."""

        self._require_resource(provider_conversation_name, _CONVERSATION_RE)
        expected_application_id = _safe_segment(application_conversation_id)
        if latest_message_name is not None:
            self._require_child_resource(
                latest_message_name,
                _MESSAGE_RE,
                provider_conversation_name,
            )
        pending = tuple(events)
        if len(pending) > _EVENT_BATCH_LIMIT:
            raise ValueError(f"event batch cannot exceed {_EVENT_BATCH_LIMIT} entries")
        if transcript_dedup is not None:
            if latest_message_name is not None:
                raise ValueError("BiDi transcript cannot claim provider message correlation")
            self._validate_bidi_transcript(
                event=event,
                application_id=expected_application_id,
                events=pending,
                dedup=transcript_dedup,
            )
        elif event.kind == "transcript":
            raise ValueError("BiDi transcript deduplication evidence is missing")
        return self._commit(
            event,
            provider_conversation_name=provider_conversation_name,
            latest_message_name=latest_message_name,
            events=pending,
            enforce_call_policy=True,
            preserve_event_audiences=transcript_dedup is not None,
            transcript_dedup=transcript_dedup,
            expected_application_id=expected_application_id,
        )

    def _commit(
        self,
        event: DecodedProviderEvent | InternalBidiProviderDelivery,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
        events: tuple[EventAppend, ...],
        enforce_call_policy: bool = False,
        preserve_event_audiences: bool = False,
        transcript_dedup: BidiTranscriptDedup | None = None,
        expected_application_id: str | None = None,
    ) -> ProviderEventCommitResult:
        """Commit one prevalidated event or no-op delivery."""

        decoded_event_digest = _canonical_event_digest(event)
        delivery_id = _delivery_identity(event)
        provider_digest = _digest(provider_conversation_name)
        message_digest = _digest(latest_message_name) if latest_message_name is not None else None
        receipt_path = self._receipt_path(_digest(delivery_id))
        message_path = (
            self._message_correlation_path(message_digest) if message_digest is not None else None
        )
        semantic_path = (
            self._bidi_transcript_index_path(_digest(f"{provider_digest}\0{transcript_dedup.author_role}"))
            if transcript_dedup is not None
            else None
        )
        if transcript_dedup is not None:
            self._validate_bidi_dedup(transcript_dedup)

        def persist(transaction: DocumentTransaction) -> ProviderEventCommitResult:
            provider_binding = transaction.get(self._provider_binding_path(provider_digest))
            application_id = self._application_id_from_binding(
                provider_binding,
                provider_conversation_name=provider_conversation_name,
            )
            if expected_application_id is not None and application_id != expected_application_id:
                raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
            application_binding = transaction.get(self._application_binding_path(application_id))
            receipt = transaction.get(receipt_path)
            message_value = transaction.get(message_path) if message_path is not None else None
            semantic_value = transaction.get(semantic_path) if semantic_path is not None else None
            dedup_value = transaction.get(self._semantic_dedup_path(application_id))

            self._require_binding_documents(
                provider_binding,
                application_binding,
                application_id=application_id,
                provider_conversation_name=provider_conversation_name,
            )
            if receipt is not None:
                return self._duplicate_result(
                    receipt,
                    kind=event.kind,
                    message_id=delivery_id,
                    decoded_event_digest=decoded_event_digest,
                    provider_conversation_digest=provider_digest,
                    provider_message_digest=message_digest,
                    application_conversation_id=application_id,
                    events=events,
                    transcript_delivery=transcript_dedup is not None,
                )
            semantic_entries = self._read_bidi_semantic_entries(
                semantic_value,
                application_id=application_id,
                dedup=transcript_dedup,
            )
            overlap_entry = (
                next(
                    (
                        entry
                        for entry in reversed(semantic_entries)
                        if (entry["call_end_sample_index"] == transcript_dedup.call_end_sample_index)
                        or (
                            abs(entry["stream_generation"] - transcript_dedup.stream_generation) == 1
                            and abs(entry["call_end_sample_index"] - transcript_dedup.call_end_sample_index)
                            <= _BIDI_OVERLAP_DEDUP_SAMPLES
                            and (entry["overlap_replayed"] or transcript_dedup.overlap_replayed)
                        )
                    ),
                    None,
                )
                if transcript_dedup is not None
                else None
            )
            logical_message_id = cast(str, overlap_entry["message_id"]) if overlap_entry is not None else None
            effective_events = self._bidi_transcript_events(
                events,
                overlap_entry=overlap_entry,
                logical_message_id=logical_message_id,
                dedup=transcript_dedup,
            )
            transcript_message_id = (
                logical_message_id or cast(HumanMessageEventPayload, events[0].payload).message_id
                if transcript_dedup is not None
                else None
            )
            disposition = (
                self._call_policy.classify(
                    transaction,
                    application_conversation_id=application_id,
                    expected_provider_binding=self._provider_binding_record(provider_binding),
                    events=events,
                )
                if enforce_call_policy
                else "accept"
            )
            if disposition == "retry_later":
                raise ProviderCallStatePending()
            if disposition == "drop_terminal":
                terminal_receipt: Document = {
                    "schema_version": _RECEIPT_SCHEMA,
                    "kind": event.kind,
                    "message_id": delivery_id,
                    "decoded_event_digest": decoded_event_digest,
                    "provider_conversation_digest": provider_digest,
                    "provider_message_digest": message_digest,
                    "application_conversation_id": application_id,
                    "operation_id": None,
                    "inquiry_id": None,
                    "outcome": "no_op",
                    "event_count": 0,
                    "source_event_count": 0,
                    "kit_event_count": 0,
                }
                if transcript_message_id is not None:
                    terminal_receipt["transcript_message_id"] = transcript_message_id
                transaction.set(receipt_path, {**terminal_receipt, "event_sequences": []})
                return ProviderEventCommitResult(
                    records=(),
                    duplicate=False,
                    outcome="no_op",
                    application_conversation_id=application_id,
                    operation_id=None,
                    inquiry_id=None,
                    transcript_message_id=transcript_message_id,
                )
            correlation = self._read_message_correlation(
                message_value,
                application_id=application_id,
                provider_conversation_name=provider_conversation_name,
                provider_message_name=latest_message_name,
                provider_message_digest=message_digest,
            )
            correlated_events = self._correlated_events(effective_events, correlation)
            # REQ 18: the semantic duplicate decision lives in the same
            # transaction as the append and the receipt. Identity excludes the
            # Pub/Sub delivery id, so identical content under a new message id
            # appends nothing — including a second ``gate.pending``.
            seen_digests = self._read_semantic_dedup(dedup_value, application_id=application_id)
            committed_events, fresh_digests = self._deduplicate_committed(
                correlated_events,
                seen=seen_digests,
                anchor_digest=message_digest or provider_digest,
            )
            source_event_count = len(committed_events)
            kit_plan = (
                cast(
                    KitProviderEventPlan,
                    self._kit_events.prepare_provider_events(
                        transaction,
                        conversation_id=application_id,
                        events=committed_events,
                    ),
                )
                if self._kit_events is not None and committed_events
                else None
            )
            if kit_plan is not None:
                committed_events = kit_plan.events
            outcome: Literal["events", "no_op"] = "events" if committed_events else "no_op"
            expected_receipt: Document = {
                "schema_version": _RECEIPT_SCHEMA,
                "kind": event.kind,
                "message_id": delivery_id,
                "decoded_event_digest": decoded_event_digest,
                "provider_conversation_digest": provider_digest,
                "provider_message_digest": message_digest,
                "application_conversation_id": application_id,
                "operation_id": correlation.operation_id if correlation is not None else None,
                "inquiry_id": correlation.inquiry_id if correlation is not None else None,
                "outcome": outcome,
                "event_count": len(committed_events),
                "source_event_count": source_event_count,
                "kit_event_count": len(committed_events) - source_event_count,
            }
            if transcript_message_id is not None:
                expected_receipt["transcript_message_id"] = transcript_message_id
            records: tuple[StoredEventRecord, ...] = ()
            if outcome == "events":
                agent_events = (
                    committed_events
                    if preserve_event_audiences
                    else tuple(
                        EventAppend(
                            kind=value.kind,
                            payload=value.payload,
                            visible_to=frozenset({"agent"}),
                        )
                        for value in committed_events
                    )
                )
                event_repository = FirestoreEventRepository(
                    self._backend,
                    namespace=self._namespace,
                    conversation_id=application_id,
                )
                records = event_repository.append_many_in_transaction(transaction, agent_events)
                if kit_plan is not None:
                    kit_plan.apply(transaction, records)
            if fresh_digests:
                transaction.set(
                    self._semantic_dedup_path(application_id),
                    {
                        "schema_version": _SEMANTIC_DEDUP_SCHEMA,
                        "application_conversation_id": application_id,
                        "digests": [*seen_digests, *fresh_digests][-_MAX_SEMANTIC_DIGESTS:],
                    },
                )
            if (
                correlation is not None
                and correlation.resolution is None
                and correlation.operation_id is not None
                and message_path is not None
                and message_value is not None
            ):
                # Record the terminal disposition this commit emitted so a
                # redelivery — or a late error after a successful answer — can
                # never emit a second terminal operation update (REQ 19).
                terminal_states = [
                    event.payload.state
                    for event in committed_events
                    if isinstance(event.payload, OperationUpdateEventPayload)
                    and event.payload.operation_id == correlation.operation_id
                    and event.payload.state in {"completed", "failed"}
                ]
                if terminal_states:
                    transaction.set(
                        message_path,
                        {**message_value, "resolution": terminal_states[-1]},
                    )
            if transcript_dedup is not None and semantic_path is not None:
                transcript_payload = cast(HumanMessageEventPayload, events[0].payload)
                self._write_bidi_semantic_entry(
                    transaction,
                    path=semantic_path,
                    entries=semantic_entries,
                    application_id=application_id,
                    message_id=logical_message_id or transcript_payload.message_id,
                    dedup=transcript_dedup,
                )
            transaction.set(
                receipt_path,
                {
                    **expected_receipt,
                    "event_sequences": [record.sequence for record in records],
                },
            )
            return ProviderEventCommitResult(
                records=records,
                duplicate=False,
                outcome=outcome,
                application_conversation_id=application_id,
                operation_id=correlation.operation_id if correlation is not None else None,
                inquiry_id=correlation.inquiry_id if correlation is not None else None,
                transcript_message_id=transcript_message_id,
            )

        try:
            return self._backend.run_transaction(persist)
        except ProviderCorrelationPending:
            if not isinstance(event, DecodedProviderEvent):
                raise
            settled = self._settle_pending_delivery(
                event,
                provider_conversation_name=provider_conversation_name,
                latest_message_name=latest_message_name,
                decoded_event_digest=decoded_event_digest,
            )
            if settled is None:
                raise
            return settled

    def _settle_pending_delivery(
        self,
        event: DecodedProviderEvent,
        *,
        provider_conversation_name: str,
        latest_message_name: str | None,
        decoded_event_digest: str,
    ) -> ProviderEventCommitResult | None:
        """Bound the retry window for a delivery that cannot yet correlate.

        REQ 20: the first-seen timestamp is durable, so a redelivery with the
        same delivery identity never restarts the clock and a restart cannot
        forget it. Before expiry this returns ``None`` and the caller keeps
        the existing retry outcome; at expiry it atomically deletes the
        pending marker, writes the terminal ``expired`` receipt, and appends
        one safe audit status when a bound conversation exists to carry it.
        Storage failures propagate — a drop is never acknowledged without its
        persisted disposition.
        """

        delivery_id = event.message_id
        provider_digest = _digest(provider_conversation_name)
        message_digest = _digest(latest_message_name) if latest_message_name is not None else None
        receipt_path = self._receipt_path(_digest(delivery_id))
        pending_path = self._pending_delivery_path(_digest(delivery_id))
        provider_binding_path = self._provider_binding_path(provider_digest)
        message_path = (
            self._message_correlation_path(message_digest) if message_digest is not None else None
        )

        def settle(transaction: DocumentTransaction) -> ProviderEventCommitResult | None:
            receipt = transaction.get(receipt_path)
            provider_binding = transaction.get(provider_binding_path)
            pending_value = transaction.get(pending_path)
            message_value = transaction.get(message_path) if message_path is not None else None

            # Re-verify whether the delivery still cannot correlate; a binding
            # or registration that landed between attempts wins immediately.
            application_id: str | None = None
            still_pending = False
            try:
                application_id = self._application_id_from_binding(
                    provider_binding,
                    provider_conversation_name=provider_conversation_name,
                )
            except ProviderCorrelationPending:
                still_pending = True
            if application_id is not None:
                application_binding = transaction.get(
                    self._application_binding_path(application_id)
                )
                self._require_binding_documents(
                    provider_binding,
                    application_binding,
                    application_id=application_id,
                    provider_conversation_name=provider_conversation_name,
                )
                if message_path is not None:
                    try:
                        self._read_message_correlation(
                            message_value,
                            application_id=application_id,
                            provider_conversation_name=provider_conversation_name,
                            provider_message_name=latest_message_name,
                            provider_message_digest=message_digest,
                        )
                    except ProviderCorrelationPending:
                        still_pending = True
            if not still_pending:
                # Correlation inputs are now durable; the caller's retry will
                # commit through the normal path.
                return None
            if receipt is not None:
                return self._duplicate_result(
                    receipt,
                    kind=event.kind,
                    message_id=delivery_id,
                    decoded_event_digest=decoded_event_digest,
                    provider_conversation_digest=provider_digest,
                    provider_message_digest=message_digest,
                    application_conversation_id=application_id,
                    events=(),
                )
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("provider event clock must include a timezone")
            if pending_value is None:
                transaction.set(
                    pending_path,
                    {
                        "schema_version": _PENDING_DELIVERY_SCHEMA,
                        "delivery_digest": _digest(delivery_id),
                        "decoded_event_digest": decoded_event_digest,
                        "provider_conversation_digest": provider_digest,
                        "provider_message_digest": message_digest,
                        "first_seen_at": now.isoformat(),
                    },
                )
                return None
            first_seen_at = self._read_pending_delivery(
                pending_value,
                delivery_id=delivery_id,
                decoded_event_digest=decoded_event_digest,
                provider_conversation_digest=provider_digest,
                provider_message_digest=message_digest,
            )
            if now - first_seen_at < _CORRELATION_WINDOW:
                return None

            records: tuple[StoredEventRecord, ...] = ()
            if application_id is not None:
                # One safe audit entry — the only record a dropped delivery
                # ever leaves — so the seat can see Agent Assist content for
                # this call expired unmatched rather than vanishing silently.
                event_repository = FirestoreEventRepository(
                    self._backend,
                    namespace=self._namespace,
                    conversation_id=application_id,
                    clock=lambda: now,
                )
                records = event_repository.append_many_in_transaction(
                    transaction,
                    (
                        EventAppend(
                            kind="companion.surface.upsert",
                            payload=CompanionStatusEventPayload(
                                stage="correlation",
                                state="unavailable",
                                code="PROVIDER_ANCHOR_EXPIRED",
                                message="Agent Assist delivery could not be matched to this call.",
                            ),
                            visible_to=frozenset({"agent"}),
                        ),
                    ),
                )
            transaction.delete(pending_path)
            transaction.set(
                receipt_path,
                {
                    "schema_version": _RECEIPT_SCHEMA,
                    "kind": event.kind,
                    "message_id": delivery_id,
                    "decoded_event_digest": decoded_event_digest,
                    "provider_conversation_digest": provider_digest,
                    "provider_message_digest": message_digest,
                    "application_conversation_id": application_id,
                    "operation_id": None,
                    "inquiry_id": None,
                    "outcome": "expired",
                    "event_count": len(records),
                    "source_event_count": 0,
                    "kit_event_count": len(records),
                    "event_sequences": [record.sequence for record in records],
                },
            )
            return ProviderEventCommitResult(
                records=records,
                duplicate=False,
                outcome="expired",
                application_conversation_id=application_id,
                operation_id=None,
                inquiry_id=None,
            )

        return self._backend.run_transaction(settle)

    @classmethod
    def _provider_binding_record(cls, value: Document | None) -> ProviderBindingRecord:
        if value is None:
            raise ProviderCorrelationPending()
        try:
            return ProviderBindingRecord(
                conversation_id=cls._stored_string(value, "provider_conversation_id"),
                conversation_name=cls._stored_string(value, "provider_conversation_name"),
                agent_participant_id=cls._stored_string(value, "agent_participant_id"),
                agent_participant_name=cls._stored_string(value, "agent_participant_name"),
                caller_participant_id=cls._stored_string(value, "caller_participant_id"),
                caller_participant_name=cls._stored_string(value, "caller_participant_name"),
            )
        except ValueError:
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT") from None

    def _duplicate_result(
        self,
        receipt: Document,
        *,
        kind: str,
        message_id: str,
        decoded_event_digest: str,
        provider_conversation_digest: str,
        provider_message_digest: str | None,
        application_conversation_id: str | None,
        events: tuple[EventAppend, ...],
        transcript_delivery: bool = False,
    ) -> ProviderEventCommitResult:
        stable_expected: Document = {
            "schema_version": _RECEIPT_SCHEMA,
            "kind": kind,
            "message_id": message_id,
            "decoded_event_digest": decoded_event_digest,
            "provider_conversation_digest": provider_conversation_digest,
            "provider_message_digest": provider_message_digest,
            "application_conversation_id": application_conversation_id,
        }
        if any(receipt.get(key) != value for key, value in stable_expected.items()):
            raise ProviderCorrelationConflict("PROVIDER_RECEIPT_CONFLICT")
        outcome = receipt.get("outcome")
        event_count = receipt.get("event_count")
        source_event_count = receipt.get("source_event_count")
        kit_event_count = receipt.get("kit_event_count")
        sequences = receipt.get("event_sequences")
        operation_id = receipt.get("operation_id")
        inquiry_id = receipt.get("inquiry_id")
        transcript_message_id = receipt.get("transcript_message_id")
        valid_sequences = isinstance(sequences, list) and not any(
            isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 1
            for sequence in sequences
        )
        contiguous_sequences = (
            valid_sequences
            and isinstance(sequences, list)
            and (not sequences or sequences == list(range(sequences[0], sequences[0] + len(sequences))))
        )
        sequence_count = len(sequences) if isinstance(sequences, list) else -1
        try:
            operation = (
                _safe_operation_id(operation_id, label="operation") if isinstance(operation_id, str) else None
            )
            inquiry = _safe_operation_id(inquiry_id, label="inquiry") if isinstance(inquiry_id, str) else None
        except ValueError:
            raise ProviderCorrelationConflict("PROVIDER_RECEIPT_CONFLICT") from None
        duplicate_correlation = (
            ProviderMessageCorrelation(
                application_conversation_id=application_conversation_id,
                provider_message_digest=provider_message_digest,
                operation_id=operation,
                inquiry_id=inquiry,
            )
            if provider_message_digest is not None and application_conversation_id is not None
            else None
        )
        expected_event_count = len(self._correlated_events(events, duplicate_correlation))
        kit_completion_allowed = self._kit_events is not None and any(
            isinstance(event.payload, SummaryEventPayload) for event in events
        )
        receipt_fields = {
            *stable_expected,
            "operation_id",
            "inquiry_id",
            "outcome",
            "event_count",
            "source_event_count",
            "kit_event_count",
            "event_sequences",
        }
        if transcript_delivery:
            receipt_fields.add("transcript_message_id")
        if outcome == "expired":
            # A terminal correlation-expiry receipt: no source events, at most
            # the one audit entry, and never a transcript or operation link.
            if (
                set(receipt) != receipt_fields
                or operation_id is not None
                or inquiry_id is not None
                or transcript_message_id is not None
                or isinstance(event_count, bool)
                or not isinstance(event_count, int)
                or event_count not in {0, 1}
                or source_event_count != 0
                or kit_event_count != event_count
                or not contiguous_sequences
                or sequence_count != event_count
            ):
                raise ProviderCorrelationConflict("PROVIDER_RECEIPT_CONFLICT")
        elif (
            set(receipt) != receipt_fields
            or (operation_id is not None and not isinstance(operation_id, str))
            or (inquiry_id is not None and not isinstance(inquiry_id, str))
            or (operation is None and inquiry is not None)
            or (
                transcript_delivery
                and (
                    not isinstance(transcript_message_id, str)
                    or _SAFE_OPERATION_ID.fullmatch(transcript_message_id) is None
                )
            )
            or isinstance(event_count, bool)
            or not isinstance(event_count, int)
            or isinstance(source_event_count, bool)
            or not isinstance(source_event_count, int)
            # Semantic dedup (REQ 18) may have suppressed some or all of the
            # correlated events on the first commit; the stored count is the
            # actually-appended count, bounded by the fresh recomputation.
            or source_event_count < 0
            or source_event_count > expected_event_count
            or isinstance(kit_event_count, bool)
            or not isinstance(kit_event_count, int)
            or kit_event_count not in ({0, 1} if kit_completion_allowed else {0})
            or event_count != source_event_count + kit_event_count
            or not contiguous_sequences
            or (outcome == "events" and (event_count < 1 or sequence_count != event_count))
            or (outcome == "no_op" and (event_count != 0 or sequences != []))
            or outcome not in {"events", "no_op"}
        ):
            raise ProviderCorrelationConflict("PROVIDER_RECEIPT_CONFLICT")
        return ProviderEventCommitResult(
            records=(),
            duplicate=True,
            outcome=outcome,
            application_conversation_id=application_conversation_id,
            operation_id=operation,
            inquiry_id=inquiry,
            transcript_message_id=(cast(str, transcript_message_id) if transcript_delivery else None),
        )

    @staticmethod
    def _bidi_transcript_events(
        events: tuple[EventAppend, ...],
        *,
        overlap_entry: dict[str, Any] | None,
        logical_message_id: str | None,
        dedup: BidiTranscriptDedup | None,
    ) -> tuple[EventAppend, ...]:
        if dedup is None or overlap_entry is None:
            return events
        if overlap_entry["content_digest"] == dedup.content_digest:
            return ()
        if logical_message_id is None:
            raise ProviderCorrelationConflict("PROVIDER_BIDI_TRANSCRIPT_INDEX_CONFLICT")
        source = events[0]
        payload = cast(HumanMessageEventPayload, source.payload)
        return (
            EventAppend(
                kind=source.kind,
                payload=payload.model_copy(update={"message_id": logical_message_id}),
                visible_to=source.visible_to,
            ),
        )

    @staticmethod
    def _read_bidi_semantic_entries(
        value: Document | None,
        *,
        application_id: str,
        dedup: BidiTranscriptDedup | None,
    ) -> list[dict[str, Any]]:
        if dedup is None:
            if value is not None:
                raise ProviderCorrelationConflict("PROVIDER_BIDI_TRANSCRIPT_INDEX_CONFLICT")
            return []
        if value is None:
            return []
        entries = value.get("entries")
        if (
            set(value)
            != {
                "schema_version",
                "application_conversation_id",
                "author_role",
                "entries",
            }
            or value.get("schema_version") != _BIDI_TRANSCRIPT_INDEX_SCHEMA
            or value.get("application_conversation_id") != application_id
            or value.get("author_role") != dedup.author_role
            or not isinstance(entries, list)
            or len(entries) > _BIDI_TRANSCRIPT_INDEX_LIMIT
        ):
            raise ProviderCorrelationConflict("PROVIDER_BIDI_TRANSCRIPT_INDEX_CONFLICT")
        checked: list[dict[str, Any]] = []
        for entry in entries:
            if (
                not isinstance(entry, dict)
                or set(entry)
                != {
                    "message_id",
                    "content_digest",
                    "stream_generation",
                    "call_end_sample_index",
                    "overlap_replayed",
                }
                or not isinstance(entry.get("message_id"), str)
                or _SAFE_OPERATION_ID.fullmatch(cast(str, entry["message_id"])) is None
                or not isinstance(entry.get("content_digest"), str)
                or re.fullmatch(r"[0-9a-f]{64}", cast(str, entry["content_digest"])) is None
                or isinstance(entry.get("stream_generation"), bool)
                or not isinstance(entry.get("stream_generation"), int)
                or not 0 <= cast(int, entry["stream_generation"]) <= 1_000_000
                or isinstance(entry.get("call_end_sample_index"), bool)
                or not isinstance(entry.get("call_end_sample_index"), int)
                or not 0 <= cast(int, entry["call_end_sample_index"]) <= 1_382_400_000
                or not isinstance(entry.get("overlap_replayed"), bool)
            ):
                raise ProviderCorrelationConflict("PROVIDER_BIDI_TRANSCRIPT_INDEX_CONFLICT")
            checked.append(entry)
        return checked

    @staticmethod
    def _write_bidi_semantic_entry(
        transaction: DocumentTransaction,
        *,
        path: str,
        entries: list[dict[str, Any]],
        application_id: str,
        message_id: str,
        dedup: BidiTranscriptDedup,
    ) -> None:
        appended = [
            *entries,
            {
                "message_id": message_id,
                "content_digest": dedup.content_digest,
                "stream_generation": dedup.stream_generation,
                "call_end_sample_index": dedup.call_end_sample_index,
                "overlap_replayed": dedup.overlap_replayed,
            },
        ][-_BIDI_TRANSCRIPT_INDEX_LIMIT:]
        transaction.set(
            path,
            {
                "schema_version": _BIDI_TRANSCRIPT_INDEX_SCHEMA,
                "application_conversation_id": application_id,
                "author_role": dedup.author_role,
                "entries": appended,
            },
        )

    @staticmethod
    def _validate_bidi_dedup(value: BidiTranscriptDedup) -> None:
        if (
            value.author_role not in {"end_user", "human_agent"}
            or len(value.content_digest) != 64
            or re.fullmatch(r"[0-9a-f]{64}", value.content_digest) is None
            or isinstance(value.stream_generation, bool)
            or not 0 <= value.stream_generation <= 1_000_000
            or isinstance(value.call_end_sample_index, bool)
            or not 0 <= value.call_end_sample_index <= 1_382_400_000
        ):
            raise ValueError("BiDi transcript deduplication evidence is invalid")

    @staticmethod
    def _validate_bidi_transcript(
        *,
        event: InternalBidiProviderDelivery,
        application_id: str,
        events: tuple[EventAppend, ...],
        dedup: BidiTranscriptDedup,
    ) -> None:
        if len(events) != 1:
            raise ValueError("BiDi transcript must contain exactly one event")
        append = events[0]
        payload = append.payload
        expected_message_id = bidi_transcript_id(
            application_id,
            dedup.author_role,
            dedup.call_end_sample_index,
        )
        expected_delivery_id = bidi_transcript_delivery_id(
            application_id,
            dedup.author_role,
            dedup.stream_generation,
            dedup.call_end_sample_index,
            dedup.content_digest,
        )
        if (
            event.kind != "transcript"
            or event.delivery_id != expected_delivery_id
            or append.kind != "message.upsert"
            or not isinstance(payload, HumanMessageEventPayload)
            or payload.message_id != expected_message_id
            or payload.author_role != dedup.author_role
            or _digest(payload.text.strip()) != dedup.content_digest
            or append.visible_to != frozenset({"caller", "agent"})
        ):
            raise ValueError("BiDi transcript evidence does not match its event")

    def _require_resource(
        self,
        value: str,
        pattern: re.Pattern[str],
    ) -> re.Match[str]:
        match = pattern.fullmatch(value)
        if (
            match is None
            or match.group("project") != self._project_id
            or match.group("location") != self._location_id
        ):
            raise ValueError("provider resource does not match configured project and location")
        return match

    def _require_child_resource(
        self,
        value: str,
        pattern: re.Pattern[str],
        conversation_name: str,
        resource_id: str | None = None,
    ) -> re.Match[str]:
        match = self._require_resource(value, pattern)
        if match.group("conversation") != conversation_name or (
            resource_id is not None and match.group("resource") != resource_id
        ):
            raise ValueError("provider resource does not belong to the bound conversation")
        return match

    def _provider_binding_path(self, provider_digest: str) -> str:
        return f"{self._root}/providerConversationBindings/{provider_digest}"

    def _application_binding_path(self, application_id: str) -> str:
        return f"{self._root}/conversations/{application_id}/providerBinding/current"

    def _tool_gate_path(self, application_id: str) -> str:
        return f"{self._root}/conversations/{application_id}/toolGateAnswerRecords/current"

    def _message_correlation_path(self, message_digest: str) -> str:
        return f"{self._root}/providerMessageCorrelations/{message_digest}"

    def _receipt_path(self, receipt_digest: str) -> str:
        return f"{self._root}/providerEventReceipts/{receipt_digest}"

    def _bidi_transcript_index_path(self, semantic_digest: str) -> str:
        return f"{self._root}/providerBidiTranscriptIndexes/{semantic_digest}"

    def _pending_delivery_path(self, delivery_digest: str) -> str:
        return f"{self._root}/providerPendingDeliveries/{delivery_digest}"

    def discard_pending_delivery(
        self, event: DecodedProviderEvent | InternalBidiProviderDelivery
    ) -> None:
        """Drop the pending-correlation marker for a delivery acknowledged obsolete.

        The application's ephemeral authority decides a delivery can never
        correlate once no live call remains; the durable first-seen marker the
        settle path may have written for it must not survive that decision.
        Absent markers delete as no-ops.
        """

        path = self._pending_delivery_path(_digest(_delivery_identity(event)))
        self._backend.run_transaction(lambda transaction: transaction.delete(path))

    def _semantic_dedup_path(self, application_id: str) -> str:
        return f"{self._root}/conversations/{application_id}/providerSemanticDedup/current"

    @staticmethod
    def _read_pending_delivery(
        value: Document,
        *,
        delivery_id: str,
        decoded_event_digest: str,
        provider_conversation_digest: str,
        provider_message_digest: str | None,
    ) -> datetime:
        """Validate the durable first-seen marker; never trusts a raw payload."""

        first_seen = value.get("first_seen_at")
        try:
            parsed = datetime.fromisoformat(first_seen) if isinstance(first_seen, str) else None
        except ValueError:
            parsed = None
        if (
            set(value)
            != {
                "schema_version",
                "delivery_digest",
                "decoded_event_digest",
                "provider_conversation_digest",
                "provider_message_digest",
                "first_seen_at",
            }
            or value.get("schema_version") != _PENDING_DELIVERY_SCHEMA
            or value.get("delivery_digest") != _digest(delivery_id)
            or value.get("decoded_event_digest") != decoded_event_digest
            or value.get("provider_conversation_digest") != provider_conversation_digest
            or value.get("provider_message_digest") != provider_message_digest
            or parsed is None
            or parsed.tzinfo is None
            or parsed.utcoffset() is None
        ):
            raise ProviderCorrelationConflict("PROVIDER_PENDING_DELIVERY_CONFLICT")
        return parsed

    @staticmethod
    def _read_semantic_dedup(value: Document | None, *, application_id: str) -> list[str]:
        """The committed content digests for one conversation, oldest first."""

        if value is None:
            return []
        digests = value.get("digests")
        if (
            set(value) != {"schema_version", "application_conversation_id", "digests"}
            or value.get("schema_version") != _SEMANTIC_DEDUP_SCHEMA
            or value.get("application_conversation_id") != application_id
            or not isinstance(digests, list)
            or len(digests) > _MAX_SEMANTIC_DIGESTS
            or any(
                not isinstance(digest, str) or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                for digest in digests
            )
        ):
            raise ProviderCorrelationConflict("PROVIDER_SEMANTIC_DEDUP_CONFLICT")
        return list(cast(list[str], digests))

    @staticmethod
    def _semantic_event_digest(anchor_digest: str, event: EventAppend) -> str:
        """Content identity: anchor + kind + payload minus volatile fields.

        The anchor is the provider message digest (or conversation digest for
        unanchored deliveries), so identical text on a different conversational
        context is never a duplicate while a redelivered copy under a new
        Pub/Sub message id always is (REQ 18).
        """

        projected = _strip_volatile(event.payload.model_dump(mode="json", by_alias=True))
        return _canonical_json_digest(
            {"anchor": anchor_digest, "kind": event.kind, "payload": projected}
        )

    def _deduplicate_committed(
        self,
        events: tuple[EventAppend, ...],
        *,
        seen: list[str],
        anchor_digest: str,
    ) -> tuple[tuple[EventAppend, ...], list[str]]:
        """Drop events whose semantic identity already committed."""

        local_seen = set(seen)
        kept: list[EventAppend] = []
        fresh: list[str] = []
        for event in events:
            digest = self._semantic_event_digest(anchor_digest, event)
            if digest in local_seen:
                continue
            local_seen.add(digest)
            kept.append(event)
            fresh.append(digest)
        return tuple(kept), fresh

    def _application_id_from_binding(
        self,
        value: Document | None,
        *,
        provider_conversation_name: str,
    ) -> str:
        if value is None:
            raise ProviderCorrelationPending()
        application_id = value.get("application_conversation_id")
        if not isinstance(application_id, str):
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
        try:
            safe_application_id = _safe_segment(application_id)
        except ValueError:
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT") from None
        self._validate_binding_document(
            value,
            application_id=safe_application_id,
            provider_conversation_name=provider_conversation_name,
        )
        return safe_application_id

    def _require_binding_documents(
        self,
        provider_value: Document | None,
        application_value: Document | None,
        *,
        application_id: str,
        provider_conversation_name: str,
    ) -> None:
        if provider_value is None or application_value is None:
            raise ProviderCorrelationPending()
        if provider_value != application_value:
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
        self._validate_binding_document(
            provider_value,
            application_id=application_id,
            provider_conversation_name=provider_conversation_name,
        )
        self._validate_binding_document(
            application_value,
            application_id=application_id,
            provider_conversation_name=provider_conversation_name,
        )

    def _validate_binding_document(
        self,
        value: Document,
        *,
        application_id: str,
        provider_conversation_name: str,
    ) -> None:
        if set(value) != _BINDING_FIELDS:
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")
        try:
            stored_application_id = self._stored_string(value, "application_conversation_id")
            conversation_id = self._stored_string(value, "provider_conversation_id")
            conversation_name = self._stored_string(value, "provider_conversation_name")
            conversation_digest = self._stored_string(value, "provider_conversation_digest")
            profile_name = self._stored_string(value, "conversation_profile_name")
            profile_digest = self._stored_string(value, "conversation_profile_digest")
            agent_id = self._stored_string(value, "agent_participant_id")
            agent_name = self._stored_string(value, "agent_participant_name")
            caller_id = self._stored_string(value, "caller_participant_id")
            caller_name = self._stored_string(value, "caller_participant_name")
            conversation_match = self._require_resource(conversation_name, _CONVERSATION_RE)
            self._require_resource(profile_name, _PROFILE_RE)
            self._require_child_resource(
                agent_name,
                _PARTICIPANT_RE,
                conversation_name,
                agent_id,
            )
            self._require_child_resource(
                caller_name,
                _PARTICIPANT_RE,
                conversation_name,
                caller_id,
            )
            _safe_segment(stored_application_id)
        except ValueError:
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT") from None
        if (
            value.get("schema_version") != _BINDING_SCHEMA
            or stored_application_id != application_id
            or conversation_name != provider_conversation_name
            or conversation_match.group("resource") != conversation_id
            or conversation_digest != _digest(conversation_name)
            or profile_digest != _digest(profile_name)
        ):
            raise ProviderCorrelationConflict("PROVIDER_BINDING_CONFLICT")

    @staticmethod
    def _stored_string(value: Document, key: str) -> str:
        stored = value.get(key)
        if not isinstance(stored, str):
            raise ValueError("stored provider binding field is invalid")
        return stored

    @staticmethod
    def _correlated_events(
        events: tuple[EventAppend, ...],
        correlation: ProviderMessageCorrelation | None,
    ) -> tuple[EventAppend, ...]:
        """Apply only the exact durable message-to-operation association.

        A provider ``error`` result under a registered message anchor fails
        that exact operation with the fixed safe message (REQ 19); a recorded
        terminal ``resolution`` suppresses every later terminal update so a
        redelivered error cannot overturn a completed answer — or repeat a
        failure the inline path already committed.
        """

        operation_id = correlation.operation_id if correlation is not None else None
        resolved = correlation.resolution if correlation is not None else None
        companion_messages = sum(isinstance(event.payload, CompanionMessageEventPayload) for event in events)
        if operation_id is not None and companion_messages > 1:
            raise ProviderCorrelationConflict("PROVIDER_EVENT_CORRELATION_CONFLICT")
        provider_reported_error = any(
            isinstance(event.payload, CompanionStatusEventPayload) and event.payload.state == "failed"
            for event in events
        )

        correlated: list[EventAppend] = []
        answered = False
        for event in events:
            if not isinstance(event.payload, CompanionMessageEventPayload):
                correlated.append(event)
                continue
            if operation_id is None:
                continue
            if event.payload.operation_id not in {None, operation_id}:
                raise ProviderCorrelationConflict("PROVIDER_EVENT_CORRELATION_CONFLICT")
            answered = True
            correlated.append(
                EventAppend(
                    kind=event.kind,
                    payload=event.payload.model_copy(update={"operation_id": operation_id}),
                    visible_to=event.visible_to,
                )
            )
            if resolved is None:
                correlated.append(
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=operation_id,
                            state="completed",
                        ),
                        visible_to=event.visible_to,
                    )
                )
        if operation_id is not None and resolved is None and not answered and provider_reported_error:
            correlated.append(
                EventAppend(
                    kind="operation.update",
                    payload=OperationUpdateEventPayload(
                        operation_id=operation_id,
                        state="failed",
                        error_message=PROVIDER_INQUIRY_FAILURE_MESSAGE,
                    ),
                    visible_to=frozenset({"agent"}),
                )
            )
        if len(correlated) > _EVENT_BATCH_LIMIT:
            raise ValueError("correlated event batch exceeds the supported limit")
        return tuple(correlated)

    @staticmethod
    def _read_message_correlation(
        value: Document | None,
        *,
        application_id: str,
        provider_conversation_name: str,
        provider_message_name: str | None,
        provider_message_digest: str | None,
    ) -> ProviderMessageCorrelation | None:
        if provider_message_name is None:
            return None
        if value is None or provider_message_digest is None:
            raise ProviderCorrelationPending()
        operation_id = value.get("operation_id")
        inquiry_id = value.get("inquiry_id")
        resolution = value.get("resolution")
        if (
            value.get("schema_version") != _MESSAGE_CORRELATION_SCHEMA
            or value.get("application_conversation_id") != application_id
            or value.get("provider_conversation_name") != provider_conversation_name
            or value.get("provider_message_name") != provider_message_name
            or value.get("provider_message_digest") != provider_message_digest
            or (operation_id is not None and not isinstance(operation_id, str))
            or (inquiry_id is not None and not isinstance(inquiry_id, str))
            or (operation_id is None and inquiry_id is not None)
            or resolution not in {None, "completed", "failed"}
            or (resolution is not None and operation_id is None)
        ):
            raise ProviderCorrelationConflict("PROVIDER_MESSAGE_CORRELATION_CONFLICT")
        try:
            operation = (
                _safe_operation_id(operation_id, label="operation") if isinstance(operation_id, str) else None
            )
            inquiry = _safe_operation_id(inquiry_id, label="inquiry") if isinstance(inquiry_id, str) else None
        except ValueError:
            raise ProviderCorrelationConflict("PROVIDER_MESSAGE_CORRELATION_CONFLICT") from None
        return ProviderMessageCorrelation(
            application_conversation_id=application_id,
            provider_message_digest=provider_message_digest,
            operation_id=operation,
            inquiry_id=inquiry,
            resolution=resolution,
        )
