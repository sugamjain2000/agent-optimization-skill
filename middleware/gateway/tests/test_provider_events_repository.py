"""Durable provider correlation and receipt tests over the document adapter."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TypeVar

import pytest

from companion_gateway.events.models import CompanionStatusEventPayload, HumanMessageEventPayload
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.provider_events.repository import (
    ProviderCorrelationConflict,
    ProviderCorrelationPending,
    ProviderEventRepository,
)
from companion_gateway.runtime.documents import Document, DocumentTransaction, InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository

NAMESPACE = "demo"
PROJECT = "neutral-project"
LOCATION = "us-central1"
APP_CONVERSATION = "call_0001"
PROFILE = "projects/neutral-project/locations/us-central1/conversationProfiles/neutral-profile"
PROVIDER_CONVERSATION = "projects/neutral-project/locations/us-central1/conversations/provider-conversation"
AGENT_PARTICIPANT = f"{PROVIDER_CONVERSATION}/participants/human-agent"
CALLER_PARTICIPANT = f"{PROVIDER_CONVERSATION}/participants/end-user"
MESSAGE_ONE = f"{PROVIDER_CONVERSATION}/messages/provider-message-one"
MESSAGE_TWO = f"{PROVIDER_CONVERSATION}/messages/provider-message-two"
T = TypeVar("T")


class _FailingReceiptTransaction:
    """Fail after event writes to prove the outer transaction rolls them back."""

    def __init__(self, delegate: DocumentTransaction) -> None:
        self._delegate = delegate

    def get(self, path: str) -> Document | None:
        return self._delegate.get(path)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        if "/providerEventReceipts/" in path:
            raise RuntimeError("synthetic receipt write failure")
        self._delegate.set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        self._delegate.delete(path)


class _FailingReceiptBackend(InMemoryDocumentBackend):
    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        return super().run_transaction(lambda transaction: operation(_FailingReceiptTransaction(transaction)))


def _binding(
    *,
    conversation_name: str = PROVIDER_CONVERSATION,
    conversation_id: str = "provider-conversation",
) -> ProviderBinding:
    return ProviderBinding(
        conversation_id=conversation_id,
        conversation_name=conversation_name,
        agent_participant_id="human-agent",
        agent_participant_name=f"{conversation_name}/participants/human-agent",
        caller_participant_id="end-user",
        caller_participant_name=f"{conversation_name}/participants/end-user",
    )


def _repository(backend: InMemoryDocumentBackend) -> ProviderEventRepository:
    return ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
    )


def _event(
    message_id: str,
    *,
    kind: str = "suggestion",
    publish_time: str = "2026-08-29T12:00:00Z",
    subscription: str = "projects/neutral-project/subscriptions/provider-events",
    attributes: dict[str, str] | None = None,
    payload: dict[str, object] | None = None,
) -> DecodedProviderEvent:
    return DecodedProviderEvent.model_validate(
        {
            "kind": kind,
            "message_id": message_id,
            "publish_time": publish_time,
            "subscription": subscription,
            "attributes": attributes if attributes is not None else {"delivery": "push"},
            "payload": (
                payload
                if payload is not None
                else {
                    "conversation": PROVIDER_CONVERSATION,
                    "latestMessage": MESSAGE_ONE,
                    "surface": {"b": 2, "a": 1},
                }
            ),
        }
    )


def _append(label: str = "ready", *, audience: frozenset[str] | None = None) -> EventAppend:
    return EventAppend(
        "companion.surface.upsert",
        CompanionStatusEventPayload(
            stage="proactive",
            state="unavailable",
            code=f"PROVIDER_{label.upper()}",
        ),
        audience,  # type: ignore[arg-type]
    )


def _register_binding(repository: ProviderEventRepository) -> None:
    repository.register_binding(
        application_conversation_id=APP_CONVERSATION,
        conversation_profile_name=PROFILE,
        binding=_binding(),
    )


def _register_message(
    repository: ProviderEventRepository,
    provider_message_name: str = MESSAGE_ONE,
    *,
    operation_id: str | None = "operation_0001",
    inquiry_id: str | None = "inquiry_0001",
) -> None:
    repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=provider_message_name,
        operation_id=operation_id,
        inquiry_id=inquiry_id,
    )


def test_binding_is_one_to_one_idempotent_and_uses_only_hashed_provider_paths() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)

    first = repository.register_binding(
        application_conversation_id=APP_CONVERSATION,
        conversation_profile_name=PROFILE,
        binding=_binding(),
    )
    repeated = repository.register_binding(
        application_conversation_id=APP_CONVERSATION,
        conversation_profile_name=PROFILE,
        binding=_binding(),
    )

    assert first == repeated
    assert first.application_conversation_id == APP_CONVERSATION
    assert len(first.provider_conversation_digest) == 64
    assert len(first.conversation_profile_digest) == 64
    assert all(PROVIDER_CONVERSATION not in path for path in backend.dump())
    assert all(PROFILE not in path for path in backend.dump())


def test_binding_accepts_opaque_leading_hyphen_profile_segment() -> None:
    repository = _repository(InMemoryDocumentBackend())
    profile = (
        "projects/neutral-project/locations/us-central1/"
        "conversationProfiles/-opaque-profile-0001"
    )

    registered = repository.register_binding(
        application_conversation_id=APP_CONVERSATION,
        conversation_profile_name=profile,
        binding=_binding(),
    )

    assert len(registered.conversation_profile_digest) == 64


@pytest.mark.parametrize(
    "segment",
    [
        "",
        ".",
        "..",
        "profile/other",
        "profile other",
        "profile?other",
        "profile#other",
        "profile%other",
        "profile-\N{SNOWMAN}",
        "x" * 129,
    ],
)
def test_binding_rejects_invalid_opaque_profile_segment(segment: str) -> None:
    repository = _repository(InMemoryDocumentBackend())
    profile = (
        "projects/neutral-project/locations/us-central1/conversationProfiles/"
        f"{segment}"
    )

    with pytest.raises(ValueError, match="provider resource"):
        repository.register_binding(
            application_conversation_id=APP_CONVERSATION,
            conversation_profile_name=profile,
            binding=_binding(),
        )


def test_binding_keeps_strict_provider_conversation_segment() -> None:
    repository = _repository(InMemoryDocumentBackend())
    conversation = "projects/neutral-project/locations/us-central1/conversations/-provider"

    with pytest.raises(ValueError, match="provider resource"):
        repository.register_binding(
            application_conversation_id=APP_CONVERSATION,
            conversation_profile_name=PROFILE,
            binding=_binding(conversation_name=conversation, conversation_id="-provider"),
        )


def test_binding_registration_repairs_one_missing_reverse_index() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    application_path = next(path for path in backend.dump() if path.endswith("/providerBinding/current"))
    backend.delete(application_path)

    _register_binding(repository)

    assert backend.get(application_path) is not None


@pytest.mark.parametrize(
    ("application_conversation_id", "profile", "binding"),
    [
        ("call_0002", PROFILE, _binding()),
        (
            APP_CONVERSATION,
            "projects/neutral-project/locations/us-central1/conversationProfiles/other",
            _binding(),
        ),
        (
            APP_CONVERSATION,
            PROFILE,
            _binding(
                conversation_name=("projects/neutral-project/locations/us-central1/conversations/other"),
                conversation_id="other",
            ),
        ),
        (
            APP_CONVERSATION,
            PROFILE,
            replace(
                _binding(),
                agent_participant_id="different-agent",
                agent_participant_name=f"{PROVIDER_CONVERSATION}/participants/different-agent",
            ),
        ),
        (
            APP_CONVERSATION,
            PROFILE,
            replace(
                _binding(),
                caller_participant_id="different-caller",
                caller_participant_name=f"{PROVIDER_CONVERSATION}/participants/different-caller",
            ),
        ),
    ],
)
def test_binding_conflicts_and_profile_resource_drift_fail_closed(
    application_conversation_id: str,
    profile: str,
    binding: ProviderBinding,
) -> None:
    repository = _repository(InMemoryDocumentBackend())
    _register_binding(repository)

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.register_binding(
            application_conversation_id=application_conversation_id,
            conversation_profile_name=profile,
            binding=binding,
        )

    assert captured.value.code == "PROVIDER_BINDING_CONFLICT"
    assert "neutral-project" not in str(captured.value)


@pytest.mark.parametrize("corruption", ["digest", "profile", "participant"])
def test_identically_corrupted_binding_indexes_fail_closed(corruption: str) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    binding_paths = [
        path
        for path in backend.dump()
        if "/providerConversationBindings/" in path or path.endswith("/providerBinding/current")
    ]
    assert len(binding_paths) == 2
    for path in binding_paths:
        value = backend.get(path)
        assert value is not None
        if corruption == "digest":
            value["provider_conversation_digest"] = "0" * 64
        elif corruption == "profile":
            invalid_profile = "projects/other/locations/us-central1/conversationProfiles/profile"
            value["conversation_profile_name"] = invalid_profile
            value["conversation_profile_digest"] = hashlib.sha256(invalid_profile.encode()).hexdigest()
        else:
            value["agent_participant_name"] = f"{PROVIDER_CONVERSATION}/messages/not-a-participant"
        backend.set(path, value)

    with pytest.raises(ProviderCorrelationConflict) as captured:
        _register_message(repository)

    assert captured.value.code == "PROVIDER_BINDING_CONFLICT"


@pytest.mark.parametrize(
    ("profile", "binding"),
    [
        (
            "projects/other/locations/us-central1/conversationProfiles/profile",
            _binding(),
        ),
        (
            PROFILE,
            _binding(
                conversation_name="projects/other/locations/us-central1/conversations/c",
                conversation_id="c",
            ),
        ),
        (
            PROFILE,
            replace(_binding(), agent_participant_name=f"{PROVIDER_CONVERSATION}/messages/not-a-participant"),
        ),
    ],
)
def test_binding_validates_full_resources_against_configured_project_and_location(
    profile: str,
    binding: ProviderBinding,
) -> None:
    repository = _repository(InMemoryDocumentBackend())

    with pytest.raises(ValueError, match="provider resource"):
        repository.register_binding(
            application_conversation_id=APP_CONVERSATION,
            conversation_profile_name=profile,
            binding=binding,
        )


def test_message_correlation_is_stable_and_conflicts_fail_closed() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    first = repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE_ONE,
        operation_id="operation_0001",
        inquiry_id="inquiry_0001",
    )
    repeated = repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE_ONE,
        operation_id="operation_0001",
        inquiry_id="inquiry_0001",
    )

    assert first == repeated
    assert first.operation_id == "operation_0001"
    assert first.inquiry_id == "inquiry_0001"
    assert len(first.provider_message_digest) == 64
    assert all(MESSAGE_ONE not in path for path in backend.dump())

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.register_message_correlation(
            application_conversation_id=APP_CONVERSATION,
            provider_conversation_name=PROVIDER_CONVERSATION,
            provider_message_name=MESSAGE_ONE,
            operation_id="operation_0002",
            inquiry_id="inquiry_0002",
        )

    assert captured.value.code == "PROVIDER_MESSAGE_CORRELATION_CONFLICT"


def test_ordinary_message_correlation_is_stable_without_an_operation() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    first = repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE_ONE,
        operation_id=None,
        inquiry_id=None,
    )
    repeated = repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE_ONE,
        operation_id=None,
        inquiry_id=None,
    )

    assert first == repeated
    assert first.operation_id is None
    assert first.inquiry_id is None

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.register_message_correlation(
            application_conversation_id=APP_CONVERSATION,
            provider_conversation_name=PROVIDER_CONVERSATION,
            provider_message_name=MESSAGE_ONE,
            operation_id="operation_0001",
            inquiry_id="inquiry_0001",
        )
    assert captured.value.code == "PROVIDER_MESSAGE_CORRELATION_CONFLICT"


def test_inquiry_without_operation_is_rejected_before_message_index_write() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    with pytest.raises(ValueError, match="inquiry requires an operation"):
        repository.register_message_correlation(
            application_conversation_id=APP_CONVERSATION,
            provider_conversation_name=PROVIDER_CONVERSATION,
            provider_message_name=MESSAGE_ONE,
            operation_id=None,
            inquiry_id="inquiry_0001",
        )

    assert not any("providerMessageCorrelations" in path for path in backend.dump())


def test_missing_message_correlation_retries_without_receipt_then_succeeds() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    with pytest.raises(ProviderCorrelationPending) as captured:
        repository.commit(
            _event("push-0001"),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )

    assert captured.value.code == "PROVIDER_CORRELATION_PENDING"
    assert captured.value.retryable is True
    assert captured.value.receipt_written is False
    assert not any("providerEventReceipts" in path for path in backend.dump())

    _register_message(repository)
    result = repository.commit(
        _event("push-0001"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    assert result.duplicate is False
    assert result.application_conversation_id == APP_CONVERSATION
    assert result.operation_id == "operation_0001"
    assert result.inquiry_id == "inquiry_0001"
    assert [record.sequence for record in result.records] == [1]
    safe_result = repr(result)
    assert PROVIDER_CONVERSATION not in safe_result
    assert MESSAGE_ONE not in safe_result
    assert all("push-0001" not in path for path in backend.dump())


def test_missing_provider_binding_retries_without_writing_any_receipt() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)

    with pytest.raises(ProviderCorrelationPending):
        repository.commit(
            _event("push-missing-binding"),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
            events=(_append(),),
        )

    dump = backend.dump()
    assert not any("providerEventReceipts" in path for path in dump)
    assert not any("/events/" in path for path in dump)
    assert len(dump) == 1
    marker = next(iter(dump.values()))
    assert marker["schema_version"] == "provider_pending_delivery_v1"
    datetime.fromisoformat(marker["first_seen_at"])


def test_identical_content_under_a_new_delivery_id_appends_no_events() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository)
    _register_message(repository, MESSAGE_TWO)
    payload = {
        "conversation": PROVIDER_CONVERSATION,
        "latestMessage": MESSAGE_ONE,
        "surface": {"a": 1},
    }
    append = _append("ready")

    first = repository.commit(
        _event("push-semantic-one", payload=payload),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(append,),
    )
    # A different Pub/Sub delivery id carrying identical content appends
    # nothing — the semantic identity excludes the delivery identity.
    second = repository.commit(
        _event("push-semantic-two", payload=payload),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(append,),
    )
    # Identical content on a different conversational anchor is not a
    # duplicate and still commits.
    third = repository.commit(
        _event(
            "push-semantic-three",
            payload={**payload, "latestMessage": MESSAGE_TWO},
        ),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_TWO,
        events=(append,),
    )
    # Changed content under the original anchor is not a duplicate either.
    fourth = repository.commit(
        _event("push-semantic-four", payload=payload),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append("changed"),),
    )

    assert len(first.records) == 1
    assert second.records == ()
    assert second.duplicate is False
    assert second.outcome == "no_op"
    assert len(third.records) == 1
    assert len(fourth.records) == 1
    page = FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=APP_CONVERSATION,
    ).replay_page(after_sequence=0, limit=10)
    assert len(page.records) == 3


def test_pushed_provider_error_fails_the_correlated_operation_once() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository)
    error_append = EventAppend(
        "companion.surface.upsert",
        CompanionStatusEventPayload(
            stage="reactive",
            state="failed",
            code="SUGGESTION_PROVIDER_ERROR",
            message="Agent Assist could not produce a suggestion.",
        ),
        frozenset({"agent"}),
    )

    first = repository.commit(
        _event("push-error"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(error_append,),
    )

    update = next(record for record in first.records if record.envelope.kind == "operation.update")
    assert update.envelope.payload.operation_id == "operation_0001"
    assert update.envelope.payload.state == "failed"
    assert update.envelope.payload.error_message == (
        "Agent Assist could not answer this inquiry."
    )
    correlation = next(
        value
        for path, value in backend.dump().items()
        if "/providerMessageCorrelations/" in path
    )
    assert correlation["resolution"] == "failed"

    # A stale redelivery of the same error under a new delivery id cannot
    # emit a second terminal update.
    second = repository.commit(
        _event("push-error-again"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(error_append,),
    )
    assert all(record.envelope.kind != "operation.update" for record in second.records)


def test_error_registered_as_failed_never_fails_the_operation_again() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    # The inline path registers the correlation already resolved so the
    # pushed twin of the provider error can neither re-fail nor resurrect.
    _register_message(repository)
    repository.register_message_correlation(
        application_conversation_id=APP_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE_ONE,
        operation_id="operation_0001",
        inquiry_id="inquiry_0001",
        resolution="failed",
    )
    error_append = EventAppend(
        "companion.surface.upsert",
        CompanionStatusEventPayload(
            stage="reactive",
            state="failed",
            code="SUGGESTION_PROVIDER_ERROR",
        ),
        frozenset({"agent"}),
    )

    result = repository.commit(
        _event("push-error-twin"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(error_append,),
    )

    assert all(record.envelope.kind != "operation.update" for record in result.records)


def test_uncorrelatable_delivery_keeps_first_seen_then_expires_with_one_audit_record() -> None:
    backend = InMemoryDocumentBackend()
    now = [datetime(2026, 9, 16, 12, 0, tzinfo=UTC)]
    repository = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
        clock=lambda: now[0],
    )
    _register_binding(repository)
    event = _event("push-late-correlation")

    with pytest.raises(ProviderCorrelationPending):
        repository.commit(
            event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )
    marker_path = next(
        path for path in backend.dump() if "providerPendingDeliveries" in path
    )
    first_seen_at = backend.get(marker_path)["first_seen_at"]

    # Redelivery inside the window keeps the durable first-seen clock; a
    # fresh repository instance (a restart) reads the same marker.
    now[0] += timedelta(seconds=60)
    restarted = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
        clock=lambda: now[0],
    )
    with pytest.raises(ProviderCorrelationPending):
        restarted.commit(
            event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )
    assert backend.get(marker_path)["first_seen_at"] == first_seen_at
    assert not any("providerEventReceipts" in path for path in backend.dump())

    # Past the bound the delivery is acknowledged once: the marker is gone,
    # the terminal receipt is durable, and the bound conversation carries
    # exactly one safe audit event.
    now[0] += timedelta(seconds=61)
    expired = restarted.commit(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    assert expired.outcome == "expired"
    assert expired.duplicate is False
    assert expired.application_conversation_id == APP_CONVERSATION
    assert [record.envelope.payload.code for record in expired.records] == [
        "PROVIDER_ANCHOR_EXPIRED"
    ]
    dump = backend.dump()
    assert marker_path not in dump
    receipt = next(
        value for path, value in dump.items() if "providerEventReceipts" in path
    )
    assert receipt["outcome"] == "expired"
    assert receipt["event_count"] == 1

    duplicate = restarted.commit(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )
    assert duplicate.duplicate is True
    assert duplicate.records == ()


def test_expired_delivery_without_a_binding_records_no_audit_event() -> None:
    backend = InMemoryDocumentBackend()
    now = [datetime(2026, 9, 16, 12, 0, tzinfo=UTC)]
    repository = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
        clock=lambda: now[0],
    )
    event = _event("push-unbound-expiry")

    with pytest.raises(ProviderCorrelationPending):
        repository.commit(
            event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )
    now[0] += timedelta(seconds=121)
    expired = repository.commit(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    assert expired.outcome == "expired"
    assert expired.records == ()
    assert expired.application_conversation_id is None
    dump = backend.dump()
    assert not any("providerPendingDeliveries" in path for path in dump)
    assert not any("/events/" in path for path in dump)
    receipt = next(
        value for path, value in dump.items() if "providerEventReceipts" in path
    )
    assert receipt["outcome"] == "expired"
    assert receipt["event_count"] == 0


def test_duplicate_canonical_payload_is_idempotent_but_changed_content_fails_closed() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository)
    original = _event("push-duplicate")
    first = repository.commit(
        original,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )
    reordered = _event(
        "push-duplicate",
        payload={
            "surface": {"a": 1, "b": 2},
            "latestMessage": MESSAGE_ONE,
            "conversation": PROVIDER_CONVERSATION,
        },
    )
    duplicate = repository.commit(
        reordered,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append("ignored-on-duplicate"),),
    )

    assert first.duplicate is False
    assert duplicate.duplicate is True
    assert duplicate.records == ()
    assert duplicate.operation_id == "operation_0001"
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APP_CONVERSATION,
        ).latest_sequence
        == 1
    )

    changed = _event(
        "push-duplicate",
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "latestMessage": MESSAGE_ONE,
            "surface": {"a": 1, "b": 3},
        },
    )
    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.commit(
            changed,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )
    assert captured.value.code == "PROVIDER_RECEIPT_CONFLICT"


def test_no_op_receipt_is_durable_idempotent_and_cannot_masquerade_as_event_loss() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    event = _event(
        "push-no-op",
        kind="conversation",
        payload={"conversation": PROVIDER_CONVERSATION},
    )

    committed = repository.commit_no_op(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=None,
    )
    duplicate = repository.commit_no_op(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=None,
    )

    assert committed.outcome == "no_op"
    assert committed.duplicate is False
    assert committed.records == ()
    assert duplicate.outcome == "no_op"
    assert duplicate.duplicate is True
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"
    assert receipt["event_count"] == 0
    assert receipt["event_sequences"] == []

    corrupted = dict(receipt)
    corrupted["outcome"] = "events"
    receipt_path = next(path for path in backend.dump() if "providerEventReceipts" in path)
    backend.set(receipt_path, corrupted)
    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.commit_no_op(
            event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
        )
    assert captured.value.code == "PROVIDER_RECEIPT_CONFLICT"


def test_changed_no_op_delivery_conflicts_without_new_receipt_or_events() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    repository.commit_no_op(
        _event(
            "push-no-op-changed",
            kind="conversation",
            payload={"conversation": PROVIDER_CONVERSATION},
        ),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=None,
    )
    before = backend.dump()

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.commit_no_op(
            _event(
                "push-no-op-changed",
                kind="conversation",
                payload={"conversation": PROVIDER_CONVERSATION, "type": "changed"},
            ),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
        )

    assert captured.value.code == "PROVIDER_RECEIPT_CONFLICT"
    assert backend.dump() == before


def test_normal_commit_still_rejects_an_empty_event_batch() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    with pytest.raises(ValueError, match="between 1 and 200"):
        repository.commit(
            _event("push-empty-normal"),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
            events=(),
        )

    assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.parametrize(
    "mutation",
    [
        lambda receipt: receipt.update({"event_sequences": [1, 1]}),
        lambda receipt: receipt.update({"unexpected": "field"}),
    ],
    ids=["noncontiguous-sequences", "unknown-field"],
)
def test_duplicate_rejects_a_corrupt_event_receipt(
    mutation: Callable[[dict[str, object]], None],
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    event = _event("push-corrupt-receipt", payload={"conversation": PROVIDER_CONVERSATION})
    repository.commit(
        event,
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=None,
        events=(_append("first"), _append("second")),
    )
    receipt_path = next(path for path in backend.dump() if "providerEventReceipts" in path)
    receipt = backend.get(receipt_path)
    assert receipt is not None
    mutation(receipt)
    backend.set(receipt_path, receipt)

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.commit(
            event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
            events=(_append("first"), _append("second")),
        )

    assert captured.value.code == "PROVIDER_RECEIPT_CONFLICT"


@pytest.mark.parametrize(
    "changed_event",
    [
        _event("push-envelope-change", kind="conversation"),
        _event("push-envelope-change", attributes={"delivery": "retry"}),
        _event(
            "push-envelope-change",
            subscription="projects/neutral-project/subscriptions/other-events",
        ),
        _event("push-envelope-change", publish_time="2026-08-29T12:00:01Z"),
    ],
    ids=["kind", "attributes", "subscription", "publish-time"],
)
def test_duplicate_message_identity_with_changed_decoded_event_fails_closed(
    changed_event: DecodedProviderEvent,
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository)
    repository.commit(
        _event("push-envelope-change"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    with pytest.raises(ProviderCorrelationConflict) as captured:
        repository.commit(
            changed_event,
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=MESSAGE_ONE,
            events=(_append(),),
        )

    assert captured.value.code == "PROVIDER_RECEIPT_CONFLICT"


def test_equivalent_publish_time_and_reordered_objects_remain_idempotent() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository)
    repository.commit(
        _event(
            "push-canonical-envelope",
            attributes={"z": "last", "a": "first"},
        ),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    duplicate = repository.commit(
        _event(
            "push-canonical-envelope",
            publish_time="2026-08-29T12:00:00+00:00",
            attributes={"a": "first", "z": "last"},
            payload={
                "surface": {"a": 1, "b": 2},
                "latestMessage": MESSAGE_ONE,
                "conversation": PROVIDER_CONVERSATION,
            },
        ),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append(),),
    )

    assert duplicate.duplicate is True


def test_out_of_order_deliveries_commit_in_arrival_order_with_contiguous_sequences() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    _register_message(repository, MESSAGE_ONE, operation_id="operation_0001", inquiry_id="inquiry_0001")
    _register_message(repository, MESSAGE_TWO, operation_id="operation_0002", inquiry_id="inquiry_0002")

    second = repository.commit(
        _event("push-second", payload={"conversation": PROVIDER_CONVERSATION, "marker": 2}),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_TWO,
        events=(_append("second"),),
    )
    first = repository.commit(
        _event("push-first", payload={"conversation": PROVIDER_CONVERSATION, "marker": 1}),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=MESSAGE_ONE,
        events=(_append("first"), _append("first-extra")),
    )

    assert [record.sequence for record in second.records] == [1]
    assert [record.sequence for record in first.records] == [2, 3]
    assert first.operation_id == "operation_0001"


@pytest.mark.parametrize(
    "audience",
    [None, frozenset({"caller"}), frozenset({"caller", "agent"})],
)
def test_every_provider_derived_event_is_forced_agent_only(
    audience: frozenset[str] | None,
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)
    result = repository.commit(
        _event(f"push-audience-{audience}"),
        provider_conversation_name=PROVIDER_CONVERSATION,
        latest_message_name=None,
        events=(_append(audience=audience),),
    )

    assert result.records[0].visible_to == frozenset({"agent"})


def test_append_failure_rolls_back_event_state_and_receipt() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    with pytest.raises(ValueError):
        repository.commit(
            _event("push-invalid-event"),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
            events=(
                EventAppend(
                    "not-a-valid-kind",
                    HumanMessageEventPayload(
                        message_id="message_0001",
                        author_role="end_user",
                        text="synthetic",
                    ),
                ),
            ),
        )

    assert not any("providerEventReceipts" in path for path in backend.dump())
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APP_CONVERSATION,
        ).latest_sequence
        == 0
    )


def test_receipt_write_failure_rolls_back_preceding_event_writes() -> None:
    backend = _FailingReceiptBackend()
    repository = _repository(backend)
    _register_binding(repository)

    with pytest.raises(RuntimeError, match="synthetic receipt write failure"):
        repository.commit(
            _event("push-transaction-failure"),
            provider_conversation_name=PROVIDER_CONVERSATION,
            latest_message_name=None,
            events=(_append("first"), _append("second")),
        )

    assert not any("providerEventReceipts" in path for path in backend.dump())
    assert not any("/events/" in path for path in backend.dump())
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APP_CONVERSATION,
        ).latest_sequence
        == 0
    )


def test_commit_validates_provider_resources_ids_and_event_count_before_writes() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    invalid_calls = [
        {
            "provider_conversation_name": "conversations/relative",
            "latest_message_name": None,
            "events": (_append(),),
        },
        {
            "provider_conversation_name": PROVIDER_CONVERSATION,
            "latest_message_name": f"{PROVIDER_CONVERSATION}/participants/not-a-message",
            "events": (_append(),),
        },
        {
            "provider_conversation_name": PROVIDER_CONVERSATION,
            "latest_message_name": None,
            "events": (),
        },
        {
            "provider_conversation_name": PROVIDER_CONVERSATION,
            "latest_message_name": None,
            "events": tuple(_append(str(index)) for index in range(201)),
        },
    ]
    for values in invalid_calls:
        with pytest.raises(ValueError):
            repository.commit(_event("push-invalid-bounds"), **values)  # type: ignore[arg-type]

    assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.parametrize(
    ("application_conversation_id", "operation_id", "inquiry_id"),
    [
        ("unsafe/call", "operation_0001", "inquiry_0001"),
        (APP_CONVERSATION, "short", "inquiry_0001"),
        (APP_CONVERSATION, "operation_0001", "tiny"),
        (APP_CONVERSATION, "o" * 129, "inquiry_0001"),
    ],
)
def test_application_operation_and_inquiry_ids_are_safe_and_bounded(
    application_conversation_id: str,
    operation_id: str,
    inquiry_id: str,
) -> None:
    repository = _repository(InMemoryDocumentBackend())
    if application_conversation_id == APP_CONVERSATION:
        _register_binding(repository)

    with pytest.raises(ValueError, match="identifier"):
        repository.register_message_correlation(
            application_conversation_id=application_conversation_id,
            provider_conversation_name=PROVIDER_CONVERSATION,
            provider_message_name=MESSAGE_ONE,
            operation_id=operation_id,
            inquiry_id=inquiry_id,
        )


def test_register_tool_gate_answer_records_preserves_monotonic_state() -> None:
    """Row 06: gate state never goes backwards; terminal and active states are preserved."""
    from companion_gateway.provider_events.normalizer import ToolGateRecord

    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register_binding(repository)

    # Initial registration: COMPLETED
    repository.register_tool_gate_answer_records(
        provider_conversation_name=PROVIDER_CONVERSATION,
        answer_records={
            "tool-1": ToolGateRecord(
                answer_record=f"{PROVIDER_CONVERSATION}/answerRecords/ar-1",
                display_name="Check balance",
                tool="companion-tools",
                action="check_balance",
                input_parameters={},
                state="COMPLETED",
            )
        },
    )
    resolved = repository.resolve_tool_gate_answer_record(
        application_conversation_id=APP_CONVERSATION,
        execution_id="tool-1",
    )
    assert resolved is not None
    assert resolved.state == "COMPLETED"

    # Redelivered message tries to set state back to NEEDS_CONFIRMATION
    repository.register_tool_gate_answer_records(
        provider_conversation_name=PROVIDER_CONVERSATION,
        answer_records={
            "tool-1": ToolGateRecord(
                answer_record=f"{PROVIDER_CONVERSATION}/answerRecords/ar-1",
                display_name="Check balance",
                tool="companion-tools",
                action="check_balance",
                input_parameters={},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    resolved = repository.resolve_tool_gate_answer_record(
        application_conversation_id=APP_CONVERSATION,
        execution_id="tool-1",
    )
    assert resolved is not None
    assert resolved.state == "COMPLETED"

    # Terminal FAILED is also preserved
    repository.register_tool_gate_answer_records(
        provider_conversation_name=PROVIDER_CONVERSATION,
        answer_records={
            "tool-failed": ToolGateRecord(
                answer_record=f"{PROVIDER_CONVERSATION}/answerRecords/ar-2",
                display_name="Check balance",
                tool="companion-tools",
                action="check_balance",
                input_parameters={},
                state="FAILED",
            )
        },
    )
    repository.register_tool_gate_answer_records(
        provider_conversation_name=PROVIDER_CONVERSATION,
        answer_records={
            "tool-failed": ToolGateRecord(
                answer_record=f"{PROVIDER_CONVERSATION}/answerRecords/ar-2",
                display_name="Check balance",
                tool="companion-tools",
                action="check_balance",
                input_parameters={},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    resolved_failed = repository.resolve_tool_gate_answer_record(
        application_conversation_id=APP_CONVERSATION,
        execution_id="tool-failed",
    )
    assert resolved_failed is not None
    assert resolved_failed.state == "FAILED"
