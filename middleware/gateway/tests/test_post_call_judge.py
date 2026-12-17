"""Tests for post-call Firestore bundle archive and async Gemini QA judge."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig
from companion_gateway.events.models import (
    HumanMessageEventPayload,
    ProactiveGuidanceEventPayload,
    SuggestedActionPayload,
)
from companion_gateway.judge import (
    CallArchiveService,
    CallEvaluation,
    CompletedCallBundle,
    GeminiCallEvaluator,
    JudgeFinding,
    build_judge_router,
)
from companion_gateway.main import create_app
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import EventLog


@pytest.mark.asyncio
async def test_archive_from_event_log_and_gemini_evaluator_persist_scorecard() -> None:
    backend = InMemoryDocumentBackend()
    archive = CallArchiveService(backend, namespace="test-ns")
    log = EventLog("conv-123")
    log.append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id="msg-1",
            author_role="end_user",
            text="My debit card was declined at the pharmacy.",
        ),
    )
    log.append(
        "companion.surface.upsert",
        ProactiveGuidanceEventPayload(
            guidance_id="g-1",
            title="Card Decline Assessment",
            suggested_action=SuggestedActionPayload(
                state="ACTIVE",
                guideline="Check card decline code.",
            ),
        ),
    )

    bundle = archive.archive_from_event_log(
        call_id="conv-123",
        log=log,
        modality="voice",
        seating="telephony",
    )
    assert bundle.call_id == "conv-123"
    assert len(bundle.transcript) == 1
    assert bundle.transcript[0].speaker == "CALLER"
    assert len(bundle.companion_guidances) == 1

    evaluator = GeminiCallEvaluator(archive, enabled=True)
    evaluation = await evaluator.evaluate_and_persist("conv-123")
    assert evaluation is not None
    assert evaluation.passed is True
    assert evaluation.overall_score == 5
    assert evaluation.model == "gemini-3.8-flash"

    persisted = archive.get_call("conv-123")
    assert persisted is not None
    assert persisted.evaluation is not None
    assert persisted.evaluation.overall_score == 5


@pytest.mark.asyncio
async def test_evaluator_failure_never_raises_into_call_teardown() -> None:
    backend = InMemoryDocumentBackend()
    archive = CallArchiveService(backend, namespace="test-ns")
    archive.record_completed_call(
        CompletedCallBundle(
            call_id="conv-err",
            ended_at=datetime.now(UTC),
        )
    )

    async def failing_scorer(_: CompletedCallBundle) -> CallEvaluation:
        raise RuntimeError("Simulated Vertex AI failure")

    evaluator = GeminiCallEvaluator(archive, enabled=True, scorer=failing_scorer)
    result = await evaluator.evaluate_and_persist("conv-err")
    assert result is None
    assert archive.get_call("conv-err") is not None


def test_call_archive_http_routes_and_controller_end_hook() -> None:
    from fastapi import FastAPI

    backend = InMemoryDocumentBackend()
    archive = CallArchiveService(backend, namespace="http-ns")
    custom_eval = CallEvaluation(
        overall_score=4,
        guidance_relevance_score=5,
        grounding_faithfulness_score=4,
        tool_accuracy_score=4,
        passed=True,
        summary_rationale="Strong guidance fidelity.",
        findings=[
            JudgeFinding(
                category="guidance_relevance",
                severity="pass",
                observation="Timely card surfaced.",
            )
        ],
    )

    async def custom_scorer(_: CompletedCallBundle) -> CallEvaluation:
        return custom_eval

    evaluator = GeminiCallEvaluator(archive, enabled=True, scorer=custom_scorer)
    archive.record_completed_call(
        CompletedCallBundle(
            call_id="call-001",
            ended_at=datetime.now(UTC),
            modality="chat",
            seating="single-player",
        )
    )

    app = FastAPI()
    app.include_router(build_judge_router(archive, evaluator))
    client = TestClient(app)

    list_resp = client.get("/api/v1/call-archives")
    assert list_resp.status_code == 200
    assert len(list_resp.json()["calls"]) == 1

    eval_resp = client.post("/api/v1/call-archives/call-001/evaluate")
    assert eval_resp.status_code == 200
    assert eval_resp.json()["evaluation"]["overall_score"] == 4

    get_resp = client.get("/api/v1/call-archives/call-001")
    assert get_resp.status_code == 200
    assert get_resp.json()["evaluation"]["summary_rationale"] == "Strong guidance fidelity."

    full_app = create_app(ConsoleConfig())
    with TestClient(full_app) as full_client:
        resp = full_client.get("/api/v1/call-archives")
        assert resp.status_code == 200


def test_call_archive_email_attribution_and_rbac() -> None:
    from fastapi import FastAPI

    from companion_gateway.access.tenant import (
        AuthenticatedTenantUser,
        TenantAuthService,
        issue_identity_cookie,
    )

    backend = InMemoryDocumentBackend()
    archive = CallArchiveService(backend, namespace="paired-ns")
    evaluator = GeminiCallEvaluator(archive, enabled=False)

    backend.set(
        "namespaces/paired-ns/callParticipants/call-paired-1",
        {
            "conversation_id": "call-paired-1",
            "agent_email": "rep@acme.example.com",
            "caller_email": "customer@acme.example.com",
        },
    )
    log = EventLog("call-paired-1")
    bundle = archive.archive_from_event_log(
        call_id="call-paired-1",
        log=log,
        modality="chat",
        seating="paired",
    )
    assert bundle.agent_email == "rep@acme.example.com"
    assert bundle.caller_email == "customer@acme.example.com"

    explicit_bundle = archive.archive_from_event_log(
        call_id="call-paired-2",
        log=EventLog("call-paired-2"),
        modality="voice",
        seating="paired",
        agent_email="explicit-agent@acme.example.com",
        caller_email="explicit-caller@acme.example.com",
    )
    assert explicit_bundle.agent_email == "explicit-agent@acme.example.com"
    assert explicit_bundle.caller_email == "explicit-caller@acme.example.com"

    tenant_service = TenantAuthService(
        backend,
        secret="test-secret-key",
        env={"TENANT_ID": "acme", "TENANT_GCP_PROJECT_ID": "acme-customer-prod"},
    )
    roster, agent_person, _ = tenant_service.upsert_person(
        "rep@acme.example.com", "agent", added_by="admin@acme.example.com"
    )
    roster, admin_person, _ = tenant_service.upsert_person(
        "admin@acme.example.com", "admin", added_by="bootstrap"
    )

    app = FastAPI()
    app.include_router(build_judge_router(archive, evaluator, tenant_service=tenant_service))
    client = TestClient(app)

    agent_cookie = issue_identity_cookie(
        AuthenticatedTenantUser(email="rep@acme.example.com", role="agent"),
        nonce=agent_person.invite_nonce,
        tenant_id="acme",
        secret="test-secret-key",
    )
    denied = client.get("/api/v1/call-archives", cookies={"companion_identity": agent_cookie})
    assert denied.status_code == 403
    assert denied.json()["code"] == "TENANT_ROLE_FORBIDDEN"

    admin_cookie = issue_identity_cookie(
        AuthenticatedTenantUser(email="admin@acme.example.com", role="admin"),
        nonce=admin_person.invite_nonce,
        tenant_id="acme",
        secret="test-secret-key",
    )
    allowed = client.get("/api/v1/call-archives", cookies={"companion_identity": admin_cookie})
    assert allowed.status_code == 200
    calls = allowed.json()["calls"]
    assert len(calls) == 2
    by_id = {c["call_id"]: c for c in calls}
    assert by_id["call-paired-1"]["agent_email"] == "rep@acme.example.com"
    assert by_id["call-paired-1"]["caller_email"] == "customer@acme.example.com"
