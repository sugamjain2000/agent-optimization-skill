"""Tests for tenant project isolation guard, OperatorIdentity, and 3-tier RBAC."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from companion_gateway.access.tenant import (
    FORBIDDEN_INTERNAL_PROJECTS,
    ROLE_RANK,
    AuthenticatedTenantUser,
    OperatorIdentity,
    TenantAuthService,
    TenantIsolationError,
    has_minimum_role,
    issue_identity_cookie,
    validate_tenant_isolation,
)
from companion_gateway.config import ConsoleConfig, PairedRuntimeConfig, ProviderConfig, StorageConfig
from companion_gateway.main import create_app


def test_forbidden_internal_projects_are_rejected_in_tenant_mode() -> None:
    assert len(FORBIDDEN_INTERNAL_PROJECTS) >= 6
    for forbidden_project in FORBIDDEN_INTERNAL_PROJECTS:
        with pytest.raises(TenantIsolationError) as exc_info:
            validate_tenant_isolation(
                env={
                    "TENANT_ID": "acme",
                    "TENANT_GCP_PROJECT_ID": forbidden_project,
                }
            )
        assert exc_info.value.code == "TENANT_ISOLATION_VIOLATION"
        assert forbidden_project in str(exc_info.value)


def test_cross_project_mismatch_rejected_by_tenant_isolation_guard() -> None:
    cfg = ConsoleConfig(
        provider=ProviderConfig(
            project="other-project-999",
            location="us-central1",
            conversation_profile_id="prof-1",
        )
    )
    with pytest.raises(TenantIsolationError) as exc_info:
        validate_tenant_isolation(
            cfg,
            env={
                "TENANT_ID": "acme",
                "TENANT_GCP_PROJECT_ID": "acme-customer-prod",
            },
        )
    assert exc_info.value.code == "TENANT_ISOLATION_VIOLATION"
    assert "other-project-999" in str(exc_info.value)

    with pytest.raises(TenantIsolationError) as bucket_exc:
        validate_tenant_isolation(
            env={
                "TENANT_ID": "acme",
                "TENANT_GCP_PROJECT_ID": "acme-customer-prod",
                "GCS_BUCKET": "gs://foreign-tenant-bucket/artifacts",
            }
        )
    assert bucket_exc.value.code == "TENANT_ISOLATION_VIOLATION"


def test_matching_customer_tenant_passes_isolation_guard() -> None:
    cfg = ConsoleConfig(
        provider=ProviderConfig(
            project="acme-customer-prod",
            location="us-central1",
            conversation_profile_id="prof-1",
        ),
        storage=StorageConfig(
            mode="firestore",
            firestore_project="acme-customer-prod",
        ),
    )
    validate_tenant_isolation(
        cfg,
        env={
            "TENANT_ID": "acme",
            "TENANT_GCP_PROJECT_ID": "acme-customer-prod",
            "GOOGLE_CLOUD_PROJECT": "acme-customer-prod",
            "GCS_BUCKET": "gs://acme-customer-prod-recordings",
        },
    )


def test_operator_identity_immutability_and_role_hierarchy() -> None:
    op = OperatorIdentity(
        id="user-1",
        display_name="Alice Operator",
        roles=frozenset({"admin"}),
        claims={"tenant": "acme"},
    )
    assert op.id == "user-1"
    with pytest.raises(ValidationError):
        op.display_name = "Mutated"  # type: ignore[misc]

    assert ROLE_RANK == {"caller": 1, "agent": 2, "admin": 3}
    assert has_minimum_role("admin", "caller") is True
    assert has_minimum_role("admin", "agent") is True
    assert has_minimum_role("agent", "caller") is True
    assert has_minimum_role("agent", "admin") is False
    assert has_minimum_role("caller", "agent") is False


def test_session_claim_rbac_and_email_attribution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TENANT_ID", "pilot")
    monkeypatch.setenv("TENANT_GCP_PROJECT_ID", "acme-customer-prod")
    monkeypatch.setenv("TENANT_INVITE_SECRET", "rbac-test-secret")

    cfg = ConsoleConfig(
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="pilot",
            room_slug="main",
            cookie_mode="loopback",
        ),
        storage=StorageConfig(mode="memory"),
    )
    app = create_app(cfg)
    tenant_svc: TenantAuthService = app.state.tenant_service
    _, caller_person, _ = tenant_svc.upsert_person(
        "caller@acme.example.com", "caller", added_by="admin@acme.example.com"
    )
    _, agent_person, _ = tenant_svc.upsert_person(
        "agent@acme.example.com", "agent", added_by="admin@acme.example.com"
    )

    caller_cookie = issue_identity_cookie(
        AuthenticatedTenantUser(email="caller@acme.example.com", role="caller"),
        nonce=caller_person.invite_nonce,
        tenant_id="pilot",
        secret="rbac-test-secret",
    )
    agent_cookie = issue_identity_cookie(
        AuthenticatedTenantUser(email="agent@acme.example.com", role="agent"),
        nonce=agent_person.invite_nonce,
        tenant_id="pilot",
        secret="rbac-test-secret",
    )

    with TestClient(app) as client:
        client.get("/api/v1/tenants/pilot/public")
        # 1. Unauthenticated session claim in tenant mode -> 401 TENANT_AUTH_REQUIRED
        unauth = client.post(
            "/api/v1/sessions",
            headers={"Idempotency-Key": "idem-unauth-001"},
            json={
                "tenantSlug": "pilot",
                "instanceSlug": "main",
                "role": "caller",
                "controllerId": "ctrl-unauth-0001",
            },
        )
        assert unauth.status_code == 401
        assert unauth.json()["code"] == "TENANT_AUTH_REQUIRED"

        client.cookies.set("companion_identity", caller_cookie)

        # 2. Caller attempting to claim the Agent seat -> 403 TENANT_ROLE_FORBIDDEN
        forbidden = client.post(
            "/api/v1/sessions",
            headers={"Idempotency-Key": "idem-caller-agent-001"},
            json={
                "tenantSlug": "pilot",
                "instanceSlug": "main",
                "role": "agent",
                "controllerId": "ctrl-caller-0001",
            },
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["code"] == "TENANT_ROLE_FORBIDDEN"

        # 3. Caller claiming the Caller seat -> 201 Created with email attribution
        caller_claim = client.post(
            "/api/v1/sessions",
            headers={"Idempotency-Key": "idem-caller-ok-001"},
            json={
                "tenantSlug": "pilot",
                "instanceSlug": "main",
                "role": "caller",
                "controllerId": "ctrl-caller-0002",
            },
        )
        assert caller_claim.status_code == 201
        assert caller_claim.json()["role"] == "caller"

        # Fresh browser cookie for the Agent seat
        client.cookies.clear()
        client.get("/api/v1/tenants/pilot/public")
        client.cookies.set("companion_identity", agent_cookie)

        # 4. Agent claiming the Agent seat -> 201 Created with email attribution
        agent_claim = client.post(
            "/api/v1/sessions",
            headers={"Idempotency-Key": "idem-agent-ok-001"},
            json={
                "tenantSlug": "pilot",
                "instanceSlug": "main",
                "role": "agent",
                "controllerId": "ctrl-agent-0001",
            },
        )
        assert agent_claim.status_code == 201
        assert agent_claim.json()["role"] == "agent"

    # Verify SessionRecord persistence includes user_email and tenant_role
    room_doc = app.state.runtime.document_backend.get("namespaces/demo-console/accessState/room")
    assert room_doc is not None
    caller_session_id = room_doc["caller_session_id"]
    agent_session_id = room_doc["agent_session_id"]
    caller_doc = app.state.runtime.document_backend.get(
        f"namespaces/demo-console/participantSessions/{caller_session_id}"
    )
    agent_doc = app.state.runtime.document_backend.get(
        f"namespaces/demo-console/participantSessions/{agent_session_id}"
    )
    assert caller_doc is not None
    assert caller_doc["user_email"] == "caller@acme.example.com"
    assert caller_doc["tenant_role"] == "caller"
    assert agent_doc is not None
    assert agent_doc["user_email"] == "agent@acme.example.com"
    assert agent_doc["tenant_role"] == "agent"
