"""Synthetic-provider acceptance for the signed two-browser text runtime."""

from __future__ import annotations

import base64
import concurrent.futures
import json
import time
from datetime import datetime
from http.cookies import SimpleCookie
from typing import Any, cast

from fastapi.testclient import TestClient

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
)
from companion_gateway.main import create_app
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderMessageSubmission,
    deterministic_conversation_id,
)
from companion_gateway.provider_events.decoder import decode_provider_event
from companion_gateway.provider_events.models import PubSubEnvelope
from companion_gateway.runtime.composition import RuntimeSecrets

PROJECT = "neutral-project"
LOCATION = "us-central1"
PROFILE_ID = "neutral-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"


class _SyntheticProvider:
    """One hermetic transport implementing the app-owned Dialogflow seam."""

    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE
        self.setup_calls: list[str] = []
        self.message_attempts: list[tuple[str, str, str, datetime]] = []
        self.reactive_attempts: list[tuple[str, str, str, datetime]] = []
        self.summary_calls: list[str] = []
        self.complete_calls: list[str] = []
        self.cleanup_calls: list[str] = []
        self.closed = False

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        provider_id = deterministic_conversation_id(call_id)
        conversation = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{provider_id}"
        return ProviderBinding(
            conversation_id=provider_id,
            conversation_name=conversation,
            agent_participant_id="synthetic-agent",
            agent_participant_name=f"{conversation}/participants/synthetic-agent",
            caller_participant_id="synthetic-caller",
            caller_participant_name=f"{conversation}/participants/synthetic-caller",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        self.setup_calls.append(call_id)
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del language_code
        self.message_attempts.append((participant_name, text, request_id, message_send_time))
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del language_code
        self.reactive_attempts.append((participant_name, query, request_id, message_send_time))
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def generate_summary(self, conversation_name: str) -> dict[str, object]:
        self.summary_calls.append(conversation_name)
        return {
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {
                            "summarySections": [
                                {
                                    "section": "OVERVIEW",
                                    "summary": "The synthetic call reached a safe resolution.",
                                }
                            ]
                        }
                    }
                }
            ]
        }

    async def complete_conversation(self, conversation_name: str) -> dict[str, object]:
        self.complete_calls.append(conversation_name)
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        self.cleanup_calls.append(call_id)
        return True

    async def aclose(self) -> None:
        self.closed = True


class _Browser:
    def __init__(self, *, role: str, controller_id: str, session_cookie: str) -> None:
        self.role = role
        self.controller_id = controller_id
        self.epoch = 1
        self.session_cookie = session_cookie

    def headers(self) -> dict[str, str]:
        return {
            "Cookie": self.session_cookie,
            "X-Pilot-Controller-ID": self.controller_id,
            "X-Pilot-Controller-Epoch": str(self.epoch),
        }


def _config() -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE_ID,
        ),
        features=FeatureConfig(text=True),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
    )


def _cookie_pair(response: Any) -> str:
    parsed = SimpleCookie()
    parsed.load(response.headers["set-cookie"])
    name, morsel = next(iter(parsed.items()))
    return f"{name}={morsel.value}"


def _join(client: TestClient, *, role: str, controller_id: str) -> _Browser:
    client.cookies.clear()
    primed = client.get("/api/v1/tenants/demo-tenant/public")
    assert primed.status_code == 200
    browser_cookie = _cookie_pair(primed)
    client.cookies.clear()
    joined = client.post(
        "/api/v1/sessions",
        headers={"Cookie": browser_cookie, "Idempotency-Key": f"join-{role}-0001"},
        json={
            "tenantSlug": "demo-tenant",
            "instanceSlug": "demo-room",
            "role": role,
            "controllerId": controller_id,
        },
    )
    assert joined.status_code == 201, joined.text
    return _Browser(
        role=role,
        controller_id=controller_id,
        session_cookie=_cookie_pair(joined),
    )


def _pubsub_message(payload: object, *, message_id: str) -> dict[str, object]:
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    return {
        "message": {
            "data": encoded,
            "messageId": message_id,
            "publishTime": "2026-08-29T12:00:00Z",
            "attributes": {"source": "synthetic-agent-assist"},
        },
        "subscription": "projects/neutral-project/subscriptions/synthetic-agent-assist",
    }


