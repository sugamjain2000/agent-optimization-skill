"""Atomic call-state policy for authenticated provider delivery."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    CallState,
    ProviderBindingRecord,
    RoomLifecycleRecord,
    TerminalIntentRecord,
    TerminalReason,
)
from companion_gateway.events.models import ProactiveGuidanceEventPayload, SummaryEventPayload
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.application import ProviderEventApplication
from companion_gateway.provider_events.models import DecodedProviderEvent, ProviderIngressRetryableError
from companion_gateway.provider_events.normalizer import (
    ProviderNormalizationConfiguration,
    ProviderNormalizationResult,
    normalize_provider_delivery,
)
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

NAMESPACE = "neutral-demo"
APPLICATION_CONVERSATION = "call_terminal_policy_0001"
PROVIDER_CONVERSATION = "projects/neutral-project/locations/us-central1/conversations/provider-conversation"
PROFILE = "projects/neutral-project/locations/us-central1/conversationProfiles/neutral-profile"
AGENT_PARTICIPANT = f"{PROVIDER_CONVERSATION}/participants/human-agent"
CALLER_PARTICIPANT = f"{PROVIDER_CONVERSATION}/participants/end-user"
NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
CONFIGURATION = ProviderNormalizationConfiguration(
    project_id="neutral-project",
    location="us-central1",
)


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


def _repository(backend: InMemoryDocumentBackend) -> ProviderEventRepository:
    repository = ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id="neutral-project",
        location_id="us-central1",
    )
    repository.register_binding(
        application_conversation_id=APPLICATION_CONVERSATION,
        conversation_profile_name=PROFILE,
        binding=ProviderBinding(
            conversation_id="provider-conversation",
            conversation_name=PROVIDER_CONVERSATION,
            agent_participant_id="human-agent",
            agent_participant_name=AGENT_PARTICIPANT,
            caller_participant_id="end-user",
            caller_participant_name=CALLER_PARTICIPANT,
        ),
    )
    return repository


def _call(
    state: CallState,
    *,
    provider_ready: bool = True,
    terminal_reason: TerminalReason | None = None,
) -> CallRecord:
    binding = ProviderBindingRecord(
        conversation_id="provider-conversation",
        conversation_name=PROVIDER_CONVERSATION,
        agent_participant_id="human-agent",
        agent_participant_name=AGENT_PARTICIPANT,
        caller_participant_id="end-user",
        caller_participant_name=CALLER_PARTICIPANT,
    )
    return CallRecord.model_validate(
        {
            "id": APPLICATION_CONVERSATION,
            "room_slug": "demo-room",
            "room_generation": 1,
            "caller_session_id": "caller-session-0001",
            "agent_session_id": "agent-session-0001",
            "modality": "chat",
            "state": state,
            "pair_binding_state": "ready" if state != "offering" else "not_started",
            "provider_setup_state": "ready" if provider_ready else "not_started",
            "provider_binding": binding if provider_ready else None,
            "media_readiness_state": "not_required",
            "terminal_intent": (
                TerminalIntentRecord(reason=terminal_reason, requested_at=NOW)
                if terminal_reason is not None
                else None
            ),
            "offer_expires_at": NOW + timedelta(seconds=30),
            "created_at": NOW,
            "updated_at": NOW,
            "accepted_at": NOW if state != "offering" else None,
            "active_at": NOW if state in {"active", "reconnecting", "complete", "failed"} else None,
            "ended_at": NOW if state in {"complete", "failed", "declined", "expired"} else None,
            "failure_code": "PROVIDER_FAILED" if state == "failed" else None,
        }
    )


def _set_call(backend: InMemoryDocumentBackend, call: CallRecord) -> None:
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{APPLICATION_CONVERSATION}",
        call.model_dump(mode="python"),
    )


def _set_live_family(backend: InMemoryDocumentBackend, call: CallRecord) -> None:
    _set_call(backend, call)
    root = f"namespaces/{NAMESPACE}/components/callLifecycle"
    backend.set(
        f"{root}/state/room",
        RoomLifecycleRecord(
            room_slug=call.room_slug,
            room_generation=call.room_generation,
            active_call_id=call.id,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )
    backend.set(
        f"{root}/state/agentPresence",
        AgentPresenceRecord(
            agent_session_id=call.agent_session_id,
            room_slug=call.room_slug,
            room_generation=call.room_generation,
            state="active",
            controller_id="agent-controller-0001",
            controller_epoch=1,
            lease_expires_at=NOW + timedelta(seconds=45),
            reserved_call_id=call.id,
            version=1,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )


def _event(message_id: str) -> DecodedProviderEvent:
    return DecodedProviderEvent(
        kind="suggestion",
        message_id=message_id,
        publish_time="2026-08-29T12:00:00Z",
        subscription="projects/neutral-project/subscriptions/provider-events",
        attributes={},
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "companionSuggestion": {
                            "guidances": [
                                {
                                    "guidanceId": "guidance-one",
                                    "displayTitle": "Verify the caller",
                                    "suggestedAction": "Follow the approved steps.",
                                }
                            ]
                        }
                    }
                }
            ],
        },
    )


def _summary_event(message_id: str) -> DecodedProviderEvent:
    return DecodedProviderEvent(
        kind="suggestion",
        message_id=message_id,
        publish_time="2026-08-29T12:00:00Z",
        subscription="projects/neutral-project/subscriptions/provider-events",
        attributes={},
        payload={
            "conversation": PROVIDER_CONVERSATION,
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {
                            "summarySections": [
                                {"section": "Resolution", "summary": "The request was resolved."}
                            ]
                        }
                    }
                }
            ],
        },
    )


def _application(
    repository: ProviderEventRepository,
    publisher: _Publisher,
    *,
    normalizer: Callable[
        [DecodedProviderEvent, ProviderNormalizationConfiguration],
        ProviderNormalizationResult,
    ] = normalize_provider_delivery,
) -> ProviderEventApplication:
    return ProviderEventApplication(
        repository=repository,
        normalization_configuration=CONFIGURATION,
        publisher=publisher,
        normalizer=normalizer,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_ready", [False, True])
async def test_connecting_retries_without_receipt_even_when_provider_is_ready(
    provider_ready: bool,
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call("connecting", provider_ready=provider_ready))

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher()).ingest(_event("delivery-not-ready"))

    assert not any("providerEventReceipts" in path for path in backend.dump())
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APPLICATION_CONVERSATION,
        ).latest_sequence
        == 0
    )


@pytest.mark.asyncio
async def test_missing_or_corrupt_call_state_retries_without_receipt() -> None:
    for corrupt in (False, True):
        backend = InMemoryDocumentBackend()
        repository = _repository(backend)
        if corrupt:
            backend.set(
                f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{APPLICATION_CONVERSATION}",
                {"state": "active", "provider_setup_state": "ready"},
            )

        with pytest.raises(ProviderIngressRetryableError):
            await _application(repository, _Publisher()).ingest(_event(f"delivery-invalid-call-{corrupt}"))

        assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["connecting", "active", "reconnecting"])
async def test_live_provider_ready_call_accepts_guidance(state: CallState) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_live_family(backend, _call(state))
    publisher = _Publisher()

    await _application(repository, publisher).ingest(_event("delivery-active"))

    assert len(publisher.records) == 1
    assert isinstance(publisher.records[0].envelope.payload, ProactiveGuidanceEventPayload)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "corruption",
    [
        "missing-room",
        "wrong-room-call",
        "missing-presence",
        "wrong-presence-agent",
        "wrong-presence-room",
        "inactive-presence",
        "wrong-reservation",
    ],
)
async def test_live_delivery_retries_when_active_family_is_incomplete_or_corrupt(
    corruption: str,
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    call = _call("active")
    _set_live_family(backend, call)
    root = f"namespaces/{NAMESPACE}/components/callLifecycle"
    if corruption == "missing-room":
        backend.delete(f"{root}/state/room")
    elif corruption == "wrong-room-call":
        room = backend.get(f"{root}/state/room")
        assert room is not None
        backend.set(f"{root}/state/room", {**room, "active_call_id": "other-call-0001"})
    elif corruption == "missing-presence":
        backend.delete(f"{root}/state/agentPresence")
    else:
        presence = backend.get(f"{root}/state/agentPresence")
        assert presence is not None
        updates_by_corruption: dict[str, dict[str, object]] = {
            "wrong-presence-agent": {"agent_session_id": "other-agent-0001"},
            "wrong-presence-room": {"room_generation": 2},
            "inactive-presence": {"state": "available", "reserved_call_id": None},
            "wrong-reservation": {"reserved_call_id": "other-call-0001"},
        }
        updates = updates_by_corruption[corruption]
        backend.set(f"{root}/state/agentPresence", {**presence, **updates})

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher()).ingest(_event(f"delivery-family-{corruption}"))

    assert not any("providerEventReceipts" in path for path in backend.dump())
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APPLICATION_CONVERSATION,
        ).latest_sequence
        == 0
    )


@pytest.mark.asyncio
async def test_live_delivery_retries_when_call_provider_binding_does_not_match_index() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    call = _call("active")
    mismatched = call.model_copy(
        update={
            "provider_binding": ProviderBindingRecord(
                conversation_id="different-provider",
                conversation_name=(
                    "projects/neutral-project/locations/us-central1/conversations/different-provider"
                ),
                agent_participant_id="different-agent",
                agent_participant_name=(
                    "projects/neutral-project/locations/us-central1/conversations/"
                    "different-provider/participants/different-agent"
                ),
                caller_participant_id="different-caller",
                caller_participant_name=(
                    "projects/neutral-project/locations/us-central1/conversations/"
                    "different-provider/participants/different-caller"
                ),
            )
        }
    )
    _set_live_family(backend, mismatched)

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher()).ingest(_event("delivery-binding-mismatch"))

    assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.asyncio
async def test_post_call_summary_retries_when_call_provider_binding_does_not_match_index() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    call = _call("complete", terminal_reason="end")
    binding = call.provider_binding
    assert binding is not None
    mismatched_binding = ProviderBindingRecord(
        conversation_id=binding.conversation_id,
        conversation_name=binding.conversation_name,
        agent_participant_id="other-agent",
        agent_participant_name=f"{PROVIDER_CONVERSATION}/participants/other-agent",
        caller_participant_id="end-user",
        caller_participant_name=CALLER_PARTICIPANT,
    )
    _set_call(backend, call.model_copy(update={"provider_binding": mismatched_binding}))

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher()).ingest(
            _summary_event("delivery-summary-binding-mismatch")
        )

    assert not any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "terminal_reason"),
    [
        ("declined", None),
        ("expired", None),
        ("failed", "failure"),
        ("complete", "end"),
    ],
)
async def test_terminal_call_durably_drops_late_guidance(
    state: CallState,
    terminal_reason: TerminalReason | None,
) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call(state, terminal_reason=terminal_reason))
    publisher = _Publisher()
    event = _event(f"delivery-{state}")
    application = _application(repository, publisher)

    await application.ingest(event)
    await application.ingest(event)

    assert publisher.records == []
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"
    assert receipt["event_count"] == 0
    assert receipt["event_sequences"] == []
    assert (
        FirestoreEventRepository(
            backend,
            namespace=NAMESPACE,
            conversation_id=APPLICATION_CONVERSATION,
        ).latest_sequence
        == 0
    )


@pytest.mark.asyncio
async def test_complete_ended_call_accepts_only_recognized_post_call_summary() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call("complete", terminal_reason="end"))
    publisher = _Publisher()

    await _application(repository, publisher).ingest(_summary_event("delivery-summary"))

    assert len(publisher.records) == 1
    assert isinstance(publisher.records[0].envelope.payload, SummaryEventPayload)
    assert publisher.records[0].visible_to == frozenset({"agent"})
    stored = backend.get(f"namespaces/{NAMESPACE}/components/callLifecycle/calls/{APPLICATION_CONVERSATION}")
    assert stored is not None
    assert CallRecord.model_validate(stored).state == "complete"


@pytest.mark.asyncio
async def test_complete_call_drops_a_delivery_mixing_summary_and_guidance() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call("complete", terminal_reason="end"))
    publisher = _Publisher()
    event = _summary_event("delivery-mixed-summary")
    event.payload["suggestionResults"] = _event("unused").payload["suggestionResults"]

    await _application(repository, publisher).ingest(event)

    assert publisher.records == []
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"


@pytest.mark.asyncio
async def test_reset_call_drops_post_call_summary() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call("complete", terminal_reason="reset"))
    publisher = _Publisher()

    await _application(repository, publisher).ingest(_summary_event("delivery-reset-summary"))

    assert publisher.records == []
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"


@pytest.mark.asyncio
async def test_terminal_drop_does_not_require_a_late_message_correlation() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_call(backend, _call("complete", terminal_reason="end"))
    event = _event("delivery-late-uncorrelated")
    generated = event.payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"]  # type: ignore[index]
    generated["latestMessage"] = f"{PROVIDER_CONVERSATION}/messages/late-message"  # type: ignore[index]

    await _application(repository, _Publisher()).ingest(event)

    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"
    assert receipt["provider_message_digest"] is not None


@pytest.mark.asyncio
async def test_terminal_transition_between_normalization_and_commit_wins_atomically() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_live_family(backend, _call("active"))
    publisher = _Publisher()
    normalized = threading.Event()
    release = threading.Event()

    def blocked_normalizer(
        event: DecodedProviderEvent,
        configuration: ProviderNormalizationConfiguration,
    ) -> ProviderNormalizationResult:
        result = normalize_provider_delivery(event, configuration)
        normalized.set()
        assert release.wait(1)
        return result

    task = asyncio.create_task(
        _application(repository, publisher, normalizer=blocked_normalizer).ingest(
            _event("delivery-raced-end")
        )
    )
    assert await asyncio.to_thread(normalized.wait, 1)
    _set_call(backend, _call("complete", terminal_reason="end"))
    release.set()
    await task

    assert publisher.records == []
    receipt = next(value for path, value in backend.dump().items() if "providerEventReceipts" in path)
    assert receipt["outcome"] == "no_op"


@pytest.mark.asyncio
async def test_exact_accepted_retry_after_end_remains_duplicate() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _set_live_family(backend, _call("active"))
    publisher = _Publisher()
    event = _event("delivery-before-end")
    application = _application(repository, publisher)
    await application.ingest(event)

    _set_call(backend, _call("complete", terminal_reason="end"))
    await application.ingest(event)

    assert len(publisher.records) == 1
    receipts = [value for path, value in backend.dump().items() if "providerEventReceipts" in path]
    assert len(receipts) == 1
    assert receipts[0]["outcome"] == "events"
    assert receipts[0]["event_count"] == 1
