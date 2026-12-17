from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.uim.proxy import (
    _await_real_reactive_response,
    _normalize_reactive_analyze_request,
    _rewrite_lifecycle_state,
    build_uim_proxy_router,
)


def test_normalize_reactive_analyze_request_translates_companion_query() -> None:
    raw = json.dumps({"textInput": {"companionQuery": "What is the return policy?"}}).encode()
    normalized, query = _normalize_reactive_analyze_request(raw)
    assert query == "What is the return policy?"
    assert normalized is not None
    parsed = json.loads(normalized)
    assert "companionQuery" not in parsed["textInput"]
    assert parsed["textInput"]["text"] == "What is the return policy?"
    assert parsed["textInput"]["languageCode"] == "en-US"
    assert parsed["assistQueryParams"]["isReactiveQuery"] is True


def test_normalize_reactive_analyze_request_passes_through_standard_utterance() -> None:
    raw = json.dumps({"textInput": {"text": "Hello there", "languageCode": "en-US"}}).encode()
    normalized, query = _normalize_reactive_analyze_request(raw)
    assert query == ""
    assert normalized == raw


def test_rewrite_lifecycle_state_converts_completed_to_in_progress() -> None:
    raw = json.dumps(
        {
            "name": "projects/p/locations/us/conversations/c1",
            "lifecycleState": "COMPLETED",
            "conversationProfile": "projects/p/locations/us/conversationProfiles/prof1",
            "nonStandardExtraField": "should-be-removed",
        }
    ).encode()
    rewritten = json.loads(_rewrite_lifecycle_state(raw))
    assert rewritten["lifecycleState"] == "IN_PROGRESS"
    assert "nonStandardExtraField" not in rewritten
    assert rewritten["conversationProfile"] == "projects/p/locations/us/conversationProfiles/prof1"


@pytest.mark.asyncio
async def test_await_real_reactive_response_returns_populated_reactive_answer() -> None:
    chunk = {"retrievedContext": {"title": "Return Policy", "uri": "https://cymbal.example/returns"}}
    upstream_payload = {
        "humanAgentSuggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "reactiveResponse": {
                            "query": "return policy",
                            "answer": "Items can be returned within 30 days.",
                        },
                        "guidances": [
                            {
                                "displayTitle": "Return Policy",
                                "suggestedAction": "Explain 30-day return window.",
                                "toolCalls": [
                                    {
                                        "toolCallInfo": {
                                            "toolCall": {
                                                "state": "COMPLETE",
                                                "action": "search_policy",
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
    res_bytes = await _await_real_reactive_response(
        json.dumps(upstream_payload).encode(),
        "return policy",
    )
    parsed = json.loads(res_bytes)
    cs = parsed["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]
    assert cs["reactiveResponse"]["answer"] == "Items can be returned within 30 days."
    assert cs["reactiveResponse"]["groundingMetadata"]["groundingChunks"] == [chunk]


def test_proxy_router_normalizes_reactive_query_and_rewrites_get_conversation() -> None:
    captured_requests: list[tuple[str, str, bytes | None]] = []

    async def fake_request(
        method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> httpx.Response:
        captured_requests.append((method, url, body))
        if method == "GET":
            return httpx.Response(
                200,
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {
                        "name": "projects/demo-proj/locations/us-central1/conversations/conv-1",
                        "lifecycleState": "COMPLETED",
                        "conversationProfile": "projects/demo-proj/locations/us-central1/conversationProfiles/prof-1",
                    }
                ).encode(),
            )
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=json.dumps(
                {
                    "humanAgentSuggestionResults": [
                        {
                            "generateCompanionSuggestionsResponse": {
                                "companionSuggestion": {
                                    "reactiveResponse": {
                                        "query": "refund limit",
                                        "answer": "Up to $100 instant credit.",
                                    },
                                    "guidances": [],
                                }
                            }
                        }
                    ]
                }
            ).encode(),
        )

    class FakeAuthority:
        def require_session(self, request: Any) -> None:
            return None

    class FakeTokenSource:
        async def token(self) -> str:
            return "fake-token"

    app = FastAPI()
    app.include_router(
        build_uim_proxy_router(
            FakeAuthority(),  # type: ignore[arg-type]
            conversation_profile="projects/demo-proj/locations/us-central1/conversationProfiles/prof-1",
            conversation_lookup=lambda: "projects/demo-proj/locations/us-central1/conversations/conv-1",
            token_source=FakeTokenSource(),
            request_fn=fake_request,
        )
    )
    client = TestClient(app)

    get_resp = client.get(
        "/api/v1/uim/df/v2beta1/projects/demo-proj/locations/us-central1/conversations/conv-1"
    )
    assert get_resp.status_code == 200
    assert get_resp.json()["lifecycleState"] == "IN_PROGRESS"

    post_resp = client.post(
        "/api/v1/uim/df/v2beta1/projects/demo-proj/locations/us-central1/conversations/conv-1/participants/agent-1:analyzeContent",
        json={"textInput": {"companionQuery": "refund limit"}},
    )
    assert post_resp.status_code == 200
    assert captured_requests[-1][2] is not None
    sent_body = json.loads(captured_requests[-1][2])
    assert sent_body["textInput"]["text"] == "refund limit"
    assert sent_body["assistQueryParams"]["isReactiveQuery"] is True
