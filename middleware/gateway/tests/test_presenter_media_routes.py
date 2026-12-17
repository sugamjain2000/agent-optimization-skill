"""Protected presenter WebSocket contract for the one-browser voice runtime."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ServerConfig,
)
from companion_gateway.main import create_app
from companion_gateway.media.models import PCM_HEADER
from companion_gateway.media.presenter_routes import build_presenter_media_router
from companion_gateway.media.provider_stream import StartedProviderAudioStream
from companion_gateway.presenter.service import PresenterAdmissionPort
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderMessageSubmission,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets

ORIGIN = "http://127.0.0.1:8181"
CONTROLLER = "presenter-tab-one"
MEDIA_SESSION = "presenter-media-session-0001"
PROJECT = "neutral-project"
LOCATION = "us-central1"
PROFILE = "neutral-profile"


class _Admission(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _Provider:
    conversation_profile_name = (
        f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE}"
    )

    async def setup(self, call_id: str) -> ProviderBinding:
        provider_id = deterministic_conversation_id(call_id)
        conversation = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{provider_id}"
        return ProviderBinding(
            conversation_id=provider_id,
            conversation_name=conversation,
            agent_participant_id="agent-participant-0001",
            agent_participant_name=f"{conversation}/participants/agent-participant-0001",
            caller_participant_id="caller-participant-0001",
            caller_participant_name=f"{conversation}/participants/caller-participant-0001",
        )

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return await self.setup(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del text, message_send_time, language_code
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def complete_conversation(self, conversation_name: str) -> bool:
        del conversation_name
        return True

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        return


class _Stream(StartedProviderAudioStream):
    def __init__(self, participant_name: str) -> None:
        self.participant_name = participant_name
        self.started = False
        self.closed = False
        self.sent: list[bytes] = []

    async def start(self) -> None:
        self.started = True

    async def send_audio(self, chunk: bytes) -> None:
        self.sent.append(chunk)

    async def close(self) -> None:
        self.closed = True

    def note_final_offset(self, offset_seconds: float) -> None:
        del offset_seconds


def _app() -> tuple[Any, list[_Stream]]:
    config = ConsoleConfig(
        server=ServerConfig(allowed_origin=ORIGIN),
        features=FeatureConfig(text=True, voice=True),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="neutral-tenant",
            room_slug="neutral-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        presenter=PresenterRuntimeConfig(enabled=True),
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE,
        ),
    )
    app = create_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=b"p" * 32),
        provider_client=cast(DialogflowClient, _Provider()),
        presenter_admission=_Admission(),
    )
    streams: list[_Stream] = []

    def factory(participant_name: str, _on_response: Any, _on_failure: Any) -> _Stream:
        stream = _Stream(participant_name)
        streams.append(stream)
        return stream

    assert app.state.runtime.media_service is not None
    app.state.runtime.media_service.provider_stream_factory = factory
    return app, streams


def _presenter(client: TestClient) -> tuple[str, int, str]:
    headers = {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": CONTROLLER,
    }
    assert client.get("/api/demo/presenter/browser", headers=headers).status_code == 204
    created = client.post("/api/demo/presenter/session", headers=headers)
    assert created.status_code == 201
    epoch = int(created.json()["controllerEpoch"])
    started = client.post(
        "/api/demo/presenter/calls",
        headers={**headers, "X-Presenter-Controller-Epoch": str(epoch)},
        json={"modality": "voice", "idempotencyKey": "presenter-voice-start-0001"},
    )
    assert started.status_code == 201, started.text
    cookie_name = cast(Any, client.app).state.runtime.presenter_service.cookie_policy.session_name
    cookie_value = client.cookies.get(cookie_name)
    assert cookie_value
    return str(started.json()["callId"]), epoch, f"{cookie_name}={cookie_value}"


def _hello(*, epoch: int, media_session: str = MEDIA_SESSION) -> dict[str, object]:
    return {
        "type": "hello",
        "schemaVersion": "media_protocol_v1",
        "controllerId": CONTROLLER,
        "controllerEpoch": epoch,
        "mediaSessionId": media_session,
        "clientVersion": "route-test",
        "lastSequence": 0,
    }


def _expect_close(ws: Any, code: int) -> None:
    with pytest.raises(WebSocketDisconnect) as closed:
        ws.receive_text()
    assert closed.value.code == code


def test_presenter_route_opens_exactly_two_role_legs_and_routes_controls() -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        path = f"/api/demo/presenter/calls/{call_id}/media"
        headers = {"Origin": ORIGIN, "Cookie": cookie}
        with client.websocket_connect(f"{path}/caller", headers=headers) as caller:
            caller.send_json(_hello(epoch=epoch))
            caller_ready = caller.receive_json()
            assert caller_ready["role"] == "caller"
            assert caller_ready["peerConnection"] == "not_required"
            with client.websocket_connect(f"{path}/agent", headers=headers) as agent:
                agent.send_json(_hello(epoch=epoch))
                agent_ready = agent.receive_json()
                assert agent_ready["role"] == "agent"
                caller_active = caller.receive_json()
                agent_active = agent.receive_json()
                assert caller_active["type"] == agent_active["type"] == "call.active"

                caller.send_json(
                    {
                        "type": "presenter.speak.set",
                        "schemaVersion": "media_protocol_v1",
                        "callId": call_id,
                        "generation": caller_ready["generation"],
                        "routeSequence": 1,
                        "active": True,
                    }
                )
                caller_state = caller.receive_json()
                agent_state = agent.receive_json()
                assert caller_state["activeRole"] == agent_state["activeRole"] == "caller"
                caller.send_bytes(bytes([PCM_HEADER]) + b"\x00\x00" * 320)

    assert len(streams) == 2
    assert streams[0].participant_name.endswith("/participants/caller-participant-0001")
    assert streams[1].participant_name.endswith("/participants/agent-participant-0001")
    assert streams[0].sent == [b"\x00\x00" * 320]
    assert streams[1].sent == []
    assert all(stream.closed for stream in streams)


@pytest.mark.parametrize(
    ("path_suffix", "origin", "hello_update", "expected"),
    [
        ("caller", "https://attacker.example", {}, 4403),
        ("caller", ORIGIN, {"controllerEpoch": 99}, 4409),
        ("caller", ORIGIN, {"role": "caller"}, 4400),
        ("caller", ORIGIN, {"unexpected": True}, 4400),
    ],
)
def test_presenter_route_denies_untrusted_or_role_bearing_hello_before_provider(
    path_suffix: str,
    origin: str,
    hello_update: dict[str, object],
    expected: int,
) -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        hello = {**_hello(epoch=epoch), **hello_update}
        with client.websocket_connect(
            f"/api/demo/presenter/calls/{call_id}/media/{path_suffix}",
            headers={"Origin": origin, "Cookie": cookie},
        ) as ws:
            ws.send_json(hello)
            _expect_close(ws, expected)
    assert streams == []
    call = app.state.runtime.call_service.get_call(call_id)
    assert call.media_readiness.caller.generation == 0
    assert call.media_readiness.agent.generation == 0


def test_presenter_route_rejects_paired_cookie_cross_use_wrong_call_and_oversized_control() -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        presenter_cookie_name = app.state.runtime.presenter_service.cookie_policy.session_name
        presenter_cookie = cookie.split("=", 1)[1]

        client.cookies.clear()
        client.cookies.set("companion_session_dev", "paired-cookie-cannot-cross")
        with client.websocket_connect(
            f"/api/demo/presenter/calls/{call_id}/media/caller",
            headers={"Origin": ORIGIN, "Cookie": "companion_session_dev=paired-cookie-cannot-cross"},
        ) as ws:
            ws.send_json(_hello(epoch=epoch))
            _expect_close(ws, 4401)

        client.cookies.clear()
        client.cookies.set(presenter_cookie_name, presenter_cookie)
        with client.websocket_connect(
            "/api/demo/presenter/calls/wrong-call-0001/media/caller",
            headers={"Origin": ORIGIN, "Cookie": f"{presenter_cookie_name}={presenter_cookie}"},
        ) as ws:
            ws.send_json(_hello(epoch=epoch))
            _expect_close(ws, 4403)

        with client.websocket_connect(
            f"/api/demo/presenter/calls/{call_id}/media/caller",
            headers={"Origin": ORIGIN, "Cookie": f"{presenter_cookie_name}={presenter_cookie}"},
        ) as ws:
            ws.send_text(json.dumps(_hello(epoch=epoch)) + (" " * 4096))
            _expect_close(ws, 4400)
    assert streams == []
    call = app.state.runtime.call_service.get_call(call_id)
    assert call.media_readiness.caller.generation == 0
    assert call.media_readiness.agent.generation == 0


def test_presenter_route_rejects_duplicate_role_socket_without_starting_second_provider_leg() -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        path = f"/api/demo/presenter/calls/{call_id}/media/caller"
        with client.websocket_connect(path, headers={"Origin": ORIGIN, "Cookie": cookie}) as first:
            first.send_json(_hello(epoch=epoch))
            first.receive_json()
            with client.websocket_connect(
                path, headers={"Origin": ORIGIN, "Cookie": cookie}
            ) as duplicate:
                duplicate.send_json(_hello(epoch=epoch))
                _expect_close(duplicate, 4409)
            assert len(streams) == 1


def test_presenter_route_rejects_stale_controller_after_explicit_takeover() -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        takeover = client.put(
            "/api/demo/presenter/session/controller",
            headers={
                "Origin": ORIGIN,
                "Sec-Fetch-Site": "same-origin",
                "Cookie": cookie,
                "X-Presenter-Controller-ID": "presenter-tab-two",
            },
            json={"takeOver": True},
        )
        assert takeover.status_code == 200
        assert takeover.json()["epoch"] > epoch
        with client.websocket_connect(
            f"/api/demo/presenter/calls/{call_id}/media/caller",
            headers={"Origin": ORIGIN, "Cookie": cookie},
        ) as stale:
            stale.send_json(_hello(epoch=epoch))
            _expect_close(stale, 4409)
    assert streams == []


def test_presenter_media_router_rejects_a_mismatched_presenter_graph() -> None:
    app, _streams = _app()
    other, _other_streams = _app()
    runtime = app.state.runtime
    other_runtime = other.state.runtime
    assert runtime.presenter_voice_ready is True
    with pytest.raises(ValueError, match="exact live presenter media graph"):
        build_presenter_media_router(
            runtime.media_service,
            presenter_service=other_runtime.presenter_service,
            call_service=runtime.call_service,
            allowed_origin=ORIGIN,
        )


def test_presenter_route_rejects_non_literal_role_before_provider_or_generation() -> None:
    app, streams = _app()
    with TestClient(app, base_url=ORIGIN) as client:
        call_id, epoch, cookie = _presenter(client)
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                f"/api/demo/presenter/calls/{call_id}/media/observer",
                headers={"Origin": ORIGIN, "Cookie": cookie},
            ) as ws:
                ws.send_json(_hello(epoch=epoch))
                ws.receive_text()
    assert streams == []
