"""Purpose-separated signed browser and presenter-session credentials."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True, slots=True)
class PresenterCookiePolicy:
    """Cookie attributes for hosted use or an explicit loopback-only mode."""

    secure: bool = True
    allow_insecure_loopback: bool = False
    http_only: bool = True
    same_site: Literal["lax"] = "lax"
    path: Literal["/"] = "/"
    domain: None = None

    def __post_init__(self) -> None:
        if not self.secure and not self.allow_insecure_loopback:
            raise ValueError("insecure cookies are allowed only for explicit loopback development")

    @property
    def browser_name(self) -> str:
        return "__Host-companion_presenter_browser" if self.secure else "companion_presenter_browser_dev"

    @property
    def session_name(self) -> str:
        return "__Host-companion_presenter_session" if self.secure else "companion_presenter_session_dev"


@dataclass(frozen=True, slots=True)
class DecodedPresenterBrowserCookie:
    token: bytes = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedPresenterBrowserCookie:
    value: str = field(repr=False)
    token_digest: str
    decoded: DecodedPresenterBrowserCookie


@dataclass(frozen=True, slots=True)
class DecodedPresenterSessionCookie:
    session_id: str
    token: bytes = field(repr=False)
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedPresenterSessionCookie:
    value: str = field(repr=False)
    token_digest: str
    decoded: DecodedPresenterSessionCookie


class PresenterCookieCodec:
    """Issue credentials under a signing domain disjoint from paired access."""

    def __init__(self, signing_key: bytes) -> None:
        if len(signing_key) < 32:
            raise ValueError("presenter signing key must contain at least 256 bits")
        self._signing_key = signing_key

    def derive_key(self, context: bytes) -> bytes:
        return hmac.digest(self._signing_key, b"gecx-presenter-authority:" + context, "sha256")

    def token_digest(self, token: bytes) -> str:
        return hmac.digest(self.derive_key(b"presenter-token-digest-v1"), token, "sha256").hex()

    def browser_claim_digest(self, token: bytes) -> str:
        return hmac.digest(self.derive_key(b"presenter-browser-claim-v1"), token, "sha256").hex()

    @staticmethod
    def encode_token(token: bytes) -> str:
        return _b64encode(token)

    def issue_browser(
        self,
        *,
        now: datetime,
        lifetime: timedelta,
    ) -> IssuedPresenterBrowserCookie:
        if lifetime <= timedelta(0):
            raise ValueError("presenter browser cookie lifetime must be positive")
        decoded = DecodedPresenterBrowserCookie(
            token=secrets.token_bytes(32),
            expires_at=now + lifetime,
        )
        value = self._encode(
            {
                "v": 1,
                "purpose": "presenter-browser",
                "token": self.encode_token(decoded.token),
                "exp": int(decoded.expires_at.timestamp()),
            },
            context=b"presenter-browser-cookie-v1",
        )
        return IssuedPresenterBrowserCookie(
            value=value,
            token_digest=self.token_digest(decoded.token),
            decoded=decoded,
        )

    def decode_browser(self, value: str, *, now: datetime) -> DecodedPresenterBrowserCookie:
        envelope = self._decode(
            value,
            context=b"presenter-browser-cookie-v1",
            label="presenter browser",
        )
        if (
            set(envelope) != {"v", "purpose", "token", "exp"}
            or envelope.get("v") != 1
            or envelope.get("purpose") != "presenter-browser"
        ):
            raise ValueError("invalid presenter browser cookie payload")
        token, expires_at = self._decode_token_and_expiry(
            envelope,
            label="presenter browser",
            now=now,
        )
        return DecodedPresenterBrowserCookie(token=token, expires_at=expires_at)

    def issue_session(
        self,
        *,
        session_id: str,
        browser_token: bytes,
        expires_at: datetime,
    ) -> IssuedPresenterSessionCookie:
        if len(browser_token) != 32:
            raise ValueError("presenter browser token must contain 256 bits")
        token = hmac.digest(
            self.derive_key(b"presenter-session-token-v1"),
            browser_token + b"\x00" + session_id.encode("utf-8"),
            "sha256",
        )
        decoded = DecodedPresenterSessionCookie(
            session_id=session_id,
            token=token,
            expires_at=expires_at,
        )
        value = self._encode(
            {
                "v": 1,
                "purpose": "presenter-session",
                "session": session_id,
                "token": self.encode_token(token),
                "exp": int(expires_at.timestamp()),
            },
            context=b"presenter-session-cookie-v1",
        )
        return IssuedPresenterSessionCookie(
            value=value,
            token_digest=self.token_digest(token),
            decoded=decoded,
        )

    def decode_session(self, value: str, *, now: datetime) -> DecodedPresenterSessionCookie:
        envelope = self._decode(
            value,
            context=b"presenter-session-cookie-v1",
            label="presenter session",
        )
        if (
            set(envelope) != {"v", "purpose", "session", "token", "exp"}
            or envelope.get("v") != 1
            or envelope.get("purpose") != "presenter-session"
        ):
            raise ValueError("invalid presenter session cookie payload")
        session_id = envelope.get("session")
        if not isinstance(session_id, str) or not 8 <= len(session_id) <= 128:
            raise ValueError("invalid presenter session cookie payload")
        token, expires_at = self._decode_token_and_expiry(
            envelope,
            label="presenter session",
            now=now,
        )
        return DecodedPresenterSessionCookie(
            session_id=session_id,
            token=token,
            expires_at=expires_at,
        )

    def _encode(self, envelope: dict[str, Any], *, context: bytes) -> str:
        payload = json.dumps(envelope, separators=(",", ":"), sort_keys=True).encode("utf-8")
        signature = hmac.digest(self.derive_key(context), payload, "sha256")
        return f"{_b64encode(payload)}.{_b64encode(signature)}"

    def _decode(self, value: str, *, context: bytes, label: str) -> dict[str, Any]:
        try:
            encoded_payload, encoded_signature = value.split(".", maxsplit=1)
            payload = _b64decode(encoded_payload)
            signature = _b64decode(encoded_signature)
        except (AttributeError, ValueError, TypeError, binascii.Error) as error:
            raise ValueError(f"invalid {label} cookie") from error
        expected = hmac.digest(self.derive_key(context), payload, "sha256")
        if not hmac.compare_digest(signature, expected):
            raise ValueError(f"invalid {label} cookie signature")
        try:
            decoded = json.loads(payload)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"invalid {label} cookie payload") from error
        if not isinstance(decoded, dict):
            raise ValueError(f"invalid {label} cookie payload")
        return decoded

    @staticmethod
    def _decode_token_and_expiry(
        envelope: dict[str, Any],
        *,
        label: str,
        now: datetime,
    ) -> tuple[bytes, datetime]:
        try:
            encoded_token = envelope["token"]
            raw_expiry = envelope["exp"]
            if not isinstance(encoded_token, str) or not isinstance(raw_expiry, int):
                raise ValueError
            token = _b64decode(encoded_token)
            expires_at = datetime.fromtimestamp(raw_expiry, tz=UTC)
        except (KeyError, ValueError, TypeError, OverflowError, OSError, binascii.Error) as error:
            raise ValueError(f"invalid {label} cookie payload") from error
        if len(token) != 32:
            raise ValueError(f"invalid {label} cookie payload")
        if expires_at <= now:
            raise ValueError(f"{label} cookie expired")
        return token, expires_at
