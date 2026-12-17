"""Exact Google OIDC authentication for the companion's tool operations.

Ports the pilot's original ``CompanionToolAuthenticator``
(``optum-financial-aa-pilot`` commit ``34e7f06`` dropped it — that pilot
moved its companion onto sandboxed Python tools reaching an internal-ingress
BFF over plain HTTP, so OIDC bought it nothing there. This console's tool
endpoints are reached over a public tunnel (see
``docs/specs/live-portal-spec.md``'s "dev ingress, as built"), so the gate this
console needs is the pilot's ORIGINAL one, before that removal.
"""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import Callable, Mapping
from typing import Any, cast

from companion_gateway.companion_tools.models import CompanionToolError, CompanionToolsConfiguration

OidcVerifier = Callable[[str, str], Mapping[str, Any]]
_log = logging.getLogger(__name__)
_BEARER = re.compile(r"^Bearer ([A-Za-z0-9._~+/\-]+={0,2})$")
_ISSUERS = frozenset({"accounts.google.com", "https://accounts.google.com"})


def _verify_google_oidc(token: str, audience: str) -> Mapping[str, Any]:
    """Construct Google's verifier transport only when the first call arrives."""

    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import id_token

    verify = cast(
        Callable[[str, Any, str], Mapping[str, Any]],
        id_token.verify_oauth2_token,
    )
    return verify(token, GoogleAuthRequest(), audience)


def _unverified_claims(token: str) -> Mapping[str, Any]:
    """Best-effort decode of a JWT payload WITHOUT verifying it — for the
    rejection log only, so a wrong audience or caller is diagnosable from our
    side. Never trusted, never returned to a caller."""

    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        decoded = json.loads(base64.urlsafe_b64decode(payload))
        return decoded if isinstance(decoded, Mapping) else {}
    except Exception:
        return {}


def _log_rejection(
    reason: str,
    configuration: CompanionToolsConfiguration,
    expected_audience: str,
    token: str | None = None,
) -> None:
    claims = _unverified_claims(token) if token else {}
    _log.warning(
        "companion tool auth rejected: %s aud=%r iss=%r email=%r azp=%r expected_aud=%r expected_email=%r",
        reason, claims.get("aud"), claims.get("iss"), claims.get("email"), claims.get("azp"),
        expected_audience, configuration.service_account_email,
    )


def _unauthorized() -> CompanionToolError:
    return CompanionToolError(
        401,
        "COMPANION_TOOL_UNAUTHORIZED",
        "Companion tool access is not authorized.",
    )


class CompanionToolAuthenticator:
    """Verify signature and require the configured CES service agent exactly.

    The token's audience is the **operation URL**, not the toolset's server
    URL: a CES OpenAPI toolset with ``serviceAgentIdTokenAuthConfig`` mints one
    ID token per call with ``aud`` = server URL + the operation's path (seen
    live 2026-09-05 as
    ``https://gecx-aa.losoapps.com/api/v1/companion-tools/find-duplicate-cases``).
    So the configured ``audience`` is the server URL and each route hands in
    its own path; the query string is never part of it.
    """

    def __init__(
        self,
        configuration: CompanionToolsConfiguration,
        *,
        verifier: OidcVerifier | None = None,
    ) -> None:
        self.configuration = configuration
        self._verifier = verifier or _verify_google_oidc

    def expected_audience(self, operation_path: str) -> str:
        """The ``aud`` CES mints for one operation: server URL + request path."""

        if not operation_path.startswith("/"):
            raise ValueError("operation path must be absolute")
        return f"{self.configuration.audience.rstrip('/')}{operation_path}"

    def verify(self, authorization: str | None, *, operation_path: str) -> Mapping[str, Any]:
        expected = self.expected_audience(operation_path)
        if authorization is None or len(authorization) > 8_200:
            _log_rejection(
                "no Authorization header" if authorization is None else "header too long",
                self.configuration,
                expected,
            )
            raise _unauthorized()
        match = _BEARER.fullmatch(authorization)
        if match is None:
            _log_rejection("not a bearer token", self.configuration, expected)
            raise _unauthorized()
        token = match.group(1)
        try:
            claims = self._verifier(token, expected)
        except Exception as error:
            _log_rejection(f"verification failed ({type(error).__name__})", self.configuration, expected, token)
            raise _unauthorized() from None
        if not isinstance(claims, Mapping) or (
            claims.get("aud") != expected
            or claims.get("iss") not in _ISSUERS
            or claims.get("email") != self.configuration.service_account_email
            or claims.get("email_verified") is not True
        ):
            _log_rejection("claims did not match", self.configuration, expected, token)
            raise _unauthorized()
        return claims
