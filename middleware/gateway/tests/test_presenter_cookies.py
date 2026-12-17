"""Security contract for purpose-bound presenter credentials."""

from __future__ import annotations

import base64
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.access.cookies import SessionCookieCodec
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
SIGNING_KEY = b"presenter-cookie-test-key-000001"


def test_presenter_cookie_policy_is_host_protected_and_loopback_relaxation_is_explicit() -> None:
    with pytest.raises(ValueError, match="loopback"):
        PresenterCookiePolicy(secure=False)

    hosted = PresenterCookiePolicy()
    assert hosted.browser_name == "__Host-companion_presenter_browser"
    assert hosted.session_name == "__Host-companion_presenter_session"
    assert hosted.secure is True
    assert hosted.http_only is True
    assert hosted.same_site == "lax"
    assert hosted.path == "/"
    assert hosted.domain is None

    loopback = PresenterCookiePolicy(secure=False, allow_insecure_loopback=True)
    assert loopback.browser_name == "companion_presenter_browser_dev"
    assert loopback.session_name == "companion_presenter_session_dev"
    assert loopback.secure is False


def test_presenter_browser_cookie_is_tamper_evident_and_expiring() -> None:
    codec = PresenterCookieCodec(SIGNING_KEY)
    issued = codec.issue_browser(now=NOW, lifetime=timedelta(hours=1))

    decoded = codec.decode_browser(issued.value, now=NOW)
    assert decoded.token == issued.decoded.token
    assert decoded.expires_at == NOW + timedelta(hours=1)

    payload, signature = issued.value.split(".", maxsplit=1)
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    tampered = bytes([raw_signature[0] ^ 1]) + raw_signature[1:]
    encoded = base64.urlsafe_b64encode(tampered).rstrip(b"=").decode("ascii")
    with pytest.raises(ValueError, match="presenter browser cookie"):
        codec.decode_browser(f"{payload}.{encoded}", now=NOW)

    with pytest.raises(ValueError, match="expired"):
        codec.decode_browser(issued.value, now=NOW + timedelta(hours=1))


def test_presenter_cookie_codec_rejects_weak_signing_keys() -> None:
    with pytest.raises(ValueError, match="256 bits"):
        PresenterCookieCodec(b"too-short")


def test_presenter_and_paired_cookie_purposes_cannot_be_confused() -> None:
    presenter = PresenterCookieCodec(SIGNING_KEY)
    paired = SessionCookieCodec(SIGNING_KEY)
    presenter_browser = presenter.issue_browser(now=NOW, lifetime=timedelta(days=1))
    paired_browser = paired.issue_browser(now=NOW, lifetime=timedelta(days=1))
    presenter_session = presenter.issue_session(
        session_id="presenter-session-12345678",
        browser_token=presenter_browser.decoded.token,
        expires_at=NOW + timedelta(hours=1),
    )
    paired_session = paired.issue_session(
        session_id="participant-session-12345678",
        browser_token=paired_browser.decoded.token,
        expires_at=NOW + timedelta(hours=1),
    )

    with pytest.raises(ValueError):
        presenter.decode_browser(paired_browser.value, now=NOW)
    with pytest.raises(ValueError):
        paired.decode_browser(presenter_browser.value, now=NOW)
    with pytest.raises(ValueError):
        presenter.decode_session(paired_session.value, now=NOW)
    with pytest.raises(ValueError):
        paired.decode_session(presenter_session.value, now=NOW)


def test_presenter_session_token_is_browser_bound_and_never_equals_raw_browser_token() -> None:
    codec = PresenterCookieCodec(SIGNING_KEY)
    owner = codec.issue_browser(now=NOW, lifetime=timedelta(days=1)).decoded
    other = codec.issue_browser(now=NOW, lifetime=timedelta(days=1)).decoded

    owner_session = codec.issue_session(
        session_id="presenter-session-12345678",
        browser_token=owner.token,
        expires_at=NOW + timedelta(hours=1),
    )
    other_session = codec.issue_session(
        session_id="presenter-session-12345678",
        browser_token=other.token,
        expires_at=NOW + timedelta(hours=1),
    )

    assert owner_session.decoded.token != owner.token
    assert owner_session.token_digest != other_session.token_digest
    assert codec.encode_token(owner_session.decoded.token) not in repr(owner_session)
    assert codec.decode_session(owner_session.value, now=NOW) == owner_session.decoded

    payload, signature = owner_session.value.split(".", maxsplit=1)
    raw_signature = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
    tampered = bytes([raw_signature[0] ^ 1]) + raw_signature[1:]
    encoded = base64.urlsafe_b64encode(tampered).rstrip(b"=").decode("ascii")
    with pytest.raises(ValueError, match="presenter session cookie"):
        codec.decode_session(f"{payload}.{encoded}", now=NOW)

    with pytest.raises(ValueError, match="expired"):
        codec.decode_session(owner_session.value, now=NOW + timedelta(hours=1))
