"""Tests for authenticated media WebSocket route /api/v1/calls/{call_id}/media."""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    LimitConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    ServerConfig,
)
from companion_gateway.main import create_app
from companion_gateway.runtime.composition import RuntimeSecrets

_SECRETS = RuntimeSecrets(session_signing_key=b"x" * 32)


def test_media_websocket_rejects_disallowed_origin() -> None:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin="https://console.example.com"),
        features=FeatureConfig(voice=True, text=True),
        paired=PairedRuntimeConfig(enabled=True, cookie_mode="hosted"),
        provider=ProviderConfig(
            project="test-proj",
            location="global",
            conversation_profile_id="prof-1",
        ),
    )
    app = create_app(config, runtime_secrets=_SECRETS)
    client = TestClient(app)

    with client.websocket_connect(
        "/api/v1/calls/call-001/media",
        headers={"Origin": "https://evil.com"},
    ) as ws:
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
        assert exc.value.code == 4403
    assert app.state.runtime.media_registry.pending_handshake_count == 0


def test_media_websocket_rejects_missing_hello_within_deadline() -> None:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin="http://127.0.0.1:8181"),
        features=FeatureConfig(voice=True, text=True),
        paired=PairedRuntimeConfig(enabled=True, cookie_mode="loopback"),
        provider=ProviderConfig(
            project="test-proj",
            location="global",
            conversation_profile_id="prof-1",
        ),
    )
    app = create_app(config, runtime_secrets=_SECRETS)
    client = TestClient(app)

    with client.websocket_connect(
        "/api/v1/calls/call-001/media",
        headers={"Origin": "http://127.0.0.1:8181"},
    ) as ws:
        ws.send_text("not json")
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_text()
        assert exc.value.code == 4400
    assert app.state.runtime.media_registry.pending_handshake_count == 0


def test_media_websocket_rejects_pending_handshake_exhaustion_without_leaking_slot() -> None:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin="http://127.0.0.1:8181"),
        features=FeatureConfig(voice=True, text=True),
        limits=LimitConfig(max_pending_media_handshakes=1),
        paired=PairedRuntimeConfig(enabled=True, cookie_mode="loopback"),
        provider=ProviderConfig(
            project="test-proj",
            location="global",
            conversation_profile_id="prof-1",
        ),
    )
    app = create_app(config, runtime_secrets=_SECRETS)
    client = TestClient(app)

    with client.websocket_connect(
        "/api/v1/calls/call-001/media",
        headers={"Origin": "http://127.0.0.1:8181"},
    ) as held:
        assert app.state.runtime.media_registry.pending_handshake_count == 1
        with client.websocket_connect(
            "/api/v1/calls/call-002/media",
            headers={"Origin": "http://127.0.0.1:8181"},
        ) as rejected:
            with pytest.raises(WebSocketDisconnect) as exhausted:
                rejected.receive_text()
            assert exhausted.value.code == 4429
        assert app.state.runtime.media_registry.pending_handshake_count == 1
        held.send_text("not json")
        with pytest.raises(WebSocketDisconnect):
            held.receive_text()

    assert app.state.runtime.media_registry.pending_handshake_count == 0
