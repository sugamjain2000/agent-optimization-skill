"""UIM relay: raw provider payloads reach the notifier only after durable commit."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.application import (
    InternalProviderDeliveryRejected,
    ProviderEventApplication,
    ProviderIngressObservation,
)
from companion_gateway.provider_events.models import (
    DecodedProviderEvent,
    InternalBidiProviderDelivery,
    ProviderIngressRetryableError,
)
from companion_gateway.provider_events.normalizer import ProviderNormalizationConfiguration
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import DocumentBackend, InMemoryDocumentBackend
from companion_gateway.runtime.store import StoredEventRecord

PROJECT = "neutral-demo"
LOCATION = "us-central1"
NAMESPACE = "demo"
APPLICATION_CONVERSATION = "call_0001"
PROVIDER_CONVERSATION = f"projects/{PROJECT}/locations/{LOCATION}/conversations/provider-call"
MESSAGE = f"{PROVIDER_CONVERSATION}/messages/provider-message"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/neutral-profile"
CONFIGURATION = ProviderNormalizationConfiguration(project_id=PROJECT, location=LOCATION)


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


class _Notifier:
    """Captures relay calls and can probe durable state at call time."""

    def __init__(self, *, backend: DocumentBackend | None = None, fail: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.receipt_seen_at_relay = False
        self._backend = backend
        self._fail = fail

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None:
        self.calls.append(
            {
                "data_type": data_type,
                "conversation": conversation,
                "data": data,
                "publish_time": publish_time,
                "message_id": message_id,
            }
        )
        if self._backend is not None:
            self.receipt_seen_at_relay = self.receipt_seen_at_relay or any(
                "providerEventReceipts" in path for path in self._backend.dump()
            )
        if self._fail:
            raise RuntimeError("SENTINEL_NOTIFIER_FAILURE")


def _repository(backend: DocumentBackend) -> ProviderEventRepository:
    return ProviderEventRepository(
        backend,
        namespace=NAMESPACE,
        project_id=PROJECT,
        location_id=LOCATION,
    )


def _register(backend: DocumentBackend, repository: ProviderEventRepository) -> None:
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
    repository.register_message_correlation(
        application_conversation_id=APPLICATION_CONVERSATION,
        provider_conversation_name=PROVIDER_CONVERSATION,
        provider_message_name=MESSAGE,
        operation_id="operation_0001",
        inquiry_id="inquiry_0001",
    )


def _payload() -> dict[str, object]:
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
            "payload": payload if payload is not None else _payload(),
        }
    )


def _application(
    repository: ProviderEventRepository,
    publisher: _Publisher,
    observations: list[ProviderIngressObservation],
    *,
    notifier: _Notifier | None = None,
) -> ProviderEventApplication:
    return ProviderEventApplication(
        repository=repository,
        normalization_configuration=CONFIGURATION,
        publisher=publisher,
        observe=observations.append,
        notifier=notifier,
    )


@pytest.mark.asyncio
async def test_committed_suggestion_relays_the_raw_payload_verbatim() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    notifier = _Notifier(backend=backend)
    event = _event()

    await _application(repository, publisher, [], notifier=notifier).ingest(event)

    assert len(notifier.calls) == 1
    relay = notifier.calls[0]
    assert relay["data_type"] == "human-agent-assistant-event"
    assert relay["conversation"] == PROVIDER_CONVERSATION
    # Byte equivalence: the exact payload JSON, not a normalized record.
    assert relay["data"] == json.dumps(event.payload)
    assert json.loads(relay["data"]) == event.payload
    assert relay["publish_time"] == "2026-08-29T12:00:00Z"
    assert relay["message_id"] == "delivery-0001"


@pytest.mark.asyncio
async def test_relay_runs_only_after_the_durable_commit_landed() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier(backend=backend)

    await _application(repository, _Publisher(), [], notifier=notifier).ingest(_event())

    assert notifier.receipt_seen_at_relay is True


@pytest.mark.asyncio
async def test_conversation_events_relay_as_lifecycle_data_type() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier()
    payload = {
        "conversation": PROVIDER_CONVERSATION,
        "type": "NEW_MESSAGE",
        "message": {"name": MESSAGE, "content": "hello", "participantRole": "END_USER"},
    }

    await _application(repository, _Publisher(), [], notifier=notifier).ingest(
        _event(kind="conversation", payload=payload)
    )

    assert [call["data_type"] for call in notifier.calls] == ["conversation-lifecycle-event"]
    assert notifier.calls[0]["data"] == json.dumps(payload)


@pytest.mark.asyncio
async def test_ingest_bidi_relays_provider_shaped_payloads() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier()
    payload = {
        "conversation": PROVIDER_CONVERSATION,
        "type": "NEW_MESSAGE",
        "message": {"name": MESSAGE, "content": "hello", "participantRole": "END_USER"},
    }
    delivery = InternalBidiProviderDelivery(
        kind="conversation",
        delivery_id="bidi-conversation-" + "a" * 40,
        payload=payload,
    )

    await _application(repository, _Publisher(), [], notifier=notifier).ingest_bidi(
        delivery,
        application_conversation_id=APPLICATION_CONVERSATION,
    )

    assert len(notifier.calls) == 1
    relay = notifier.calls[0]
    assert relay["data_type"] == "conversation-lifecycle-event"
    assert relay["conversation"] == PROVIDER_CONVERSATION
    assert relay["data"] == json.dumps(payload)
    assert relay["publish_time"] is None
    assert relay["message_id"] == delivery.delivery_id


@pytest.mark.asyncio
async def test_duplicate_delivery_relays_again_for_the_socket_tail() -> None:
    # Redelivery after a relay failure commits as an exact duplicate; the
    # notifier still receives it so the socket tail keeps at-least-once shape.
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier()
    application = _application(repository, _Publisher(), [], notifier=notifier)

    await application.ingest(_event())
    await application.ingest(_event())

    assert len(notifier.calls) == 2


@pytest.mark.asyncio
async def test_unbound_call_never_relays() -> None:
    # No provider binding registered: commit cannot resolve the call, so the
    # delivery retries and the notifier stays silent.
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    notifier = _Notifier()
    observations: list[ProviderIngressObservation] = []

    with pytest.raises(ProviderIngressRetryableError):
        await _application(repository, _Publisher(), observations, notifier=notifier).ingest(
            _event()
        )

    assert notifier.calls == []
    assert observations[-1].reason == "correlation_pending"


@pytest.mark.asyncio
async def test_normalization_rejection_never_relays() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier()

    await _application(repository, _Publisher(), [], notifier=notifier).ingest(
        _event(payload={"unexpected": True})
    )

    assert notifier.calls == []


@pytest.mark.asyncio
async def test_bidi_rejection_never_relays() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    notifier = _Notifier()
    delivery = InternalBidiProviderDelivery(
        kind="suggestion",
        delivery_id="bidi-suggestion-" + "b" * 40,
        payload={"unrecognized": True},
    )

    with pytest.raises(InternalProviderDeliveryRejected):
        await _application(repository, _Publisher(), [], notifier=notifier).ingest_bidi(
            delivery,
            application_conversation_id=APPLICATION_CONVERSATION,
        )

    assert notifier.calls == []


@pytest.mark.asyncio
async def test_notifier_failure_cannot_rewrite_a_durable_commit() -> None:
    # The socket tail is best-effort, matching the broadcaster's own policy:
    # a failed emit logs and leaves the committed receipt and records intact.
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()
    notifier = _Notifier(fail=True)

    await _application(repository, publisher, [], notifier=notifier).ingest(_event())

    assert notifier.calls
    assert publisher.records
    assert any("providerEventReceipts" in path for path in backend.dump())


@pytest.mark.asyncio
async def test_ingest_without_notifier_still_commits() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    _register(backend, repository)
    publisher = _Publisher()

    await _application(repository, publisher, []).ingest(_event())

    assert publisher.records
