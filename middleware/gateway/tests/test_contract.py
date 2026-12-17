"""Contract tests for ``companion_event_v1`` (the kit's wire contract)."""

from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from companion_gateway.config import load_config
from companion_gateway.events.models import CompanionEvent, CompanionEventPayload
from companion_gateway.main import create_app

BASE = {
    "schemaVersion": "companion_event_v1",
    "eventId": "evt_0000000000000001",
    "conversationId": "conv_000000000001",
    "sequence": 1,
    "occurredAt": "2026-08-27T12:00:00Z",
}

PAYLOAD_SAMPLES: dict[str, dict[str, Any]] = {
    "conversation_state": {
        "kind": "conversation.state",
        "payload": {"type": "conversation_state", "stage": "active_text", "modality": "text"},
    },
    "participant_media": {
        "kind": "participant.media",
        "payload": {
            "type": "participant_media",
            "speaker": "CALLER",
            "state": "live",
            "muted": False,
        },
    },
    "human_message": {
        "kind": "message.upsert",
        "payload": {
            "type": "human_message",
            "messageId": "msg_1",
            "authorRole": "end_user",
            "text": "My card was declined.",
        },
    },
    "companion_message": {
        "kind": "message.upsert",
        "payload": {
            "type": "companion_message",
            "messageId": "cmsg_1",
            "role": "companion",
            "parts": [
                {"type": "text", "text": "The card is suspended pending documentation."},
                {"type": "citation", "title": "Substantiation policy", "uri": "https://example.com/p1"},
            ],
            "operationId": "op_1",
            "toolExecutions": [
                {
                    "executionId": "tx_2",
                    "displayName": "optum_financial_policy_search",
                    "state": "COMPLETED",
                    "resultPreview": "Cards suspend when documentation is outstanding.",
                }
            ],
        },
    },
    "proactive_guidance": {
        "kind": "companion.surface.upsert",
        "payload": {
            "type": "proactive_guidance",
            "guidanceId": "gid_1",
            "contentId": "cid_1",
            "title": "Declined card: establish current facts",
            "suggestedAction": {
                "guideline": "Present the current card state first.",
                "state": "ACTIVE",
            },
            "suggestedReply": {"text": "Let me check that for you.", "confidence": 0.9},
            "instructionSource": {
                "playbookName": "Declined card: establish current facts",
                "condition": "The member reports a declined card.",
                "actions": ["Retrieve card context."],
            },
            "knowledgeSources": [
                {
                    "title": "Card suspension policy",
                    "uri": "https://example.com/policy",
                    "snippets": ["Cards suspend when documentation is outstanding."],
                }
            ],
            "suggestedQuestions": [
                {"query": "Why would a card be suspended?", "answer": "Missing documentation."}
            ],
            "toolExecutions": [
                {
                    "executionId": "tx_1",
                    "displayName": "optum_financial_context_bridge",
                    "state": "COMPLETED",
                }
            ],
        },
    },
    "companion_status": {
        "kind": "companion.surface.upsert",
        "payload": {
            "type": "companion_status",
            "stage": "proactive",
            "state": "truncated",
            "code": "GUIDANCE_TRUNCATED",
            "message": "Some Agent Assist content was shortened.",
        },
    },
    "smart_reply": {
        "kind": "companion.surface.upsert",
        "payload": {
            "type": "smart_reply",
            "replies": [{"replyId": "sr_1", "text": "Let me check that card for you."}],
        },
    },
    "sentiment": {
        "kind": "companion.surface.upsert",
        "payload": {"type": "sentiment", "sentiment": "NEGATIVE", "score": -0.6},
    },
    "summary": {
        "kind": "companion.surface.upsert",
        "payload": {
            "type": "summary",
            "summaryId": "sum_1",
            "sections": {"SITUATION": "Member reported a declined card."},
        },
    },
    "translation": {
        "kind": "translation",
        "payload": {
            "type": "translation",
            "messageId": "msg_1",
            "originalText": "Hola, mi tarjeta fue rechazada.",
            "translatedText": "Hi, my card was declined.",
            "sourceLanguage": "es",
            "targetLanguage": "en",
            "authorRole": "end_user",
        },
    },
    "workflow_state": {
        "kind": "workflow.update",
        "payload": {
            "type": "workflow_state",
            "workflow": {
                "workflowId": "wf_1",
                "workflowDisplayName": "Card Decline SOP",
                "executionState": "RUNNING",
                "activeStepId": "ws_1",
                "steps": [
                    {
                        "stepId": "ws_1",
                        "stepTitle": "Verify member identity",
                        "state": "ACTIVE",
                        "requiredVariables": ["member_id"],
                    }
                ],
            },
        },
    },
    "gate_pending": {
        "kind": "gate.pending",
        "payload": {
            "type": "gate_pending",
            "gate": {
                "id": "gate_1",
                "gateId": "gate_1",
                "executionId": "tx_3",
                "actionDescription": "Send a secure documentation-upload link.",
                "parameterSummary": {"claim": "C-1042"},
                "status": "PENDING",
                "timestamp": "2026-08-27T12:00:30Z",
            },
        },
    },
    "tool_execution": {
        "kind": "tool.execution",
        "payload": {
            "type": "tool_execution",
            "execution": {
                "executionId": "tx_4",
                "displayName": "pharmacy_refill",
                "state": "FAILED",
                "error": "A2A_UNAUTHENTICATED: credentials rejected.",
                "retryable": True,
            },
        },
    },
    "blackboard_update": {
        "kind": "companion.surface.upsert",
        "payload": {"type": "blackboard_update", "variables": {"claim_number": "C-1042"}},
    },
    "operator_inquiry": {
        "kind": "operator.inquiry",
        "payload": {
            "type": "operator_inquiry",
            "inquiryId": "inq_1",
            "question": "What's the step therapy policy?",
            "operationId": "op_1",
        },
    },
    "operation_update": {
        "kind": "operation.update",
        "payload": {
            "type": "operation_update",
            "operationId": "op_1",
            "state": "submitted",
        },
    },
    "host_feedback": {
        "kind": "host.feedback",
        "payload": {
            "type": "host_feedback",
            "feedbackId": "fb_1",
            "suggestionId": "gid_1",
            "rating": "UNHELPFUL",
            "reasonCode": "INAPPROPRIATE",
            "sequence": 1,
        },
    },
    "host_delivery_failure": {
        "kind": "host.delivery_failure",
        "payload": {
            "type": "host_delivery_failure",
            "messageId": "msg_1",
            "failureStatus": 502,
            "failureCode": "PROVIDER_MESSAGE_FAILED",
        },
    },
}


