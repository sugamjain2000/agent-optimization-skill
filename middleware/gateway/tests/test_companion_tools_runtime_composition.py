"""Companion tools wiring: fail-loud config, router registration, /api/readyz.

Mirrors the provider-push composition acceptance style in
``test_app_runtime_composition.py``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.models import CompanionToolsConfiguration
from companion_gateway.config import CompanionToolsConfig, ConsoleConfig, PairedRuntimeConfig, ProviderConfig
from companion_gateway.main import create_app
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets, compose_runtime

AUDIENCE = "gecx-aa.losoapps.com"
SERVICE_ACCOUNT_EMAIL = "service-998027031353@gcp-sa-ces.iam.gserviceaccount.com"


def _paired_config(*, companion_tools_enabled: bool = False, paired_enabled: bool = True) -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(),
        paired=PairedRuntimeConfig(
            enabled=paired_enabled,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        companion_tools=CompanionToolsConfig(enabled=companion_tools_enabled),
    )


def _secrets(*, audience: str | None = None, service_account_email: str | None = None) -> RuntimeSecrets:
    return RuntimeSecrets(
        session_signing_key=b"s" * 32,
        companion_tools_audience=audience,
        companion_tools_service_account_email=service_account_email,
    )


def test_disabled_by_default_and_absent_from_routes_and_readyz() -> None:
    app = create_app(_paired_config(companion_tools_enabled=False), runtime_secrets=_secrets())

    with TestClient(app) as client:
        response = client.get("/api/readyz")
        absent = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"X-CES-Session-Id": "any-session-id"},
            json={"member_id": "OF-40218"},
        )

    assert response.json()["capabilities"]["companion_tools"] == "disabled"
    assert app.state.runtime.companion_tools_ready is False
    assert absent.status_code == 404


def test_enabling_without_credentials_fails_loud() -> None:
    with pytest.raises(RuntimeCompositionError, match="companion tools"):
        compose_runtime(_paired_config(companion_tools_enabled=True), secrets=_secrets())


def test_enabling_without_the_paired_runtime_fails_loud() -> None:
    with pytest.raises(RuntimeCompositionError, match="paired runtime"):
        compose_runtime(
            _paired_config(companion_tools_enabled=True, paired_enabled=False),
            secrets=_secrets(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL),
        )


def test_half_supplied_credentials_fail_loud() -> None:
    with pytest.raises(RuntimeCompositionError, match="incomplete"):
        compose_runtime(
            _paired_config(companion_tools_enabled=False),
            secrets=_secrets(audience=AUDIENCE, service_account_email=None),
        )


def test_invalid_service_account_email_fails_loud() -> None:
    with pytest.raises(RuntimeCompositionError, match="invalid"):
        compose_runtime(
            _paired_config(companion_tools_enabled=True),
            secrets=_secrets(audience=AUDIENCE, service_account_email="not-a-service-account@example.test"),
        )


def test_enabled_with_credentials_mounts_the_router_and_reports_ready() -> None:
    app = create_app(
        _paired_config(companion_tools_enabled=True),
        runtime_secrets=_secrets(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL),
    )

    with TestClient(app) as client:
        response = client.get("/api/readyz")
        # The routes exist (never 404) and the real OIDC gate rejects an
        # unauthenticated call — 401, not a silently-absent route.
        member_context = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"X-CES-Session-Id": "any-session-id"},
            json={"member_id": "OF-40218"},
        )
        order_new_card = client.post(
            "/api/v1/companion-tools/order-new-card",
            headers={"X-CES-Session-Id": "any-session-id"},
            json={"member_id": "OF-40218"},
        )

    assert response.json()["capabilities"]["companion_tools"] == "ready"
    runtime = app.state.runtime
    assert runtime.companion_tools_ready is True
    assert runtime.companion_tools_configuration == CompanionToolsConfiguration(
        audience=AUDIENCE,
        service_account_email=SERVICE_ACCOUNT_EMAIL,
    )
    assert member_context.status_code == 401
    assert order_new_card.status_code == 401


def test_companion_tool_validation_failures_are_logged_with_the_offending_fields(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # FastAPI validates the body before the endpoint's OIDC gate runs, so a
    # schema drift between the CES toolset and our models surfaces as a 422
    # that CES never shows us. The app logs what was wrong (UIM-62).
    app = create_app(
        _paired_config(companion_tools_enabled=True),
        runtime_secrets=_secrets(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL),
    )

    with TestClient(app) as client, caplog.at_level("WARNING", logger="companion_gateway.main"):
        response = client.post(
            "/api/v1/companion-tools/member-context",
            headers={"X-CES-Session-Id": "any-session-id"},
            json={"member_id": "OF-40218", "unexpected_field": "secret_value"},
        )

    assert response.status_code == 422
    [record] = [r for r in caplog.records if "companion tool request rejected" in r.getMessage()]
    message = record.getMessage()
    assert "POST /api/v1/companion-tools/member-context" in message
    assert "'unexpected_field'" in message and "extra_forbidden" in message
    assert "secret_value" not in message


def test_injected_authenticator_must_match_the_composed_configuration() -> None:
    mismatched = CompanionToolAuthenticator(
        CompanionToolsConfiguration(audience="other-host.test", service_account_email=SERVICE_ACCOUNT_EMAIL)
    )
    with pytest.raises(RuntimeCompositionError, match="mismatch"):
        compose_runtime(
            _paired_config(companion_tools_enabled=True),
            secrets=_secrets(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL),
            companion_tool_authenticator=mismatched,
        )


def test_foreign_origin_reaches_companion_tool_auth_not_browser_guard() -> None:
    """Row 13: When a tool callback carries an Origin header, the gateway shall
    apply the tool's own authentication instead of the browser-origin guard.
    A foreign Origin with a valid token is handled; with an invalid token it gets 401, not 403."""
    config = CompanionToolsConfiguration(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL)
    valid_token = "valid-token-for-test"

    def verifier(token: str, audience: str) -> dict[str, object]:
        if token != valid_token:
            raise ValueError("invalid token")
        return {
            "aud": audience,
            "email": SERVICE_ACCOUNT_EMAIL,
            "email_verified": True,
            "iss": "https://accounts.google.com",
        }

    authenticator = CompanionToolAuthenticator(config, verifier=verifier)
    app = create_app(
        _paired_config(companion_tools_enabled=True),
        runtime_secrets=_secrets(audience=AUDIENCE, service_account_email=SERVICE_ACCOUNT_EMAIL),
        companion_tool_authenticator=authenticator,
    )

    with TestClient(app) as client:
        # 1. Invalid token with foreign Origin -> 401 COMPANION_TOOL_UNAUTHORIZED, NOT 403 CROSS_SITE_REQUEST_DENIED
        unauth_response = client.post(
            "/api/v1/companion-tools/member-context",
            headers={
                "Origin": "https://foreign.example.com",
                "Authorization": "Bearer invalid-token",
                "X-CES-Session-Id": "any-session-id",
            },
            json={"member_id": "OF-40218"},
        )
        assert unauth_response.status_code == 401
        assert unauth_response.json()["detail"]["code"] == "COMPANION_TOOL_UNAUTHORIZED"

        # 2. Valid token with foreign Origin -> passes browser guard and tool auth (status != 403)
        valid_response = client.post(
            "/api/v1/companion-tools/member-context",
            headers={
                "Origin": "https://foreign.example.com",
                "Authorization": f"Bearer {valid_token}",
                "X-CES-Session-Id": "any-session-id",
            },
            json={"member_id": "OF-40218"},
        )
        assert valid_response.status_code != 403
