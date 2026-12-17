"""Provider deliveries become bounded, privacy-safe Companion event appends."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest

from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.provider_events.normalizer import (
    ProviderNormalizationConfiguration,
    ProviderNormalizationError,
    ToolGateRecord,
    normalize_provider_delivery,
)

PROJECT = "neutral-demo"
LOCATION = "us-central1"
CONVERSATION = f"projects/{PROJECT}/locations/{LOCATION}/conversations/call-one"
MESSAGE = f"{CONVERSATION}/messages/message-one"
CONFIGURATION = ProviderNormalizationConfiguration(project_id=PROJECT, location=LOCATION)


def _event(
    payload: dict[str, object],
    *,
    kind: str = "suggestion",
    message_id: str = "pubsub-message-one",
) -> DecodedProviderEvent:
    return DecodedProviderEvent(
        kind=kind,
        message_id=message_id,
        publish_time="2026-08-29T12:00:00Z",
        subscription="projects/neutral-demo/subscriptions/agent-assist",
        attributes={},
        payload=payload,
    )


def _suggestion_payload() -> dict[str, object]:
    return {
        "conversation": CONVERSATION,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": MESSAGE,
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "guidanceId": "provider-guidance-one",
                                "displayTitle": "Verify the caller",
                                "suggestedAction": "Follow the approved verification steps.",
                                "suggestedReply": "Let me verify that for you.",
                                "instructionSource": {
                                    "sourceIdentifier": "private/source/verify",
                                    "displayName": "Caller verification",
                                    "condition": "The caller asks about an account.",
                                    "actions": [
                                        {"description": "Confirm the caller's identity."},
                                    ],
                                },
                                "knowledgeSources": [
                                    {
                                        "title": "Verification policy",
                                        "uri": "https://example.test/verification",
                                        "snippet": "Use the approved verification flow.",
                                    }
                                ],
                                "suggestedQueriesAndAnswers": [
                                    {
                                        "query": "What can I disclose?",
                                        "answer": "Only approved account details.",
                                    }
                                ],
                            }
                        ],
                        "reactiveResponse": {
                            "response": "Use the approved verification policy.",
                            "groundingMetadata": {
                                "groundingChunks": [
                                    {
                                        "web": {
                                            "title": "Verification policy",
                                            "uri": "https://example.test/verification",
                                            "snippet": "Approved process.",
                                        }
                                    }
                                ]
                            },
                        },
                    },
                }
            },
            {
                "suggestSmartRepliesResponse": {
                    "smartReplyAnswers": [{"reply": "I can help with that.", "confidence": 0.75}]
                }
            },
        ],
    }


def _wire(result: object) -> str:
    return json.dumps(
        [
            value.payload.model_dump(mode="json", by_alias=True)
            for value in result.events  # type: ignore[attr-defined]
        ],
        sort_keys=True,
    )


def test_guidance_reactive_smart_reply_and_sources_become_typed_appends() -> None:
    result = normalize_provider_delivery(_event(_suggestion_payload()), CONFIGURATION)

    assert result.outcome == "events"
    assert result.correlation.provider_conversation_name == CONVERSATION
    assert result.correlation.latest_message_name == MESSAGE
    assert result.correlation.conversation_hint.startswith("provider-conversation-")
    assert result.correlation.message_hint.startswith("provider-message-")
    assert [event.kind for event in result.events] == [
        "message.upsert",
        "companion.surface.upsert",
        "companion.surface.upsert",
    ]
    reactive, guidance, smart = [event.payload for event in result.events]
    assert reactive.type == "companion_message"
    assert reactive.operation_id is None
    assert [part.type for part in reactive.parts] == ["text", "citation"]
    assert guidance.type == "proactive_guidance"
    assert guidance.suggested_action.state == "NOT_STARTED"
    assert guidance.instruction_source.actions == ["Confirm the caller's identity."]
    assert guidance.knowledge_sources[0].uri == "https://example.test/verification"
    assert guidance.suggested_questions[0].query == "What can I disclose?"
    assert smart.type == "smart_reply"


def test_knowledge_article_fields_yield_sources_and_url_only_labels_article() -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    guidance["knowledgeSources"] = [
        {
            "knowledgeArticleTitle": "Delivery policy",
            "knowledgeArticleUrl": "https://example.test/delivery",
        },
        {"knowledgeArticleUrl": "https://example.test/article-only"},
        {"knowledgeArticleUrl": "javascript:alert(1)"},
        {"knowledgeArticleTitle": "No usable address", "knowledgeArticleUrl": "not a url"},
    ]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    guidance_payload = next(
        event.payload for event in result.events if event.payload.type == "proactive_guidance"
    )

    assert [(source.title, source.uri) for source in guidance_payload.knowledge_sources] == [
        ("Delivery policy", "https://example.test/delivery"),
        ("Article", "https://example.test/article-only"),
        ("No usable address", None),
    ]


def test_guidance_grounding_chunks_become_typed_sources_without_unsupported_status() -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    guidance["groundingMetadata"] = {
        "groundingChunks": [
            {
                "web": {
                    "title": "Portal guide",
                    "uri": "https://example.test/portal",
                    "snippet": "Open the portal.",
                }
            },
            {
                "retrievedContext": {
                    "title": "Policy document",
                    "uri": "https://example.test/policy",
                    "text": "Approved policy text.",
                }
            },
            {"web": {"title": "Portal guide", "uri": "https://example.test/portal"}},
            {"web": {"title": "Unsafe", "uri": "javascript:alert(1)"}},
            "not-a-mapping",
            {"web": {"uri": "https://example.test/no-title"}},
        ]
    }

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    guidance_payload = next(
        event.payload for event in result.events if event.payload.type == "proactive_guidance"
    )

    assert "companion_status" not in [event.payload.type for event in result.events]
    assert [
        (source.title, source.uri, source.source_kind)
        for source in guidance_payload.knowledge_sources
    ] == [
        ("Verification policy", "https://example.test/verification", None),
        ("Portal guide", "https://example.test/portal", "web"),
        ("Policy document", "https://example.test/policy", "document"),
        ("Unsafe", None, "web"),
        ("Source", "https://example.test/no-title", "web"),
    ]
    assert guidance_payload.knowledge_sources[1].snippets == ["Open the portal."]


def test_suggestion_results_report_error_only_when_no_reactive_answer_survives() -> None:
    from companion_gateway.provider_events.normalizer import (
        provider_suggestion_results_report_error,
    )

    error_result = {"error": {"code": 500, "message": "PRIVATE provider detail"}}
    answer_result = {
        "generateCompanionSuggestionsResponse": {
            "companionSuggestion": {"reactiveResponse": {"response": "Approved answer."}}
        }
    }

    assert provider_suggestion_results_report_error([error_result]) is True
    assert provider_suggestion_results_report_error([error_result, answer_result]) is False
    assert provider_suggestion_results_report_error([answer_result]) is False
    assert provider_suggestion_results_report_error([]) is False


def test_equivalent_object_order_is_deterministic_and_semantic_change_changes_content_id() -> None:
    first_payload = _suggestion_payload()
    reversed_payload = json.loads(json.dumps(first_payload, sort_keys=True))
    changed_payload = deepcopy(first_payload)
    guidance = changed_payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    guidance["suggestedReply"] = "A meaningfully different reply."

    first = normalize_provider_delivery(_event(first_payload), CONFIGURATION)
    reordered = normalize_provider_delivery(_event(reversed_payload), CONFIGURATION)
    changed = normalize_provider_delivery(_event(changed_payload), CONFIGURATION)

    assert _wire(first) == _wire(reordered)
    first_guidance = next(
        event.payload for event in first.events if event.payload.type == "proactive_guidance"
    )
    changed_guidance = next(
        event.payload for event in changed.events if event.payload.type == "proactive_guidance"
    )
    assert first_guidance.guidance_id == changed_guidance.guidance_id
    assert first_guidance.content_id != changed_guidance.content_id


def test_semantic_identities_do_not_depend_on_pubsub_redelivery_identity() -> None:
    first = normalize_provider_delivery(
        _event(_suggestion_payload(), message_id="delivery-attempt-one"),
        CONFIGURATION,
    )
    repeated = normalize_provider_delivery(
        _event(_suggestion_payload(), message_id="delivery-attempt-two"),
        CONFIGURATION,
    )

    first_payloads = [event.payload for event in first.events]
    repeated_payloads = [event.payload for event in repeated.events]
    assert first_payloads[0].message_id == repeated_payloads[0].message_id
    assert first_payloads[1].guidance_id == repeated_payloads[1].guidance_id
    assert first_payloads[1].content_id == repeated_payloads[1].content_id
    assert first_payloads[2].replies[0].reply_id == repeated_payloads[2].replies[0].reply_id


def test_tool_results_arguments_and_provider_resources_are_never_projected() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {
                    "cesTool": "projects/neutral-demo/locations/us-central1/tools/lookup_account",
                    "action": "lookup",
                    "toolDisplayName": "Look up account",
                    "inputParameters": {"account": "SECRET-INPUT"},
                    "state": "COMPLETED",
                },
                "toolCallResult": {
                    "content": '{"account":"SECRET-RESULT"}',
                    "rawContent": "SECRET-PREVIEW",
                },
            }
        }
    ]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    wire = _wire(result)

    assert [event.kind for event in result.events].count("tool.execution") == 1
    assert "lookup_account" in wire
    for secret in ("SECRET-INPUT", "SECRET-RESULT", "SECRET-PREVIEW", "projects/neutral-demo"):
        assert secret not in wire
    tool_event = next(event.payload for event in result.events if event.kind == "tool.execution")
    assert tool_event.execution.result_preview is None
    assert tool_event.execution.state == "COMPLETED"


def _tool_call_block(
    *,
    answer_record: str,
    display_name: str = "Look up account",
    completed: bool = False,
) -> dict[str, object]:
    tool_call: dict[str, object] = {
        "answerRecord": answer_record,
        "toolDisplayName": display_name,
        "action": "lookup",
    }
    tool_call_result: dict[str, object] = {"answerRecord": answer_record}
    if completed:
        tool_call_result["content"] = '{"account":"ok"}'
    return {"toolCallInfo": {"toolCall": tool_call, "toolCallResult": tool_call_result}}


def test_one_call_attached_to_every_guidance_card_it_produced_collapses_to_one_execution() -> None:
    payload = _suggestion_payload()
    companion = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]
    same_answer_record = "projects/neutral-demo/locations/us-central1/answerRecords/shared-one"
    companion["reactiveResponse"]["toolCalls"] = [_tool_call_block(answer_record=same_answer_record)]
    first_guidance = companion["guidances"][0]
    first_guidance["toolCalls"] = [_tool_call_block(answer_record=same_answer_record)]
    second_guidance = deepcopy(first_guidance)
    second_guidance["guidanceId"] = "provider-guidance-two"
    # Google reattaches the identical tool call with a slightly different
    # createTime per card — identity must ignore that when answerRecord matches.
    second_guidance["toolCalls"][0]["toolCallInfo"]["toolCall"]["createTime"] = "2026-08-29T12:00:05Z"
    companion["guidances"].append(second_guidance)

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.kind for event in result.events].count("tool.execution") == 1


def test_tool_execution_carries_description_and_a_bounded_parameter_summary() -> None:
    # REQ-D4: the module renders toolDisplayDetails and inputParameters; the
    # record carries the description and the gate-style projection, never
    # the raw arguments.
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"]["companionSuggestion"][
        "guidances"
    ][0]  # type: ignore[index]
    guidance["toolCalls"] = [
        {
            "toolCall": {
                "toolDisplayName": "get_member_context",
                "toolDisplayDetails": "Looks up the member's bounded record.",
                "state": "TRIGGERED",
                "answerRecord": f"{CONVERSATION}/answerRecords/ar-1",
                "inputParameters": {
                    "member_id": "OF-40218",
                    "attempts": 2,
                    "nested": {"secret": "DO-NOT-ECHO"},
                    "Bad-Key": "ALSO-DO-NOT-ECHO",
                    "note": "n" * 300,
                },
            }
        }
    ]
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    [execution] = [e.payload for e in result.events if e.payload.type == "tool_execution"]
    record = execution.execution
    assert record.tool_description == "Looks up the member's bounded record."
    # Keys survive; string values are masked (tool arguments never reach the
    # browser, G2); numbers pass as text; nested and oddly keyed entries drop.
    assert record.parameter_summary == {
        "member_id": "\u2022\u2022\u2022",
        "attempts": "2",
        "note": "\u2022\u2022\u2022",
    }
    assert record.truncated is True
    wire = _wire(result)
    assert "DO-NOT-ECHO" not in wire and "OF-40218" not in wire


def test_answer_record_identity_is_stable_across_deliveries_and_newest_state_wins() -> None:
    same_answer_record = "projects/neutral-demo/locations/us-central1/answerRecords/shared-two"
    triggered_payload = _suggestion_payload()
    triggered_reactive = triggered_payload["suggestionResults"][0][  # type: ignore[index]
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["reactiveResponse"]
    triggered_reactive["toolCalls"] = [_tool_call_block(answer_record=same_answer_record, completed=False)]

    completed_payload = _suggestion_payload()
    completed_reactive = completed_payload["suggestionResults"][0][  # type: ignore[index]
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["reactiveResponse"]
    completed_reactive["toolCalls"] = [_tool_call_block(answer_record=same_answer_record, completed=True)]

    first = normalize_provider_delivery(_event(triggered_payload, message_id="one"), CONFIGURATION)
    second = normalize_provider_delivery(_event(completed_payload, message_id="two"), CONFIGURATION)

    first_tool = next(event.payload for event in first.events if event.kind == "tool.execution")
    second_tool = next(event.payload for event in second.events if event.kind == "tool.execution")

    assert first_tool.execution.execution_id == second_tool.execution.execution_id
    assert first_tool.execution.state == "TRIGGERED"
    assert second_tool.execution.state == "COMPLETED"


def test_correlation_carries_the_raw_answer_record_for_the_kit_gate_and_never_the_wire() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    answer_record = "projects/neutral-demo/locations/us-central1/answerRecords/gate-one"
    reactive["toolCalls"] = [_tool_call_block(answer_record=answer_record)]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    tool_event = next(event.payload for event in result.events if event.kind == "tool.execution")

    assert result.correlation.tool_answer_records == {
        tool_event.execution.execution_id: ToolGateRecord(
            answer_record=answer_record,
            display_name="Look up account",
            tool="",
            action="lookup",
            state="TRIGGERED",
        )
    }
    assert answer_record not in _wire(result)
    assert "answerRecord" not in _wire(result)


@pytest.mark.parametrize("profile_tail", ["private-profile", "-opaque-profile-0001"])
def test_resource_names_embedded_in_display_text_are_redacted_or_reduced_to_tails(
    profile_tail: str,
) -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    private_resource = f"projects/neutral-demo/locations/us-central1/conversationProfiles/{profile_tail}"
    guidance["displayTitle"] = f"Use {private_resource} now"
    guidance["suggestedReply"] = f"The provider used {private_resource}."
    guidance["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {
                    "toolDisplayName": f"Run {private_resource}",
                    "action": "projects/neutral-demo/locations/us-central1/tools/private_action",
                }
            }
        }
    ]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    wire = _wire(result)

    assert private_resource not in wire
    assert "private_action" in wire
    assert "[provider resource]" in wire


def test_tool_error_is_generic_and_provider_error_detail_is_dropped() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {"toolDisplayName": "Look up account"},
                "toolCallResult": {"error": {"message": "SECRET provider failure"}},
            }
        }
    ]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    tool_event = next(event.payload for event in result.events if event.kind == "tool.execution")
    assert tool_event.execution.state == "FAILED"
    assert tool_event.execution.error == "The Companion tool did not return a result."
    assert "SECRET" not in _wire(result)


def test_present_but_empty_tool_error_still_fails_closed() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {"toolDisplayName": "Look up account"},
                "toolCallResult": {"error": {}},
            }
        }
    ]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    tool_event = next(event.payload for event in result.events if event.kind == "tool.execution")
    assert tool_event.execution.state == "FAILED"


@pytest.mark.parametrize("status", ["error", "FAILED", "cancelled"])
def test_json_shaped_result_content_that_is_itself_an_error_never_becomes_completed(status: str) -> None:
    # REQ item 4: a toolCallResult with no top-level `error` but whose own
    # `content` decodes to an error envelope must classify FAILED, never
    # COMPLETED -- and the downstream detail stays off the wire (G2), same as
    # an explicit `toolCallResult.error`.
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {"action": "lookup"},
                "toolCallResult": {"content": json.dumps({"status": status, "errorCode": "SECRET"})},
            }
        }
    ]
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    record = next(event.payload.execution for event in result.events if event.kind == "tool.execution")
    assert record.state == "FAILED"
    assert record.error == "The Companion tool did not return a result."
    assert "SECRET" not in _wire(result)


def test_json_result_message_only_error_without_a_status_field_also_fails_closed() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {"action": "order_new_card"},
                "toolCallResult": {"content": json.dumps({"errorMessage": "SECRET downstream failure"})},
            }
        }
    ]
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    record = next(event.payload.execution for event in result.events if event.kind == "tool.execution")
    assert record.state == "FAILED"
    assert "SECRET" not in _wire(result)


def test_review_values_require_server_declaration_and_grounding_keeps_source_kind() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive["toolCalls"] = [
        {
            "toolCallInfo": {
                "toolCall": {
                    "action": "create_case",
                    "state": "NEEDS_CONFIRMATION",
                    "inputParameters": {"subject": "Replace damaged item", "account": "PRIVATE"},
                }
            }
        }
    ]
    reactive["groundingMetadata"]["groundingChunks"].append(
        {
            "retrievedContext": {"title": "Case policy", "text": "Use the case title."},
        }
    )
    configured = ProviderNormalizationConfiguration(
        project_id=PROJECT,
        location=LOCATION,
        reviewable_tool_parameters={"create_case": ("subject",)},
    )
    result = normalize_provider_delivery(_event(payload), configured)
    record = next(event.payload.execution for event in result.events if event.kind == "tool.execution")
    assert record.review_parameters == {"subject": "Replace damaged item"}
    assert record.parameter_summary["account"] == "•••"
    parts = next(event.payload.parts for event in result.events if event.payload.type == "companion_message")
    assert [part.source_kind for part in parts if part.type == "citation"] == ["web", "document"]
    assert "PRIVATE" not in _wire(result)
    unconfigured = normalize_provider_delivery(_event(payload), CONFIGURATION)
    assert all(
        event.payload.execution.review_parameters == {}
        for event in unconfigured.events
        if event.kind == "tool.execution"
    )


def test_citations_are_https_only_deduplicated_and_bounded() -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    safe = {"web": {"title": "Safe", "uri": "https://example.test/a"}}
    reactive["groundingMetadata"] = {
        "groundingChunks": [
            safe,
            {
                "web": {
                    "title": "Safe",
                    "uri": "https://example.test/a",
                    "snippet": "Duplicate source with a different snippet.",
                }
            },
            {"web": {"title": "Unsafe", "uri": "javascript:alert(1)"}},
            {
                "web": {
                    "title": "Private resource",
                    "uri": (
                        "https://console.example.test/projects/neutral-demo/locations/"
                        "us-central1/conversations/private-call"
                    ),
                }
            },
            {
                "web": {
                    "title": "Credentials",
                    "uri": "https://user:password@example.test/private",
                }
            },
            *(
                {"web": {"title": f"Source {index}", "uri": f"https://example.test/{index}"}}
                for index in range(80)
            ),
        ]
    }

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    reactive_payload = result.events[0].payload
    citations = [part for part in reactive_payload.parts if part.type == "citation"]
    assert len(citations) == 49
    assert len([value for value in citations if value.title == "Safe"]) == 1
    assert next(value for value in citations if value.title == "Unsafe").uri is None
    assert next(value for value in citations if value.title == "Private resource").uri is None
    assert next(value for value in citations if value.title == "Credentials").uri is None
    assert all(value.uri is None or value.uri.startswith("https://") for value in citations)


@pytest.mark.parametrize(
    ("conversation", "latest"),
    [
        ("projects/other/locations/us-central1/conversations/call-one", MESSAGE),
        (CONVERSATION, "projects/neutral-demo/locations/europe-west1/conversations/call-one/messages/m"),
        (CONVERSATION, f"projects/{PROJECT}/locations/{LOCATION}/conversations/other/messages/m"),
        (CONVERSATION, f"{CONVERSATION}/participants/not-a-message"),
    ],
)
def test_wrong_project_location_conversation_or_resource_kind_fails_closed(
    conversation: str,
    latest: str,
) -> None:
    payload = _suggestion_payload()
    payload["conversation"] = conversation
    payload["latestMessage"] = latest

    with pytest.raises(ProviderNormalizationError) as raised:
        normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert raised.value.code == "INVALID_PROVIDER_RESOURCE"
    assert conversation not in repr(raised.value)
    assert latest not in repr(raised.value)


def test_top_level_and_nested_latest_message_must_agree() -> None:
    payload = _suggestion_payload()
    payload["latestMessage"] = f"{CONVERSATION}/messages/different"

    with pytest.raises(ProviderNormalizationError) as raised:
        normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert raised.value.code == "PROVIDER_RESOURCE_CONFLICT"


def test_conversation_and_latest_message_mapping_shapes_are_supported() -> None:
    payload = _suggestion_payload()
    payload["conversation"] = {"name": CONVERSATION}
    generated = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"]  # type: ignore[index]
    generated["latestMessage"] = {"name": MESSAGE}

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert result.correlation.provider_conversation_name == CONVERSATION
    assert result.correlation.latest_message_name == MESSAGE


def test_unknown_nonempty_semantic_result_emits_bounded_status_without_echo() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "suggestionResults": [{"futureCompanionResponse": {"secret": "DO-NOT-ECHO"}}],
            }
        ),
        CONFIGURATION,
    )

    assert result.outcome == "events"
    assert result.events[0].payload.model_dump(mode="json", by_alias=True) == {
        "type": "companion_status",
        "stage": "proactive",
        "state": "unsupported",
        "code": "PROVIDER_SEMANTIC_UNSUPPORTED",
        "message": "Agent Assist returned content this console cannot display yet.",
    }
    assert "DO-NOT-ECHO" not in _wire(result)


def test_unknown_nonempty_top_level_semantic_emits_one_unsupported_status() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "futureDelivery": {"secret": "DO-NOT-ECHO"},
                "anotherFutureDelivery": ["ALSO-DO-NOT-ECHO"],
            }
        ),
        CONFIGURATION,
    )

    assert [event.payload.type for event in result.events] == ["companion_status"]
    assert result.events[0].payload.state == "unsupported"
    assert "DO-NOT-ECHO" not in _wire(result)


def test_live_delivery_metadata_and_lifecycle_events_are_not_unsupported() -> None:
    # Shapes captured live 2026-09-05 (UIM-65): every companion delivery
    # carries originatingParticipant/participant beside the results, the
    # lifecycle topic announces CONVERSATION_STARTED, and a generator's
    # answers arrive as a per-result generateSuggestionsResponse.
    payload = _suggestion_payload()
    payload["originatingParticipant"] = f"{CONVERSATION}/participants/end-user"
    payload["participant"] = f"{CONVERSATION}/participants/agent"
    payload["suggestionResults"].append(  # type: ignore[union-attr]
        {"generateSuggestionsResponse": {"generatorSuggestionAnswers": [{"generatorSuggestion": {}}]}}
    )
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    kinds = [event.payload.type for event in result.events]
    assert "companion_status" not in kinds
    assert "proactive_guidance" in kinds

    started = normalize_provider_delivery(
        _event({"conversation": CONVERSATION, "type": "CONVERSATION_STARTED"}, kind="conversation"),
        CONFIGURATION,
    )
    assert list(started.events) == []

    unknown = normalize_provider_delivery(
        _event({"conversation": CONVERSATION, "type": "SOMETHING_NEW"}, kind="conversation"),
        CONFIGURATION,
    )
    assert [event.payload.state for event in unknown.events] == ["unsupported"]


def test_per_result_generator_summary_is_rendered() -> None:
    payload = {
        "conversation": CONVERSATION,
        "suggestionResults": [
            {
                "generateSuggestionsResponse": {
                    "generatorSuggestionAnswers": [
                        {
                            "generatorSuggestion": {
                                "summarySuggestion": {
                                    "summarySections": [
                                        {"section": "situation", "summary": "Caller needs help."},
                                    ]
                                }
                            }
                        }
                    ]
                }
            }
        ],
    }
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    assert [event.payload.type for event in result.events] == ["summary"]


def test_unsupported_fall_through_logs_key_names_and_never_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # Log-and-learn (UIM-64): the shape of what we do not handle yet is the
    # only way to extend the handled set from evidence — but the log must
    # stay inside the module's no-echo contract.
    with caplog.at_level("WARNING", logger="companion_gateway.provider_events.normalizer"):
        normalize_provider_delivery(
            _event(
                {
                    "conversation": CONVERSATION,
                    "futureDelivery": {"secret": "DO-NOT-ECHO", "items": ["ALSO-DO-NOT-ECHO"]},
                }
            ),
            CONFIGURATION,
        )

    [record] = [r for r in caplog.records if "fell through as unsupported" in r.getMessage()]
    message = record.getMessage()
    assert "kind=suggestion" in message
    assert '"futureDelivery"' in message and '"secret": "str"' in message and '"items": [1, "str"]' in message
    assert "DO-NOT-ECHO" not in message and CONVERSATION not in message


def test_known_companion_and_unknown_generated_sibling_render_once_with_status() -> None:
    payload = _suggestion_payload()
    generated = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"]  # type: ignore[index]
    generated["futureGeneratedSurface"] = {"secret": "DO-NOT-ECHO"}

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.payload.type for event in result.events].count("companion_status") == 1
    assert any(event.payload.type == "proactive_guidance" for event in result.events)
    assert any(event.payload.type == "companion_message" for event in result.events)
    assert "DO-NOT-ECHO" not in _wire(result)


@pytest.mark.parametrize("include_answer", [False, True])
def test_unknown_reactive_semantics_emit_one_status_and_preserve_known_answer(
    include_answer: bool,
) -> None:
    payload = _suggestion_payload()
    reactive = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["reactiveResponse"]
    reactive.clear()
    reactive["futureAnswerField"] = {"secret": "DO-NOT-ECHO"}
    if include_answer:
        reactive["response"] = "Safe known answer."

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.payload.type for event in result.events].count("companion_status") == 1
    messages = [event.payload for event in result.events if event.payload.type == "companion_message"]
    assert len(messages) == (1 if include_answer else 0)
    if messages:
        assert messages[0].parts[0].text == "Safe known answer."
    assert "DO-NOT-ECHO" not in _wire(result)


def test_truthy_malformed_provider_error_emits_generic_failed_status_without_echo() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "suggestionResults": [{"error": "SECRET malformed error"}],
            }
        ),
        CONFIGURATION,
    )

    assert len(result.events) == 1
    status = result.events[0].payload
    assert status.type == "companion_status"
    assert status.state == "failed"
    assert status.code == "SUGGESTION_PROVIDER_ERROR"
    assert "SECRET" not in _wire(result)


@pytest.mark.parametrize(
    "guidance",
    [
        {},
        {"guidanceId": "identity-only"},
        {"futureGuidance": {"secret": "DO-NOT-ECHO"}},
    ],
)
def test_empty_or_nonrenderable_guidance_emits_status_not_a_blank_card(
    guidance: dict[str, object],
) -> None:
    payload = _suggestion_payload()
    companion = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]
    companion["reactiveResponse"] = {}
    companion["guidances"] = [guidance]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert not any(event.payload.type == "proactive_guidance" for event in result.events)
    assert [event.payload.type for event in result.events].count("companion_status") == 1
    assert "DO-NOT-ECHO" not in _wire(result)


def test_renderable_guidance_with_unknown_semantics_keeps_card_and_adds_one_status() -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    guidance["futureGuidance"] = {"secret": "DO-NOT-ECHO"}
    guidance["anotherFutureGuidance"] = ["ALSO-DO-NOT-ECHO"]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.payload.type for event in result.events].count("proactive_guidance") == 1
    assert [event.payload.type for event in result.events].count("companion_status") == 1
    assert "DO-NOT-ECHO" not in _wire(result)


@pytest.mark.parametrize("field", ["suggestionResults", "humanAgentSuggestionResults"])
@pytest.mark.parametrize("malformed", [{"not": "a list"}, "DO-NOT-ECHO"])
def test_truthy_wrong_type_result_collection_emits_unsupported(
    field: str,
    malformed: object,
) -> None:
    result = normalize_provider_delivery(
        _event({"conversation": CONVERSATION, field: malformed}),
        CONFIGURATION,
    )

    assert [event.payload.type for event in result.events] == ["companion_status"]
    assert result.events[0].payload.state == "unsupported"
    assert "DO-NOT-ECHO" not in _wire(result)


@pytest.mark.parametrize(
    "payload",
    [
        {
            "conversation": CONVERSATION,
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "latestMessage": MESSAGE,
                        "companionSuggestion": {"guidances": "DO-NOT-ECHO"},
                    }
                }
            ],
        },
        {
            "conversation": CONVERSATION,
            "suggestionResults": [{"suggestSmartRepliesResponse": {"smartReplyAnswers": "DO-NOT-ECHO"}}],
        },
        {
            "conversation": CONVERSATION,
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "latestMessage": MESSAGE,
                        "companionSuggestion": {"reactiveResponse": {"groundingMetadata": "DO-NOT-ECHO"}},
                    }
                }
            ],
        },
        {
            "conversation": CONVERSATION,
            "generatorSuggestionAnswers": "DO-NOT-ECHO",
        },
    ],
)
def test_truthy_wrong_type_nested_collection_emits_one_unsupported(
    payload: dict[str, object],
) -> None:
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.payload.type for event in result.events] == ["companion_status"]
    assert result.events[0].payload.state == "unsupported"
    assert "DO-NOT-ECHO" not in _wire(result)


@pytest.mark.parametrize(
    ("field", "malformed"),
    [
        ("instructionSource", "DO-NOT-ECHO"),
        ("knowledgeSources", "DO-NOT-ECHO"),
        ("sources", {"not": "a list"}),
        ("suggestedQueriesAndAnswers", "DO-NOT-ECHO"),
        ("toolCalls", "DO-NOT-ECHO"),
        ("toolCallInfo", 42),
    ],
)
@pytest.mark.parametrize("renderable", [False, True])
def test_malformed_guidance_nested_shape_emits_one_status_and_keeps_known_card(
    field: str,
    malformed: object,
    renderable: bool,
) -> None:
    guidance: dict[str, object] = {field: malformed}
    if renderable:
        guidance["displayTitle"] = "Known guidance"
    payload: dict[str, object] = {
        "conversation": CONVERSATION,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": MESSAGE,
                    "companionSuggestion": {"guidances": [guidance]},
                }
            }
        ],
    }

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    assert [event.payload.type for event in result.events].count("companion_status") == 1
    assert [event.payload.type for event in result.events].count("proactive_guidance") == (
        1 if renderable else 0
    )
    assert "DO-NOT-ECHO" not in _wire(result)


def test_unknown_nonempty_nested_companion_shape_emits_unsupported_status() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "suggestionResults": [
                    {
                        "generateCompanionSuggestionsResponse": {
                            "latestMessage": MESSAGE,
                            "companionSuggestion": {"futureSurface": {"secret": "DO-NOT-ECHO"}},
                        }
                    }
                ],
            }
        ),
        CONFIGURATION,
    )

    assert result.events[0].payload.type == "companion_status"
    assert result.events[0].payload.state == "unsupported"
    assert "DO-NOT-ECHO" not in _wire(result)


def test_unknown_smart_reply_semantics_emit_status_instead_of_silent_noop() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "suggestionResults": [{"suggestSmartRepliesResponse": {"futureReplies": ["DO-NOT-ECHO"]}}],
            }
        ),
        CONFIGURATION,
    )

    assert result.events[0].payload.type == "companion_status"
    assert result.events[0].payload.state == "unsupported"
    assert "DO-NOT-ECHO" not in _wire(result)


def test_empty_delivery_has_a_deliberate_noop_outcome() -> None:
    result = normalize_provider_delivery(
        _event({"conversation": CONVERSATION, "suggestionResults": []}),
        CONFIGURATION,
    )

    assert result.outcome == "no_op"
    assert result.events == ()


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -float("inf"), 1.01, -1.01])
def test_nonfinite_or_out_of_range_sentiment_is_safely_dropped(score: float) -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "type": "NEW_MESSAGE",
                "newMessagePayload": {
                    "name": MESSAGE,
                    "sentimentAnalysis": {"queryTextSentiment": {"score": score, "magnitude": 0.4}},
                },
            },
            kind="conversation",
        ),
        CONFIGURATION,
    )

    assert result.outcome == "no_op"


@pytest.mark.parametrize(
    ("score", "sentiment"),
    [(-0.6, "NEGATIVE"), (0.0, "NEUTRAL"), (0.6, "POSITIVE")],
)
def test_message_sentiment_uses_target_vocabulary(score: float, sentiment: str) -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "type": "NEW_MESSAGE",
                "newMessagePayload": {
                    "name": MESSAGE,
                    "sentimentAnalysis": {"queryTextSentiment": {"score": score, "magnitude": 0.4}},
                },
            },
            kind="conversation",
        ),
        CONFIGURATION,
    )

    sentiment_payload = result.events[0].payload
    assert result.events[0].kind == "companion.surface.upsert"
    assert sentiment_payload.sentiment == sentiment
    assert sentiment_payload.message_id.startswith("provider-message-")
    assert MESSAGE not in _wire(result)


def test_summary_sections_are_bounded_and_neutral() -> None:
    result = normalize_provider_delivery(
        _event(
            {
                "conversation": CONVERSATION,
                "generatorSuggestionAnswers": [
                    {
                        "generatorSuggestion": {
                            "summarySuggestion": {
                                "summarySections": [
                                    {"section": "situation", "summary": "Caller needs help."},
                                    {"section": "resolution", "summary": "Issue resolved."},
                                    {"section": "empty", "summary": "  "},
                                ]
                            }
                        }
                    }
                ],
            }
        ),
        CONFIGURATION,
    )

    summary = result.events[0].payload
    assert summary.type == "summary"
    assert summary.sections == {
        "situation": "Caller needs help.",
        "resolution": "Issue resolved.",
    }
    assert summary.generator == "agent-assist"


def test_malformed_collections_and_oversized_content_do_not_crash_or_escape_bounds() -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"][  # type: ignore[index]
        "companionSuggestion"
    ]["guidances"][0]
    guidance["displayTitle"] = "t" * 1_000
    guidance["suggestedReply"] = "r" * 8_000
    guidance["knowledgeSources"] = ["bad", *({"title": f"Source {i}"} for i in range(100))]
    payload["suggestionResults"].extend("malformed" for _ in range(300))  # type: ignore[union-attr]

    result = normalize_provider_delivery(_event(payload), CONFIGURATION)

    guidance_payload = next(
        event.payload for event in result.events if event.payload.type == "proactive_guidance"
    )
    assert len(guidance_payload.title) == 500
    assert len(guidance_payload.suggested_reply.text) == 4_000
    assert len(guidance_payload.knowledge_sources) == 50
    assert any(
        event.payload.type == "companion_status" and event.payload.state == "truncated"
        for event in result.events
    )
    assert len(result.events) <= 200


def test_safe_repr_never_contains_provider_resources() -> None:
    result = normalize_provider_delivery(_event(_suggestion_payload()), CONFIGURATION)

    rendered = repr(result)
    assert CONVERSATION not in rendered
    assert MESSAGE not in rendered
    assert "provider-conversation-" in rendered


def test_reserved_keys_are_stripped_from_input_parameters_and_parameter_summary() -> None:
    payload = _suggestion_payload()
    guidance = payload["suggestionResults"][0]["generateCompanionSuggestionsResponse"]["companionSuggestion"][
        "guidances"
    ][0]  # type: ignore[index]
    guidance["toolCalls"] = [
        {
            "toolCall": {
                "toolDisplayName": "order_new_card",
                "action": "order_new_card",
                "state": "NEEDS_CONFIRMATION",
                "answerRecord": f"{CONVERSATION}/answerRecords/ar-reserved",
                "inputParameters": {
                    "member_id": "OF-40218",
                    "Session_Id": "placeholder-1",
                    "x-ces-session-id": "placeholder-2",
                    "X-CES-Session-Context": "placeholder-3",
                    "session_context": "placeholder-4",
                    "Approval_Reference": "model-appr-ref",
                    "confirmation_ref": "model-conf-ref",
                    "Confirmation_Reference": "model-conf-ref-2",
                },
            }
        }
    ]
    result = normalize_provider_delivery(_event(payload), CONFIGURATION)
    [execution] = [e.payload for e in result.events if e.payload.type == "tool_execution"]
    record = execution.execution
    assert record.parameter_summary == {"member_id": "\u2022\u2022\u2022"}
    tool_gate = result.correlation.tool_answer_records[record.execution_id]
    assert tool_gate.input_parameters == {"member_id": "OF-40218"}


def test_completed_tool_attaches_receipt_only_for_known_outcome() -> None:
    config_with_outcomes = ProviderNormalizationConfiguration(
        project_id=PROJECT,
        location=LOCATION,
        known_tool_outcomes={"lookup": ("ok", "success")},
    )

    # 1. Known outcome: receipt attached
    payload_known = _suggestion_payload()
    payload_known["suggestionResults"][0]["generateCompanionSuggestionsResponse"]["companionSuggestion"][
        "guidances"
    ][0]["toolCalls"] = [
        {
            "toolCall": {"action": "lookup", "answerRecord": f"{CONVERSATION}/answerRecords/known-1"},
            "toolCallResult": {"content": '{"status": "ok"}'},
        }
    ]
    result_known = normalize_provider_delivery(_event(payload_known), config_with_outcomes)
    [execution_known] = [e.payload for e in result_known.events if e.payload.type == "tool_execution"]
    assert execution_known.execution.state == "COMPLETED"
    assert execution_known.execution.result_receipt == "Tool completed."

    # 2. Unrecognized outcome: receipt is None instead of "Tool completed."
    payload_unknown = _suggestion_payload()
    payload_unknown["suggestionResults"][0]["generateCompanionSuggestionsResponse"]["companionSuggestion"][
        "guidances"
    ][0]["toolCalls"] = [
        {
            "toolCall": {"action": "lookup", "answerRecord": f"{CONVERSATION}/answerRecords/unknown-1"},
            "toolCallResult": {"content": '{"status": "mystery_status"}'},
        }
    ]
    result_unknown = normalize_provider_delivery(_event(payload_unknown), config_with_outcomes)
    [execution_unknown] = [e.payload for e in result_unknown.events if e.payload.type == "tool_execution"]
    assert execution_unknown.execution.state == "COMPLETED"
    assert execution_unknown.execution.result_receipt is None

    # 3. No outcomes configured for this action: receipt is None
    result_no_config = normalize_provider_delivery(_event(payload_known), CONFIGURATION)
    [execution_no_config] = [e.payload for e in result_no_config.events if e.payload.type == "tool_execution"]
    assert execution_no_config.execution.state == "COMPLETED"
    assert execution_no_config.execution.result_receipt is None
