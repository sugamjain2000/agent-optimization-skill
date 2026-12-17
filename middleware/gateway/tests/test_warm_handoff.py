from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    WarmHandoffContext,
    WarmHandoffTurn,
    build_warm_handoff_batch_messages,
    format_consolidated_va_transcript,
    seed_warm_handoff,
    warm_handoff_to_human_assist,
)

CONVERSATION = "projects/demo-proj/locations/us-central1/conversations/conv-1"
END_USER = f"{CONVERSATION}/participants/caller-1"
HUMAN_AGENT = f"{CONVERSATION}/participants/agent-1"
VA_AGENT = f"{CONVERSATION}/participants/va-1"


class FakeTokenSource:
    async def token(self) -> str:
        return "fake-token"


def test_format_consolidated_va_transcript() -> None:
    turns = [
        WarmHandoffTurn(role="USER", text="My package is missing."),
        WarmHandoffTurn(role="AGENT", text="I found order ORD-9912. Let me connect you to an advocate."),
    ]
    formatted = format_consolidated_va_transcript(turns)
    assert formatted == (
        "Virtual Agent Handoff Transcript:\n"
        "Customer: My package is missing.\n"
        "Virtual Agent: I found order ORD-9912. Let me connect you to an advocate."
    )


def test_build_warm_handoff_batch_messages_consolidated_vs_sequential() -> None:
    t0 = datetime(2026, 10, 7, 0, 0, 0, tzinfo=UTC)
    turns = [
        WarmHandoffTurn(role="USER", text="Hi, I have a billing dispute."),
        WarmHandoffTurn(role="AGENT", text="I can transfer you to billing support."),
        WarmHandoffTurn(role="USER", text="Thank you."),
    ]

    consolidated = build_warm_handoff_batch_messages(
        turns,
        end_user_participant_name=END_USER,
        va_participant_name=VA_AGENT,
        consolidate=True,
        base_time=t0,
    )
    assert len(consolidated) == 1
    assert consolidated[0]["participant"] == VA_AGENT
    assert consolidated[0]["participantRole"] == "AUTOMATED_AGENT"
    assert "Virtual Agent Handoff Transcript:" in consolidated[0]["content"]

    sequential = build_warm_handoff_batch_messages(
        turns,
        end_user_participant_name=END_USER,
        va_participant_name=VA_AGENT,
        consolidate=False,
        base_time=t0,
    )
    assert len(sequential) == 3
    assert [m["sendTime"] for m in sequential] == [
        "2026-10-07T00:00:00Z",
        "2026-10-07T00:00:02Z",
        "2026-10-07T00:00:04Z",
    ]
    assert sequential[0]["participantRole"] == "END_USER"
    assert sequential[1]["participantRole"] == "AUTOMATED_AGENT"


@pytest.mark.asyncio
async def test_seed_warm_handoff_enforces_single_message_batch_create_and_stage_transition() -> None:
    calls: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = httpx.Response(200, content=request.content).json() if request.content else None
        calls.append((request.method, str(request.url), body))
        url = str(request.url)
        if url.endswith("/participants"):
            role = (body or {}).get("role", "AUTOMATED_AGENT")
            pid = "va-1" if role == "AUTOMATED_AGENT" else "agent-1"
            return httpx.Response(200, json={"name": f"{CONVERSATION}/participants/{pid}", "role": role})
        if url.endswith("/messages:batchCreate"):
            assert body is not None
            assert len(body["requests"]) == 1
            return httpx.Response(200, json={"messages": [body["requests"][0]["message"]]})
        if url.endswith(":ingestContextReferences"):
            return httpx.Response(200, json={})
        if request.method == "PATCH":
            return httpx.Response(
                200,
                json={"name": CONVERSATION, "conversationStage": "HUMAN_ASSIST_STAGE"},
            )
        if url.endswith(":analyzeContent"):
            return httpx.Response(
                200,
                json={"message": {"name": f"{CONVERSATION}/messages/msg-ha-1"}},
            )
        return httpx.Response(200, json={})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DialogflowClient(
            "demo-proj",
            "us-central1",
            "prof-1",
            token_source=FakeTokenSource(),
            http_client=http_client,
        )
        result = await seed_warm_handoff(
            client,
            CONVERSATION,
            WarmHandoffContext(
                va_turns=[
                    WarmHandoffTurn(role="USER", text="Need help with ORD-9912"),
                    WarmHandoffTurn(role="AGENT", text="Transferring to a specialist now."),
                ],
                context_references={"order_id": "ORD-9912", "tier": "Cymbal Plus"},
            ),
            end_user_participant_name=END_USER,
            human_agent_participant_name=HUMAN_AGENT,
            consolidate=False,
        )

    assert result["seeded_messages"] == 2
    batch_calls = [c for c in calls if c[1].endswith("/messages:batchCreate")]
    assert len(batch_calls) == 2
    for _, _, body in batch_calls:
        assert body is not None
        assert len(body["requests"]) == 1

    ingest_calls = [c for c in calls if c[1].endswith(":ingestContextReferences")]
    assert len(ingest_calls) == 1
    assert ingest_calls[0][2] is not None
    assert (
        ingest_calls[0][2]["contextReferences"]["order_id"]["updateMode"]
        == "OVERWRITE"
    )

    patch_calls = [c for c in calls if c[0] == "PATCH"]
    assert len(patch_calls) == 1
    assert "updateMask=conversationStage" in patch_calls[0][1]
    assert patch_calls[0][2] == {"conversationStage": "HUMAN_ASSIST_STAGE"}

    analyze_calls = [c for c in calls if c[1].endswith(":analyzeContent")]
    assert len(analyze_calls) == 1
    assert analyze_calls[0][2] == {
        "eventInput": {"name": "human_agent_assigned", "languageCode": "en-US"}
    }


@pytest.mark.asyncio
async def test_warm_handoff_to_human_assist_consolidated_mode() -> None:
    batch_requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = httpx.Response(200, content=request.content).json() if request.content else {}
        url = str(request.url)
        if url.endswith("/messages:batchCreate"):
            batch_requests.append(body)
            return httpx.Response(200, json={"messages": [body["requests"][0]["message"]]})
        return httpx.Response(200, json={"name": CONVERSATION})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DialogflowClient(
            "demo-proj",
            "us-central1",
            "prof-1",
            token_source=FakeTokenSource(),
            http_client=http_client,
        )
        result = await warm_handoff_to_human_assist(
            client,
            CONVERSATION,
            va_turns=[
                {"role": "USER", "text": "Where is my order?"},
                {"role": "AGENT", "text": "Connecting you to an agent."},
            ],
            context_references={"order_id": "ORD-9912"},
            end_user_participant_name=END_USER,
            human_agent_participant_name=HUMAN_AGENT,
            va_participant_name=VA_AGENT,
            consolidate=True,
        )

    assert result["seeded_messages"] == 1
    assert len(batch_requests) == 1
    assert len(batch_requests[0]["requests"]) == 1