def _deliver_suggestion(client: TestClient, app: Any, envelope: dict[str, object]) -> None:
    """Hand one synthetic Pub/Sub message to the ingest handler pull uses."""
    event = decode_provider_event(PubSubEnvelope.model_validate(envelope), "suggestion")
    assert client.portal is not None
    client.portal.call(app.state.runtime.provider_application.ingest, event)


def _replay(client: TestClient, browser: _Browser, call_id: str) -> dict[str, Any]:
    response = client.get(
        f"/api/v1/calls/{call_id}/events",
        params={"afterSequence": 0, "limit": 200},
        headers=browser.headers(),
    )
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "no-store"
    return cast(dict[str, Any], response.json())


def _message(identity: str, text: str, last_sequence: int) -> dict[str, object]:
    return {
        "messageId": identity,
        "text": text,
        "idempotencyKey": f"mutation-{identity}",
        "lastSequence": last_sequence,
    }


def test_two_signed_browsers_complete_replay_private_assistance_and_repeat_call() -> None:
    provider = _SyntheticProvider()
    app = create_app(
        _config(),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        provider_client=cast(DialogflowClient, provider),
    )

    with TestClient(app) as client:
        caller = _join(client, role="caller", controller_id="caller-controller")
        agent = _join(client, role="agent", controller_id="agent-controller")
        client.cookies.clear()

        available = client.put(
            "/api/v1/agent/presence",
            headers=agent.headers(),
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
        )
        assert available.status_code == 200
        offered = client.post(
            "/api/v1/calls",
            headers=caller.headers(),
            json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
        )
        assert offered.status_code == 201
        discovered = client.get("/api/v1/agent/offer", headers=agent.headers())
        assert discovered.status_code == 200
        assert discovered.json() == offered.json()
        call_id = str(discovered.json()["callId"])
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent.headers(),
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert accepted.status_code == 200
        assert accepted.json()["state"] == "active"

        caller_message = _message("caller-message-0001", "I need help with my request.", 0)
        caller_sent = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller.headers(),
            json=caller_message,
        )
        assert caller_sent.status_code == 201
        agent_sent = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=agent.headers(),
            json=_message("agent-message-000001", "I can help with that.", 1),
        )
        assert agent_sent.status_code == 201
        retried = client.post(
            f"/api/v1/calls/{call_id}/messages",
            headers=caller.headers(),
            json=caller_message,
        )
        assert retried.status_code == 200
        assert retried.json() == caller_sent.json()
        assert len(provider.message_attempts) == 2
        assert provider.message_attempts[0][0].endswith("/participants/synthetic-caller")
        assert provider.message_attempts[1][0].endswith("/participants/synthetic-agent")

        transcript = _replay(client, caller, call_id)
        assert [event["payload"]["authorRole"] for event in transcript["events"]] == [
            "end_user",
            "human_agent",
        ]

        binding = provider.binding(call_id)
        proactive_message = f"{binding.conversation_name}/messages/{provider.message_attempts[0][2]}"
        _deliver_suggestion(
            client,
            app,
            _pubsub_message(
                {
                    "conversation": binding.conversation_name,
                    "suggestionResults": [
                        {
                            "generateCompanionSuggestionsResponse": {
                                "latestMessage": proactive_message,
                                "companionSuggestion": {
                                    "guidances": [
                                        {
                                            "guidanceId": "guidance-synthetic-0001",
                                            "displayTitle": "Verify the request",
                                            "suggestedAction": "Follow the approved neutral process.",
                                        }
                                    ]
                                },
                            }
                        }
                    ],
                },
                message_id="synthetic-proactive-0001",
            ),
        )

        proactive_page = _replay(client, agent, call_id)
        guidance_id = next(
            str(event["payload"]["guidanceId"])
            for event in proactive_page["events"]
            if event["payload"]["type"] == "proactive_guidance"
        )

        inquiry_cursor = proactive_page["latestSequence"]
        inquiry = client.post(
            "/api/v1/kit/inquiry",
            headers=agent.headers(),
            json={
                "conversation": call_id,
                "query": "What should I do next?",
                "operationId": "operation-synthetic-0001",
                "inquiryId": "inquiry-synthetic-0001",
                "idempotencyKey": "inquiry-key-0001",
                "lastSequence": inquiry_cursor,
            },
        )
        assert inquiry.status_code == 202
        reactive_message = f"{binding.conversation_name}/messages/{provider.reactive_attempts[0][2]}"
        _deliver_suggestion(
            client,
            app,
            _pubsub_message(
                {
                    "conversation": binding.conversation_name,
                    "suggestionResults": [
                        {
                            "generateCompanionSuggestionsResponse": {
                                "latestMessage": reactive_message,
                                "companionSuggestion": {
                                    "reactiveResponse": {"response": "Use the approved synthetic workflow."}
                                },
                            }
                        }
                    ],
                },
                message_id="synthetic-reactive-0001",
            ),
        )

        summary_cursor = _replay(client, agent, call_id)["latestSequence"]
        summary = client.post(
            "/api/v1/kit/summary",
            headers=agent.headers(),
            json={
                "conversation": call_id,
                "sections": ["overview"],
                "idempotencyKey": "summary-key-0001",
                "lastSequence": summary_cursor,
            },
        )
        assert summary.status_code == 202
        assert summary.json()["state"] == "completed"

        ratings: list[tuple[str, str | None]] = [
            ("HELPFUL", None),
            ("UNHELPFUL", "INAPPROPRIATE"),
            ("CLICKED_AND_COPIED", None),
            ("DISMISSED", None),
        ]
        feedback_responses = []
        last_feedback_body: dict[str, object] | None = None
        for rating, reason in ratings:
            feedback_cursor = _replay(client, agent, call_id)["latestSequence"]
            body: dict[str, object] = {
                "conversation": call_id,
                "suggestionId": guidance_id,
                "rating": rating,
                "sequence": feedback_cursor,
                "turnIndex": 1,
            }
            if reason is not None:
                body["reasonCode"] = reason
            feedback_responses.append(client.post("/api/v1/kit/feedback", headers=agent.headers(), json=body))
            last_feedback_body = body
        assert [response.status_code for response in feedback_responses] == [201, 201, 201, 201]
        assert last_feedback_body is not None
        repeated_feedback = client.post(
            "/api/v1/kit/feedback",
            headers=agent.headers(),
            json=last_feedback_body,
        )
        assert repeated_feedback.status_code == 200

        caller_page = _replay(client, caller, call_id)
        agent_page = _replay(client, agent, call_id)
        caller_types = [event["payload"]["type"] for event in caller_page["events"]]
        agent_types = [event["payload"]["type"] for event in agent_page["events"]]
        assert caller_types == ["human_message", "human_message"]
        assert {"proactive_guidance", "operator_inquiry", "companion_message", "summary"}.issubset(
            agent_types
        )
        assert agent_types.count("host_feedback") == 4
        assert caller_page["nextSequence"] == agent_page["nextSequence"]
        assert caller_page["latestSequence"] == agent_page["latestSequence"]

        hidden_page = client.get(
            f"/api/v1/calls/{call_id}/events",
            params={"afterSequence": 2, "limit": 1},
            headers=caller.headers(),
        )
        assert hidden_page.status_code == 200
        assert hidden_page.json()["events"] == []
        assert hidden_page.json()["nextSequence"] == 3
        future_cursor = client.get(
            f"/api/v1/calls/{call_id}/events",
            params={"afterSequence": agent_page["latestSequence"] + 1},
            headers=caller.headers(),
        )
        assert future_cursor.status_code == 409
        assert future_cursor.json()["error"]["code"] == "EVENT_REPLAY_GAP"

        def read_caller_live_stream() -> Any:
            return client.get(
                "/api/v1/kit/stream",
                headers={"Cookie": caller.session_cookie},
                params={
                    "conversationId": call_id,
                    "controllerId": caller.controller_id,
                    "controllerEpoch": caller.epoch,
                    "afterSequence": 2,
                },
            )

        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            live_response = executor.submit(read_caller_live_stream)
            deadline = time.monotonic() + 2
            while app.state.runtime.broadcaster.subscriber_count(call_id) != 1:
                assert time.monotonic() < deadline
                time.sleep(0.01)

            live_feedback_cursor = _replay(client, agent, call_id)["latestSequence"]
            live_feedback = client.post(
                "/api/v1/kit/feedback",
                headers=agent.headers(),
                json={
                    "conversation": call_id,
                    "suggestionId": guidance_id,
                    "rating": "HELPFUL",
                    "sequence": live_feedback_cursor,
                    "turnIndex": 2,
                },
            )
            assert live_feedback.status_code == 201
            after_feedback = _replay(client, agent, call_id)["latestSequence"]
            live_public = client.post(
                f"/api/v1/calls/{call_id}/messages",
                headers=agent.headers(),
                json=_message("live-public-0001", "A public transcript update.", after_feedback),
            )
            assert live_public.status_code == 201
            time.sleep(0.05)

            caller_takeover = client.put(
                "/api/v1/session/controller",
                headers={"Cookie": caller.session_cookie},
                json={"controllerId": "caller-controller-new", "takeOver": True},
            )
            assert caller_takeover.status_code == 200
            assert caller_takeover.json()["epoch"] == 2
            stale_caller_headers = caller.headers()
            after_live = _replay(client, agent, call_id)["latestSequence"]
            post_revoke = client.post(
                f"/api/v1/calls/{call_id}/messages",
                headers=agent.headers(),
                json=_message("post-revoke-0001", "This arrives after revocation.", after_live),
            )
            assert post_revoke.status_code == 201
            streamed = live_response.result(timeout=2)

        assert streamed.status_code == 200
        assert "live-public-0001" in streamed.text
        assert "post-revoke-0001" not in streamed.text
        assert "host_feedback" not in streamed.text
        assert "proactive_guidance" not in streamed.text
        assert "companion_message" not in streamed.text
        assert "summary" not in streamed.text
        stale_caller_replay = client.get(
            f"/api/v1/calls/{call_id}/events",
            headers=stale_caller_headers,
        )
        assert stale_caller_replay.status_code == 409
        caller.controller_id = "caller-controller-new"
        caller.epoch = 2

        caller_inquiry = client.post(
            "/api/v1/kit/inquiry",
            headers=caller.headers(),
            json={
                "conversation": call_id,
                "query": "Leak assistance?",
                "operationId": "operation-caller-0001",
            },
        )
        assert caller_inquiry.status_code == 403

        takeover = client.put(
            "/api/v1/session/controller",
            headers={"Cookie": agent.session_cookie},
            json={"controllerId": "agent-controller-new", "takeOver": True},
        )
        assert takeover.status_code == 200
        assert takeover.json()["epoch"] == 2
        stale_replay = client.get(
            f"/api/v1/calls/{call_id}/events",
            headers=agent.headers(),
        )
        assert stale_replay.status_code == 409
        stale_stream = client.get(
            "/api/v1/kit/stream",
            headers={"Cookie": agent.session_cookie},
            params={
                "conversationId": call_id,
                "controllerId": agent.controller_id,
                "controllerEpoch": agent.epoch,
                "afterSequence": agent_page["latestSequence"],
            },
        )
        assert stale_stream.status_code == 403
        agent.controller_id = "agent-controller-new"
        agent.epoch = 2

        ended = client.post(
            f"/api/v1/calls/{call_id}/end",
            headers=agent.headers(),
            json={"idempotencyKey": "end-key-00000001"},
        )
        assert ended.status_code == 200
        assert ended.json()["state"] == "complete"
        assert provider.complete_calls == [binding.conversation_name]

        available_again = client.put(
            "/api/v1/agent/presence",
            headers=agent.headers(),
            json={"state": "available", "idempotencyKey": "presence-key-0002"},
        )
        assert available_again.status_code == 200
        second_offer = client.post(
            "/api/v1/calls",
            headers=caller.headers(),
            json={"modality": "chat", "idempotencyKey": "offer-key-000002"},
        )
        assert second_offer.status_code == 201
        second_id = str(client.get("/api/v1/agent/offer", headers=agent.headers()).json()["callId"])
        assert second_id != call_id
        second_accept = client.post(
            f"/api/v1/calls/{second_id}/accept",
            headers=agent.headers(),
            json={"idempotencyKey": "accept-key-00002"},
        )
        assert second_accept.status_code == 200
        second_message = client.post(
            f"/api/v1/calls/{second_id}/messages",
            headers=caller.headers(),
            json=_message("caller-message-0002", "This is a second call.", 0),
        )
        assert second_message.status_code == 201
        second_end = client.post(
            f"/api/v1/calls/{second_id}/end",
            headers=caller.headers(),
            json={"idempotencyKey": "end-key-00000002"},
        )
        assert second_end.status_code == 200
        assert second_end.json()["state"] == "complete"

    assert provider.setup_calls == [call_id, second_id]
    assert len(provider.complete_calls) == 2
    assert provider.closed is True
