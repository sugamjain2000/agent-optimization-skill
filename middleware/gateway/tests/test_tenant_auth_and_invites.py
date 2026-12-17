"""Tests for tenant bootstrap, 7-day signed invite links, roster management, caller invite, and IAP."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.access.tenant import (
    TenantAuthError,
    TenantAuthService,
    build_tenant_router,
    mint_invite_token,
    set_default_iap_verifier,
    verify_invite_token,
)
from companion_gateway.runtime.documents import InMemoryDocumentBackend


def _make_tenant_test_app(
    *,
    bootstrap_code: str = "acme-boot-secret-123",
    secret: str = "acme-hmac-signing-key",
    tenant_admins: str = "",
) -> tuple[FastAPI, TenantAuthService]:
    backend = InMemoryDocumentBackend()
    env = {
        "TENANT_ID": "acme",
        "TENANT_NAME": "Acme Health",
        "TENANT_GCP_PROJECT_ID": "acme-customer-prod",
        "TENANT_BOOTSTRAP_CODE": bootstrap_code,
        "TENANT_INVITE_SECRET": secret,
        "TENANT_ADMINS": tenant_admins,
        "TENANT_IAP_AUDIENCE": "/projects/12345/apps/acme",
    }
    service = TenantAuthService(backend, secret=secret, env=env)
    app = FastAPI()
    app.state.tenant_service = service
    app.include_router(build_tenant_router(service))
    return app, service


def test_first_admin_bootstrap_and_roster_lifecycle() -> None:
    app, _ = _make_tenant_test_app()
    client = TestClient(app)

    # Unauthenticated status in tenant mode
    status_resp = client.get("/api/v1/tenant/status")
    assert status_resp.status_code == 200
    assert status_resp.json()["tenant_mode"] is True
    assert status_resp.json()["user"] is None

    # Wrong bootstrap code -> 401 TENANT_BOOTSTRAP_INVALID
    bad_boot = client.post(
        "/api/v1/tenant/bootstrap",
        json={"email": "admin@acme.example.com", "code": "wrong-code"},
    )
    assert bad_boot.status_code == 401
    assert bad_boot.json()["code"] == "TENANT_BOOTSTRAP_INVALID"

    # Valid first-admin bootstrap -> 200 and sets identity cookie
    ok_boot = client.post(
        "/api/v1/tenant/bootstrap",
        json={"email": "admin@acme.example.com", "code": "acme-boot-secret-123"},
    )
    assert ok_boot.status_code == 200
    assert ok_boot.json()["user"]["email"] == "admin@acme.example.com"
    assert ok_boot.json()["user"]["role"] == "admin"

    # Second bootstrap attempt -> 409 TENANT_ALREADY_BOOTSTRAPPED
    second_boot = client.post(
        "/api/v1/tenant/bootstrap",
        json={"email": "second@acme.example.com", "code": "acme-boot-secret-123"},
    )
    assert second_boot.status_code == 409
    assert second_boot.json()["code"] == "TENANT_ALREADY_BOOTSTRAPPED"

    # Admin can view and mutate roster
    people_get = client.get("/api/v1/tenant/people")
    assert people_get.status_code == 200
    assert "admin@acme.example.com" in people_get.json()["people"]

    upsert_agent = client.post(
        "/api/v1/tenant/people",
        json={"action": "upsert", "email": "agent1@acme.example.com", "role": "agent"},
    )
    assert upsert_agent.status_code == 200
    invite_url = upsert_agent.json()["invite_url"]
    assert invite_url.startswith("/invite/")

    # Redeem invite link in a new client session
    agent_client = TestClient(app)
    redeem_resp = agent_client.get(invite_url, follow_redirects=False)
    assert redeem_resp.status_code == 302
    assert redeem_resp.headers["location"] == "/join.html"

    agent_status = agent_client.get("/api/v1/tenant/status")
    assert agent_status.status_code == 200
    assert agent_status.json()["user"]["email"] == "agent1@acme.example.com"
    assert agent_status.json()["user"]["role"] == "agent"

    # Agent cannot access admin roster endpoints
    agent_people = agent_client.get("/api/v1/tenant/people")
    assert agent_people.status_code == 403
    assert agent_people.json()["code"] == "TENANT_ROLE_FORBIDDEN"

    # Admin rotates agent1's nonce -> old invite link and cookie are revoked immediately
    rotate_resp = client.post(
        "/api/v1/tenant/people",
        json={"action": "rotate_nonce", "email": "agent1@acme.example.com"},
    )
    assert rotate_resp.status_code == 200
    new_invite_url = rotate_resp.json()["invite_url"]
    assert new_invite_url != invite_url

    after_rotate_status = agent_client.get("/api/v1/tenant/status")
    assert after_rotate_status.json()["user"] is None

    revoked_redeem = agent_client.get(invite_url, follow_redirects=False)
    assert revoked_redeem.status_code == 401
    assert revoked_redeem.json()["code"] == "TENANT_INVITE_INVALID"

    # Admin removes agent1 -> new invite link is also revoked
    remove_resp = client.post(
        "/api/v1/tenant/people",
        json={"action": "remove", "email": "agent1@acme.example.com"},
    )
    assert remove_resp.status_code == 200
    assert "agent1@acme.example.com" not in remove_resp.json()["roster"]["people"]

    removed_redeem = client.get(new_invite_url, follow_redirects=False)
    assert removed_redeem.status_code == 401
    assert removed_redeem.json()["code"] == "TENANT_INVITE_INVALID"


def test_caller_invite_from_waiting_room_and_token_tamper_expiry() -> None:
    app, service = _make_tenant_test_app()
    _, agent_person, agent_token = service.upsert_person(
        "rep@acme.example.com", "agent", added_by="admin@acme.example.com"
    )

    agent_client = TestClient(app)
    agent_client.get(f"/invite/{agent_token}", follow_redirects=False)

    # Agent mints a 7-day caller invite link from the waiting room
    invite_resp = agent_client.post(
        "/api/v1/tenant/caller-invite",
        json={"email": "patient@acme.example.com", "character_id": "char-1"},
    )
    assert invite_resp.status_code == 200
    caller_invite_url = invite_resp.json()["invite_url"]
    assert caller_invite_url.startswith("/invite/")
    assert invite_resp.json()["role"] == "caller"
    assert invite_resp.json()["email"] == "patient@acme.example.com"

    # Caller redeems the invite link
    caller_client = TestClient(app)
    redeem_caller = caller_client.get(caller_invite_url, follow_redirects=False)
    assert redeem_caller.status_code == 302
    assert redeem_caller.headers["location"] == "/join.html?seat=caller"

    caller_status = caller_client.get("/api/v1/tenant/status")
    assert caller_status.json()["user"]["email"] == "patient@acme.example.com"
    assert caller_status.json()["user"]["role"] == "caller"

    # Caller cannot mint caller invites
    caller_attempt = caller_client.post(
        "/api/v1/tenant/caller-invite",
        json={"email": "friend@acme.example.com"},
    )
    assert caller_attempt.status_code == 403
    assert caller_attempt.json()["code"] == "TENANT_ROLE_FORBIDDEN"

    # Expired token -> 401 TENANT_INVITE_INVALID
    roster = service.get_roster()
    expired_token = mint_invite_token(
        agent_person,
        tenant_id="acme",
        secret="acme-hmac-signing-key",
        ttl_seconds=10,
        now_ts=1000,
    )
    with pytest.raises(TenantAuthError) as exp_err:
        verify_invite_token(
            expired_token,
            roster=roster,
            secret="acme-hmac-signing-key",
            tenant_id="acme",
            now_ts=2000,
        )
    assert exp_err.value.code == "TENANT_INVITE_INVALID"

    # Tampered signature -> 401 TENANT_INVITE_INVALID
    tampered = caller_invite_url.removeprefix("/invite/")[:-4] + "AAAA"
    tampered_resp = caller_client.get(f"/invite/{tampered}", follow_redirects=False)
    assert tampered_resp.status_code == 401
    assert tampered_resp.json()["code"] == "TENANT_INVITE_INVALID"


def test_iap_jwt_assertion_verification() -> None:
    app, service = _make_tenant_test_app(tenant_admins="iap-admin@acme.example.com")
    service.upsert_person("iap-agent@acme.example.com", "agent", added_by="admin")

    def fake_verifier(assertion: str, audience: str) -> dict[str, str]:
        assert audience == "/projects/12345/apps/acme"
        return {
            "iss": "https://cloud.google.com/iap",
            "email": f"accounts.google.com:{assertion}",
        }

    set_default_iap_verifier(fake_verifier)
    try:
        client = TestClient(app)
        admin_status = client.get(
            "/api/v1/tenant/status",
            headers={"x-goog-iap-jwt-assertion": "iap-admin@acme.example.com"},
        )
        assert admin_status.status_code == 200
        assert admin_status.json()["user"]["email"] == "iap-admin@acme.example.com"
        assert admin_status.json()["user"]["role"] == "admin"
        assert admin_status.json()["user"]["auth_source"] == "iap"

        agent_status = client.get(
            "/api/v1/tenant/status",
            headers={"x-goog-iap-jwt-assertion": "iap-agent@acme.example.com"},
        )
        assert agent_status.status_code == 200
        assert agent_status.json()["user"]["email"] == "iap-agent@acme.example.com"
        assert agent_status.json()["user"]["role"] == "agent"
    finally:
        set_default_iap_verifier(None)
