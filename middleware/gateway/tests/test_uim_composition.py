"""UIM substrate composition: gates, wiring, and the mounted socket.io path."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    ServerConfig,
    UimConfig,
)
from companion_gateway.main import create_app
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend

PROVIDER = ProviderConfig(
    project="neutral-project",
    location="us",
    conversation_profile_id="neutral-profile",
)
PROFILE = "projects/neutral-project/locations/us/conversationProfiles/neutral-profile"
STANDBY = "projects/neutral-project/locations/us/conversations/standby"
CONVERSATION = "projects/neutral-project/locations/us/conversations/provider-call"
ROOM = "projects/neutral-project/conversations/provider-call"
CALL_ID = "call_0001"


def _paired_config(**overrides: object) -> ConsoleConfig:
    return ConsoleConfig(
        provider=PROVIDER,
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        **overrides,  # type: ignore[arg-type]
    )


def _secrets() -> RuntimeSecrets:
    return RuntimeSecrets(session_signing_key=b"s" * 32)


@pytest.mark.parametrize(
    ("config", "match"),
    [
        (
            ConsoleConfig(uim=UimConfig(enabled=True)),
            "requires the paired runtime",
        ),
        (
            _paired_config(
                uim=UimConfig(enabled=True),
                features=FeatureConfig(text=False, voice=False),
            ),
            "requires paired text",
        ),
        (
            _paired_config(uim=UimConfig(enabled=True)).model_copy(
                update={"provider": ProviderConfig()}
            ),
            "requires a configured provider",
        ),
    ],
)
def test_uim_requires_paired_text_and_a_configured_provider(
    config: ConsoleConfig, match: str
) -> None:
    with pytest.raises(RuntimeCompositionError, match=match):
        create_app(config, runtime_secrets=_secrets())


def test_uim_runtime_wires_notifier_into_the_ingress_tail() -> None:
    backend = InMemoryDocumentBackend()
    app = create_app(
        _paired_config(uim=UimConfig(enabled=True)),
        runtime_secrets=_secrets(),
        document_backend=backend,
    )

    runtime = app.state.runtime
    assert runtime.uim_ready is True
    assert runtime.uim_conversation_profile == PROFILE
    assert runtime.uim_notifier is not None
    assert runtime.provider_application._notifier is runtime.uim_notifier


def test_uim_disabled_by_default_leaves_no_surface() -> None:
    client = TestClient(create_app(_paired_config(), runtime_secrets=_secrets()))

    assert client.post("/api/v1/uim/notifier-token").status_code == 404
    assert (
        client.get("/api/v1/uim/socket.io/?EIO=4&transport=polling").status_code == 404
    )


def _join_agent(client: TestClient) -> None:
    # The public room read primes the signed browser cookie a session needs.
    assert client.get("/api/v1/tenants/demo-tenant/public").status_code == 200
    response = client.post(
        "/api/v1/sessions",
        headers={"Idempotency-Key": "join-agent-0001"},
        json={
            "tenantSlug": "demo-tenant",
            "instanceSlug": "demo-room",
            "role": "agent",
            "controllerId": "agent-controller-0001",
        },
    )
    assert response.status_code == 201


def _bind_call(backend: InMemoryDocumentBackend) -> None:
    now = datetime.now(UTC)
    backend.set(
        "namespaces/demo-console/components/callLifecycle/calls/call_0001",
        CallRecord(
            id=CALL_ID,
            room_slug="demo-room",
            room_generation=1,
            caller_session_id="caller-session-0001",
            agent_session_id="agent-session-0001",
            modality="chat",
            state="active",
            pair_binding_state="ready",
            provider_setup_state="ready",
            provider_binding=ProviderBindingRecord(
                conversation_id="provider-call",
                conversation_name=CONVERSATION,
                agent_participant_id="human-agent",
                agent_participant_name=f"{CONVERSATION}/participants/human-agent",
                caller_participant_id="end-user",
                caller_participant_name=f"{CONVERSATION}/participants/end-user",
            ),
            media_readiness_state="not_required",
            offer_expires_at=now + timedelta(seconds=30),
            created_at=now,
            updated_at=now,
            accepted_at=now,
            active_at=now,
        ).model_dump(mode="python"),
    )
    backend.set(
        "namespaces/demo-console/components/callLifecycle/state/room",
        RoomLifecycleRecord(
            room_slug="demo-room",
            room_generation=1,
            active_call_id=CALL_ID,
            updated_at=now,
        ).model_dump(mode="python"),
    )


def _poll_handshake(client: TestClient) -> str:
    response = client.get("/api/v1/uim/socket.io/?EIO=4&transport=polling")
    assert response.status_code == 200
    assert response.text.startswith("0{")
    return json.loads(response.text[1:])["sid"]


def _socketio_connect(client: TestClient, sid: str, token: str) -> str:
    url = f"/api/v1/uim/socket.io/?EIO=4&transport=polling&sid={sid}"
    # Socket.IO namespace connect: '40/<namespace>,<auth>'.
    assert (
        client.post(url, content=f'40/api/v1/uim,{{"token":"{token}"}}').status_code == 200
    )
    return client.get(url).text


def test_mounted_app_mints_tokens_and_serves_socketio_with_session_auth() -> None:
    backend = InMemoryDocumentBackend()
    app = create_app(
        _paired_config(uim=UimConfig(enabled=True)),
        runtime_secrets=_secrets(),
        document_backend=backend,
    )
    client = TestClient(app)
    _join_agent(client)
    controller = {
        "X-Pilot-Controller-ID": "agent-controller-0001",
        "X-Pilot-Controller-Epoch": "1",
    }

    response = client.post("/api/v1/uim/notifier-token", headers=controller)
    assert response.status_code == 200
    body = response.json()
    assert body["conversationProfile"] == PROFILE
    assert body["standbyConversation"] == STANDBY
    token = body["token"]

    # The real minted token completes the socket.io namespace handshake
    # through the mounted ASGI app.
    sid = _poll_handshake(client)
    assert _socketio_connect(client, sid, token).startswith("40/api/v1/uim,")

    # A bad token is refused: the connector's unauthenticated event, then a
    # socket.io connect error for the namespace — not a crash.
    sid = _poll_handshake(client)
    refused = _socketio_connect(client, sid, "not-a-jwt")
    assert '42/api/v1/uim,["unauthenticated"]' in refused
    assert "44/api/v1/uim," in refused


def test_mounted_app_authorizes_joins_against_the_bound_call() -> None:
    backend = InMemoryDocumentBackend()
    _bind_call(backend)
    app = create_app(
        _paired_config(uim=UimConfig(enabled=True)),
        runtime_secrets=_secrets(),
        document_backend=backend,
    )
    client = TestClient(app)
    _join_agent(client)
    controller = {
        "X-Pilot-Controller-ID": "agent-controller-0001",
        "X-Pilot-Controller-Epoch": "1",
    }
    token = client.post("/api/v1/uim/notifier-token", headers=controller).json()["token"]

    sid = _poll_handshake(client)
    url = f"/api/v1/uim/socket.io/?EIO=4&transport=polling&sid={sid}"
    assert _socketio_connect(client, sid, token).startswith("40/api/v1/uim,")

    # join-conversation for the bound room acks true with the room name;
    # a foreign conversation acks false. Socket.IO event packets carry the
    # namespace and an ack id: '42/api/v1/uim,<ack>[...]'.
    join = json.dumps(["join-conversation", CONVERSATION])
    assert client.post(url, content=f"42/api/v1/uim,0{join}").status_code == 200
    packets = client.get(url).text
    assert "43/api/v1/uim,0" in packets
    assert ROOM in packets

    foreign = json.dumps(["join-conversation", "projects/neutral-project/locations/us/conversations/conv-x"])
    assert client.post(url, content=f"42/api/v1/uim,1{foreign}").status_code == 200
    packets = client.get(url).text
    assert "43/api/v1/uim,1" in packets and "false" in packets


def test_spa_static_mount_does_not_swallow_the_socketio_path(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html><body>console</body></html>")
    app = create_app(
        _paired_config(uim=UimConfig(enabled=True)).model_copy(
            update={
                "server": ServerConfig(
                    allowed_origin="http://127.0.0.1:5173",
                    static_root=tmp_path,
                )
            }
        ),
        runtime_secrets=_secrets(),
    )
    client = TestClient(app)

    assert client.get("/").status_code == 200
    assert "console" in client.get("/").text
    assert (
        client.get("/api/v1/uim/socket.io/?EIO=4&transport=polling").status_code == 200
    )
    # The token route is also reachable — the mount did not shadow it.
    assert client.post("/api/v1/uim/notifier-token").status_code == 401
