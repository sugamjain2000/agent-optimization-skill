"""OIDC-gated companion tool routes: auth, session resolution, dispatch.

Builds the router directly against a fake ``CompanionToolAuthenticator``
verifier and the real ``CompanionToolService`` (mirrors
``test_provider_events_routes.py``'s isolation style) rather than the full
paired call lifecycle — end-to-end behaviors (member lookups, workflow
snapshot append, preview-only verbs) are covered by
``test_companion_tools_service.py``; runtime wiring (config -> composition
-> main -> /api/readyz) is covered by
``test_companion_tools_runtime_composition.py``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    CallRecord,
    MediaReadinessRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.models import CompanionToolsConfiguration
from companion_gateway.companion_tools.repository import CompanionToolsRepository
from companion_gateway.companion_tools.routes import build_companion_tools_router
from companion_gateway.companion_tools.service import CompanionToolService
from companion_gateway.companion_tools.synthetic import member_directory
from companion_gateway.kit.gate_completion import GateCompletion
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import StoredEventRecord

NAMESPACE = "demo-console"
CALL_ID = "call-0000000000000001"
CONVERSATION_ID = "11111111-1111-4111-8111-111111111111"
CONVERSATION_NAME = f"projects/neutral-project/locations/us/conversations/{CONVERSATION_ID}"
DANA = "CH-40218"

TOKEN = "test-ces-token"


def _configuration() -> CompanionToolsConfiguration:
    return CompanionToolsConfiguration(
        audience="gecx-aa.losoapps.com",
        service_account_email="service-998027031353@gcp-sa-ces.iam.gserviceaccount.com",
    )


def _claims(configuration: CompanionToolsConfiguration, **overrides: object) -> Mapping[str, Any]:
    claims: dict[str, Any] = {
        "aud": configuration.audience,
        "email": configuration.service_account_email,
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }
    claims.update(overrides)
    return claims


def _authenticator(configuration: CompanionToolsConfiguration) -> CompanionToolAuthenticator:
    def verifier(token: str, audience: str) -> Mapping[str, Any]:
        if token != TOKEN:
            raise ValueError("bad token")
        # Google's verifier hands back the audience it was asked to check; CES
        # mints that per operation, so the fake echoes it the same way.
        return _claims(configuration, aud=audience)

    return CompanionToolAuthenticator(configuration, verifier=verifier)


def _seed_active_call(backend: InMemoryDocumentBackend, calls: CallLifecycleRepository) -> None:
    now = datetime.now(UTC)
    binding = ProviderBindingRecord(
        conversation_id=CONVERSATION_ID,
        conversation_name=CONVERSATION_NAME,
        agent_participant_id="agent-participant-0001",
        agent_participant_name=f"{CONVERSATION_NAME}/participants/agent-participant-0001",
        caller_participant_id="caller-participant-0001",
        caller_participant_name=f"{CONVERSATION_NAME}/participants/caller-participant-0001",
    )
    call = CallRecord(
        id=CALL_ID,
        room_slug="demo-room",
        room_generation=1,
        owner_kind="paired",
        caller_session_id="caller-session-00001",
        agent_session_id="agent-session-000001",
        presenter_session_id=None,
        modality="chat",
        state="active",
        pair_binding_state="ready",
        provider_setup_state="ready",
        provider_binding=binding,
        media_readiness_state="not_required",
        media_readiness=MediaReadinessRecord(),
        media_setup_started=False,
        terminal_intent=None,
        offer_expires_at=now - timedelta(minutes=5),
        created_at=now - timedelta(minutes=5),
        updated_at=now,
        accepted_at=now - timedelta(minutes=4),
        active_at=now - timedelta(minutes=4),
        ended_at=None,
        failure_code=None,
    )
    backend.set(calls.call_path(CALL_ID), call.model_dump(mode="python"))
    backend.set(
        calls.room_path,
        RoomLifecycleRecord(
            room_slug="demo-room",
            room_generation=1,
            active_call_id=CALL_ID,
            updated_at=now,
        ).model_dump(mode="python"),
    )


class _Publisher:
    def __init__(self) -> None:
        self.records: list[StoredEventRecord] = []

    def publish(self, record: StoredEventRecord) -> None:
        self.records.append(record)


def _app(
    *,
    seed_gate: bool = False,
    approval_reference: str = "appr_test_reference_0000000000",
    member_id: str = DANA,
) -> tuple[FastAPI, CompanionToolsConfiguration]:
    backend = InMemoryDocumentBackend()
    calls = CallLifecycleRepository(backend, namespace=NAMESPACE)
    _seed_active_call(backend, calls)
    repository = CompanionToolsRepository(backend, namespace=NAMESPACE, calls=calls)
    gate_completion = None
    if seed_gate:
        kit_repo = KitOperationRepository(backend, namespace=NAMESPACE)
        kit_repo.begin_gate(
            conversation_id=CALL_ID,
            tool_call_id="tool-call-1",
            action="CONFIRM",
            display_name="Order replacement card",
            tool="companion-tools",
            tool_action="order_new_card",
            approval_reference=approval_reference,
            approved_parameters={"member_id": member_id},
        )
        gate_completion = GateCompletion(backend, namespace=NAMESPACE, publisher=_Publisher())
    service = CompanionToolService(
        repository=repository,
        directory=member_directory(),
        complete_gate_by_action=gate_completion.complete_gate_by_action if gate_completion is not None else None,
    )
    configuration = _configuration()
    router = build_companion_tools_router(service, authenticator=_authenticator(configuration))
    app = FastAPI()
    app.include_router(router)
    return app, configuration


def test_every_route_requires_a_valid_bearer_token() -> None:
    app, _configuration = _app()
    with TestClient(app) as client:
        no_auth = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"X-CES-Session-Id": CONVERSATION_ID},
            json={"member_id": DANA},
        )
        wrong_token = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"X-CES-Session-Id": CONVERSATION_ID, "Authorization": "Bearer wrong-token"},
            json={"member_id": DANA},
        )

    assert no_auth.status_code == 401
    assert no_auth.json()["detail"]["code"] == "COMPANION_TOOL_UNAUTHORIZED"
    assert wrong_token.status_code == 401


def test_member_context_requires_a_session_id_from_header_or_query() -> None:
    app, _configuration = _app()
    with TestClient(app) as client:
        missing = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"member_id": DANA},
        )
        via_header = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_ID},
            json={"member_id": DANA},
        )
        via_query = client.post(
            f"/api/v1/companion-tools/member-context?session_id={CONVERSATION_ID}",
            headers={"Authorization": f"Bearer {TOKEN}"},
            json={"member_id": DANA},
        )

    assert missing.status_code == 422
    assert via_header.status_code == 200
    assert via_header.json()["status"] == "ok"
    assert via_query.status_code == 200
    assert via_query.json() == via_header.json()


def test_identity_probe_reports_uuid_vs_resource_shape() -> None:
    app, _configuration = _app()
    with TestClient(app) as client:
        uuid_probe = client.post(
            "/api/v1/companion-tools/identity-probe",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_ID},
        )
        resource_probe = client.post(
            "/api/v1/companion-tools/identity-probe",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_NAME},
        )

    assert uuid_probe.json()["session_format"] == "provider_uuid"
    assert resource_probe.json()["session_format"] == "provider_resource"


def test_order_new_card_route_refuses_missing_approval_reference() -> None:
    app, _configuration = _app()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/companion-tools/order-new-card",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_ID},
            json={"member_id": DANA},
        )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "TOOL_APPROVAL_REQUIRED"


def test_order_new_card_route_returns_a_preview() -> None:
    app, _configuration = _app(seed_gate=True, member_id=DANA)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/companion-tools/order-new-card",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_ID},
            json={"member_id": DANA, "approval_reference": "appr_test_reference_0000000000"},
        )

    assert response.status_code == 200
    assert response.json()["status"] == "preview"


def test_identity_probe_fails_with_422_on_known_placeholder_sessions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Row 12: When a tool call's session header is a known placeholder, the
    gateway shall log the fallback by header class without the value, and the
    identity probe shall not report success."""
    app, _configuration = _app()
    placeholders = ["tool-execution-session-id", "gka_end_user_metadata"]
    with TestClient(app) as client:
        for placeholder in placeholders:
            caplog.clear()
            with caplog.at_level(logging.INFO):
                response = client.post(
                    "/api/v1/companion-tools/identity-probe",
                    headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": placeholder},
                )

            assert response.status_code == 422
            assert response.json()["detail"]["code"] == "SESSION_PLACEHOLDER"
            assert "ces_placeholder_session" in caplog.text
            assert placeholder not in caplog.text


def test_find_duplicate_cases_route_is_preview_only() -> None:
    app, _configuration = _app()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/companion-tools/find-duplicate-cases",
            headers={"Authorization": f"Bearer {TOKEN}", "X-CES-Session-Id": CONVERSATION_ID},
            json={"member_id": DANA, "summary": "Card declined at the pharmacy."},
        )

    assert response.status_code == 200
    assert response.json()["preview_only"] is True
