"""Security contract for the single-room browser cookies."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


def test_cookie_codec_rejects_weak_signing_keys() -> None:
    with pytest.raises(ValueError, match="256 bits"):
        SessionCookieCodec(b"too-short")


def test_browser_cookie_is_signed_expiring_and_tamper_evident() -> None:
    codec = SessionCookieCodec(b"s" * 32)
    issued = codec.issue_browser(now=NOW, lifetime=timedelta(hours=1))

    decoded = codec.decode_browser(issued.value, now=NOW)
    assert decoded.token == issued.decoded.token
    assert decoded.expires_at == NOW + timedelta(hours=1)
    assert issued.token_digest == codec.token_digest(decoded.token)

    payload, signature = issued.value.split(".", maxsplit=1)
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    tampered = bytes([raw_signature[0] ^ 1]) + raw_signature[1:]
    encoded = base64.urlsafe_b64encode(tampered).rstrip(b"=").decode("ascii")
    with pytest.raises(ValueError, match="invalid browser cookie"):
        codec.decode_browser(f"{payload}.{encoded}", now=NOW)

    with pytest.raises(ValueError, match="expired"):
        codec.decode_browser(issued.value, now=NOW + timedelta(hours=1))


def test_participant_cookie_is_bound_to_browser_session_and_expiry() -> None:
    codec = SessionCookieCodec(b"s" * 32)
    browser = codec.issue_browser(now=NOW, lifetime=timedelta(days=1)).decoded
    issued = codec.issue_session(
        session_id="session-12345678",
        browser_token=browser.token,
        expires_at=NOW + timedelta(hours=2),
    )

    decoded = codec.decode_session(issued.value, now=NOW)
    assert decoded.session_id == "session-12345678"
    assert decoded.expires_at == NOW + timedelta(hours=2)
    assert issued.token_digest == codec.token_digest(decoded.token)

    other_browser = codec.issue_browser(now=NOW, lifetime=timedelta(days=1)).decoded
    other = codec.issue_session(
        session_id="session-12345678",
        browser_token=other_browser.token,
        expires_at=NOW + timedelta(hours=2),
    )
    assert other.token_digest != issued.token_digest


def test_insecure_cookie_policy_requires_explicit_loopback_relaxation() -> None:
    with pytest.raises(ValueError, match="loopback"):
        CookiePolicy(secure=False)

    hosted = CookiePolicy()
    assert hosted.browser_name == "__Host-companion_browser"
    assert hosted.session_name == "__Host-companion_session"

    local = CookiePolicy(secure=False, allow_insecure_loopback=True)
    assert local.browser_name == "companion_browser_dev"
    assert local.session_name == "companion_session_dev"
