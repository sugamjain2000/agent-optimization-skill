"""Durable presenter-authored messages without fabricated paired sessions."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import cast

import pytest

from companion_gateway.calls.models import (
    CallLifecycleError,
    CallRecord,
    MediaReadinessRecord,
    ParticipantMediaReadinessRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.messages import (
    PresenterMessageRepository,
    PresenterMessageRequest,
    PresenterMessageService,
)
from companion_gateway.presenter.models import PresenterActor, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider.dialogflow import (
    ProviderError,
    ProviderMessageSubmission,
    ProviderOutcomeUnknown,
)
from companion_gateway.provider.lifecycle_adapter import (
    DialogflowProviderLifecycleAdapter,
    ProviderLifecycleAdapterError,
)
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import CommittedEventPublisher, StoredEventRecord

NOW = datetime(2026, 8, 29, 15, tzinfo=UTC)
NAMESPACE = "demo"
ROOM = "main-room"
SIGNING_KEY = b"presenter-message-signing-key-001"


class _Admission(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class _Provider:
    def __init__(self) -> None:
        self.attempts: list[tuple[str, str, str, datetime]] = []
        self.calls: list[tuple[str, str, str, datetime]] = []
        self.error: Exception | None = None
        self.before_send: Callable[[], None] | None = None

    def send_human_message(
        self,
        *,
        call_id: str,
        binding: ProviderBindingRecord,
        role: str,
        text: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderMessageSubmission:
        del call_id
        participant = (
            binding.caller_participant_name
            if role == "caller"
            else binding.agent_participant_name
            if role == "agent"
            else "invalid"
        )
        attempt = (participant, text, request_id, message_send_time)
        self.attempts.append(attempt)
        if self.before_send is not None:
            self.before_send()
        if self.error is not None:
            error = self.error
            if isinstance(error, ProviderOutcomeUnknown):
                self.error = None
            raise error
        if all(existing[2] != request_id for existing in self.calls):
            self.calls.append(attempt)
        return ProviderMessageSubmission(
            provider_conversation_name=binding.conversation_name,
            provider_message_name=f"{binding.conversation_name}/messages/{request_id}",
        )


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []
        self.fail = False

    def publish(self, record: StoredEventRecord) -> None:
        if self.fail:
            raise RuntimeError("synthetic broadcaster outage")
        self.records.append(record)


@dataclass
class _Harness:
    backend: InMemoryDocumentBackend
    clock: _Clock
    presenter_service: PresenterService
    presenter_repository: PresenterRepository
    calls: CallLifecycleRepository
    actor: PresenterActor
    presenter_cookie: str
    call_id: str
    provider: _Provider
    publisher: _Publisher
    repository: PresenterMessageRepository
    service: PresenterMessageService


def _binding(call_id: str) -> ProviderBindingRecord:
    conversation = f"projects/neutral/locations/us/conversations/{call_id}"
    return ProviderBindingRecord(
        conversation_id=call_id,
        conversation_name=conversation,
        agent_participant_id="human-agent",
        agent_participant_name=f"{conversation}/participants/human-agent",
        caller_participant_id="end-user",
        caller_participant_name=f"{conversation}/participants/end-user",
    )


def _harness(*, owner_kind: str = "presenter", max_turn_chars: int = 4000) -> _Harness:
    backend = InMemoryDocumentBackend()
    clock = _Clock()
    presenter_repository = PresenterRepository(backend, namespace=NAMESPACE)
    presenter_service = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug=ROOM,
            runtime_revision=3,
        ),
        repository=presenter_repository,
        cookie_codec=PresenterCookieCodec(SIGNING_KEY),
        cookie_policy=PresenterCookiePolicy(),
        admission=_Admission(),
        clock=clock,
    )
    browser = presenter_service.prime_browser_cookie(None).cookie
    assert browser is not None
    created = presenter_service.create_session(browser.value, controller_id="presenter-tab-one")
    actor = presenter_service.require_controller(
        created.cookie.value,
        controller_id="presenter-tab-one",
        controller_epoch=created.controller.epoch,
    )
    calls = CallLifecycleRepository(backend, namespace=NAMESPACE)
    call_id = "presenter-call-0001"
    binding = _binding(call_id)
    if owner_kind == "presenter":
        call = CallRecord(
            id=call_id,
            room_slug=ROOM,
            room_generation=1,
            owner_kind="presenter",
            presenter_session_id=actor.presenter_session_id,
            modality="chat",
            state="active",
            pair_binding_state="not_required",
            provider_setup_state="ready",
            provider_binding=binding,
            offer_expires_at=None,
            created_at=NOW,
            updated_at=NOW,
            accepted_at=NOW,
            active_at=NOW,
        )
    else:
        call = CallRecord(
            id=call_id,
            room_slug=ROOM,
            room_generation=1,
            owner_kind="paired",
            caller_session_id="caller-session-0001",
            agent_session_id="agent-session-00001",
            modality="chat",
            state="active",
            pair_binding_state="ready",
            provider_setup_state="ready",
            provider_binding=binding,
            offer_expires_at=NOW + timedelta(seconds=30),
            created_at=NOW,
            updated_at=NOW,
            accepted_at=NOW,
            active_at=NOW,
        )
    backend.set(calls.call_path(call_id), call.model_dump(mode="python"))
    backend.set(
        calls.room_path,
        RoomLifecycleRecord(
            room_slug=ROOM,
            room_generation=1,
            active_call_id=call_id,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )
    provider = _Provider()
    publisher = _Publisher()
    repository = PresenterMessageRepository(
        backend,
        namespace=NAMESPACE,
        calls=calls,
        presenters=presenter_repository,
        clock=clock,
    )
    service = PresenterMessageService(
        repository=repository,
        provider=cast(DialogflowProviderLifecycleAdapter, provider),
        publisher=cast(CommittedEventPublisher, publisher),
        max_turn_chars=max_turn_chars,
    )
    return _Harness(
        backend=backend,
        clock=clock,
        presenter_service=presenter_service,
        presenter_repository=presenter_repository,
        calls=calls,
        actor=actor,
        presenter_cookie=created.cookie.value,
        call_id=call_id,
        provider=provider,
        publisher=publisher,
        repository=repository,
        service=service,
    )


def test_configured_turn_limit_rejects_before_presenter_mutation_or_provider_io() -> None:
    harness = _harness(max_turn_chars=2000)
    accepted = harness.service.send(
        harness.actor,
        call_id=harness.call_id,
        request=_request(text="a" * 2000),
    )
    before_documents = harness.backend.dump()
    before_provider_calls = list(harness.provider.calls)
    before_published = list(harness.publisher.records)

    with pytest.raises(CallLifecycleError) as rejected:
        harness.service.send(
            harness.actor,
            call_id=harness.call_id,
            request=_request(
                message_id="presenter-message-0002",
                text="private-sentinel-" + "b" * 1984,
                last_sequence=1,
            ),
        )

    assert accepted.created is True
    assert rejected.value.status_code == 422
    assert rejected.value.code == "TURN_TEXT_TOO_LONG"
    assert "private-sentinel" not in rejected.value.message
    assert harness.backend.dump() == before_documents
    assert harness.provider.calls == before_provider_calls
    assert harness.publisher.records == before_published


def test_presenter_message_service_rejects_limit_above_model_ceiling() -> None:
    with pytest.raises(ValueError, match="turn text limit"):
        _harness(max_turn_chars=4001)


def _request(
    *,
    author_role: str = "end_user",
    message_id: str = "presenter-message-0001",
    text: str = "I need help with my policy.",
    key: str | None = None,
    last_sequence: int = 0,
) -> PresenterMessageRequest:
    return PresenterMessageRequest.model_validate(
        {
            "authorRole": author_role,
            "messageId": message_id,
            "text": text,
            "idempotencyKey": key or f"mutation-{message_id}",
            "lastSequence": last_sequence,
        }
    )


def _events(harness: _Harness) -> tuple[StoredEventRecord, ...]:
    return (
        FirestoreEventRepository(
            harness.backend,
            namespace=NAMESPACE,
            conversation_id=harness.call_id,
        )
        .replay_page(after_sequence=0, limit=200)
        .records
    )


def test_presenter_can_author_both_roles_after_durable_commit() -> None:
    harness = _harness()
    observed_sequences: list[int] = []

    def observe_commit() -> None:
        observed_sequences.append(len(_events(harness)))

    harness.provider.before_send = observe_commit
    caller = harness.service.send(
        harness.actor,
        call_id=harness.call_id,
        request=_request(),
    )
    agent = harness.service.send(
        harness.actor,
        call_id=harness.call_id,
        request=_request(
            author_role="human_agent",
            message_id="presenter-message-0002",
            text="I can help with that.",
            last_sequence=1,
        ),
    )

    assert caller.event.payload.author_role == "end_user"  # type: ignore[union-attr]
    assert agent.event.payload.author_role == "human_agent"  # type: ignore[union-attr]
    assert harness.provider.calls[0][0].endswith("/participants/end-user")
    assert harness.provider.calls[1][0].endswith("/participants/human-agent")
    assert observed_sequences == [1, 2]
    assert [record.visible_to for record in _events(harness)] == [
        frozenset({"caller", "agent"}),
        frozenset({"caller", "agent"}),
    ]


def test_exact_retry_is_stable_after_cursor_advance_and_changed_retry_conflicts() -> None:
    harness = _harness()
    request = _request()
    first = harness.service.send(harness.actor, call_id=harness.call_id, request=request)
    harness.service.send(
        harness.actor,
        call_id=harness.call_id,
        request=_request(message_id="presenter-message-0002", last_sequence=1),
    )
    repeated = harness.service.send(harness.actor, call_id=harness.call_id, request=request)

    assert repeated.event == first.event
    assert repeated.created is False
    assert len(harness.provider.attempts) == 2
    with pytest.raises(CallLifecycleError) as changed:
        harness.service.send(
            harness.actor,
            call_id=harness.call_id,
            request=_request(author_role="human_agent", key=request.idempotency_key),
        )
    assert changed.value.code == "IDEMPOTENCY_CONFLICT"
    assert len(harness.provider.attempts) == 2


def test_concurrent_exact_retry_creates_one_event_and_one_provider_identity() -> None:
    harness = _harness()
    barrier = Barrier(8)

    def send() -> tuple[str, str]:
        barrier.wait()
        result = harness.service.send(
            harness.actor,
            call_id=harness.call_id,
            request=_request(),
        )
        return result.event.event_id, harness.provider.attempts[-1][2]

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(send) for _ in range(8)]
        results = [future.result() for future in futures]

    assert len({event_id for event_id, _request_id in results}) == 1
    assert len({request_id for _event_id, request_id in results}) == 1
    assert len(_events(harness)) == 1
    assert len(harness.provider.attempts) == 1


def test_replay_gap_is_checked_before_event_or_provider_side_effect() -> None:
    harness = _harness()

    with pytest.raises(CallLifecycleError) as stale:
        harness.service.send(
            harness.actor,
            call_id=harness.call_id,
            request=_request(last_sequence=4),
        )

    assert stale.value.code == "EVENT_REPLAY_GAP"
    assert _events(harness) == ()
    assert harness.provider.attempts == []


@pytest.mark.parametrize("owner_kind", ["paired"])
def test_paired_or_wrong_presenter_owner_is_denied_without_fabricating_roles(owner_kind: str) -> None:
    harness = _harness(owner_kind=owner_kind)

    with pytest.raises(CallLifecycleError) as denied:
        harness.service.send(harness.actor, call_id=harness.call_id, request=_request())

    assert denied.value.code == "CALL_NOT_ASSIGNED"
    assert _events(harness) == ()
    assert harness.provider.attempts == []

    stored = harness.backend.get(harness.calls.call_path(harness.call_id))
    assert stored is not None
    stored["owner_kind"] = "presenter"
    stored["presenter_session_id"] = "other-presenter-session"
    stored["caller_session_id"] = None
    stored["agent_session_id"] = None
    stored["offer_expires_at"] = None
    stored["pair_binding_state"] = "not_required"
    stored["access_cleanup"] = {"state": "not_required"}
    harness.backend.set(harness.calls.call_path(harness.call_id), stored)
    with pytest.raises(CallLifecycleError) as wrong_presenter:
        harness.service.send(harness.actor, call_id=harness.call_id, request=_request())
    assert wrong_presenter.value.code == "CALL_NOT_ASSIGNED"
    assert harness.provider.attempts == []


def test_controller_takeover_expiry_and_terminal_call_fail_before_side_effects() -> None:
    takeover = _harness()
    takeover.presenter_service.claim_controller(
        takeover.presenter_cookie,
        controller_id="presenter-tab-two",
        take_over=True,
    )
    with pytest.raises(CallLifecycleError) as stale:
        takeover.service.send(takeover.actor, call_id=takeover.call_id, request=_request())
    assert stale.value.code == "STALE_PRESENTER_CONTROLLER"
    assert _events(takeover) == ()
    assert takeover.provider.attempts == []

    expired = _harness()
    expired.clock.now = NOW + timedelta(seconds=31)
    with pytest.raises(CallLifecycleError) as lease:
        expired.service.send(expired.actor, call_id=expired.call_id, request=_request())
    assert lease.value.code == "STALE_PRESENTER_CONTROLLER"
    assert expired.provider.attempts == []

    terminal = _harness()
    value = terminal.backend.get(terminal.calls.call_path(terminal.call_id))
    assert value is not None
    value.update(
        {
            "state": "complete",
            "terminal_intent": {"reason": "end", "requested_at": NOW},
            "ended_at": NOW,
        }
    )
    terminal.backend.set(terminal.calls.call_path(terminal.call_id), value)
    with pytest.raises(CallLifecycleError) as ended:
        terminal.service.send(terminal.actor, call_id=terminal.call_id, request=_request())
    assert ended.value.code == "CALL_NOT_ACTIVE"
    assert terminal.provider.attempts == []
    assert _events(terminal) == ()


def test_same_controller_renewal_preserves_actor_and_reset_fences_pending_retry() -> None:
    renewed = _harness()
    renewed.clock.now = NOW + timedelta(seconds=1)
    lease = renewed.presenter_service.claim_controller(
        renewed.presenter_cookie,
        controller_id=renewed.actor.controller_id,
        take_over=False,
    )
    assert lease.epoch == renewed.actor.controller_epoch
    result = renewed.service.send(
        renewed.actor,
        call_id=renewed.call_id,
        request=_request(),
    )
    assert result.created is True

    pending = _harness()
    pending.provider.error = ProviderOutcomeUnknown()
    request = _request()
    with pytest.raises(CallLifecycleError) as unknown:
        pending.service.send(pending.actor, call_id=pending.call_id, request=request)
    assert unknown.value.code == "PROVIDER_MESSAGE_OUTCOME_UNKNOWN"
    room = pending.backend.get(pending.calls.room_path)
    assert room is not None
    room["active_call_id"] = None
    pending.backend.set(pending.calls.room_path, room)
    with pytest.raises(CallLifecycleError) as reset:
        pending.service.send(pending.actor, call_id=pending.call_id, request=request)
    assert reset.value.code == "CALL_NOT_ACTIVE"
    assert len(pending.provider.attempts) == 1
    assert len(_events(pending)) == 1


def test_pending_retry_after_takeover_or_end_never_returns_to_provider() -> None:
    takeover = _harness()
    takeover.provider.error = ProviderOutcomeUnknown()
    request = _request()
    with pytest.raises(CallLifecycleError):
        takeover.service.send(takeover.actor, call_id=takeover.call_id, request=request)
    takeover.presenter_service.claim_controller(
        takeover.presenter_cookie,
        controller_id="presenter-tab-two",
        take_over=True,
    )
    with pytest.raises(CallLifecycleError) as stale:
        takeover.service.send(takeover.actor, call_id=takeover.call_id, request=request)
    assert stale.value.code == "STALE_PRESENTER_CONTROLLER"
    assert len(takeover.provider.attempts) == 1

    ended = _harness()
    ended.provider.error = ProviderOutcomeUnknown()
    with pytest.raises(CallLifecycleError):
        ended.service.send(ended.actor, call_id=ended.call_id, request=request)
    call = ended.backend.get(ended.calls.call_path(ended.call_id))
    assert call is not None
    call.update(
        {
            "state": "complete",
            "terminal_intent": {"reason": "end", "requested_at": NOW},
            "ended_at": NOW,
        }
    )
    ended.backend.set(ended.calls.call_path(ended.call_id), call)
    with pytest.raises(CallLifecycleError) as terminal:
        ended.service.send(ended.actor, call_id=ended.call_id, request=request)
    assert terminal.value.code == "CALL_NOT_ACTIVE"
    assert len(ended.provider.attempts) == 1


def test_pending_retry_fails_closed_if_provider_binding_changes() -> None:
    harness = _harness()
    harness.provider.error = ProviderOutcomeUnknown()
    request = _request()
    with pytest.raises(CallLifecycleError):
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)
    call = harness.backend.get(harness.calls.call_path(harness.call_id))
    assert call is not None
    provider_binding = cast(dict[str, object], call["provider_binding"])
    provider_binding["caller_participant_id"] = "other-end-user"
    provider_binding["caller_participant_name"] = (
        f"{provider_binding['conversation_name']}/participants/other-end-user"
    )
    harness.backend.set(harness.calls.call_path(harness.call_id), call)

    with pytest.raises(CallLifecycleError) as conflict:
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)

    assert conflict.value.code == "CALL_STATE_CONFLICT"
    assert len(harness.provider.attempts) == 1


def test_known_provider_failure_is_persisted_and_redacted() -> None:
    harness = _harness()
    harness.provider.error = ProviderError(429, "PROVIDER_RATE_LIMITED")
    request = _request()

    with pytest.raises(CallLifecycleError) as first:
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)
    with pytest.raises(CallLifecycleError) as repeated:
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)

    assert (first.value.status_code, first.value.code) == (503, "PROVIDER_RATE_LIMITED")
    assert (repeated.value.status_code, repeated.value.code) == (503, "PROVIDER_RATE_LIMITED")
    assert len(harness.provider.attempts) == 1
    assert len(_events(harness)) == 1

    private = _harness()
    sentinel = "PRIVATE_PROVIDER_FAILURE_SENTINEL"
    private.provider.error = ProviderError(400, sentinel)
    with pytest.raises(CallLifecycleError) as failed:
        private.service.send(private.actor, call_id=private.call_id, request=_request())
    assert failed.value.code == "PROVIDER_MESSAGE_FAILED"
    assert sentinel not in json.dumps(private.backend.dump(), default=str)


@pytest.mark.parametrize(
    "error",
    [
        ProviderOutcomeUnknown(),
        ProviderLifecycleAdapterError("PROVIDER_MESSAGE_CORRELATION_UNKNOWN"),
        RuntimeError("private transport failure"),
    ],
)
def test_unknown_outcome_survives_service_restart_with_one_event(error: Exception) -> None:
    harness = _harness()
    harness.provider.error = error
    request = _request()

    with pytest.raises(CallLifecycleError) as unknown:
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)
    assert unknown.value.code == "PROVIDER_MESSAGE_OUTCOME_UNKNOWN"
    harness.provider.error = None
    restarted = PresenterMessageService(
        repository=PresenterMessageRepository(
            harness.backend,
            namespace=NAMESPACE,
            calls=harness.calls,
            presenters=harness.presenter_repository,
            clock=harness.clock,
        ),
        provider=cast(DialogflowProviderLifecycleAdapter, harness.provider),
        publisher=cast(CommittedEventPublisher, harness.publisher),
    )
    recovered = restarted.send(harness.actor, call_id=harness.call_id, request=request)

    assert recovered.created is False
    assert len(_events(harness)) == 1
    assert len(harness.provider.attempts) == 2
    assert harness.provider.attempts[0][2:] == harness.provider.attempts[1][2:]


def test_event_and_mutation_corruption_fail_closed_without_redispatch() -> None:
    event_corrupt = _harness()
    request = _request()
    event_corrupt.service.send(event_corrupt.actor, call_id=event_corrupt.call_id, request=request)
    snapshot = event_corrupt.backend.dump()
    event_path = next(path for path in snapshot if "/events/" in path)
    changed_event = snapshot[event_path]
    envelope = cast(dict[str, object], changed_event["envelope"])
    payload = cast(dict[str, object], envelope["payload"])
    payload["text"] = "tampered"
    event_corrupt.backend.set(event_path, changed_event)
    with pytest.raises(CallLifecycleError) as event_error:
        event_corrupt.service.send(
            event_corrupt.actor,
            call_id=event_corrupt.call_id,
            request=request,
        )
    assert event_error.value.code == "EVENT_REPLAY_GAP"
    assert len(event_corrupt.provider.attempts) == 1

    mutation_corrupt = _harness()
    mutation_corrupt.service.send(
        mutation_corrupt.actor,
        call_id=mutation_corrupt.call_id,
        request=request,
    )
    snapshot = mutation_corrupt.backend.dump()
    mutation_path = next(path for path in snapshot if "/presenterMessages/" in path)
    changed_mutation = snapshot[mutation_path]
    changed_mutation["request_id"] = "presenter-message-00000000000000000000000000000000"
    mutation_corrupt.backend.set(mutation_path, changed_mutation)
    with pytest.raises(CallLifecycleError) as mutation_error:
        mutation_corrupt.service.send(
            mutation_corrupt.actor,
            call_id=mutation_corrupt.call_id,
            request=request,
        )
    assert mutation_error.value.code == "IDEMPOTENCY_CONFLICT"
    assert len(mutation_corrupt.provider.attempts) == 1


def test_publish_is_best_effort_and_mutation_keeps_no_raw_provider_message_name() -> None:
    harness = _harness()
    harness.publisher.fail = True

    result = harness.service.send(harness.actor, call_id=harness.call_id, request=_request())

    assert result.created is True
    assert len(_events(harness)) == 1
    snapshot = harness.backend.dump()
    mutation = next(value for path, value in snapshot.items() if "/presenterMessages/" in path)
    provider_name = f"{_binding(harness.call_id).conversation_name}/messages/"
    assert provider_name not in json.dumps(mutation, default=str)
    assert mutation["schema_version"] == "presenter_human_message_v1"
    assert mutation["controller_id"] == harness.actor.controller_id
    assert mutation["controller_epoch"] == harness.actor.controller_epoch


def test_voice_calls_refuse_typed_turns() -> None:
    harness = _harness()
    call = harness.calls.get_call(harness.call_id)
    assert call is not None
    call.modality = "voice"
    call.media_readiness_state = "ready"
    call.media_readiness = MediaReadinessRecord(
        caller=ParticipantMediaReadinessRecord(generation=1, ready=True),
        agent=ParticipantMediaReadinessRecord(generation=1, ready=True),
    )
    harness.backend.set(harness.calls.call_path(harness.call_id), call.model_dump(mode="python"))

    with pytest.raises(CallLifecycleError) as rejected:
        harness.service.send(harness.actor, call_id=harness.call_id, request=_request())

    assert rejected.value.status_code == 409
    assert rejected.value.code == "CALL_MODALITY_CONFLICT"
    assert rejected.value.message == "Voice calls do not accept typed turns."
    assert harness.provider.attempts == []


def test_known_provider_failure_502_publishes_host_delivery_failure() -> None:
    harness = _harness()
    harness.provider.error = ProviderError(400, "PROVIDER_INVALID_ARGUMENT")
    request = _request()

    with pytest.raises(CallLifecycleError) as failed:
        harness.service.send(harness.actor, call_id=harness.call_id, request=request)

    assert (failed.value.status_code, failed.value.code) == (502, "PROVIDER_INVALID_ARGUMENT")
    events = _events(harness)
    assert len(events) == 2
    assert events[0].envelope.payload.type == "human_message"
    assert events[1].envelope.payload.type == "host_delivery_failure"
    assert events[1].envelope.payload.failure_status == 502
    assert events[1].envelope.payload.failure_code == "PROVIDER_INVALID_ARGUMENT"
    assert events[1].envelope.payload.message_id == request.message_id
    assert len(harness.publisher.records) == 2
    assert harness.publisher.records[1].envelope.payload.type == "host_delivery_failure"


@pytest.mark.asyncio
async def test_submission_lock_orders_message_and_inquiry_on_same_conversation() -> None:
    harness = _harness()
    locks = harness.service.submission_locks
    execution_order: list[str] = []

    with locks.hold(harness.call_id):
        async def inquiry_task() -> None:
            async with locks.hold_async(harness.call_id):
                execution_order.append("inquiry")

        task = asyncio.create_task(inquiry_task())
        await asyncio.sleep(0.02)
        execution_order.append("message")
        assert execution_order == ["message"]

    await task
    assert execution_order == ["message", "inquiry"]
