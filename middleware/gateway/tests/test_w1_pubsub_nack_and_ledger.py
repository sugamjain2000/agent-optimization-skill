"""Tests for Wave 1 A2: Pub/Sub shared-topic NACK, RelayLedger cross-source dedup, and CONVERSATION_FINISHED hold."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.events.stream import CallEventBroadcaster
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.application import ProviderEventApplication
from companion_gateway.provider_events.models import DecodedProviderEvent, ProviderIngressRetryableError
from companion_gateway.provider_events.normalizer import ProviderNormalizationConfiguration
from companion_gateway.provider_events.pull import ProviderPullIngress, PullSubscriptionBinding
from companion_gateway.provider_events.relay_ledger import RelayLedger, answer_records
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend


class _RecordingNotifier:
    def __init__(self) -> None:
        self.relayed: list[tuple[str, str, str]] = []

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None:
        del data, publish_time
        self.relayed.append((data_type, conversation, message_id))


def test_relay_ledger_dedups_cross_source_answer_records_while_keeping_same_source_retries() -> None:
    ledger = RelayLedger()
    conv = "projects/cymbal-demo/locations/us/conversations/conv-1"
    payload = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "answerRecord": f"{conv}/answerRecords/ar-101",
                    "companionSuggestion": {},
                }
            }
        ]
    }
    assert answer_records(payload) == [f"{conv}/answerRecords/ar-101"]
    # First arrival via inline/BiDi relays
    assert ledger.claim_payload(conv, payload, "inline") is True
    # Same-source retry stays allowed
    assert ledger.claim_payload(conv, payload, "inline") is True
    # Opposite-source duplicate from Pub/Sub is suppressed!
    assert ledger.claim_payload(conv, payload, "pubsub") is False


async def test_shared_pubsub_topic_nacks_unbound_conversation_and_holds_conversation_finished() -> None:
    backend = InMemoryDocumentBackend()
    repo = ProviderEventRepository(
        backend,
        namespace="demo-console",
        project_id="cymbal-demo",
        location_id="us",
    )
    notifier = _RecordingNotifier()
    app = ProviderEventApplication(
        repository=repo,
        normalization_configuration=ProviderNormalizationConfiguration(
            project_id="cymbal-demo",
            location="us",
        ),
        publisher=CallEventBroadcaster(),
        pending_delivery_has_live_authority=lambda: True,
        notifier=notifier,
        hold_conversation_finished=lambda conv: not app.relay_ledger.is_wrap_up_completed(conv),
    )

    # 1. Foreign conversation on a shared Pub/Sub topic raises retryable error -> NACK
    sub_name = "projects/cymbal-demo/subscriptions/shared-conv-sub"
    foreign_conv = "projects/cymbal-demo/locations/us/conversations/foreign-conv"
    foreign_event = DecodedProviderEvent(
        kind="conversation",
        message_id="msg-foreign-1",
        subscription=sub_name,
        publish_time=None,
        attributes={},
        payload={
            "conversation": foreign_conv,
            "type": "NEW_MESSAGE",
            "newMessagePayload": {
                "name": f"{foreign_conv}/messages/m1",
                "content": "Hello",
                "participantRole": "END_USER",
            },
        },
    )
    with pytest.raises(ProviderIngressRetryableError):
        await app.ingest(foreign_event)

    # Verify ProviderPullIngress NACKs unowned messages via :modifyAckDeadline ackDeadlineSeconds=0
    nack_requests: list[dict[str, Any]] = []

    class _StaticToken:
        async def token(self) -> str:
            return "test-token"

    async def _pubsub_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith(":modifyAckDeadline"):
            nack_requests.append(json.loads(req.content.decode("utf-8")))
        return httpx.Response(200, json={})

    pull_ingress = ProviderPullIngress(
        bindings=[PullSubscriptionBinding(subscription=sub_name, kind="conversation")],
        project="cymbal-demo",
        ingress=app,
        token_source=_StaticToken(),
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(_pubsub_handler)),
    )
    encoded_foreign = base64.b64encode(json.dumps(foreign_event.payload).encode("utf-8")).decode("ascii")
    outcome_foreign = await pull_ingress._handle(
        PullSubscriptionBinding(subscription=sub_name, kind="conversation"),
        {
            "ackId": "ack-foreign-1",
            "message": {"messageId": "msg-foreign-1", "data": encoded_foreign},
        },
    )
    assert outcome_foreign == "released"
    await pull_ingress._release(sub_name, ["ack-foreign-1"])
    assert nack_requests == [{"ackIds": ["ack-foreign-1"], "ackDeadlineSeconds": 0}]
    await pull_ingress.aclose()

    # 2. Bound conversation holds CONVERSATION_FINISHED UIM relay until wrap-up is marked completed
    def _seed_active_call(call_id: str, conv_name: str) -> None:
        repo.register_binding(
            application_conversation_id=call_id,
            conversation_profile_name="projects/cymbal-demo/locations/us/conversationProfiles/prof-1",
            binding=ProviderBinding(
                conversation_id=conv_name.rsplit("/", 1)[-1],
                conversation_name=conv_name,
                agent_participant_id="agent-1",
                agent_participant_name=f"{conv_name}/participants/agent-1",
                caller_participant_id="caller-1",
                caller_participant_name=f"{conv_name}/participants/caller-1",
            ),
        )
        now = datetime(2026, 11, 9, 4, 0, tzinfo=UTC)
        backend.set(
            f"namespaces/demo-console/components/callLifecycle/calls/{call_id}",
            CallRecord(
                id=call_id,
                room_slug="demo-room",
                room_generation=1,
                caller_session_id="caller-session-0001",
                agent_session_id="agent-session-0001",
                modality="chat",
                state="active",
                pair_binding_state="ready",
                provider_setup_state="ready",
                provider_binding=ProviderBindingRecord(
                    conversation_id=conv_name.rsplit("/", 1)[-1],
                    conversation_name=conv_name,
                    agent_participant_id="agent-1",
                    agent_participant_name=f"{conv_name}/participants/agent-1",
                    caller_participant_id="caller-1",
                    caller_participant_name=f"{conv_name}/participants/caller-1",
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
            "namespaces/demo-console/components/callLifecycle/state/room",
            RoomLifecycleRecord(
                room_slug="demo-room",
                room_generation=1,
                active_call_id=call_id,
                updated_at=now,
            ).model_dump(mode="python"),
        )
        backend.set(
            "namespaces/demo-console/components/callLifecycle/state/agentPresence",
            AgentPresenceRecord(
                agent_session_id="agent-session-0001",
                room_slug="demo-room",
                room_generation=1,
                state="active",
                controller_id="agent-controller-0001",
                controller_epoch=1,
                lease_expires_at=now + timedelta(seconds=45),
                reserved_call_id=call_id,
                version=1,
                updated_at=now,
            ).model_dump(mode="python"),
        )

    bound_conv = "projects/cymbal-demo/locations/us/conversations/bound-conv"
    _seed_active_call("call_bound_01", bound_conv)
    hold_flag = True
    app._hold_conversation_finished = lambda _conv: hold_flag
    finished_event = DecodedProviderEvent(
        kind="conversation",
        message_id="msg-fin-1",
        subscription=sub_name,
        publish_time=None,
        attributes={},
        payload={
            "conversation": bound_conv,
            "type": "CONVERSATION_FINISHED",
        },
    )
    outcome = await app.ingest(finished_event)
    assert outcome == "delivered"
    # Held while wrap-up is still active
    assert notifier.relayed == []

    # Once wrap-up completes, CONVERSATION_FINISHED is relayed to UIM
    bound_conv_2 = "projects/cymbal-demo/locations/us/conversations/bound-conv-2"
    _seed_active_call("call_bound_02", bound_conv_2)
    hold_flag = False
    finished_event_2 = DecodedProviderEvent(
        kind="conversation",
        message_id="msg-fin-2",
        subscription=sub_name,
        publish_time=None,
        attributes={},
        payload={
            "conversation": bound_conv_2,
            "type": "CONVERSATION_FINISHED",
        },
    )
    await app.ingest(finished_event_2)
    assert notifier.relayed == [("conversation-lifecycle-event", bound_conv_2, "msg-fin-2")]
