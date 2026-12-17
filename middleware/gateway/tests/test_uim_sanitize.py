from __future__ import annotations

import json
from typing import Any

from companion_gateway.uim.sanitize import (
    DEFAULT_WORKFLOW_OPENER_TITLES,
    _scrub_suggested_action,
    inject_active_workflow_guidances,
    sanitize_companion_payload,
)


def _active_workflow_guidance(
    workflow_id: str = "card_decline",
    display_name: str = "Card Decline: Initial Assessment",
) -> list[dict[str, Any]]:
    return [
        {
            "workflowState": {
                "workflowDetails": {
                    "workflow": f"workflows/{workflow_id}",
                    "displayName": display_name,
                },
                "workflowExecution": {
                    "state": "RUNNING",
                    "stepExecutions": [
                        {
                            "stepId": "verify_identity",
                            "title": "Verify cardholder identity",
                            "instruction": "Confirm name and last four digits.",
                            "state": "IN_PROGRESS",
                        }
                    ],
                },
            },
            "suggestedWorkflows": [
                {
                    "workflow": f"workflows/{workflow_id}",
                    "displayName": display_name,
                }
            ],
        }
    ]


def test_inject_active_workflow_guidances_strips_blank_tool_cards_and_honors_topic_pivot() -> None:
    active_wf = _active_workflow_guidance()

    # Case 1: Live push payload containing a background tool card + re-fired
    # workflow opener + a genuine topic-pivot guidance card.
    # With preserve_on_topic_pivot=False:
    # - The blank background tool card is dropped (UIM-26),
    # - The redundant workflow opener card is dropped (xz() = tH() || Ll()),
    # - The genuine topic pivot card survives,
    # - The active workflow is NOT injected so tH() renders the pivot card cleanly,
    # - The background tool call history is preserved on the surviving card (UIM-69).
    pivot_payload: dict[str, Any] = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "title": "Agent Assist guidance",
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "displayName": "fetch_customer_profile",
                                                "state": "COMPLETED",
                                            }
                                        }
                                    }
                                ],
                            },
                            {
                                "displayTitle": "Card Decline: Initial Assessment",
                                "suggestedAction": {"guideline": "Check card status."},
                            },
                            {
                                "displayTitle": "International Travel Notification",
                                "suggestedAction": {
                                    "guideline": "Record travel destination and dates."
                                },
                                "suggestedReply": {
                                    "text": "I can note your upcoming travel right away."
                                },
                            },
                        ]
                    }
                }
            }
        ]
    }
    cleaned_pivot = inject_active_workflow_guidances(
        pivot_payload, active_wf, preserve_on_topic_pivot=False
    )
    guidances = cleaned_pivot["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert len(guidances) == 1
    assert guidances[0]["displayTitle"] == "International Travel Notification"
    assert guidances[0]["suggestedAction"] == "Record travel destination and dates."
    assert guidances[0]["suggestedReply"] == "I can note your upcoming travel right away."
    assert "workflowState" not in guidances[0]
    assert len(guidances[0]["toolCalls"]) == 1

    # Case 2: Live push payload with only a background tool card + re-fired
    # workflow opener (no topic pivot).
    # With preserve_on_topic_pivot=False:
    # - Both the blank tool card and the redundant opener are dropped,
    # - The active workflow state IS injected so UIM keeps the stepper mounted (Ll()),
    # - The background tool history is attached to the injected workflow card (UIM-69).
    same_topic_payload: dict[str, Any] = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "title": "Agent Assist guidance",
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "displayName": "fetch_customer_profile",
                                                "state": "COMPLETED",
                                            }
                                        }
                                    }
                                ],
                            },
                            {
                                "displayTitle": "Card Decline: Initial Assessment",
                                "suggestedAction": {"guideline": "Check card status."},
                            },
                        ]
                    }
                }
            }
        ]
    }
    cleaned_same = inject_active_workflow_guidances(
        same_topic_payload, active_wf, preserve_on_topic_pivot=False
    )
    same_guidances = cleaned_same["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert len(same_guidances) == 1
    assert "workflowState" in same_guidances[0]
    assert "suggestedWorkflows" in same_guidances[0]
    assert len(same_guidances[0]["toolCalls"]) == 1


def test_hitl_needs_confirmation_gate_survives_and_preempts_workflow_injection() -> None:
    active_wf = _active_workflow_guidance()
    confirm_payload: dict[str, Any] = {
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "title": "Agent Assist guidance",
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "displayName": "issue_replacement_card",
                                                "state": "NEEDS_CONFIRMATION",
                                            }
                                        }
                                    }
                                ],
                            }
                        ]
                    }
                }
            }
        ]
    }
    cleaned = inject_active_workflow_guidances(
        confirm_payload, active_wf, preserve_on_topic_pivot=False
    )
    guidances = cleaned["suggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert len(guidances) == 1
    assert "workflowState" not in guidances[0]
    assert guidances[0]["toolCalls"][0]["toolCallInfo"]["toolCall"]["state"] == "NEEDS_CONFIRMATION"


def test_dynamic_workflow_display_name_suppresses_custom_opener_card() -> None:
    custom_active = _active_workflow_guidance(
        workflow_id="wire_fraud_dispute",
        display_name="Wire Fraud Dispute Intake",
    )
    assert "Wire Fraud Dispute Intake" not in DEFAULT_WORKFLOW_OPENER_TITLES

    payload: dict[str, Any] = {
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "Wire Fraud Dispute Intake",
                                "suggestedAction": {"guideline": "Start dispute intake."},
                            }
                        ]
                    }
                }
            }
        ]
    }
    cleaned = inject_active_workflow_guidances(
        payload, custom_active, preserve_on_topic_pivot=False
    )
    guidances = cleaned["suggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert len(guidances) == 1
    assert "workflowState" in guidances[0]
    assert guidances[0]["suggestedWorkflows"][0]["displayName"] == "Wire Fraud Dispute Intake"


def test_byte_for_byte_passthrough_when_payload_unchanged() -> None:
    raw_bytes = json.dumps(
        {
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "companionSuggestion": {
                            "guidances": [
                                {
                                    "displayTitle": "Travel Notice Policy",
                                    "suggestedAction": "Confirm destination country.",
                                }
                            ]
                        }
                    }
                }
            ]
        }
    ).encode()
    result = inject_active_workflow_guidances(raw_bytes, [], preserve_on_topic_pivot=True)
    assert result is raw_bytes


