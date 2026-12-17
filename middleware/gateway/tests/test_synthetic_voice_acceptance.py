"""Synthetic-provider acceptance for the signed two-browser voice runtime."""

from __future__ import annotations

import json
from datetime import datetime
from http.cookies import SimpleCookie
from typing import Any

from starlette.testclient import TestClient

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    ServerConfig,
)
from companion_gateway.main import create_app
from companion_gateway.media.models import validate_pcm_frame
from companion_gateway.media.provider_stream import (
    BidiRecognition,
    NormalizedBidiResponse,
    StartedProviderAudioStream,
)
from companion_gateway.provider.dialogflow import (
    ProviderBinding,
    ProviderMessageSubmission,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets

PROJECT = "neutral-project"
LOCATION = "us-central1"
PROFILE_ID = "neutral-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"
ALLOWED_ORIGIN = "http://127.0.0.1:8181"
SIGNING_KEY = b"k" * 32
_SECRETS = RuntimeSecrets(session_signing_key=SIGNING_KEY)


class _SyntheticProvider:
    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE
        self.closed = False

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        provider_id = deterministic_conversation_id(call_id)
        conversation = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{provider_id}"
        return ProviderBinding(
            conversation_id=provider_id,
            conversation_name=conversation,
            agent_participant_id="synthetic-agent",
            agent_participant_name=f"{conversation}/participants/synthetic-agent",
            caller_participant_id="synthetic-caller",
            caller_participant_name=f"{conversation}/participants/synthetic-caller",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del language_code, text, message_send_time
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del language_code, query, message_send_time
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def generate_summary(self, conversation_name: str) -> dict[str, str]:
        del conversation_name
        return {}

    async def complete_conversation(self, conversation_name: str) -> bool:
        del conversation_name
        return True

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        self.closed = True


class _FakeBidiStream(StartedProviderAudioStream):
    def __init__(
        self,
        participant_name: str,
        on_response: Any,
        on_failure: Any,
    ) -> None:
        self.participant_name = participant_name
        self.on_response = on_response
        self.on_failure = on_failure
        self.sent_chunks: list[bytes] = []
        self.started = False
        self.closed = False

    async def start(self) -> None:
        self.started = True

    async def send_audio(self, chunk: bytes) -> None:
        self.sent_chunks.append(chunk)

    async def close(self) -> None:
        self.closed = True

    def note_final_offset(self, offset_seconds: float) -> None:
        pass


class _Browser:
    def __init__(self, *, role: str, controller_id: str, session_cookie: str) -> None:
        self.role = role
        self.controller_id = controller_id
        self.epoch = 1
        self.session_cookie = session_cookie

    def headers(self) -> dict[str, str]:
        return {
            "Cookie": self.session_cookie,
            "Origin": ALLOWED_ORIGIN,
            "X-Pilot-Controller-ID": self.controller_id,
            "X-Pilot-Controller-Epoch": str(self.epoch),
        }


def _cookie_pair(response: Any) -> str:
    parsed: SimpleCookie = SimpleCookie()
    parsed.load(response.headers["set-cookie"])
    name, morsel = next(iter(parsed.items()))
    return f"{name}={morsel.value}"


def _join(client: TestClient, *, role: str, controller_id: str) -> _Browser:
    client.cookies.clear()
    primed = client.get("/api/v1/tenants/demo-tenant/public")
    assert primed.status_code == 200
    browser_cookie = _cookie_pair(primed)
    client.cookies.clear()
    joined = client.post(
        "/api/v1/sessions",
        headers={"Cookie": browser_cookie, "Idempotency-Key": f"join-{role}-0001"},
        json={
            "tenantSlug": "demo-tenant",
            "instanceSlug": "demo-room",
            "role": role,
            "controllerId": controller_id,
        },
    )
    assert joined.status_code == 201, joined.text
    return _Browser(
        role=role,
        controller_id=controller_id,
        session_cookie=_cookie_pair(joined),
    )


def test_synthetic_voice_call_full_lifecycle() -> None:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin=ALLOWED_ORIGIN),
        features=FeatureConfig(voice=True, text=True),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            cookie_mode="loopback",
        ),
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE_ID,
        ),
    )

    fake_streams: list[_FakeBidiStream] = []

    def fake_factory(participant_name: str, on_response: Any, on_failure: Any) -> StartedProviderAudioStream:
        stream = _FakeBidiStream(participant_name, on_response, on_failure)
        fake_streams.append(stream)
        return stream

    synthetic_provider = _SyntheticProvider()

    app = create_app(
        config,
        runtime_secrets=_SECRETS,
        provider_client=synthetic_provider,  # type: ignore[arg-type]
    )

    assert app.state.runtime.media_service is not None
    app.state.runtime.media_service.provider_stream_factory = fake_factory

    with TestClient(app) as client:
        # Step 1 & 2: Caller and Agent join room
        caller = _join(client, role="caller", controller_id="caller-ctrl")
        agent = _join(client, role="agent", controller_id="agent-ctrl")
        client.cookies.clear()

        # Step 3: Agent sets presence to available
        agent_presence = client.put(
            "/api/v1/agent/presence",
            headers=agent.headers(),
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
        )
        assert agent_presence.status_code == 200

        # Step 4: Caller starts voice call
        caller_call = client.post(
            "/api/v1/calls",
            headers=caller.headers(),
            json={"modality": "voice", "idempotencyKey": "voice-call-00001"},
        )
        assert caller_call.status_code == 201
        call_data = caller_call.json()
        call_id = call_data["callId"]
        assert call_data["modality"] == "voice"
        assert call_data["state"] == "offering"

        # Step 5: Agent accepts voice call
        agent_accept = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent.headers(),
            json={"idempotencyKey": "accept-key-000001"},
        )
        assert agent_accept.status_code == 200

        # Step 6: Caller connects WebSocket media
        with client.websocket_connect(
            f"/api/v1/calls/{call_id}/media",
            headers={
                "Origin": ALLOWED_ORIGIN,
                "Cookie": caller.session_cookie,
            },
        ) as caller_ws:
            caller_ws.send_text(
                json.dumps({
                    "type": "hello",
                    "schemaVersion": "media_protocol_v1",
                    "clientVersion": "0.1.0",
                    "mediaSessionId": "caller-media-0000001",
                    "controllerId": "caller-ctrl",
                    "controllerEpoch": 1,
                    "lastSequence": 0,
                })
            )

            caller_ready = caller_ws.receive_json()
            assert caller_ready["type"] == "ready"
            assert caller_ready["role"] == "caller"

            # Caller receives initial peer.state (agent is connecting)
            caller_peer_init = caller_ws.receive_json()
            assert caller_peer_init["type"] == "peer.state"
            assert caller_peer_init["role"] == "agent"
            assert caller_peer_init["connection"] == "connecting"
            assert app.state.runtime.call_service.get_call(call_id).state == "connecting"

            # Step 7: Agent connects WebSocket media
            with client.websocket_connect(
                f"/api/v1/calls/{call_id}/media",
                headers={
                    "Origin": ALLOWED_ORIGIN,
                    "Cookie": agent.session_cookie,
                },
            ) as agent_ws:
                agent_ws.send_text(
                    json.dumps({
                        "type": "hello",
                        "schemaVersion": "media_protocol_v1",
                        "clientVersion": "0.1.0",
                        "mediaSessionId": "agent-media-00000001",
                        "controllerId": "agent-ctrl",
                        "controllerEpoch": 1,
                        "lastSequence": 0,
                    })
                )
                agent_ready = agent_ws.receive_json()
                assert agent_ready["type"] == "ready"
                assert agent_ready["role"] == "agent"

                # Drain handshake controls after agent connects
                agent_h1 = agent_ws.receive_json()
                agent_h2 = agent_ws.receive_json()
                assert {agent_h1["type"], agent_h2["type"]} == {"peer.state", "call.active"}

                caller_h1 = caller_ws.receive_json()
                caller_h2 = caller_ws.receive_json()
                assert caller_h1["type"] in {"peer.state", "call.active"}
                assert caller_h2["type"] in {"peer.state", "call.active"}

                # Both streams are started
                assert len(fake_streams) == 2
                assert all(s.started for s in fake_streams)

                # Step 8: Caller streams 1 frame of PCM audio
                framed_bytes = b"\x01" + (b"\x00\x00" * 320)
                assert validate_pcm_frame(framed_bytes) is not None
                caller_ws.send_bytes(framed_bytes)

                # Agent receives the peer audio frame
                agent_received_frame = agent_ws.receive_bytes()
                assert agent_received_frame == framed_bytes

                # Step 9: Simulate provider BiDi recognition response on Caller stream
                caller_stream = next(s for s in fake_streams if "synthetic-caller" in s.participant_name)
                import asyncio
                asyncio.run(
                    caller_stream.on_response(
                        NormalizedBidiResponse(
                            recognition=BidiRecognition(
                                text="Hello, I need help with my account.",
                                is_final=True,
                                speech_end_offset_seconds=2.5,
                            )
                        )
                    )
                )

                caller_ctrl = caller_ws.receive_json()
                while caller_ctrl.get("type") in {"peer.state", "call.active"}:
                    caller_ctrl = caller_ws.receive_json()
                assert caller_ctrl["type"] == "transcript.provisional-final"
                assert caller_ctrl["text"] == "Hello, I need help with my account."

                agent_ctrl = agent_ws.receive_json()
                while agent_ctrl.get("type") in {"peer.state", "call.active"}:
                    agent_ctrl = agent_ws.receive_json()
                assert agent_ctrl["type"] == "transcript.provisional-final"
                assert agent_ctrl["text"] == "Hello, I need help with my account."

                # Step 10: Test Ping / Pong
                caller_ws.send_text(
                    json.dumps({
                        "type": "ping",
                        "schemaVersion": "media_protocol_v1",
                        "callId": call_id,
                        "generation": caller_ready["generation"],
                    })
                )
                caller_pong = caller_ws.receive_json()
                assert caller_pong["type"] == "pong"

                # Step 11: Caller sets Muted
                caller_ws.send_text(
                    json.dumps({
                        "type": "mute.set",
                        "schemaVersion": "media_protocol_v1",
                        "callId": call_id,
                        "generation": caller_ready["generation"],
                        "muted": True,
                    })
                )
                agent_peer_state = agent_ws.receive_json()
                assert agent_peer_state["type"] == "peer.state"
                assert agent_peer_state["role"] == "caller"
                assert agent_peer_state["muted"] is True
