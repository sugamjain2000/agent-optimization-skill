"""Tests for media models, control parsing, and binary PCM validation."""

from __future__ import annotations

import pytest

from companion_gateway.media.models import (
    MediaHello,
    MediaMuteSet,
    MediaPing,
    parse_client_control,
    parse_presenter_client_control,
    validate_pcm_frame,
)


def test_validate_pcm_frame_accepts_valid_frames() -> None:
    # 20ms of 16kHz 16-bit mono = 640 bytes payload + 1 byte header = 641 bytes
    frame = b"\x01" + (b"\x00\x01" * 320)
    payload = validate_pcm_frame(frame)
    assert len(payload) == 640
    assert payload == b"\x00\x01" * 320


def test_validate_pcm_frame_rejects_missing_or_bad_header() -> None:
    with pytest.raises(ValueError, match="unsupported media frame type"):
        validate_pcm_frame(b"")

    with pytest.raises(ValueError, match="unsupported media frame type"):
        validate_pcm_frame(b"\x02" + b"\x00" * 320)


def test_validate_pcm_frame_rejects_undersized_or_oversized() -> None:
    # Under 10ms (under 320 bytes payload)
    with pytest.raises(ValueError, match="PCM payload must be 10-100 ms"):
        validate_pcm_frame(b"\x01" + b"\x00" * 300)

    # Over 100ms (over 3200 bytes payload)
    with pytest.raises(ValueError, match="PCM payload must be 10-100 ms"):
        validate_pcm_frame(b"\x01" + b"\x00" * 3202)

    # Odd length payload
    with pytest.raises(ValueError, match="PCM payload must be 10-100 ms"):
        validate_pcm_frame(b"\x01" + b"\x00" * 641)


def test_parse_client_control_hello() -> None:
    raw = """{
        "type": "hello",
        "schemaVersion": "media_protocol_v1",
        "controllerId": "controller-1234",
        "controllerEpoch": 1,
        "mediaSessionId": "media-session-12345678",
        "clientVersion": "0.1.0",
        "lastSequence": 0,
        "traceparent": "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
    }"""
    control = parse_client_control(raw)
    assert isinstance(control, MediaHello)
    assert control.type == "hello"
    assert control.controller_id == "controller-1234"
    assert control.controller_epoch == 1
    assert control.media_session_id == "media-session-12345678"
    assert control.last_sequence == 0


def test_parse_client_control_mute_set_and_ping() -> None:
    mute_raw = """{
        "type": "mute.set",
        "schemaVersion": "media_protocol_v1",
        "callId": "call-12345678",
        "generation": 1,
        "muted": true
    }"""
    mute = parse_client_control(mute_raw)
    assert isinstance(mute, MediaMuteSet)
    assert mute.call_id == "call-12345678"
    assert mute.muted is True

    ping_raw = """{
        "type": "ping",
        "schemaVersion": "media_protocol_v1",
        "callId": "call-12345678",
        "generation": 1
    }"""
    ping = parse_client_control(ping_raw)
    assert isinstance(ping, MediaPing)
    assert ping.call_id == "call-12345678"


def test_parse_client_control_rejects_oversized_or_invalid() -> None:
    oversized = "{" + '"a": "' + "x" * 5000 + '"}'
    with pytest.raises(ValueError, match="media control exceeds 4 KiB"):
        parse_client_control(oversized)

    with pytest.raises(ValueError, match="invalid media control"):
        parse_client_control('{"type": "unknown"}')


def test_presenter_speak_control_is_strict_and_does_not_extend_paired_controls() -> None:
    raw = """{
        "type": "presenter.speak.set",
        "schemaVersion": "media_protocol_v1",
        "callId": "call-00000001",
        "generation": 2,
        "routeSequence": 7,
        "active": true
    }"""

    control = parse_presenter_client_control(raw)

    assert control.type == "presenter.speak.set"
    assert control.route_sequence == 7
    with pytest.raises(ValueError, match="invalid media control"):
        parse_client_control(raw)

    boundary = raw.replace('"routeSequence": 7', '"routeSequence": 9007199254740991')
    assert parse_presenter_client_control(boundary).route_sequence == 9_007_199_254_740_991
    overflow = raw.replace('"routeSequence": 7', '"routeSequence": 9007199254740992')
    with pytest.raises(ValueError, match="invalid media control"):
        parse_presenter_client_control(overflow)
