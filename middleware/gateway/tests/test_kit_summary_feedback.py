"""Durable authenticated Kit summary and suggestion-feedback verticals."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

from companion_gateway.events.models import (
    HostFeedbackEventPayload,
    OperationUpdateEventPayload,
    ProactiveGuidanceEventPayload,
    SmartReplyEntryPayload,
    SmartReplyEventPayload,
    SummaryEventPayload,
)
from companion_gateway.kit.models import (
    AuthorizedKitCall,
    KitError,
    KitFeedbackRequest,
    KitSummaryRequest,
    ProviderInquirySubmission,
    ProviderSummarySubmission,
)
from companion_gateway.kit.provider import DialogflowKitInquiryProvider
from companion_gateway.kit.repository import Clock, KitOperationRepository, _digest
from companion_gateway.kit.routes import build_kit_router
from companion_gateway.kit.service import KitOperationService, KitProviderOutcomeUnknown
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderBinding, ProviderError
from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.provider_events.repository import ProviderCorrelationConflict, ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    OrdinaryRateLimits,
    SharedRateLimiter,
)
from companion_gateway.runtime.store import StoredEventRecord

NOW = datetime(2026, 8, 29, 17, 15, tzinfo=UTC)
CONVERSATION_ID = "call-summary-feedback"
CONVERSATION_NAME = "projects/demo-project/locations/us-central1/conversations/provider-call"
AGENT_PARTICIPANT = f"{CONVERSATION_NAME}/participants/provider-agent"


class _MutableClock:
    def __init__(self, start: datetime = NOW) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _Authority:
    def __init__(self, *, role: str = "agent", state: str = "active") -> None:
        self.role = role
        self.state = state

    def require_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        del session_cookie, controller_id, controller_epoch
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
        self.summary_calls: list[tuple[str, str]] = []
        self.summary_failures: list[Exception] = []

    async def submit_reactive_query(
        self,
        *,
        conversation_id: str,
        query: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderInquirySubmission:
        del conversation_id, query, request_id, message_send_time
        raise AssertionError("inquiry is outside this focused harness")

    async def submit_summary(self, *, conversation_id: str, request_id: str) -> ProviderSummarySubmission:
        self.summary_calls.append((conversation_id, request_id))
        if self.summary_failures:
            raise self.summary_failures.pop(0)
        return ProviderSummarySubmission(
            summary=SummaryEventPayload(
                summary_id=f"summary-{request_id}"[:128],
                sections={"OVERVIEW": "The neutral call is complete."},
                generator="agent-assist",
            )
        )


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
    repository: KitOperationRepository
    correlations: ProviderEventRepository
    authority: _Authority
    provider: _Provider
    publisher: _Publisher
    service: KitOperationService


def _harness(*, role: str = "agent", state: str = "active", clock: Clock | None = None) -> _Harness:
    use_clock = clock or (lambda: NOW)
    backend = InMemoryDocumentBackend()
    repository = KitOperationRepository(backend, namespace="demo", clock=use_clock)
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
        clock=use_clock,
    )
    return _Harness(backend, repository, correlations, authority, provider, publisher, service)


def _summary_request(**changes: object) -> KitSummaryRequest:
    value: dict[str, object] = {
        "conversation": CONVERSATION_ID,
        "sections": ["overview"],
        "idempotencyKey": "summary-action-0001",
        "lastSequence": 0,
    }
    value.update(changes)
    return KitSummaryRequest.model_validate(value)


def _feedback_request(**changes: object) -> KitFeedbackRequest:
    value: dict[str, object] = {
        "conversation": CONVERSATION_ID,
        "suggestionId": "guidance-safe-0001",
        "rating": "HELPFUL",
        "sequence": 1,
        "turnIndex": 7,
    }
    value.update(changes)
    return KitFeedbackRequest.model_validate(value)


@pytest.mark.asyncio
async def test_queued_feedback_reauthorizes_before_spending_rate_or_mutating() -> None:
    harness = _harness()
    _seed_guidance(harness)
    harness.service._rate_fence = OrdinaryMutationRateFence(
        SharedRateLimiter(harness.backend, namespace="demo", hmac_key=b"r" * 32),
        limits=OrdinaryRateLimits(feedback_per_minute=1),
    )
    before = harness.backend.dump()
    await harness.service._dispatch_lock.acquire()
    task = asyncio.create_task(
        harness.service.feedback(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_feedback_request(),
        )
    )
    await asyncio.sleep(0)
    harness.authority.role = "caller"
    harness.service._dispatch_lock.release()

    with pytest.raises(KitError) as rejected:
        await task
    assert rejected.value.code == "AUTHORITY_DENIED"
    assert harness.backend.dump() == before


def _provider_event(message_id: str) -> DecodedProviderEvent:
    return DecodedProviderEvent(
        kind="suggestion",
        message_id=message_id,
        publish_time=NOW.isoformat(),
        subscription="projects/demo-project/subscriptions/neutral",
        attributes={},
        payload={"neutral": True},
    )


def _headers() -> dict[str, str]:
    return {
        "Cookie": "pilot_session=signed-session",
        "X-Pilot-Controller-ID": "agent-controller",
        "X-Pilot-Controller-Epoch": "2",
    }


def _seed_guidance(harness: _Harness) -> None:
    result = harness.correlations.commit(
        _provider_event("guidance-delivery-0001"),
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=None,
        events=(
            EventAppend(
                kind="companion.surface.upsert",
                payload=ProactiveGuidanceEventPayload(
                    guidance_id="guidance-safe-0001",
                    content_id="content-safe-0001",
                    title="Review the next neutral step",
                ),
            ),
        ),
    )
    assert [record.sequence for record in result.records] == [1]


@pytest.mark.asyncio
async def test_summary_optional_identity_and_cursor_use_stable_server_defaults() -> None:
    harness = _harness()
    request = KitSummaryRequest.model_validate({"conversation": CONVERSATION_ID})

    first = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=3,
        request=request,
    )
    retry = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=3,
        request=request,
    )

    assert first == retry
    assert first.state == "completed"
    assert len(harness.provider.summary_calls) == 1


@pytest.mark.asyncio
async def test_summary_persists_before_provider_and_exact_retry_does_not_redispatch() -> None:
    harness = _harness()
    first = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=3,
        request=_summary_request(),
    )
    retry = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=3,
        request=_summary_request(lastSequence=3),
    )

    assert retry == first
    assert first.state == "completed"
    assert len(harness.provider.summary_calls) == 1
    assert harness.provider.summary_calls[0][0] == CONVERSATION_ID
    assert harness.provider.summary_calls[0][1].startswith("summary-")
    assert [record.envelope.kind for record in harness.publisher.records] == [
        "operation.update",
        "companion.surface.upsert",
        "operation.update",
    ]
    operation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path and "/operations/" in path
    )
    assert operation["state"] == "completed"
    assert operation["dispatch_started"] is True
    assert operation["provider_submitted"] is True


@pytest.mark.asyncio
async def test_async_post_call_summary_atomically_completes_exact_operation() -> None:
    harness = _harness(state="complete")
    harness.provider.summary_failures.append(KitProviderOutcomeUnknown())
    with pytest.raises(KitError, match="SUMMARY_REQUEST_OUTCOME_UNKNOWN"):
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=4,
            request=_summary_request(),
        )
    operation_before = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path and "/operations/" in path
    )
    operation_id = str(operation_before["operation_id"])

    delivery = _provider_event("summary-delivery-0001")
    normalized = (
        EventAppend(
            kind="companion.surface.upsert",
            payload=SummaryEventPayload(
                summary_id="summary-safe-0001",
                sections={"OVERVIEW": "The neutral call is complete."},
                generator="agent-assist",
            ),
        ),
    )
    result = harness.correlations.commit(
        delivery,
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=None,
        events=normalized,
    )

    assert [record.envelope.kind for record in result.records] == [
        "companion.surface.upsert",
        "operation.update",
    ]
    update = result.records[-1].envelope.payload
    assert isinstance(update, OperationUpdateEventPayload)
    assert update.operation_id == operation_id
    assert update.state == "completed"
    operation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path and "/operations/" in path
    )
    assert operation["state"] == "completed"

    duplicate = harness.correlations.commit(
        delivery,
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=None,
        events=normalized,
    )
    assert duplicate.duplicate is True
    assert duplicate.records == ()
    receipt_path = next(path for path in harness.backend.dump() if "/providerEventReceipts/" in path)
    receipt = harness.backend.get(receipt_path)
    assert receipt is not None
    assert receipt["source_event_count"] == 1
    assert receipt["kit_event_count"] == 1
    assert receipt["event_count"] == 2

    receipt["event_count"] = 1
    harness.backend.set(receipt_path, receipt)
    with pytest.raises(ProviderCorrelationConflict, match="PROVIDER_RECEIPT_CONFLICT"):
        harness.correlations.commit(
            delivery,
            provider_conversation_name=CONVERSATION_NAME,
            latest_message_name=None,
            events=normalized,
        )


def test_provider_summary_before_dispatch_claim_does_not_complete_operation() -> None:
    harness = _harness()
    dispatch = harness.repository.begin_summary(
        conversation_id=CONVERSATION_ID,
        operation_id="summary-operation-unclaimed",
        idempotency_key="summary-action-unclaimed",
        sections=None,
        last_sequence=0,
    )

    result = harness.correlations.commit(
        _provider_event("unrelated-summary-delivery"),
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=None,
        events=(
            EventAppend(
                kind="companion.surface.upsert",
                payload=SummaryEventPayload(
                    summary_id="summary-unrelated",
                    sections={"OVERVIEW": "A separately delivered summary."},
                    generator="agent-assist",
                ),
            ),
        ),
    )

    assert [record.envelope.kind for record in result.records] == ["companion.surface.upsert"]
    operation = next(
        value
        for path, value in harness.backend.dump().items()
        if "/kit/conversations/" in path
        and "/operations/" in path
        and value.get("operation_id") == dispatch.operation_id
    )
    assert operation["state"] == "submitted"
    assert operation["dispatch_started"] is False


@pytest.mark.asyncio
async def test_ambiguous_summary_is_waiting_and_never_dispatched_twice() -> None:
    harness = _harness()
    harness.provider.summary_failures.append(KitProviderOutcomeUnknown())

    with pytest.raises(KitError, match="SUMMARY_REQUEST_OUTCOME_UNKNOWN") as first:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(),
        )
    with pytest.raises(KitError, match="SUMMARY_REQUEST_OUTCOME_UNKNOWN") as retry:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(lastSequence=2),
        )

    assert first.value.status_code == retry.value.status_code == 503
    assert len(harness.provider.summary_calls) == 1
    updates = [record.envelope.payload for record in harness.publisher.records]
    assert all(isinstance(update, OperationUpdateEventPayload) for update in updates)
    assert [update.state for update in updates if isinstance(update, OperationUpdateEventPayload)] == [
        "submitted",
        "waiting",
    ]


@pytest.mark.asyncio
async def test_known_summary_rejection_is_terminal_and_redacted() -> None:
    harness = _harness()
    harness.provider.summary_failures.append(ProviderError(400, "SYNTHETIC_PRIVATE_DETAIL"))

    with pytest.raises(KitError, match="SUMMARY_REQUEST_FAILED") as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(),
        )

    assert caught.value.status_code == 502
    assert "PRIVATE" not in caught.value.message
    failed = harness.publisher.records[-1].envelope.payload
    assert isinstance(failed, OperationUpdateEventPayload)
    assert failed.state == "failed"
    assert "PRIVATE" not in repr(harness.backend.dump())


@pytest.mark.asyncio
async def test_known_retryable_summary_rejection_allows_exact_redispatch() -> None:
    harness = _harness()
    harness.provider.summary_failures.append(ProviderError(503, "SYNTHETIC_RETRYABLE"))

    with pytest.raises(KitError, match="SUMMARY_REQUEST_FAILED") as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(),
        )
    completed = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_summary_request(),
    )

    assert caught.value.status_code == 503
    assert completed.state == "completed"
    assert len(harness.provider.summary_calls) == 2
    states = [
        payload.state
        for record in harness.publisher.records
        if isinstance((payload := record.envelope.payload), OperationUpdateEventPayload)
    ]
    assert states == ["submitted", "failed", "submitted", "completed"]


@pytest.mark.asyncio
async def test_dialogflow_summary_uses_configured_generator_and_normalizes_immediate_result() -> None:
    observed: dict[str, object] = {}

    def handle(request: httpx.Request) -> httpx.Response:
        observed["url"] = str(request.url)
        observed["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "generatorSuggestionAnswers": [
                    {
                        "generatorSuggestion": {
                            "summarySuggestion": {
                                "summarySections": [
                                    {
                                        "section": "OVERVIEW",
                                        "summary": "The neutral call is complete.",
                                    }
                                ]
                            }
                        }
                    }
                ]
            },
        )

    harness = _harness()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http_client:
        client = DialogflowClient(
            "demo-project",
            "us-central1",
            "profile",
            token_source=_Tokens(),
            http_client=http_client,
        )
        adapter = DialogflowKitInquiryProvider(client=client, bindings=harness.correlations)
        result = await adapter.submit_summary(
            conversation_id=CONVERSATION_ID,
            request_id="summary-request-0001",
        )

    assert observed["body"] == {"triggerEvents": ["MANUAL_CALL"]}
    assert str(observed["url"]).endswith(f"{CONVERSATION_NAME}/suggestions:generate")
    assert result.summary.sections == {"OVERVIEW": "The neutral call is complete."}


@pytest.mark.asyncio
async def test_dialogflow_empty_summary_success_is_a_known_invalid_response() -> None:
    harness = _harness()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={}))
    ) as http_client:
        client = DialogflowClient(
            "demo-project",
            "us-central1",
            "profile",
            token_source=_Tokens(),
            http_client=http_client,
        )
        adapter = DialogflowKitInquiryProvider(client=client, bindings=harness.correlations)
        with pytest.raises(ProviderError, match="INVALID_PROVIDER_RESPONSE") as caught:
            await adapter.submit_summary(
                conversation_id=CONVERSATION_ID,
                request_id="summary-request-0002",
            )

    assert caught.value.status == 502


@pytest.mark.asyncio
async def test_missing_summary_binding_is_known_retryable_before_provider_io() -> None:
    backend = InMemoryDocumentBackend()
    repository = KitOperationRepository(backend, namespace="demo", clock=lambda: NOW)
    correlations = ProviderEventRepository(
        backend,
        namespace="demo",
        project_id="demo-project",
        location_id="us-central1",
        kit_events=repository,
    )
    provider_calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal provider_calls
        provider_calls += 1
        return httpx.Response(
            200,
            json={
                "generatorSuggestionAnswers": [
                    {
                        "generatorSuggestion": {
                            "summarySuggestion": {
                                "summarySections": [
                                    {"section": "OVERVIEW", "summary": "A safe retry succeeded."}
                                ]
                            }
                        }
                    }
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http_client:
        client = DialogflowClient(
            "demo-project",
            "us-central1",
            "profile",
            token_source=_Tokens(),
            http_client=http_client,
        )
        adapter = DialogflowKitInquiryProvider(client=client, bindings=correlations)
        publisher = _Publisher()
        service = KitOperationService(
            authority=_Authority(),
            repository=repository,
            correlations=correlations,
            provider=adapter,
            publisher=publisher,
        )

        with pytest.raises(KitError, match="SUMMARY_REQUEST_FAILED") as missing:
            await service.summary(
                "signed-session",
                controller_id="agent-controller",
                controller_epoch=2,
                request=_summary_request(),
            )
        assert missing.value.status_code == 503
        assert provider_calls == 0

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
        completed = await service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=2,
            request=_summary_request(),
        )

    assert completed.state == "completed"
    assert provider_calls == 1


@pytest.mark.asyncio
async def test_corrupt_summary_binding_is_known_nonretryable_before_provider_io() -> None:
    harness = _harness()
    binding_path = next(path for path in harness.backend.dump() if path.endswith("/providerBinding/current"))
    corrupt = harness.backend.get(binding_path)
    assert corrupt is not None
    corrupt["schema_version"] = "private invalid binding detail"
    harness.backend.set(binding_path, corrupt)
    provider_binding_path = next(
        path for path in harness.backend.dump() if "/providerConversationBindings/" in path
    )
    harness.backend.set(provider_binding_path, corrupt)
    provider_calls = 0

    def handle(_request: httpx.Request) -> httpx.Response:
        nonlocal provider_calls
        provider_calls += 1
        raise AssertionError("provider I/O must not run for a corrupt binding")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http_client:
        client = DialogflowClient(
            "demo-project",
            "us-central1",
            "profile",
            token_source=_Tokens(),
            http_client=http_client,
        )
        adapter = DialogflowKitInquiryProvider(client=client, bindings=harness.correlations)
        with pytest.raises(ProviderError, match="PROVIDER_BINDING_INVALID") as caught:
            await adapter.submit_summary(
                conversation_id=CONVERSATION_ID,
                request_id="summary-request-corrupt-binding",
            )

    assert caught.value.status == 502
    assert provider_calls == 0
    assert "private invalid binding detail" not in str(caught.value)


@pytest.mark.parametrize("rating", ["HELPFUL", "UNHELPFUL", "CLICKED_AND_COPIED", "DISMISSED"])
@pytest.mark.asyncio
async def test_all_public_feedback_ratings_persist_without_coercion(rating: str) -> None:
    harness = _harness()
    _seed_guidance(harness)
    reason = "INAPPROPRIATE" if rating == "UNHELPFUL" else None
    result = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(
            rating=rating,
            reasonCode=reason,
        ),
    )

    assert result.changed is True
    payload = result.event.payload
    assert isinstance(payload, HostFeedbackEventPayload)
    assert payload.rating == rating
    assert payload.reason_code == reason
    assert result.event.kind == "host.feedback"
    assert result.record.visible_to == frozenset({"agent"})
    documents = harness.backend.dump()
    verdict = next(value for path, value in documents.items() if "/feedback/" in path)
    assert verdict["rating"] == rating
    assert verdict["reason_code"] == reason
    assert verdict["schema_version"] == "kit_feedback_v2"
    assert "feedback_principal_digest" in verdict
    assert "agent_session_digest" not in verdict


@pytest.mark.asyncio
async def test_feedback_reads_the_legacy_paired_principal_schema_without_changing_identity() -> None:
    harness = _harness()
    _seed_guidance(harness)
    first = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(),
    )
    documents = harness.backend.dump()
    verdict_path = next(path for path in documents if "/feedback/" in path)
    legacy = documents[verdict_path]
    legacy["schema_version"] = "kit_feedback_v1"
    legacy["agent_session_digest"] = legacy.pop("feedback_principal_digest")
    harness.backend.set(verdict_path, legacy)

    repeated = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(sequence=2),
    )

    assert repeated.changed is False
    assert repeated.event.sequence == first.event.sequence


@pytest.mark.asyncio
async def test_feedback_edited_text_is_explicitly_unsupported_without_mutation() -> None:
    harness = _harness()
    _seed_guidance(harness)
    before = harness.backend.dump()

    with pytest.raises(KitError, match="EDITED_TEXT_UNSUPPORTED") as caught:
        await harness.service.feedback(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=2,
            request=_feedback_request(editedText="synthetic private edit"),
        )

    assert caught.value.status_code == 422
    assert harness.backend.dump() == before


@pytest.mark.asyncio
async def test_feedback_exact_retry_and_restatement_are_200_semantics() -> None:
    harness = _harness()
    _seed_guidance(harness)
    request = _feedback_request()
    first = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=request,
    )
    exact_retry = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=request,
    )
    restated = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(sequence=2),
    )

    assert first.changed is True
    assert exact_retry.changed is False
    assert restated.changed is False
    assert exact_retry.event.sequence == restated.event.sequence == first.event.sequence
    assert len(harness.publisher.records) == 1


@pytest.mark.asyncio
async def test_changed_feedback_requires_current_cursor_and_keeps_feedback_identity() -> None:
    harness = _harness()
    _seed_guidance(harness)
    first = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(),
    )

    with pytest.raises(KitError, match="EVENT_REPLAY_GAP"):
        await harness.service.feedback(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=2,
            request=_feedback_request(rating="DISMISSED"),
        )
    changed = await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(rating="DISMISSED", sequence=2),
    )

    assert changed.changed is True
    changed_payload = changed.event.payload
    first_payload = first.event.payload
    assert isinstance(changed_payload, HostFeedbackEventPayload)
    assert isinstance(first_payload, HostFeedbackEventPayload)
    assert changed_payload.feedback_id == first_payload.feedback_id
    assert changed.event.sequence == first.event.sequence + 1
    verdicts = [value for path, value in harness.backend.dump().items() if "/feedback/" in path]
    assert len(verdicts) == 1


@pytest.mark.asyncio
async def test_feedback_denies_unknown_suggestion_and_non_agent_without_mutation() -> None:
    unknown = _harness()
    with pytest.raises(KitError, match="SUGGESTION_NOT_FOUND") as missing:
        await unknown.service.feedback(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=2,
            request=_feedback_request(sequence=0),
        )
    assert missing.value.status_code == 404

    caller = _harness(role="caller")
    _seed_guidance(caller)
    with pytest.raises(KitError) as denied:
        await caller.service.feedback(
            "signed-session",
            controller_id="caller-controller",
            controller_epoch=2,
            request=_feedback_request(),
        )
    assert denied.value.status_code == 403
    assert not any("/feedback/" in path for path in caller.backend.dump())


@pytest.mark.asyncio
async def test_clicked_and_copied_does_not_claim_smart_reply_feedback_support() -> None:
    """Pinned source limits feedback attribution to delivered guidance IDs."""

    harness = _harness()
    result = harness.correlations.commit(
        _provider_event("smart-reply-delivery-0001"),
        provider_conversation_name=CONVERSATION_NAME,
        latest_message_name=None,
        events=(
            EventAppend(
                kind="companion.surface.upsert",
                payload=SmartReplyEventPayload(
                    replies=[
                        SmartReplyEntryPayload(
                            reply_id="smart-reply-safe-0001",
                            text="Use the approved neutral response.",
                        ),
                    ]
                ),
            ),
        ),
    )
    assert [record.sequence for record in result.records] == [1]

    with pytest.raises(KitError, match="SUGGESTION_NOT_FOUND") as unsupported:
        await harness.service.feedback(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=2,
            request=_feedback_request(
                suggestionId="smart-reply-safe-0001",
                rating="CLICKED_AND_COPIED",
                sequence=1,
            ),
        )

    assert unsupported.value.status_code == 404
    assert not any("/feedback/" in path for path in harness.backend.dump())


def test_inappropriate_reason_requires_unhelpful_rating() -> None:
    with pytest.raises(ValueError):
        _feedback_request(rating="HELPFUL", reasonCode="INAPPROPRIATE")
    with pytest.raises(ValueError):
        _feedback_request(rating="CLICKED_AND_COPIED", reasonCode="INAPPROPRIATE")


@pytest.mark.asyncio
async def test_http_summary_and_feedback_return_truthful_status_and_no_store() -> None:
    harness = _harness()
    _seed_guidance(harness)
    app = FastAPI()
    app.include_router(build_kit_router(harness.service, session_cookie_name="pilot_session"))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://demo.test",
    ) as client:
        summary = await client.post(
            "/api/v1/kit/summary",
            headers=_headers(),
            json=_summary_request(lastSequence=1).model_dump(mode="json", by_alias=True),
        )
        feedback_body = _feedback_request(
            rating="CLICKED_AND_COPIED",
            sequence=4,
        ).model_dump(mode="json", by_alias=True)
        feedback = await client.post(
            "/api/v1/kit/feedback",
            headers=_headers(),
            json=feedback_body,
        )
        retried = await client.post(
            "/api/v1/kit/feedback",
            headers=_headers(),
            json=feedback_body,
        )

    assert summary.status_code == 202
    assert summary.json()["state"] == "completed"
    assert feedback.status_code == 201
    assert feedback.json()["payload"]["rating"] == "CLICKED_AND_COPIED"
    assert retried.status_code == 200
    assert feedback.headers["Cache-Control"] == retried.headers["Cache-Control"] == "no-store"


@pytest.mark.asyncio
async def test_summary_and_feedback_are_agent_only_but_available_post_call() -> None:
    complete = _harness(state="complete")
    _seed_guidance(complete)
    summary = await complete.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_summary_request(lastSequence=1),
    )
    feedback = await complete.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(sequence=4),
    )
    assert summary.state == "completed"
    assert feedback.changed is True


@pytest.mark.asyncio
async def test_feedback_event_is_replayable_only_to_agent() -> None:
    harness = _harness()
    _seed_guidance(harness)
    await harness.service.feedback(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=2,
        request=_feedback_request(),
    )
    page = FirestoreEventRepository(
        harness.backend,
        namespace="demo",
        conversation_id=CONVERSATION_ID,
    ).replay_page(after_sequence=0, limit=10)
    assert [record.visible_to for record in page.records] == [
        frozenset({"agent"}),
        frozenset({"agent"}),
    ]


@pytest.mark.asyncio
async def test_summary_timeout_expires_to_failed_and_retry_retains_timeout() -> None:
    clock = _MutableClock(NOW)
    harness = _harness(clock=clock)
    harness.provider.summary_failures.append(KitProviderOutcomeUnknown())

    # First request: provider outcome is unknown -> status 503 SUMMARY_REQUEST_OUTCOME_UNKNOWN, state waiting
    with pytest.raises(KitError) as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )
    assert caught.value.status_code == 503
    assert caught.value.code == "SUMMARY_REQUEST_OUTCOME_UNKNOWN"

    # Within 120s deadline, retry of same identity still returns 503 SUMMARY_REQUEST_OUTCOME_UNKNOWN
    clock.advance(60)
    with pytest.raises(KitError) as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )
    assert caught.value.status_code == 503
    assert caught.value.code == "SUMMARY_REQUEST_OUTCOME_UNKNOWN"

    # Advance past 120s deadline (60 + 61 = 121s > 120s)
    clock.advance(61)

    # Retry of old identity: now expired to failed (504, SUMMARY_REQUEST_TIMEOUT)
    with pytest.raises(KitError) as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )
    assert caught.value.status_code == 504
    assert caught.value.code == "SUMMARY_REQUEST_TIMEOUT"

    # Exact retry of old identity again: retains the 504 failure!
    with pytest.raises(KitError) as caught:
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )
    assert caught.value.status_code == 504
    assert caught.value.code == "SUMMARY_REQUEST_TIMEOUT"

    # Fresh request identity: accepted and succeeds!
    second = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_summary_request(idempotencyKey="summary-req-2", lastSequence=3),
    )
    assert second.state == "completed"


@pytest.mark.asyncio
async def test_late_summary_result_cannot_complete_replacement_request() -> None:
    clock = _MutableClock(NOW)
    harness = _harness(clock=clock)
    harness.provider.summary_failures.append(KitProviderOutcomeUnknown())

    # Request 1 enters waiting
    with pytest.raises(KitError):
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )

    # Get dispatch 1 from repo
    op_id = "summary-operation-" + _digest("summary-req-1")[:24]
    dispatch_1 = harness.repository.begin_summary(
        conversation_id=CONVERSATION_ID,
        operation_id=op_id,
        idempotency_key="summary-req-1",
        sections=["overview"],
        last_sequence=None,
    )

    # Advance past deadline
    clock.advance(130)

    # Request 2 is accepted and completes
    second = await harness.service.summary(
        "signed-session",
        controller_id="agent-controller",
        controller_epoch=1,
        request=_summary_request(idempotencyKey="summary-req-2", lastSequence=2),
    )
    assert second.state == "completed"

    # Now simulate late completion of request 1
    with pytest.raises(KitError, match="CONFLICT"):
        harness.repository.complete_summary(
            dispatch_1,
            summary=SummaryEventPayload(
                summary_id="summary-late-1",
                sections={"OVERVIEW": "Late summary 1"},
                generator="agent-assist",
            ),
        )


@pytest.mark.asyncio
async def test_summary_deadline_reconciliation_expires_waiting_operation() -> None:
    clock = _MutableClock(NOW)
    harness = _harness(clock=clock)
    harness.provider.summary_failures.append(KitProviderOutcomeUnknown())

    with pytest.raises(KitError, match="SUMMARY_REQUEST_OUTCOME_UNKNOWN"):
        await harness.service.summary(
            "signed-session",
            controller_id="agent-controller",
            controller_epoch=1,
            request=_summary_request(idempotencyKey="summary-req-1"),
        )

    # Reconcile within deadline: does not expire
    clock.advance(60)
    assert await harness.service.reconcile_summary_deadline(CONVERSATION_ID) is None

    # Advance past deadline: reconcile expires it
    clock.advance(65)
    expired = await harness.service.reconcile_summary_deadline(CONVERSATION_ID)
    assert expired is not None
    assert expired.state == "failed"
    assert expired.failure_status == 504
    assert expired.failure_code == "SUMMARY_REQUEST_TIMEOUT"

    # Publisher received the failed event
    assert harness.publisher.records[-1].envelope.kind == "operation.update"
    payload = harness.publisher.records[-1].envelope.payload
    assert isinstance(payload, OperationUpdateEventPayload)
    assert payload.state == "failed"
