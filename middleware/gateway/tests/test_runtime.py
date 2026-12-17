"""Runtime tests: the normalizer against the live-observed response
shape (2026-08-27 probe, identifiers replaced with synthetic ones), and
the controller flow over a fake provider client."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig
from companion_gateway.events.models import ProactiveGuidanceEventPayload
from companion_gateway.main import create_app
from companion_gateway.provider.dialogflow import ProviderError
from companion_gateway.provider.normalizer import normalize_analyze_response
from companion_gateway.runtime.controller import ConversationController

_PARENT = "projects/synthetic-project/locations/us"
_CONV = f"{_PARENT}/conversations/conv0000000000000000"

# The exact structure analyzeContent returned live (content synthetic).
ANALYZE_RESPONSE: dict[str, Any] = {
    "message": {
        "name": f"{_CONV}/messages/aaaa1111bbbb2222",
        "content": "Hi, my prescription was denied and I don't understand why.",
        "languageCode": "en-US",
        "participant": f"{_CONV}/participants/pppp3333",
        "participantRole": "END_USER",
        "createTime": "2026-08-27T20:39:02.485487Z",
    },
    "humanAgentSuggestionResults": [
        {
            "generateCompanionSuggestionsResponse": {
                "companionSuggestion": {
                    "guidances": [
                        {
                            "suggestedReply": "Before I can discuss details, can you confirm your date of birth?",
                            "suggestedAction": "Confirm date of birth before sharing any account detail.",
                            "instructionSource": {
                                "displayName": "Verify the member",
                                "displayDetails": "Confirm identity first.",
                                "condition": "A member contacts support.",
                                "actions": [
                                    {"description": "Use cymbal_lookup_member to confirm the member."},
                                    {"description": "Confirm date of birth."},
                                ],
                            },
                        },
                        {
                            "suggestedAction": "Use cymbal_check_pa_status to retrieve the denial reason.",
                            "instructionSource": {
                                "displayName": "Explain the prior-authorization denial",
                                "condition": "The member asks about a denied medication.",
                                "actions": [{"description": "Retrieve the PA and its denial reason."}],
                            },
                        },
                    ]
                },
                "answerRecord": f"{_PARENT}/answerRecords/rec1234deadbeef",
                "latestMessage": f"{_CONV}/messages/aaaa1111bbbb2222",
            }
        }
    ],
}


def test_normalizer_maps_the_observed_guidance_shape() -> None:
    payloads = normalize_analyze_response(ANALYZE_RESPONSE)
    assert [p.type for p in payloads] == ["proactive_guidance", "proactive_guidance"]

    first, second = payloads
    assert isinstance(first, ProactiveGuidanceEventPayload)
    assert isinstance(second, ProactiveGuidanceEventPayload)
    assert first.title == "Verify the member"
    assert first.guidance_id == "g_rec1234deadbeef_0"
    assert first.content_id and first.content_id.startswith("ins_")
    assert first.suggested_reply is not None
    assert first.suggested_reply.confidence is None  # bare string on the wire
    assert first.suggested_action is not None
    assert first.suggested_action.state == "ACTIVE"
    assert first.instruction_source is not None
    assert first.instruction_source.actions == [
        "Use cymbal_lookup_member to confirm the member.",
        "Confirm date of birth.",
    ]

    assert second.suggested_reply is None
    # Same instruction re-emitted later must upsert, not duplicate:
    again = normalize_analyze_response(ANALYZE_RESPONSE)
    assert isinstance(again[0], ProactiveGuidanceEventPayload)
    assert again[0].content_id == first.content_id


def test_normalizer_never_leaks_resource_names() -> None:
    import json

    wire = json.dumps([p.model_dump(mode="json") for p in normalize_analyze_response(ANALYZE_RESPONSE)])
    assert "projects/" not in wire
    assert "synthetic-project" not in wire


class FakeProvider:
    """Scripted provider: analyze returns the observed shape; summary
    fails the way the live profile does (unconfigured)."""

    def __init__(self) -> None:
        self.completed = False

    async def create_conversation(self) -> dict[str, Any]:
        return {"name": _CONV}

    async def create_participant(self, conversation_name: str, role: str) -> dict[str, Any]:
        return {"name": f"{conversation_name}/participants/{role.lower()}", "role": role}

    async def analyze_content(
        self, participant_name: str, text: str, language_code: str = "en-US"
    ) -> dict[str, Any]:
        if text.startswith("HUMAN_AGENT_INQUIRY:"):
            return {
                "humanAgentSuggestionResults": [
                    {"generateCompanionSuggestionsResponse": {"companionSuggestion": {}}}
                ]
            }
        return ANALYZE_RESPONSE

    async def suggest_conversation_summary(self, conversation_name: str) -> dict[str, Any]:
        raise ProviderError(400, "SUMMARIZATION_NOT_CONFIGURED")

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        self.completed = True
        return {"name": conversation_name, "lifecycleState": "COMPLETED"}


@pytest.fixture()
def controller() -> ConversationController:
    instance = ConversationController(ConsoleConfig())
    fake = FakeProvider()
    instance._provider = fake  # type: ignore[assignment]
    # provider.configured is false in the default config; bypass the
    # guard since the fake stands in for the live client.
    instance._provider_client = lambda: fake  # type: ignore[assignment,return-value]
    return instance


async def test_controller_full_text_flow(controller: ConversationController) -> None:
    await controller.start("text")
    conversation_id = controller.conversation_id
    assert conversation_id and controller.log is not None

    await controller.send_turn(conversation_id, "msg_000000001", "end_user", "My claim was denied.")
    kinds = [event.kind for event in controller.log.replay()]
    assert kinds[0] == "conversation.state"
    assert kinds[1] == "message.upsert"  # the human turn
    assert kinds.count("companion.surface.upsert") == 2  # both guidances

    # Reactive: empty synchronous answer -> waiting (async transport
    # pending), inquiry + submitted on the log first.
    state = await controller.reactive_query(conversation_id, "op_test_1", "What was denied?", "inq_client_1")
    assert state == "waiting"
    events = [event.payload.model_dump(by_alias=True) for event in controller.log.replay()]
    inquiry = next(e for e in events if e["type"] == "operator_inquiry")
    assert inquiry["inquiryId"] == "inq_client_1"  # client id echoed (G15-R1a)
    operation_states = [e["state"] for e in events if e["type"] == "operation_update"]
    assert operation_states == ["submitted", "waiting"]

    # Summary: typed degradation, failed operation, nothing fabricated.
    state = await controller.summary(conversation_id, "op_test_2")
    assert state == "failed"
    status = [e.payload.model_dump() for e in controller.log.replay() if e.payload.type == "companion_status"]
    assert status[-1]["code"] == "SUMMARIZATION_NOT_CONFIGURED"
    assert status[-1]["state"] == "unsupported"

    await controller.end(conversation_id)
    assert controller.log.replay()[-1].payload.model_dump()["stage"] == "ended"
    assert controller._provider.completed  # type: ignore[union-attr]

    # Replay is faithful: sequences are contiguous from 1.
    sequences = [event.sequence for event in controller.log.replay()]
    assert sequences == list(range(1, len(sequences) + 1))


def test_kit_stream_and_replay_routes() -> None:
    app = create_app(ConsoleConfig())
    with TestClient(app) as client:
        # No conversation yet: current is honest, stream 404s.
        current = client.get("/api/demo/conversations/current")
        assert current.json()["conversationId"] is None
        assert client.get("/api/demo/kit/stream", params={"conversationId": "conv_x"}).status_code == 404
