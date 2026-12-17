"""Outbound Kit contract: one real inquiry slice and honest unsupported seams."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from companion_gateway.events.models import CompanionStatusEventPayload, SummaryEventPayload
from companion_gateway.kit.models import (
    AuthorizedKitCall,
    KitError,
    KitInquiryRequest,
    ProviderInquirySubmission,
    ProviderSummarySubmission,
)
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.kit.routes import build_kit_router
from companion_gateway.kit.service import KitOperationService, KitProviderOutcomeUnknown
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderBinding, ProviderError
from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.provider_events.normalizer import ToolGateRecord
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    OrdinaryRateLimits,
    SharedRateLimiter,
)
from companion_gateway.runtime.store import StoredEventRecord

NOW = datetime(2026, 8, 29, 16, 30, tzinfo=UTC)
CONVERSATION_ID = "call-00000001"
CONVERSATION_NAME = "projects/demo-project/locations/us-central1/conversations/provider-call"
MESSAGE_NAME = f"{CONVERSATION_NAME}/messages/provider-message"
AGENT_PARTICIPANT = f"{CONVERSATION_NAME}/participants/provider-agent"


class _Authority:
    def __init__(self, *, role: str = "agent", state: str = "active") -> None:
        self.role = role
        self.state = state
        self.calls: list[tuple[str, str, int, str]] = []

    def require_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        self.calls.append((session_cookie, controller_id, controller_epoch, conversation_id))
        if self.role != "agent":
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        return AuthorizedKitCall(
            conversation_id=conversation_id,
            role="agent",
            state=self.state,
            feedback_principal_id="agent-session-exact",
        )

    require_live_agent = require_agent


class _Provider:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, str, datetime]] = []
        self.failures: list[Exception] = []
        self.gate_calls: list[tuple[str, str, str, dict[str, str], str, datetime]] = []
        self.reported_error = False

    async def submit_reactive_query(
        self,
        *,
        conversation_id: str,
        query: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderInquirySubmission:
        self.calls.append((conversation_id, query, request_id, message_send_time))
        if self.failures:
            raise self.failures.pop(0)
        return ProviderInquirySubmission(
            provider_conversation_name=CONVERSATION_NAME,
            provider_message_name=MESSAGE_NAME,
            reported_error=self.reported_error,
        )

    async def submit_summary(
        self,
        *,
        conversation_id: str,
        request_id: str,
    ) -> ProviderSummarySubmission:
        del conversation_id
        return ProviderSummarySubmission(
            summary=SummaryEventPayload(
                summary_id=f"summary-{request_id}"[:128],
                sections={"OVERVIEW": "The neutral call is complete."},
                generator="agent-assist",
            )
        )

    async def submit_suggestion_input(
        self,
        *,
        conversation_id: str,
        action: str,
        answer_record: str,
        parameters: dict[str, str],
        request_id: str,
        message_send_time: datetime,
    ) -> None:
        self.gate_calls.append(
            (conversation_id, action, answer_record, dict(parameters), request_id, message_send_time)
        )
        if self.failures:
            raise self.failures.pop(0)


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


class _Tokens:
    async def token(self) -> str:
        return "test-token"


@dataclass
class _Harness:
    backend: InMemoryDocumentBackend
    authority: _Authority
    provider: _Provider
    publisher: _Publisher
    service: KitOperationService
    correlations: ProviderEventRepository


def _harness(*, role: str = "agent", state: str = "active", max_turn_chars: int = 4000) -> _Harness:
    backend = InMemoryDocumentBackend()
    repository = KitOperationRepository(backend, namespace="demo", clock=lambda: NOW)
    correlations = ProviderEventRepository(
        backend,
        namespace="demo",
        project_id="demo-project",
        location_id="us-central1",
        kit_events=repository,
    )
    correlations.register_binding(
        application_conversation_id=CONVERSATION_ID,
        conversation_profile_name=(
            "projects/demo-project/locations/us-central1/conversationProfiles/profile"
        ),
        binding=ProviderBinding(
            conversation_id="provider-call",
            conversation_name=CONVERSATION_NAME,
            agent_participant_id="provider-agent",
            agent_participant_name=AGENT_PARTICIPANT,
            caller_participant_id="provider-caller",
            caller_participant_name=f"{CONVERSATION_NAME}/participants/provider-caller",
        ),
    )
    authority = _Authority(role=role, state=state)
    provider = _Provider()
    publisher = _Publisher()
    service = KitOperationService(
        authority=authority,
        repository=repository,
        correlations=correlations,
        provider=provider,
        publisher=publisher,
        max_turn_chars=max_turn_chars,
        reviewable_tool_parameters={"order_new_card": ("card_type",)},
    )
    return _Harness(backend, authority, provider, publisher, service, correlations)


def test_kit_service_rejects_limit_above_model_ceiling() -> None:
    with pytest.raises(ValueError, match="turn text limit"):
        _harness(max_turn_chars=4001)


@pytest.mark.asyncio
async def test_configured_turn_limit_rejects_before_paired_kit_mutation_or_provider_io() -> None:
    harness = _harness(max_turn_chars=2000)
    accepted = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(query="a" * 2000),
    )
    before_documents = harness.backend.dump()
    before_provider_calls = list(harness.provider.calls)
    before_published = list(harness.publisher.records)
    harness.authority.calls.clear()

    with pytest.raises(KitError) as rejected:
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(
                query="private-sentinel-" + "b" * 1984,
                inquiryId="inquiry-00000002",
                operationId="operation-000002",
                idempotencyKey="mutation-key-0002",
                lastSequence=2,
            ),
        )

    assert accepted.state == "submitted"
    assert rejected.value.status_code == 422
    assert rejected.value.code == "TURN_TEXT_TOO_LONG"
    assert "private-sentinel" not in rejected.value.message
    assert harness.backend.dump() == before_documents
    assert harness.provider.calls == before_provider_calls
    assert harness.publisher.records == before_published
    assert harness.authority.calls == []


def _request(**changes: object) -> KitInquiryRequest:
    value: dict[str, object] = {
        "conversation": CONVERSATION_ID,
        "query": "What should I do next?",
        "inquiryId": "inquiry-00000001",
        "operationId": "operation-000001",
        "idempotencyKey": "mutation-key-0001",
        "lastSequence": 0,
    }
    value.update(changes)
    return KitInquiryRequest.model_validate(value)


@pytest.mark.asyncio
async def test_queued_inquiry_reauthorizes_before_spending_rate_or_mutating() -> None:
    harness = _harness()
    harness.service._rate_fence = OrdinaryMutationRateFence(
        SharedRateLimiter(harness.backend, namespace="demo", hmac_key=b"r" * 32),
        limits=OrdinaryRateLimits(companion_per_minute=1),
    )
    before = harness.backend.dump()
    await harness.service._dispatch_lock.acquire()
    task = asyncio.create_task(
        harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(),
        )
    )
    for _ in range(10):
        if harness.authority.calls:
            break
        await asyncio.sleep(0)
    harness.authority.state = "offering"
    harness.service._dispatch_lock.release()

    with pytest.raises(KitError) as rejected:
        await task
    assert rejected.value.code == "COMPANION_NOT_AVAILABLE"
    assert harness.backend.dump() == before
    assert harness.provider.calls == []


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("  What changed?  ", "What changed?"),
        (" HUMAN_AGENT_INQUIRY:  What changed? ", "What changed?"),
    ],
)
def test_inquiry_contract_normalizes_one_marker_and_serializes_camel_case(
    raw: str,
    normalized: str,
) -> None:
    request = _request(query=raw)
    assert request.query == normalized
    assert set(request.model_dump(by_alias=True)) == {
        "conversation",
        "query",
        "inquiryId",
        "operationId",
        "idempotencyKey",
        "lastSequence",
    }


def test_inquiry_requires_stable_caller_identity() -> None:
    with pytest.raises(ValueError):
        _request(inquiryId=None, operationId=None, idempotencyKey=None)


def test_inquiry_preserves_approved_normalized_provider_truncation() -> None:
    assert _request(query="x" * 4001).query == "x" * 4000


@pytest.mark.asyncio
async def test_inquiry_commits_agent_events_before_reactive_provider_and_exact_correlation() -> None:
    harness = _harness()
    response = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=3,
        request=_request(),
    )

    assert response.model_dump(by_alias=True) == {
        "operationId": "operation-000001",
        "state": "submitted",
    }
    assert harness.provider.calls == [
        (
            CONVERSATION_ID,
            "What should I do next?",
            harness.provider.calls[0][2],
            NOW,
        )
    ]
    assert harness.provider.calls[0][2].startswith("kit-")
    assert [record.envelope.kind for record in harness.publisher.records] == [
        "operator.inquiry",
        "operation.update",
    ]
    assert all(record.visible_to == frozenset({"agent"}) for record in harness.publisher.records)
    page = FirestoreEventRepository(
        harness.backend,
        namespace="demo",
        conversation_id=CONVERSATION_ID,
    ).replay_page(after_sequence=0, limit=10)
    assert [record.envelope.kind for record in page.records] == [
        "operator.inquiry",
        "operation.update",
    ]
    documents = harness.backend.dump()
    correlation = next(value for path, value in documents.items() if "/providerMessageCorrelations/" in path)
    assert correlation["operation_id"] == "operation-000001"
    assert correlation["inquiry_id"] == "inquiry-00000001"


@pytest.mark.asyncio
async def test_exact_retry_does_not_append_publish_or_call_provider_again() -> None:
    harness = _harness()
    first = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(),
    )
    second = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(),
    )
    assert second == first
    assert len(harness.provider.calls) == 1
    assert len(harness.publisher.records) == 2


@pytest.mark.asyncio
async def test_changed_retry_fails_closed_without_provider_or_event_append() -> None:
    harness = _harness()
    await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(),
    )
    with pytest.raises(KitError, match="IDEMPOTENCY_CONFLICT") as caught:
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(query="A changed question"),
        )
    assert caught.value.status_code == 409
    assert len(harness.provider.calls) == 1
    assert len(harness.publisher.records) == 2


@pytest.mark.asyncio
async def test_new_inquiry_requires_exact_durable_event_cursor_but_replay_may_advance() -> None:
    harness = _harness()
    with pytest.raises(KitError, match="EVENT_REPLAY_GAP"):
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(lastSequence=1),
        )
    assert harness.provider.calls == []
    assert harness.publisher.records == []

    first = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(lastSequence=0),
    )
    replay = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(lastSequence=2),
    )
    assert replay == first
    assert len(harness.provider.calls) == 1

    with pytest.raises(KitError, match="EVENT_REPLAY_GAP"):
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(
                operationId="operation-000002",
                inquiryId="inquiry-00000002",
                idempotencyKey="mutation-key-0002",
                lastSequence=0,
            ),
        )
    assert len(harness.provider.calls) == 1


@pytest.mark.asyncio
async def test_unknown_provider_outcome_retries_same_durable_request_identity() -> None:
    harness = _harness()
    harness.provider.failures.append(KitProviderOutcomeUnknown())
    with pytest.raises(KitError, match="COMPANION_REQUEST_OUTCOME_UNKNOWN") as caught:
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(),
        )
    assert caught.value.status_code == 503

    result = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(),
    )
    assert result.state == "submitted"
    assert len(harness.provider.calls) == 2
    assert harness.provider.calls[0][2] == harness.provider.calls[1][2]
    assert len(harness.publisher.records) == 2


@pytest.mark.asyncio
async def test_known_provider_failure_commits_failed_event_and_exact_retry_does_not_resubmit() -> None:
    harness = _harness()
    harness.provider.failures.append(RuntimeError("raw provider secret"))
    with pytest.raises(KitError, match="COMPANION_REQUEST_FAILED") as first:
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(),
        )
    assert first.value.status_code == 502
    assert "secret" not in first.value.message
    assert [record.envelope.kind for record in harness.publisher.records] == [
        "operator.inquiry",
        "operation.update",
        "operation.update",
    ]
    assert harness.publisher.records[-1].envelope.payload.model_dump()["state"] == "failed"
    operation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path and "/operations/" in path
    )
    assert operation["failure_code"] == "COMPANION_REQUEST_FAILED"
    assert operation["failure_retryable"] is False

    with pytest.raises(KitError, match="COMPANION_REQUEST_FAILED"):
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(lastSequence=3),
        )
    assert len(harness.provider.calls) == 1
    assert len(harness.publisher.records) == 3


@pytest.mark.asyncio
async def test_inline_provider_error_fails_the_inquiry_and_pre_resolves_the_pushed_twin() -> None:
    harness = _harness()
    harness.provider.reported_error = True

    response = await harness.service.inquiry(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_request(),
    )

    assert response.state == "failed"
    update = next(
        record
        for record in reversed(harness.publisher.records)
        if record.envelope.kind == "operation.update"
    )
    assert update.envelope.payload.model_dump()["state"] == "failed"
    assert update.envelope.payload.error_message == (
        "Agent Assist could not answer this inquiry."
    )
    operation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path and "/operations/" in path
    )
    assert operation["failure_code"] == "PROVIDER_INQUIRY_FAILED"
    assert operation["failure_retryable"] is False
    assert operation["provider_submitted"] is False
    correlation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/providerMessageCorrelations/" in path
    )
    assert correlation["resolution"] == "failed"

    # An exact retry reports the stored failure without resubmitting, and a
    # pushed copy of the same provider error cannot re-fail the operation.
    with pytest.raises(KitError, match="PROVIDER_INQUIRY_FAILED") as retry:
        await harness.service.inquiry(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_request(lastSequence=3),
        )
    assert retry.value.message == "Agent Assist could not answer this inquiry."
    assert len(harness.provider.calls) == 1

    settled = harness.correlations.commit(
        DecodedProviderEvent.model_validate(
            {
                "kind": "suggestion",
                "message_id": "push-error-twin",
                "publish_time": "2026-08-29T12:00:00Z",
                "subscription": "projects/demo-project/subscriptions/agent-assist",
                "attributes": {},
                "payload": {
                    "conversation": CONVERSATION_NAME,
                    "latestMessage": MESSAGE_NAME,
                    "suggestionResults": [{"error": {"code": 500}}],
                },
            }
        ),
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=MESSAGE_NAME,
        events=(
            EventAppend(
                kind="companion.surface.upsert",
                payload=CompanionStatusEventPayload(
                    stage="reactive",
                    state="failed",
                    code="SUGGESTION_PROVIDER_ERROR",
                ),
                visible_to=frozenset({"agent"}),
            ),
        ),
    )
    assert all(
        record.envelope.kind != "operation.update" for record in settled.records
    )


@pytest.mark.asyncio
async def test_dialogflow_reactive_transport_sets_human_agent_semantics_and_exact_identity() -> None:
    observed: dict[str, object] = {}

    async def fake_stream(
        participant: str,
        query: str,
        access_token: str,
        user_project: str,
        location: str,
    ) -> AsyncIterator[dict[str, object]]:
        observed["participant"] = participant
        observed["query"] = query
        observed["access_token"] = access_token
        observed["user_project"] = user_project
        observed["location"] = location
        yield {
            "answerRecord": f"{CONVERSATION_NAME.rsplit('/conversations/', 1)[0]}/answerRecords/ar-reactive-1",
            "textMessageId": "msg-stream-001",
            "isFinal": True,
            "reactiveModeFinalResponse": {
                "response": "Verify the member's billing ZIP before issuing a replacement.",
            },
        }

    def fail_on_http(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"reactive_query must not call unary HTTP {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(fail_on_http)) as http_client:
        client = DialogflowClient(
            "demo-project",
            "us-central1",
            "profile",
            token_source=_Tokens(),
            http_client=http_client,
            reactive_stream_fn=fake_stream,
        )
        result = await client.reactive_query(
            AGENT_PARTICIPANT,
            "What should I do next?",
            request_id="kit-request-0001",
            message_send_time=NOW,
        )

    assert result.provider_conversation_name == CONVERSATION_NAME
    assert result.provider_message_name == f"{CONVERSATION_NAME}/messages/reactive-kit-request-0001"
    assert observed == {
        "participant": AGENT_PARTICIPANT,
        "query": "What should I do next?",
        "access_token": "test-token",
        "user_project": "demo-project",
        "location": "us-central1",
    }
    assert len(result.suggestion_results) == 1
    reactive = result.suggestion_results[0]["generateCompanionSuggestionsResponse"][
        "companionSuggestion"
    ]["reactiveResponse"]
    assert reactive["response"] == "Verify the member's billing ZIP before issuing a replacement."


@pytest.mark.asyncio
async def test_inquiry_is_agent_only_and_requires_live_call() -> None:
    for harness in (_harness(role="caller"), _harness(state="complete")):
        with pytest.raises(KitError) as caught:
            await harness.service.inquiry(
                "signed-session",
                controller_id="agent-controller",
                controller_epoch=1,
                request=_request(),
            )
        assert caught.value.status_code in {403, 409}
        assert harness.provider.calls == []


@pytest_asyncio.fixture
async def kit_client() -> AsyncIterator[tuple[httpx.AsyncClient, _Harness]]:
    harness = _harness()
    app = FastAPI()
    app.include_router(build_kit_router(harness.service, session_cookie_name="pilot_session"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://demo.test",
    ) as client:
        yield client, harness


def _headers() -> dict[str, str]:
    return {
        "Cookie": "pilot_session=signed-session",
        "X-Pilot-Controller-ID": "agent-controller",
        "X-Pilot-Controller-Epoch": "1",
    }


@pytest.mark.asyncio
async def test_route_returns_202_no_store_and_redacted_error_envelope(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, _harness_value = kit_client
    accepted = await client.post(
        "/api/v1/kit/inquiry",
        headers=_headers(),
        json=_request().model_dump(mode="json", by_alias=True),
    )
    assert accepted.status_code == 202
    assert accepted.headers["Cache-Control"] == "no-store"

    invalid = await client.post(
        "/api/v1/kit/inquiry",
        headers=_headers(),
        json={"conversation": CONVERSATION_ID, "query": "secret raw payload"},
    )
    assert invalid.status_code == 422
    assert invalid.headers["Cache-Control"] == "no-store"
    assert invalid.json()["error"]["code"] == "INVALID_REQUEST"
    assert "secret" not in repr(invalid.json())


@pytest.mark.asyncio
async def test_gate_confirm_of_an_unknown_tool_call_authenticates_then_404s(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-1",
            "action": "CONFIRM",
            "overrides": {"card_type": "standard"},
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "GATE_UNKNOWN_TOOL_CALL"
    assert response.headers["Cache-Control"] == "no-store"
    assert harness.authority.calls[-1][-1] == CONVERSATION_ID
    assert harness.provider.gate_calls == []


@pytest.mark.asyncio
async def test_gate_reject_of_unknown_tool_call_returns_404(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "unknown-tool-call",
            "action": "REJECT",
        },
    )
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "GATE_UNKNOWN_TOOL_CALL"
    assert harness.provider.gate_calls == []


@pytest.mark.asyncio
async def test_gate_reject_with_overrides_returns_422(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/order-new-card-reject-ov"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-reject-ov": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={"member_id": "OF-40218", "card_type": "premium"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-ov",
            "action": "REJECT",
            "overrides": {"card_type": "standard"},
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "GATE_OVERRIDE_NOT_ALLOWED"
    assert harness.provider.gate_calls == []


@pytest.mark.asyncio
async def test_gate_reject_declines_proposal_via_cancel(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/order-new-card-reject-1"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-reject-1": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={"member_id": "OF-40218", "card_type": "premium"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )

    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-1",
            "action": "REJECT",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "submitted"
    assert response.headers["Cache-Control"] == "no-store"
    assert len(harness.provider.gate_calls) == 1
    (
        gated_conversation,
        gated_action,
        gated_answer_record,
        gated_parameters,
        _request_id,
        _sent_at,
    ) = harness.provider.gate_calls[0]
    assert gated_conversation == CONVERSATION_ID
    assert gated_action == "CANCEL"
    assert gated_answer_record == answer_record
    assert gated_parameters == {}

    assert harness.service._repository.get_gate_decision(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-reject-1",
    ) == "CANCELLED"

    replayed = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-1",
            "action": "REJECT",
        },
    )
    assert replayed.status_code == 200
    assert replayed.json()["operationId"] == body["operationId"]
    assert len(harness.provider.gate_calls) == 1

    conflicted = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-1",
            "action": "CONFIRM",
        },
    )
    assert conflicted.status_code == 409
    assert conflicted.json()["error"]["code"] == "GATE_ALREADY_DECIDED"


@pytest.mark.asyncio
async def test_gate_reject_provider_error_leaves_gate_pending(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/order-new-card-reject-err"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-reject-err": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={"member_id": "OF-40218"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    harness.provider.failures.append(ProviderError(502, "Agent Assist unavailable"))

    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-err",
            "action": "REJECT",
        },
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "GATE_PROVIDER_ERROR"

    assert harness.service._repository.get_gate_decision(
        conversation_id=CONVERSATION_ID,
        tool_call_id="tool-call-reject-err",
    ) is None

    confirm_resp = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reject-err",
            "action": "CONFIRM",
        },
    )
    assert confirm_resp.status_code == 200
    assert confirm_resp.json()["state"] == "submitted"


@pytest.mark.asyncio
async def test_gate_confirm_late_failure_is_recorded_and_cannot_retry(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/order-new-card-late-fail"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-late-fail": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={"member_id": "OF-40218"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    harness.provider.failures.append(RuntimeError("Injected binding or runtime error"))

    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-late-fail",
            "action": "CONFIRM",
        },
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "GATE_PROVIDER_ERROR"

    retry = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-late-fail",
            "action": "CONFIRM",
        },
    )
    assert retry.status_code == 502
    assert retry.json()["error"]["code"] == "GATE_PROVIDER_ERROR"


@pytest.mark.asyncio
async def test_gate_confirm_of_a_known_tool_call_dispatches_the_stored_answer_record(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/order-new-card-one"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-1": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={"member_id": "OF-40218", "card_type": "premium"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )

    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-1",
            "action": "CONFIRM",
            "overrides": {"card_type": "standard"},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "submitted"
    assert response.headers["Cache-Control"] == "no-store"
    assert len(harness.provider.gate_calls) == 1
    (
        gated_conversation,
        gated_action,
        gated_answer_record,
        gated_parameters,
        _request_id,
        _sent_at,
    ) = harness.provider.gate_calls[0]
    assert gated_conversation == CONVERSATION_ID
    assert gated_action == "CONFIRM"
    assert gated_answer_record == answer_record
    assert gated_parameters["member_id"] == "OF-40218"
    assert gated_parameters["card_type"] == "standard"
    assert gated_parameters["approval_reference"].startswith("appr_")
    assert answer_record not in json.dumps(body)
    assert "OF-40218" not in json.dumps(body)

    # A replayed confirm click (same call, tool_call_id, action) is idempotent:
    # no second provider dispatch, same operation id back.
    replayed = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-1",
            "action": "CONFIRM",
            "overrides": {"card_type": "standard"},
        },
    )
    assert replayed.status_code == 200
    assert replayed.json()["operationId"] == body["operationId"]
    assert len(harness.provider.gate_calls) == 1

    changed = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-1",
            "action": "CONFIRM",
            "overrides": {"card_type": "premium"},
        },
    )
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "GATE_ALREADY_DECIDED"
    assert len(harness.provider.gate_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action,overrides",
    [
        ("order_new_card", {"member_id": "ATTACKER"}),
        ("order_new_card", {"card_type": "standard", "unknown": "injected"}),
        ("unknown_action", {"card_type": "standard"}),
    ],
)
async def test_gate_rejects_undeclared_edits_before_any_write_or_dispatch(
    kit_client: tuple[httpx.AsyncClient, _Harness],
    action: str,
    overrides: dict[str, str],
) -> None:
    client, harness = kit_client
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-1": ToolGateRecord(
                answer_record="projects/demo-project/locations/us-central1/answerRecords/proposal",
                display_name="Review proposal",
                tool="companion-tools",
                action=action,
                input_parameters={"member_id": "MEMBER", "card_type": "premium"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    before = harness.backend.dump()
    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-1",
            "action": "CONFIRM",
            "overrides": overrides,
        },
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "GATE_OVERRIDE_NOT_ALLOWED"
    assert harness.provider.gate_calls == []
    assert harness.backend.dump() == before


@pytest.mark.asyncio
@pytest.mark.parametrize("unknown", [False, True])
async def test_gate_http_failure_stays_honest_on_repeat_without_redispatch(
    kit_client: tuple[httpx.AsyncClient, _Harness],
    unknown: bool,
) -> None:
    client, harness = kit_client
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "proposal": ToolGateRecord(
                answer_record="projects/demo-project/locations/us-central1/answerRecords/proposal",
                display_name="Create case",
                tool="case_tool",
                action="create_case",
                input_parameters={"subject": "Damaged item"},
                state="NEEDS_CONFIRMATION",
            )
        },
    )
    harness.provider.failures.append(
        KitProviderOutcomeUnknown() if unknown else ProviderError(503, "UNAVAILABLE")
    )
    request = {"conversation": CONVERSATION_ID, "toolCallId": "proposal", "action": "CONFIRM"}
    first = await client.post("/api/v1/kit/gate", headers=_headers(), json=request)
    repeated = await client.post("/api/v1/kit/gate", headers=_headers(), json=request)
    assert first.status_code == repeated.status_code == 503
    code = "COMPANION_REQUEST_OUTCOME_UNKNOWN" if unknown else "GATE_PROVIDER_ERROR"
    assert first.json()["error"]["code"] == repeated.json()["error"]["code"] == code
    assert len(harness.provider.gate_calls) == 1
    states = [
        record.envelope.payload.execution.state
        for record in harness.publisher.records
        if record.envelope.kind == "tool.execution"
    ]
    assert states == (["RUNNING"] if unknown else ["RUNNING", "FAILED"])


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_state", ["COMPLETED", None])
async def test_first_gate_dispatch_requires_observed_pending_proposal(
    kit_client: tuple[httpx.AsyncClient, _Harness],
    tool_state: str | None,
) -> None:
    client, harness = kit_client
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "proposal": ToolGateRecord(
                answer_record="projects/demo-project/locations/us-central1/answerRecords/proposal",
                display_name="Create case",
                tool="case_tool",
                action="create_case",
                state=tool_state,  # type: ignore[arg-type]
            )
        },
    )
    before = harness.backend.dump()
    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "proposal",
            "action": "CONFIRM",
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "GATE_ALREADY_DECIDED"
    assert harness.provider.gate_calls == []
    assert harness.backend.dump() == before


@pytest.mark.asyncio
async def test_gate_confirm_strips_mixed_case_reserved_keys(
    kit_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = kit_client
    answer_record = "projects/demo-project/locations/us-central1/answerRecords/reserved-test"
    harness.correlations.register_tool_gate_answer_records(
        provider_conversation_name=CONVERSATION_NAME,
        answer_records={
            "tool-call-reserved": ToolGateRecord(
                answer_record=answer_record,
                display_name="Order replacement card",
                tool="companion-tools",
                action="order_new_card",
                input_parameters={
                    "member_id": "OF-40218",
                    "Session_Id": "model-injected-session",
                    "X-CES-Session-Id": "model-injected-header",
                    "Confirmation_Ref": "model-injected-ref",
                    "approval_reference": "model-injected-appr",
                },
                state="NEEDS_CONFIRMATION",
            )
        },
    )

    response = await client.post(
        "/api/v1/kit/gate",
        headers=_headers(),
        json={
            "conversation": CONVERSATION_ID,
            "toolCallId": "tool-call-reserved",
            "action": "CONFIRM",
        },
    )

    assert response.status_code == 200
    assert len(harness.provider.gate_calls) == 1
    (
        _conv,
        _act,
        _ans,
        gated_parameters,
        _req,
        _time,
    ) = harness.provider.gate_calls[0]
    assert gated_parameters["member_id"] == "OF-40218"
    assert "Session_Id" not in gated_parameters
    assert "session_id" not in gated_parameters
    assert "X-CES-Session-Id" not in gated_parameters
    assert "x-ces-session-id" not in gated_parameters
    assert "Confirmation_Ref" not in gated_parameters
    assert "confirmation_ref" not in gated_parameters
    assert gated_parameters["approval_reference"].startswith("appr_")
    assert gated_parameters["approval_reference"] != "model-injected-appr"
