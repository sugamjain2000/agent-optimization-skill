"""Purpose-bound signed browser and participant cookies."""

from __future__ import annotations

import base64
import binascii
import hmac
import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


@dataclass(frozen=True, slots=True)
class CookiePolicy:
    secure: bool = True
    allow_insecure_loopback: bool = False

    def __post_init__(self) -> None:
        if not self.secure and not self.allow_insecure_loopback:
            raise ValueError("insecure cookies are allowed only for explicit loopback development")

    @property
    def browser_name(self) -> str:
        return "__Host-companion_browser" if self.secure else "companion_browser_dev"

    @property
    def session_name(self) -> str:
        return "__Host-companion_session" if self.secure else "companion_session_dev"


@dataclass(frozen=True, slots=True)
class DecodedBrowserCookie:
    token: bytes
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedBrowserCookie:
    value: str
    token_digest: str
    decoded: DecodedBrowserCookie


@dataclass(frozen=True, slots=True)
class DecodedSessionCookie:
    session_id: str
    token: bytes
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedSessionCookie:
    value: str
    token_digest: str
    decoded: DecodedSessionCookie


class SessionCookieCodec:
    """Issue opaque 256-bit credentials in signed, expiring envelopes."""

    def __init__(self, signing_key: bytes) -> None:
        if len(signing_key) < 32:
            raise ValueError("session signing key must contain at least 256 bits")
        self._signing_key = signing_key

    def derive_key(self, context: bytes) -> bytes:
        return hmac.digest(self._signing_key, b"gecx-access:" + context, "sha256")

    def token_digest(self, token: bytes) -> str:
        return hmac.digest(self.derive_key(b"token-digest-v1"), token, "sha256").hex()

    def browser_claim_digest(self, token: bytes) -> str:
        return hmac.digest(self.derive_key(b"browser-claim-v1"), token, "sha256").hex()

    @staticmethod
    def encode_token(token: bytes) -> str:
        return _b64encode(token)

    def issue_browser(self, *, now: datetime, lifetime: timedelta) -> IssuedBrowserCookie:
        if lifetime <= timedelta(0):
            raise ValueError("browser cookie lifetime must be positive")
        decoded = DecodedBrowserCookie(
            token=secrets.token_bytes(32),
            expires_at=now + lifetime,
        )
        value = self._encode(
            {
                "v": 1,
                "token": self.encode_token(decoded.token),
                "exp": int(decoded.expires_at.timestamp()),
            },
            context=b"browser-cookie-v1",
        )
        return IssuedBrowserCookie(
            value=value,
            token_digest=self.token_digest(decoded.token),
            decoded=decoded,
        )

    def decode_browser(self, value: str, *, now: datetime) -> DecodedBrowserCookie:
        envelope = self._decode(value, context=b"browser-cookie-v1", label="browser")
        if set(envelope) != {"v", "token", "exp"} or envelope.get("v") != 1:
            raise ValueError("invalid browser cookie payload")
        token, expires_at = self._decode_token_and_expiry(envelope, label="browser", now=now)
        return DecodedBrowserCookie(token=token, expires_at=expires_at)

    def issue_session(
        self,
        *,
        session_id: str,
        browser_token: bytes,
        expires_at: datetime,
    ) -> IssuedSessionCookie:
        if len(browser_token) != 32:
            raise ValueError("browser token must contain 256 bits")
        token = hmac.digest(
            self.derive_key(b"participant-token-v1"),
            browser_token + b"\x00" + session_id.encode("utf-8"),
            "sha256",
        )
        decoded = DecodedSessionCookie(
            session_id=session_id,
            token=token,
            expires_at=expires_at,
        )
        value = self._encode(
            {
                "v": 1,
                "session": session_id,
                "token": self.encode_token(token),
                "exp": int(expires_at.timestamp()),
            },
            context=b"participant-cookie-v1",
        )
        return IssuedSessionCookie(
            value=value,
            token_digest=self.token_digest(token),
            decoded=decoded,
        )

    def decode_session(self, value: str, *, now: datetime) -> DecodedSessionCookie:
        envelope = self._decode(value, context=b"participant-cookie-v1", label="participant")
        if set(envelope) != {"v", "session", "token", "exp"} or envelope.get("v") != 1:
            raise ValueError("invalid participant cookie payload")
        session_id = envelope.get("session")
        if not isinstance(session_id, str) or not 8 <= len(session_id) <= 128:
            raise ValueError("invalid participant cookie payload")
        token, expires_at = self._decode_token_and_expiry(envelope, label="participant", now=now)
        return DecodedSessionCookie(session_id=session_id, token=token, expires_at=expires_at)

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
