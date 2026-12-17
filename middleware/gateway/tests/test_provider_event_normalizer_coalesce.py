"""Tests for React normalizer blank-stub coalescing (Req 59)."""

from __future__ import annotations

from companion_gateway.events.models import (
    ProactiveGuidanceEventPayload,
    WorkflowStepView,
)
from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.provider_events.normalizer import (
    ProviderNormalizationConfiguration,
    _normalize_workflow_state,
    _parameter_summary,
    normalize_provider_delivery,
)


def test_normalizer_coalesces_blank_tool_stub_into_substantive_guidance_card() -> None:
    event = DecodedProviderEvent(
        kind="suggestion",
        message_id="pubsub-msg-1",
        publish_time=None,
        subscription=None,
        attributes={},
        payload={
            "conversation": "projects/p1/locations/us-central1/conversations/conv-1",
            "latestMessage": "projects/p1/locations/us-central1/conversations/conv-1/messages/m1",
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "companionSuggestion": {
                            "guidances": [
                                {
                                    "toolCalls": [
                                        {
                                            "toolCallInfo": {
                                                "toolCall": {
                                                    "displayName": "Get Member Context",
                                                    "action": "get_member_context",
                                                    "state": "COMPLETED",
                                                },
                                                "toolCallResult": {
                                                    "content": '{"status": "ok"}',
                                                },
                                            }
                                        }
                                    ]
                                },
                                {
                                    "displayTitle": "Card Decline Assessment",
                                    "suggestedAction": "Review recent card decline code.",
                                    "suggestedReply": "I can check the decline reason right away.",
                                },
                            ]
                        }
                    }
                }
            ],
        },
    )
    normalized = normalize_provider_delivery(
        event,
        configuration=ProviderNormalizationConfiguration(
            project_id="p1",
            location="us-central1",
        ),
    )
    guidances = [
        append.payload
        for append in normalized.events
        if isinstance(append.payload, ProactiveGuidanceEventPayload)
    ]
    assert len(guidances) == 1
    assert guidances[0].title == "Card Decline Assessment"
    assert len(guidances[0].tool_executions) == 1
    assert guidances[0].tool_executions[0].display_name == "Get Member Context"


def test_normalize_workflow_state_parses_private_ga_step_type_and_verbatim_reply() -> None:
    raw_wf = {
        "state": "RUNNING",
        "executionId": "exec-77",
        "workflowDetails": {
            "workflow": "projects/p1/locations/us-central1/workflows/order_dispute_resolution",
            "displayName": "Order Dispute Resolution",
        },
        "steps": [
            {
                "details": {
                    "id": "collect_order",
                    "title": "Collect Order Number",
                    "subtitle": "Ask customer for their Cymbal order ID.",
                },
                "state": "ACTIVE",
                "stepType": "INFORMATION_COLLECTION",
                "messageSuggestionConfig": {
                    "verbatim": True,
                    "suggestedMessage": "May I have your order number?",
                },
            }
        ],
    }
    wf = _normalize_workflow_state(raw_wf)
    assert wf is not None
    assert len(wf.steps) == 1
    step = wf.steps[0]
    assert isinstance(step, WorkflowStepView)
    assert step.step_id == "collect_order"
    assert step.step_type == "INFORMATION_COLLECTION"
    assert step.verbatim is True
    assert step.suggested_reply == "May I have your order number?"


def test_parameter_summary_preserves_operational_arguments_and_masks_sensitive_pii() -> None:
    summary, truncated = _parameter_summary(
        {
            "order_id": "ORD-9912",
            "account_id": "ACC-4401",
            "ssn": "123-45-6789",
            "card_number": "4111222233334444",
        }
    )
    assert truncated is False
    assert summary["order_id"] == "ORD-9912"
    assert summary["account_id"] == "ACC-4401"
    assert summary["ssn"] == "•••"
    assert summary["card_number"] == "•••"