def test_topic_pivot_suppresses_refired_opener_even_when_active_workflow_list_is_empty() -> None:
    payload: dict[str, Any] = {
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "Card Decline: Initial Assessment",
                                "suggestedAction": {"guideline": "Check card status."},
                            },
                            {
                                "displayTitle": "Investigate a Missing or Pending Contribution",
                                "suggestedAction": {
                                    "guideline": "Review payroll deposit timing."
                                },
                            },
                        ]
                    }
                }
            }
        ]
    }
    cleaned = inject_active_workflow_guidances(
        payload, [], preserve_on_topic_pivot=False
    )
    guidances = cleaned["suggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"]
    assert len(guidances) == 1
    assert guidances[0]["displayTitle"] == "Investigate a Missing or Pending Contribution"


def test_running_workflow_strips_top_level_action_and_injects_suggested_workflows() -> None:
    payload = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "displayTitle": "Order Dispute Workflow",
                                "suggestedAction": "Verify order status first.",
                                "suggestedReply": "Let me look into that order.",
                                "workflow_state": {
                                    "state": "RUNNING",
                                    "workflowDetails": {
                                        "workflow": "projects/p/locations/us/workflows/order_dispute_resolution",
                                        "steps": [
                                            {
                                                "name": "verify_order",
                                                "stepProgressState": "IN_PROGRESS",
                                                "suggestedAction": "Check shipment carrier tracking.",
                                            }
                                        ],
                                    },
                                },
                            }
                        ]
                    }
                }
            }
        ]
    }
    cleaned = json.loads(sanitize_companion_payload(json.dumps(payload).encode()))
    guidance = cleaned["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"][0]

    assert "suggestedAction" not in guidance
    assert "suggestedReply" not in guidance
    assert (
        guidance["workflowState"]["workflowDetails"]["steps"][0]["suggestedAction"]
        == "Check shipment carrier tracking."
    )
    assert guidance["suggestedWorkflows"] == [
        {
            "workflow": "projects/p/locations/us/workflows/order_dispute_resolution",
            "displayName": "Order Dispute Resolution",
        }
    ]


def test_scrub_suggested_action_removes_using_phrase_and_title_cases_tools() -> None:
    raw = "Verify the customer's order using retrieve_order_details and then call execute_refund."
    scrubbed = _scrub_suggested_action(raw)
    assert "using retrieve_order_details" not in scrubbed
    assert "retrieve_order_details" not in scrubbed
    assert "Execute Refund" in scrubbed


def test_grounding_chunks_hoisted_from_tool_call_results() -> None:
    chunk = {"retrievedContext": {"title": "Return Policy", "uri": "https://cymbal.example/returns"}}
    payload = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "reactiveResponse": {"query": "return window", "answer": "30 days."},
                        "guidances": [
                            {
                                "displayTitle": "Return Policy Lookup",
                                "suggestedAction": "Share the 30-day return window.",
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "state": "COMPLETE",
                                                "action": "search_policy_kb",
                                            },
                                            "toolCallResult": {
                                                "groundingMetadata": {
                                                    "groundingChunks": [chunk]
                                                }
                                            },
                                        }
                                    }
                                ],
                            }
                        ],
                    }
                }
            }
        ]
    }
    cleaned = json.loads(sanitize_companion_payload(json.dumps(payload).encode()))
    cs = cleaned["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]
    assert cs["guidances"][0]["groundingMetadata"]["groundingChunks"] == [chunk]
    assert cs["reactiveResponse"]["groundingMetadata"]["groundingChunks"] == [chunk]


def test_standalone_tool_only_push_sets_empty_workflow_state() -> None:
    payload = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "state": "TRIGGERED",
                                                "action": "lookup_order_status",
                                            }
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                }
            }
        ]
    }
    cleaned = json.loads(sanitize_companion_payload(json.dumps(payload).encode()))
    guidance = cleaned["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"][0]
    assert guidance["workflowState"] == {}
    assert (
        guidance["toolCalls"][0]["toolCallInfo"]["toolCall"]["toolDisplayName"]
        == "Lookup Order Status"
    )
