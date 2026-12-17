"""Companion tool OIDC identity is exact, lazy, and privacy-safe.

Mirrors ``tests/test_provider_events_auth.py`` — the two authenticators share
the same shape by design (see ``companion_gateway.companion_tools.auth``'s docstring).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pytest
from pydantic import ValidationError

from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.models import CompanionToolError, CompanionToolsConfiguration


def _configuration(**overrides: object) -> CompanionToolsConfiguration:
    values: dict[str, object] = {
        "audience": "gecx-aa.losoapps.com",
        "service_account_email": "service-998027031353@gcp-sa-ces.iam.gserviceaccount.com",
    }
    values.update(overrides)
    return CompanionToolsConfiguration.model_validate(values)


# One operation path stands in for all eight routes; the audience CES mints is
# server URL + this path (docs/reference/qa-log.md UIM-59).
_PATH = "/api/v1/companion-tools/identity-probe"


def _claims(configuration: CompanionToolsConfiguration, **overrides: object) -> Mapping[str, Any]:
    claims: dict[str, Any] = {
        "aud": f"{configuration.audience}{_PATH}",
        "email": configuration.service_account_email,
        "email_verified": True,
        "iss": "https://accounts.google.com",
    }
    claims.update(overrides)
    return claims


def test_configuration_accepts_a_bare_hostname_audience() -> None:
    # The companion tool audience is never
    # forced into an HTTPS URL shape — CES's own dev tunnel audience is a
    # bare hostname (docs/specs/live-portal-spec.md's "dev ingress, as built").
    configuration = _configuration(audience="gecx-aa.losoapps.com")
    assert configuration.audience == "gecx-aa.losoapps.com"

    configuration = _configuration(audience="https://demo-service-abc123-uc.a.run.app")
    assert configuration.audience == "https://demo-service-abc123-uc.a.run.app"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("audience", ""),
        ("audience", " gecx-aa.losoapps.com"),
        ("audience", "gecx-aa.losoapps.com\n"),
        ("service_account_email", "not-a-service-account@example.test"),
        ("service_account_email", "service-998027031353@gcp-sa-ces.iam.gserviceaccount.com "),
    ],
)
def test_configuration_rejects_blank_or_malformed_identity(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        _configuration(**{field: value})


def test_authenticator_is_lazy_and_accepts_only_exact_ces_identity() -> None:
    configuration = _configuration()
    invocations: list[tuple[str, str]] = []

    def verifier(token: str, audience: str) -> Mapping[str, Any]:
        invocations.append((token, audience))
        return _claims(configuration)

    authenticator = CompanionToolAuthenticator(configuration, verifier=verifier)

    assert invocations == []
    assert authenticator.verify("Bearer signed-token", operation_path=_PATH) == _claims(configuration)
    assert invocations == [("signed-token", f"{configuration.audience}{_PATH}")]


def test_expected_audience_is_the_operation_url_not_the_server() -> None:
    # Seen live: aud='https://gecx-aa.losoapps.com/api/v1/companion-tools/find-duplicate-cases'
    # for a toolset whose server URL is 'https://gecx-aa.losoapps.com'.
    authenticator = CompanionToolAuthenticator(
        _configuration(audience="https://gecx-aa.losoapps.com/"),
        verifier=lambda token, audience: {},
    )
    assert (
        authenticator.expected_audience("/api/v1/companion-tools/find-duplicate-cases")
        == "https://gecx-aa.losoapps.com/api/v1/companion-tools/find-duplicate-cases"
    )
    with pytest.raises(ValueError):
        authenticator.expected_audience("api/v1/companion-tools/find-duplicate-cases")


@pytest.mark.parametrize(
    "authorization",
    [None, "", "bearer token", "Bearer", "Bearer ", "Bearer  token", "Basic token"],
)
def test_authenticator_requires_one_exact_bearer_token(authorization: str | None) -> None:
    configuration = _configuration()
    authenticator = CompanionToolAuthenticator(
        configuration,
        verifier=lambda token, audience: _claims(configuration),
    )

    with pytest.raises(CompanionToolError) as captured:
        authenticator.verify(authorization, operation_path=_PATH)

    assert captured.value.status_code == 401
    assert captured.value.code == "COMPANION_TOOL_UNAUTHORIZED"
    assert "token" not in str(captured.value).lower()


@pytest.mark.parametrize(
    "claim_overrides",
    [
        {"aud": "gecx-aa.other-host.test"},
        # The bare server URL is what this gate accepted before the live run;
        # a token minted for the server, not the operation, must not pass.
        {"aud": "gecx-aa.losoapps.com"},
        {"aud": "gecx-aa.losoapps.com/api/v1/companion-tools/member-context"},
        {"email": "someone-else@gcp-sa-ces.iam.gserviceaccount.com"},
        {"email_verified": False},
        {"iss": "https://evil.example.test"},
    ],
)
def test_authenticator_rejects_any_claim_mismatch(claim_overrides: dict[str, object]) -> None:
    configuration = _configuration()
    authenticator = CompanionToolAuthenticator(
        configuration,
        verifier=lambda token, audience: _claims(configuration, **claim_overrides),
    )

    with pytest.raises(CompanionToolError) as captured:
        authenticator.verify("Bearer signed-token", operation_path=_PATH)

    assert captured.value.status_code == 401


def test_authenticator_wraps_a_raising_verifier_without_leaking_it() -> None:
    configuration = _configuration()

    def failing_verifier(token: str, audience: str) -> Mapping[str, Any]:
        raise ValueError("token signature invalid")

    authenticator = CompanionToolAuthenticator(configuration, verifier=failing_verifier)

    with pytest.raises(CompanionToolError) as captured:
        authenticator.verify("Bearer signed-token", operation_path=_PATH)

    assert captured.value.status_code == 401
    assert "signature" not in str(captured.value).lower()