def test_samples_cover_every_payload_type() -> None:
    union = CompanionEventPayload.__origin__  # type: ignore[attr-defined]
    declared = {arg.model_fields["type"].default for arg in union.__args__}
    assert declared == set(PAYLOAD_SAMPLES)


@pytest.mark.parametrize("name", sorted(PAYLOAD_SAMPLES))
def test_every_payload_type_round_trips_camel_case(name: str) -> None:
    event = CompanionEvent.model_validate({**BASE, **PAYLOAD_SAMPLES[name]})
    wire = event.model_dump(mode="json")
    assert wire["schemaVersion"] == "companion_event_v1"
    assert CompanionEvent.model_validate(wire) == event


def test_unknown_payload_type_is_rejected() -> None:
    with pytest.raises(ValidationError):
        CompanionEvent.model_validate(
            {**BASE, "kind": "companion.surface.upsert", "payload": {"type": "hologram"}}
        )


def test_unknown_kind_is_rejected_but_host_kinds_pass() -> None:
    # The kind is informational routing (consumers switch on
    # payload.type), so the host namespace stays open even though the
    # console no longer defines a host payload of its own.
    sample = {**BASE, **PAYLOAD_SAMPLES["human_message"]}
    host = CompanionEvent.model_validate({**sample, "kind": "host.telemetry"})
    assert host.kind == "host.telemetry"
    with pytest.raises(ValidationError):
        CompanionEvent.model_validate({**sample, "kind": "surprise.kind"})


def test_extra_fields_are_rejected() -> None:
    sample = {**BASE, **PAYLOAD_SAMPLES["human_message"]}
    sample["payload"] = {**sample["payload"], "surprise": True}
    with pytest.raises(ValidationError):
        CompanionEvent.model_validate(sample)


def client() -> TestClient:
    return TestClient(create_app(load_config()))


def test_current_conversation_is_truthfully_empty() -> None:
    response = client().get("/api/demo/conversations/current")
    assert response.status_code == 200
    assert response.json() == {
        "conversationId": None,
        "stage": None,
        "modality": None,
        "latestSequence": 0,
    }


def test_unknown_conversation_replay_is_404() -> None:
    response = client().get("/api/demo/conversations/conv_x/events")
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"


def test_mutations_validate_before_the_conversation_lookup() -> None:
    c = client()
    blank = c.post(
        "/api/demo/conversations/conv_x/turns",
        json={"idempotencyKey": "k" * 12, "messageId": "m" * 12, "authorRole": "end_user", "text": "   "},
    )
    assert blank.status_code == 422

    valid = c.post(
        "/api/demo/conversations/conv_x/turns",
        json={"idempotencyKey": "k" * 12, "messageId": "m" * 12, "authorRole": "end_user", "text": "hi"},
    )
    # Validation passes; the unknown conversation is the honest failure
    # now that the controller is live.
    assert valid.status_code == 404
    assert valid.json()["detail"]["code"] == "CONVERSATION_NOT_FOUND"

    unknown_speaker = c.post(
        "/api/demo/conversations/conv_x/turns",
        json={"idempotencyKey": "k" * 12, "messageId": "m" * 12, "authorRole": "narrator", "text": "hi"},
    )
    assert unknown_speaker.status_code == 422
