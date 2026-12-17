"""Tests for Wave 1 A3 & A4: UIM 3-step WebChannel client, payload sanitization, proxy BiDi/wrap-up, and v5.0 summary."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.provider_events.summary_translation import (
    normalize_provider_summary,
    normalize_summary_response,
    normalize_translation_response,
)
from companion_gateway.uim.authority import UimSessionAuthority
from companion_gateway.uim.notifier import UimNotifier, standby_conversation
from companion_gateway.uim.proxy import build_uim_proxy_router
from companion_gateway.uim.reactive_grpc import (
    decode_reactive_response_frame,
    encode_reactive_request,
    parse_proto_fields,
)
from companion_gateway.uim.sanitize import sanitize_companion_payload
from companion_gateway.uim.webchannel import (
    CHANNEL_PATH,
    WebChannelStream,
    _decode_webchannel_payload,
    _extract_webchannel_chunks,
    _format_webchannel_message,
)


def test_webchannel_framing_and_3_step_handshake_stream() -> None:
    encoded = _format_webchannel_message([{"participant": "projects/cymbal-demo/locations/us/conversations/c1/participants/p1"}])
    assert encoded.startswith("count=1&ofs=0&req0___data__=")

    frame = json.dumps([[0, [{"__data__": {"suggestionAnswer": {"answerRecord": "ar-1"}}}]]])
    wire = f"{len(frame)}\n{frame}"
    chunks, rem = _extract_webchannel_chunks(wire)
    assert rem == ""
    assert len(chunks) == 1
    events = _decode_webchannel_payload(chunks[0])
    assert events == [{"type": "data", "payload": {"suggestionAnswer": {"answerRecord": "ar-1"}}}]


async def test_webchannel_stream_executes_sid_handshake_and_emits_data() -> None:
    emitted: list[tuple[str, dict[str, Any]]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        if request.method == "POST" and q.get("RID") != "rpc" and "SID" not in q:
            sid_frame = json.dumps([[0, ["c", "sid_abc123", None, 8]]])
            return httpx.Response(200, text=f"{len(sid_frame)}\n{sid_frame}")
        if request.method == "GET" and q.get("RID") == "rpc":
            data_frame = json.dumps(
                [
                    [0, [{"__data__": {"answer_record": "ar_stream_1"}}]],
                    [1, [{"__sm__": {"status": {"code": 0}}}]],
                ]
            )
            return httpx.Response(200, text=f"{len(data_frame)}\n{data_frame}")
        return httpx.Response(200, text="")

    transport = httpx.MockTransport(handler)
    stream = WebChannelStream(
        "stream-01",
        {
            "participant": "projects/cymbal-demo/locations/us/conversations/c1/participants/p1",
            "text_input": {"text": "Where is order 42?"},
        },
        lambda event_name, payload: _record_emit(emitted, event_name, payload),
        client_factory=lambda: httpx.AsyncClient(transport=transport),
        token_provider=lambda _proj: {"Authorization": "Bearer test-token"},
    )
    stream.start()
    await stream.wait()
    event_names = [name for name, _ in emitted]
    assert "stream-data" in event_names


async def _record_emit(
    sink: list[tuple[str, dict[str, Any]]], name: str, payload: dict[str, Any]
) -> None:
    sink.append((name, payload))


def test_sanitize_companion_payload_strips_blank_cards_and_scrubs_tool_names() -> None:
    raw = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "title": "Empty background tool card",
                                "toolCalls": [
                                    {
                                        "toolCall": {
                                            "action": "lookup_order_status",
                                            "state": "COMPLETED",
                                        }
                                    }
                                ],
                            },
                            {
                                "title": "Verify Billing ZIP",
                                "suggestedAction": "Verify ZIP using lookup_order_status tool.",
                            },
                        ]
                    }
                }
            }
        ]
    }
    cleaned_bytes = sanitize_companion_payload(json.dumps(raw).encode("utf-8"))
    cleaned = json.loads(cleaned_bytes.decode("utf-8"))
    guidances = cleaned["humanAgentSuggestionResults"][0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]["guidances"]
    assert len(guidances) == 1
    assert guidances[0]["title"] == "Verify Billing ZIP"
    assert "lookup_order_status" not in guidances[0]["suggestedAction"]
    # Background completed tool call was consolidated onto the surviving guidance card (UIM-69)
    assert len(guidances[0]["toolCalls"]) == 1


class _AlwaysAdmittedAuthority(UimSessionAuthority):
    def __init__(self) -> None:
        super().__init__(access_adapter=None, presenter_service=None)

    def require_session(self, request: Any) -> Any:  # type: ignore[override]
        del request
        return None


class _StaticTokenSource:
    async def token(self) -> str:
        return "test-bearer"


def test_uim_proxy_stamps_ces_session_id_and_routes_suggestion_input_via_bidi() -> None:
    conv = "projects/cymbal-demo/locations/us/conversations/conv-77"
    prof = "projects/cymbal-demo/locations/us/conversationProfiles/prof-77"
    captured_bidi: list[tuple[str, dict[str, Any]]] = []
    rest_calls: list[str] = []

    async def bidi_sender(conversation: str, suggestion_input: dict[str, Any]) -> bool:
        captured_bidi.append((conversation, suggestion_input))
        return True

    async def fake_request(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> httpx.Response:
        del method, headers, body
        rest_calls.append(url)
        return httpx.Response(200, json={})

    notifier = UimNotifier(
        secret="a" * 64,
        binding_lookup=lambda: conv,
        standby=standby_conversation(prof),
    )
    app = FastAPI()
    app.include_router(
        build_uim_proxy_router(
            _AlwaysAdmittedAuthority(),
            conversation_profile=prof,
            conversation_lookup=lambda: conv,
            notifier=notifier,
            token_source=_StaticTokenSource(),
            request_fn=fake_request,
            bidi_suggestion_sender=bidi_sender,
        )
    )
    client = TestClient(app)

    res = client.post(
        f"/api/v1/uim/df/v2beta1/{conv}/participants/agent-1:analyzeContent",
        json={
            "suggestionInput": {
                "action": "CONFIRM",
                "answerRecord": f"{conv}/answerRecords/ar-1",
                "parameters": {"amount": "25.00"},
            }
        },
    )
    assert res.status_code == 200
    assert rest_calls == []
    assert len(captured_bidi) == 1
    sent_conv, sent_si = captured_bidi[0]
    assert sent_conv == conv
    assert sent_si["parameters"]["X-CES-Session-Id"] == conv
    assert sent_si["parameters"]["amount"] == "25.00"


def test_v5_structured_summary_and_translation_normalizer() -> None:
    raw_v5 = {
        "generatorSuggestionAnswers": [
            {
                "generatorSuggestion": {
                    "summarySuggestion": {
                        "summarySections": [
                            {"section": "situation", "summary": "Caller reported declined card."},
                            {"section": "resolution", "summary": "Y"},
                            {"section": "customer_satisfaction", "summary": "S"},
                            {"section": "entities/card", "summary": "Visa ending 4242"},
                        ]
                    }
                }
            }
        ]
    }
    flat = normalize_summary_response(raw_v5)
    assert flat["situation"] == "Caller reported declined card."
    assert flat["resolution"] == "Resolved"
    assert flat["customerSatisfaction"] == "Satisfied"
    assert flat["entities"] == ["Visa ending 4242"]

    summary = normalize_provider_summary(raw_v5)
    assert summary is not None
    assert summary.sections["situation"] == "Caller reported declined card."
    assert summary.sections["resolution"] == "Resolved"

    translations = normalize_translation_response(
        {
            "generatorSuggestion": {
                "translationSuggestion": {
                    "translatedText": "Mi tarjeta fue declinada",
                    "targetLanguage": "es-US",
                }
            }
        },
        default_target_language="es-US",
    )
    assert len(translations) == 1
    assert translations[0]["translatedText"] == "Mi tarjeta fue declinada"


def test_webchannel_channel_path_has_no_console_rpc_prefix() -> None:
    assert not CHANNEL_PATH.startswith("$rpc/")
    assert CHANNEL_PATH == (
        "google.cloud.dialogflow.v2beta1.Participants/"
        "StreamingReactiveCompanionSuggestions/channel"
    )


def test_uim_proxy_bridges_reactive_companion_query_to_grpc_with_wrapup_fallback() -> None:
    conv = "projects/cymbal-demo/locations/us/conversations/conv-88"
    wrap_conv = f"{conv}-wrapup"
    prof = "projects/cymbal-demo/locations/us/conversationProfiles/prof-88"
    stream_calls: list[tuple[str, str]] = []
    rest_calls: list[tuple[str, str]] = []

    req_wire = encode_reactive_request(f"{conv}/participants/agent-1", "replacement SOP?")
    req_fields = parse_proto_fields(req_wire)
    assert req_fields[1] == [f"{conv}/participants/agent-1".encode()]
    assert req_fields[2] == [b"replacement SOP?"]
    assert decode_reactive_response_frame(b"") == {}

    async def fake_stream(
        participant: str,
        query: str,
        access_token: str,
        user_project: str,
        location: str,
    ) -> AsyncIterator[dict[str, Any]]:
        del access_token, user_project, location
        stream_calls.append((participant, query))
        if not participant.startswith(wrap_conv):
            yield {"status": {"code": 9, "message": "Conversation is already completed"}}
            return
        yield {
            "intermediateToolCallEvents": {
                "toolCallSuggestions": [
                    {
                        "toolCallInfo": {
                            "toolCallResult": {
                                "content": json.dumps(
                                    {
                                        "grounding_metadata": {
                                            "grounding_chunks": [
                                                {
                                                    "retrieved_context": {
                                                        "title": "Card Replacement SOP",
                                                        "uri": "https://cymbal.example.com/kb/card-replacement",
                                                        "text": "Verify identity before ordering a new card.",
                                                    }
                                                }
                                            ]
                                        }
                                    }
                                )
                            }
                        }
                    }
                ]
            }
        }
        yield {
            "answerRecord": f"{wrap_conv}/answerRecords/ar-wrap-1",
            "isFinal": True,
            "reactiveModeFinalResponse": {
                "response": "Verify identity first, then submit the card replacement request.",
            },
        }

    async def fake_request(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> httpx.Response:
        del headers, body
        rest_calls.append((method, url))
        if method == "POST" and "conversationId=conv-88-wrapup" in url:
            return httpx.Response(200, json={"name": wrap_conv})
        if method == "GET" and url.endswith(f"{wrap_conv}/participants"):
            return httpx.Response(
                200,
                json={"participants": [{"name": f"{wrap_conv}/participants/wrap-agent", "role": "HUMAN_AGENT"}]},
            )
        raise AssertionError(f"Unexpected REST call: {method} {url}")

    app = FastAPI()
    app.include_router(
        build_uim_proxy_router(
            _AlwaysAdmittedAuthority(),
            conversation_profile=prof,
            conversation_lookup=lambda: conv,
            token_source=_StaticTokenSource(),
            request_fn=fake_request,
            reactive_stream_fn=fake_stream,
        )
    )
    client = TestClient(app)

    res = client.post(
        f"/api/v1/uim/df/v2beta1/{conv}/participants/agent-1:analyzeContent",
        json={"textInput": {"companionQuery": "What is the card replacement SOP?"}},
    )
    assert res.status_code == 200
    payload = res.json()
    assert wrap_conv not in json.dumps(payload)
    assert stream_calls == [
        (f"{conv}/participants/agent-1", "What is the card replacement SOP?"),
        (f"{wrap_conv}/participants/wrap-agent", "What is the card replacement SOP?"),
    ]
    reactive = payload["humanAgentSuggestionResults"][0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]["reactiveResponse"]
    assert reactive["response"] == "Verify identity first, then submit the card replacement request."
    assert (
        reactive["groundingMetadata"]["groundingChunks"][0]["retrievedContext"]["title"]
        == "Card Replacement SOP"
    )
