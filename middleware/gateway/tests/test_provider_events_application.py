"""Provider ingress composes normalization, durable commit, and live publish."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TypeVar

import pytest

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.application import (
    ProviderEventApplication,
    ProviderIngressObservation,
)
from companion_gateway.provider_events.models import DecodedProviderEvent, ProviderIngressRetryableError
from companion_gateway.provider_events.normalizer import (
    ProviderNormalizationConfiguration,
    ProviderNormalizationResult,
    normalize_provider_delivery,
)
from companion_gateway.provider_events.repository import ProviderEventCommitResult, ProviderEventRepository
from companion_gateway.runtime.documents import DocumentBackend, DocumentTransaction, InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

PROJECT = "neutral-demo"
LOCATION = "us-central1"
NAMESPACE = "demo"
APPLICATION_CONVERSATION = "call_0001"
PROVIDER_CONVERSATION = f"projects/{PROJECT}/locations/{LOCATION}/conversations/provider-call"
MESSAGE = f"{PROVIDER_CONVERSATION}/messages/provider-message"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/neutral-profile"
CONFIGURATION = ProviderNormalizationConfiguration(project_id=PROJECT, location=LOCATION)
T = TypeVar("T")


class _Publisher:
    def __init__(self, *, fail_at: int | None = None) -> None:
        self.records: list[StoredEventRecord] = []
        self.attempted_sequences: list[int] = []
        self.fail_at = fail_at

    def publish(self, record: StoredEventRecord) -> None:
        self.attempted_sequences.append(record.sequence)
        if self.fail_at == record.sequence:
            raise RuntimeError("SENTINEL_PRIVATE_PUBLISHER_FAILURE")
        self.records.append(record)


class _ToggleFailureBackend(InMemoryDocumentBackend):
    def __init__(self) -> None:
        super().__init__()
        self.failure: Exception | None = None

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        if self.failure is not None:
            raise self.failure
        return super().run_transaction(operation)


class _BlockingCommitBackend(InMemoryDocumentBackend):
    def __init__(self) -> None:
        super().__init__()
        self.block = False
        self.entered = threading.Event()
        self.release = threading.Event()
        self.finished = threading.Event()

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        if not self.block:
            return super().run_transaction(operation)
        self.block = False
        self.entered.set()
        self.release.wait(timeout=2)
        try:
            return super().run_transaction(operation)
        finally:
            self.finished.set()


class _RecordingBackend(InMemoryDocumentBackend):
    def __init__(self) -> None:
        super().__init__()
        self.record = False
        self.threads: list[int] = []

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        if self.record:
            self.threads.append(threading.get_ident())
        return super().run_transaction(operation)


def _repository(backend: DocumentBackend) -> ProviderEventRepository:
    return ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
    )


def _register(
    backend: DocumentBackend,
    repository: ProviderEventRepository,
    *,
    message: bool = False,
    operation_id: str | None = "operation_0001",
    inquiry_id: str | None = "inquiry_0001",
) -> None:
    repository.register_binding(
        application_conversation_id=APPLICATION_CONVERSATION,
        conversation_profile_name=PROFILE,
        binding=ProviderBinding(
            conversation_id="provider-call",
            conversation_name=PROVIDER_CONVERSATION,
            agent_participant_id="human-agent",
            agent_participant_name=f"{PROVIDER_CONVERSATION}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{PROVIDER_CONVERSATION}/participants/end-user",
        ),
    )
    now = datetime(2026, 8, 29, 12, tzinfo=UTC)
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{APPLICATION_CONVERSATION}",
        CallRecord(
            id=APPLICATION_CONVERSATION,
            room_slug="demo-room",
            room_generation=1,
            caller_session_id="caller-session-0001",
            agent_session_id="agent-session-0001",
            modality="chat",
            state="active",
            pair_binding_state="ready",
            provider_setup_state="ready",
            provider_binding=ProviderBindingRecord(
                conversation_id="provider-call",
                conversation_name=PROVIDER_CONVERSATION,
                agent_participant_id="human-agent",
                agent_participant_name=f"{PROVIDER_CONVERSATION}/participants/human-agent",
                caller_participant_id="end-user",
                caller_participant_name=f"{PROVIDER_CONVERSATION}/participants/end-user",
            ),
            media_readiness_state="not_required",
            offer_expires_at=now + timedelta(seconds=30),
            created_at=now,
            updated_at=now,
            accepted_at=now,
            active_at=now,
        ).model_dump(mode="python"),
    )
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/state/room",
        RoomLifecycleRecord(
            room_slug="demo-room",
            room_generation=1,
            active_call_id=APPLICATION_CONVERSATION,
            updated_at=now,
        ).model_dump(mode="python"),
    )
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/state/agentPresence",
        AgentPresenceRecord(
            agent_session_id="agent-session-0001",
            room_slug="demo-room",
            room_generation=1,
            state="active",
            controller_id="agent-controller-0001",
            controller_epoch=1,
            lease_expires_at=now + timedelta(seconds=45),
            reserved_call_id=APPLICATION_CONVERSATION,
            version=1,
            updated_at=now,
        ).model_dump(mode="python"),
    )
    if message:
        repository.register_message_correlation(
            application_conversation_id=APPLICATION_CONVERSATION,
            provider_conversation_name=PROVIDER_CONVERSATION,
            provider_message_name=MESSAGE,
            operation_id=operation_id,
            inquiry_id=inquiry_id,
        )


def _event(
    message_id: str = "delivery-0001",
    *,
    payload: dict[str, object] | None = None,
    kind: str = "suggestion",
) -> DecodedProviderEvent:
    return DecodedProviderEvent.model_validate(
        {
            "kind": kind,
            "message_id": message_id,
            "publish_time": "2026-08-29T12:00:00Z",
            "subscription": f"projects/{PROJECT}/subscriptions/agent-assist",
            "attributes": {"source": "agent-assist"},
            "payload": payload if payload is not None else _multi_event_payload(),
        }
    )


def _multi_event_payload() -> dict[str, object]:
    return {
        "conversation": PROVIDER_CONVERSATION,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": MESSAGE,
                    "companionSuggestion": {
                        "reactiveResponse": {"response": "Use the approved neutral process."},
                        "guidances": [
                            {
                                "guidanceId": "guidance-one",
                                "displayTitle": "Verify the caller",
                                "suggestedAction": "Follow the approved verification steps.",
                            }
                        ],
                    },
                }
            }
        ],
    }


def _reactive_only_payload() -> dict[str, object]:
    return {
        "conversation": PROVIDER_CONVERSATION,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": MESSAGE,
                    "companionSuggestion": {
                        "reactiveResponse": {"response": "Use the approved neutral process."},
                    },
                }
            }
        ],
    }


def _no_op_event(message_id: str = "delivery-no-op") -> DecodedProviderEvent:
    return _event(
        message_id,
        kind="conversation",
        payload={"conversation": PROVIDER_CONVERSATION},
    )


def _application(
    repository: ProviderEventRepository,
    publisher: _Publisher,
    observations: list[ProviderIngressObservation],
    normalizer: Callable[
        [DecodedProviderEvent, ProviderNormalizationConfiguration],
        ProviderNormalizationResult,
    ] = normalize_provider_delivery,
    pending_delivery_has_live_authority: Callable[[], bool] | None = None,
) -> ProviderEventApplication:
    return ProviderEventApplication(
        repository=repository,
        normalization_configuration=CONFIGURATION,
        publisher=publisher,
        observe=observations.append,
        normalizer=normalizer,
        pending_delivery_has_live_authority=pending_delivery_has_live_authority,
    )


@pytest.mark.asyncio
async def test_committed_records_publish_in_exact_sequence_order_after_commit() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    await _application(repository, publisher, observations).ingest(_event())

    assert publisher.attempted_sequences == [1, 2, 3]
    assert [record.sequence for record in publisher.records] == [1, 2, 3]
    assert all(record.visible_to == frozenset({"agent"}) for record in publisher.records)
    assert [record.envelope.payload.type for record in publisher.records] == [
        "companion_message",
        "operation_update",
        "proactive_guidance",
    ]
    assert publisher.records[0].envelope.payload.operation_id == "operation_0001"  # type: ignore[union-attr]
    assert publisher.records[1].envelope.payload.operation_id == "operation_0001"  # type: ignore[union-attr]
    assert publisher.records[1].envelope.payload.state == "completed"  # type: ignore[union-attr]
    assert observations == [
        ProviderIngressObservation(
            outcome="committed",
            event_count=3,
            published_count=3,
            reason=None,
        )
    ]


@pytest.mark.asyncio
async def test_ordinary_message_commits_proactive_guidance_without_unowned_answer() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True, operation_id=None, inquiry_id=None)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    await _application(repository, publisher, observations).ingest(_event())

    assert [record.envelope.payload.type for record in publisher.records] == ["proactive_guidance"]
    assert observations == [
        ProviderIngressObservation(
            outcome="committed",
            event_count=1,
            published_count=1,
            reason=None,
        )
    ]
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["operation_id"] is None
    assert receipt["inquiry_id"] is None
    assert receipt["outcome"] == "events"
    assert receipt["event_count"] == 1
    assert receipt["event_sequences"] == [1]


@pytest.mark.asyncio
async def test_unowned_reactive_answer_only_commits_an_explicit_no_op_receipt() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True, operation_id=None, inquiry_id=None)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    await _application(repository, publisher, observations).ingest(
        _event("delivery-unowned-answer", payload=_reactive_only_payload())
    )

    assert publisher.records == []
    assert observations[-1].outcome == "no_op"
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"
    assert receipt["event_count"] == 0
    assert receipt["event_sequences"] == []


@pytest.mark.asyncio
async def test_ingest_registers_the_tool_gate_answer_record_scoped_to_the_call() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    answer_record = f"projects/{PROJECT}/locations/{LOCATION}/answerRecords/gate-one"
    payload = {
        "conversation": PROVIDER_CONVERSATION,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "reactiveResponse": {
                            "response": "Use the approved process.",
                            "toolCalls": [
                                {
                                    "toolCallInfo": {
                                        "toolCall": {
                                            "answerRecord": answer_record,
                                            "toolDisplayName": "Order replacement card",
                                            "action": "order_new_card",
                                            "state": "NEEDS_CONFIRMATION",
                                            "inputParameters": {"member_id": "OF-40218", "expedite": True},
                                        }
                                    }
                                }
                            ],
                        }
                    }
                }
            }
        ],
    }

    await _application(repository, publisher, []).ingest(_event(payload=payload))

    tool_event = next(
        record.envelope.payload
        for record in publisher.records
        if record.envelope.payload.type == "tool_execution"
    )
    resolved = repository.resolve_tool_gate_answer_record(
        application_conversation_id=APPLICATION_CONVERSATION,
        execution_id=tool_event.execution.execution_id,  # type: ignore[union-attr]
    )
    assert resolved is not None
    assert resolved.answer_record == answer_record
    assert resolved.display_name == "Order replacement card"
    assert resolved.action == "order_new_card"
    # The provider wants the tool's own inputParameters echoed on CONFIRM
    # (UIM-45); they stay server-side and never reach the browser unmasked.
    assert resolved.input_parameters == {"member_id": "OF-40218", "expedite": "true"}
    for record in publisher.records:
        assert "OF-40218" not in record.envelope.model_dump_json(by_alias=True)
    # REQ-C6: the pending confirmation reaches the native panel as its own
    # gate event, keyed by the execution id the gate route resolves.
    gate_event = next(
        record.envelope.payload
        for record in publisher.records
        if record.envelope.payload.type == "gate_pending"
    )
    assert gate_event.gate.gate_id == tool_event.execution.execution_id  # type: ignore[union-attr]
    assert gate_event.gate.execution_id == tool_event.execution.execution_id  # type: ignore[union-attr]
    assert gate_event.gate.status == "PENDING"  # type: ignore[union-attr]
    assert gate_event.gate.action_description == "Order replacement card"  # type: ignore[union-attr]
    for record in publisher.records:
        assert answer_record not in record.envelope.model_dump_json(by_alias=True)


@pytest.mark.asyncio
async def test_exact_duplicate_acknowledges_without_publishing_again() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)

    await application.ingest(_event())
    await application.ingest(_event())

    assert publisher.attempted_sequences == [1, 2, 3]
    assert observations[-1].outcome == "duplicate"
    assert observations[-1].event_count == 0


@pytest.mark.asyncio
async def test_changed_duplicate_fails_closed_without_publish_or_retry() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)
    await application.ingest(_event())

    changed = _multi_event_payload()
    result = changed["suggestionResults"][0]  # type: ignore[index]
    generated = result["generateCompanionSuggestionsResponse"]  # type: ignore[index]
    generated["companionSuggestion"]["reactiveResponse"]["response"] = "Changed."  # type: ignore[index]
    await application.ingest(_event(payload=changed))

    assert publisher.attempted_sequences == [1, 2, 3]
    assert observations[-1].outcome == "rejected"
    assert observations[-1].reason == "correlation_conflict"
    assert "neutral-demo" not in repr(observations[-1])


@pytest.mark.asyncio
async def test_missing_correlation_requests_retry_without_receipt() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    with pytest.raises(ProviderIngressRetryableError) as captured:
        await _application(repository, publisher, observations).ingest(_event())

    assert "neutral-demo" not in str(captured.value)
    assert publisher.records == []
    assert observations[-1].outcome == "retry_required"
    assert observations[-1].reason == "correlation_pending"
    assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.asyncio
async def test_ephemeral_restart_drops_pending_delivery_when_no_live_call_remains() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    await _application(
        repository,
        publisher,
        observations,
        pending_delivery_has_live_authority=lambda: False,
    ).ingest(_event("delivery-from-reset-process"))

    assert backend.dump() == {}
    assert publisher.records == []
    assert observations[-1] == ProviderIngressObservation(
        outcome="no_op",
        event_count=0,
        published_count=0,
        reason="ephemeral_state_absent",
    )


@pytest.mark.asyncio
async def test_ephemeral_pending_delivery_retries_while_a_live_call_can_finish_correlation() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    observations: list[ProviderIngressObservation] = []

    with pytest.raises(ProviderIngressRetryableError):
        await _application(
            repository,
            _Publisher(),
            observations,
            pending_delivery_has_live_authority=lambda: True,
        ).ingest(_event("delivery-raced-correlation"))

    assert observations[-1].outcome == "retry_required"
    assert observations[-1].reason == "correlation_pending"


@pytest.mark.asyncio
async def test_ephemeral_pending_authority_read_failure_keeps_retry_semantics() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    observations: list[ProviderIngressObservation] = []

    def fail_authority_read() -> bool:
        raise RuntimeError("private state failure")

    with pytest.raises(ProviderIngressRetryableError):
        await _application(
            repository,
            _Publisher(),
            observations,
            pending_delivery_has_live_authority=fail_authority_read,
        ).ingest(_event("delivery-authority-unknown"))

    assert observations[-1].outcome == "retry_required"
    assert observations[-1].reason == "correlation_pending"


@pytest.mark.asyncio
async def test_expired_pending_delivery_commits_one_audit_record_and_is_observed() -> None:
    backend = InMemoryDocumentBackend()
    now = [datetime(2026, 9, 16, 12, 0, tzinfo=UTC)]
    repository = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
        clock=lambda: now[0],
    )
    _register(backend, repository)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)

    with pytest.raises(ProviderIngressRetryableError):
        await application.ingest(_event("delivery-expires"))
    assert observations[-1].outcome == "retry_required"

    now[0] += timedelta(seconds=121)
    await application.ingest(_event("delivery-expires"))

    assert observations[-1] == ProviderIngressObservation(
        outcome="expired",
        event_count=1,
        published_count=1,
        reason=None,
    )
    assert [record.envelope.payload.code for record in publisher.records] == [
        "PROVIDER_ANCHOR_EXPIRED"
    ]

    # The terminal receipt is durable: a redelivery is an acknowledged
    # duplicate, never a second drop.
    await application.ingest(_event("delivery-expires"))
    assert observations[-1].outcome == "duplicate"
    assert len(publisher.records) == 1


@pytest.mark.asyncio
async def test_pushed_provider_error_fails_the_correlated_inquiry_with_a_fixed_message() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    payload = {
        "conversation": PROVIDER_CONVERSATION,
        "latestMessage": MESSAGE,
        "suggestionResults": [
            {"error": {"code": 500, "message": "PRIVATE provider failure detail"}}
        ],
    }

    await _application(repository, publisher, observations).ingest(_event(payload=payload))

    update = next(
        record for record in publisher.records if record.envelope.kind == "operation.update"
    )
    assert update.envelope.payload.operation_id == "operation_0001"
    assert update.envelope.payload.state == "failed"
    assert update.envelope.payload.error_message == (
        "Agent Assist could not answer this inquiry."
    )
    assert "PRIVATE" not in repr(publisher.records)
    assert observations[-1].outcome == "committed"


@pytest.mark.asyncio
async def test_normalization_resource_rejection_is_permanent_and_writes_nothing() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    private_resource = "projects/private/locations/us-central1/conversations/secret"

    await _application(repository, publisher, observations).ingest(
        _event(payload={"conversation": private_resource})
    )

    assert backend.dump() == {}
    assert publisher.records == []
    assert observations == [
        ProviderIngressObservation(
            outcome="rejected",
            event_count=0,
            published_count=0,
            reason="normalization_rejected",
        )
    ]
    assert private_resource not in repr(observations)


@pytest.mark.asyncio
async def test_unknown_repository_failure_is_redacted_and_retryable() -> None:
    backend = _ToggleFailureBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    backend.failure = RuntimeError("projects/private/locations/secret SENTINEL_PRIVATE_PAYLOAD")
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []

    with pytest.raises(ProviderIngressRetryableError) as captured:
        await _application(repository, publisher, observations).ingest(_event())

    assert "private" not in str(captured.value)
    assert "SENTINEL" not in str(captured.value)
    assert observations[-1].reason == "repository_failure"
    assert "private" not in repr(observations[-1])


@pytest.mark.asyncio
async def test_no_op_commits_receipt_and_exact_retry_is_duplicate() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)

    await application.ingest(_no_op_event())
    await application.ingest(_no_op_event())

    assert publisher.records == []
    assert [observation.outcome for observation in observations] == ["no_op", "duplicate"]
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"
    assert receipt["event_count"] == 0
    assert receipt["event_sequences"] == []


@pytest.mark.asyncio
async def test_changed_no_op_duplicate_is_permanently_rejected() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)
    await application.ingest(_no_op_event())

    await application.ingest(
        _event(
            "delivery-no-op",
            kind="conversation",
            payload={"conversation": PROVIDER_CONVERSATION, "type": "IGNORED_CHANGE"},
        )
    )

    assert publisher.records == []
    assert observations[-1].outcome == "rejected"
    assert observations[-1].reason == "correlation_conflict"


@pytest.mark.asyncio
async def test_publisher_failure_is_observed_after_commit_and_never_retried() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher(fail_at=2)
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)

    await application.ingest(_event())
    await application.ingest(_event())

    assert publisher.attempted_sequences == [1, 2]
    assert [record.sequence for record in publisher.records] == [1]
    assert observations[-2] == ProviderIngressObservation(
        outcome="publish_failed",
        event_count=3,
        published_count=1,
        reason="publisher_failure",
    )
    assert observations[-1].outcome == "duplicate"
    event_repository = FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=APPLICATION_CONVERSATION,
    )
    assert event_repository.latest_sequence == 3


@pytest.mark.asyncio
async def test_normalization_and_repository_work_execute_off_the_event_loop() -> None:
    backend = _RecordingBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    threads: list[int] = []

    def recording_normalizer(
        event: DecodedProviderEvent,
        configuration: ProviderNormalizationConfiguration,
    ) -> ProviderNormalizationResult:
        threads.append(threading.get_ident())
        return normalize_provider_delivery(event, configuration)

    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    loop_thread = threading.get_ident()
    backend.record = True
    application = _application(
        repository,
        publisher,
        observations,
        normalizer=recording_normalizer,
    )

    await application.ingest(_event())

    assert len(threads) == 1
    assert len(backend.threads) == 1
    assert all(thread != loop_thread for thread in [*threads, *backend.threads])


@pytest.mark.asyncio
async def test_transaction_failure_rolls_back_before_retry_is_requested() -> None:
    class FailingReceiptTransaction:
        def __init__(self, delegate: DocumentTransaction) -> None:
            self.delegate = delegate

        def get(self, path: str) -> dict[str, object] | None:
            return self.delegate.get(path)

        def set(self, path: str, value: dict[str, object], *, merge: bool = False) -> None:
            if "/providerEventReceipts/" in path:
                raise RuntimeError("synthetic receipt failure")
            self.delegate.set(path, value, merge=merge)

        def delete(self, path: str) -> None:
            self.delegate.delete(path)

    class FailingReceiptBackend(InMemoryDocumentBackend):
        def __init__(self) -> None:
            super().__init__()
            self.fail = False

        def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
            if not self.fail:
                return super().run_transaction(operation)
            return super().run_transaction(
                lambda transaction: operation(FailingReceiptTransaction(transaction))
            )

    backend = FailingReceiptBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    backend.fail = True
    observations: list[ProviderIngressObservation] = []

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher(), observations).ingest(_event())

    assert not any("providerEventReceipts" in path for path in backend.dump())
    assert not any("/events/" in path for path in backend.dump())


@pytest.mark.asyncio
async def test_concurrent_duplicate_delivery_commits_and_publishes_one_batch() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository, message=True)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)

    await asyncio.gather(application.ingest(_event()), application.ingest(_event()))

    assert publisher.attempted_sequences == [1, 2, 3]
    assert sorted(observation.outcome for observation in observations) == ["committed", "duplicate"]


@pytest.mark.asyncio
async def test_concurrent_distinct_deliveries_cannot_publish_out_of_sequence() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    release_first_commit = asyncio.Event()

    async def delaying_runner(operation: Callable[[], object]) -> object:
        result = await asyncio.to_thread(operation)
        if (
            isinstance(result, ProviderEventCommitResult)
            and result.records
            and result.records[0].sequence == 1
        ):
            await release_first_commit.wait()
        return result

    application = ProviderEventApplication(
        repository=repository,
        normalization_configuration=CONFIGURATION,
        publisher=publisher,
        observe=observations.append,
        run_blocking=delaying_runner,
    )
    first = _event(
        "delivery-order-one",
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {"summarySections": [{"section": "Result", "summary": "First"}]}
                    }
                }
            ],
        },
    )
    second = _event(
        "delivery-order-two",
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {"summarySections": [{"section": "Result", "summary": "Second"}]}
                    }
                }
            ],
        },
    )

    first_task = asyncio.create_task(application.ingest(first))
    second_task = asyncio.create_task(application.ingest(second))
    asyncio.get_running_loop().call_later(0.05, release_first_commit.set)
    await asyncio.gather(first_task, second_task)

    assert publisher.attempted_sequences == [1, 2]
    assert [observation.outcome for observation in observations] == ["committed", "committed"]


@pytest.mark.asyncio
async def test_cancelled_commit_holds_ordering_fence_until_thread_finishes() -> None:
    backend = _BlockingCommitBackend()
    repository = _repository(backend)
    _register(backend, repository)
    backend.block = True
    publisher = _Publisher()
    observations: list[ProviderIngressObservation] = []
    application = _application(repository, publisher, observations)
    first = _event(
        "delivery-cancelled-first",
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {"summarySections": [{"section": "Result", "summary": "First"}]}
                    }
                }
            ],
        },
    )
    second = _event(
        "delivery-after-cancel",
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {"summarySections": [{"section": "Result", "summary": "Second"}]}
                    }
                }
            ],
        },
    )

    task = asyncio.create_task(application.ingest(first))
    assert await asyncio.to_thread(backend.entered.wait, 1)
    task.cancel()
    second_task = asyncio.create_task(application.ingest(second))
    await asyncio.sleep(0.05)

    assert second_task.done() is False
    assert publisher.records == []
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APPLICATION_CONVERSATION,
        ).latest_sequence
        == 0
    )

    backend.release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(backend.finished.wait, 1)
    await second_task

    replay = FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=APPLICATION_CONVERSATION,
    ).replay_page(after_sequence=0, limit=10)
    assert [record.sequence for record in replay.records] == [1, 2]
    assert publisher.attempted_sequences == [2]

    await application.ingest(first)

    assert publisher.attempted_sequences == [2]
    assert observations[-1].outcome == "duplicate"


def test_observation_hook_failure_never_changes_delivery_policy() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)

    def broken_observer(observation: ProviderIngressObservation) -> None:
        del observation
        raise RuntimeError("observer unavailable")

    application = ProviderEventApplication(
        repository=repository,
        normalization_configuration=CONFIGURATION,
        publisher=_Publisher(),
        observe=broken_observer,
    )

    asyncio.run(application.ingest(_no_op_event()))
