from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from companion_gateway.calls.models import (
    CallLifecycleSettings,
    CallRecord,
    ProviderBindingRecord,
)
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.models import MediaHello, PresenterSpeakSet
from companion_gateway.media.presenter_authority import PresenterMediaAuthority, PresenterMediaGrant
from companion_gateway.media.provider_stream import BidiRecognition, NormalizedBidiResponse
from companion_gateway.media.registry import (
    MediaRegistration,
    MediaSessionRegistry,
)
from companion_gateway.media.service import MediaError, MediaService
from companion_gateway.presenter.models import PresenterError

NOW = datetime(2026, 8, 29, 22, 0, tzinfo=UTC)
CALL_ID = "presenter-call-0001"
MEDIA_SESSION_ID = "presenter-media-session"


@dataclass
class _Socket:
    controls: list[dict[str, object]] = field(default_factory=list)
    binary: list[bytes] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)

    async def send_bytes(self, value: bytes) -> None:
        self.binary.append(value)

    async def send_json(self, value: dict[str, object]) -> None:
        self.controls.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.closed.append(code)


class _BlockingSocket(_Socket):
    def __init__(self) -> None:
        super().__init__()
        self.send_started = asyncio.Event()
        self.send_release = asyncio.Event()

    async def send_json(self, value: dict[str, object]) -> None:
        self.send_started.set()
        await self.send_release.wait()
        await super().send_json(value)


class _BlockingProviderEvents:
    def __init__(self) -> None:
        self.ingest_started = asyncio.Event()
        self.ingest_release = asyncio.Event()

    async def ingest(self, **values: object) -> str:
        del values
        self.ingest_started.set()
        await self.ingest_release.wait()
        return "committed-transcript-id"


@dataclass
class _Provider:
    participant_name: str
    started: bool = False
    audio: list[bytes] = field(default_factory=list)
    closed: int = 0

    async def start(self) -> None:
        self.started = True

    async def send_audio(self, value: bytes) -> None:
        self.audio.append(value)

    async def close(self) -> None:
        self.closed += 1


class _Repository:
    def __init__(self, call: CallRecord) -> None:
        self.call = call
        self.prepares = 0
        self.generations = {"caller": 0, "agent": 0}
        self.ready: list[tuple[str, int]] = []
        self.disconnected: list[tuple[str, int]] = []

    def prepare_media(self, **values: object) -> None:
        del values
        self.prepares += 1
        self.call.media_setup_started = True

    def open_media_generation(self, **values: object) -> int:
        role = str(values["role"])
        self.generations[role] += 1
        participant = (
            self.call.media_readiness.caller
            if role == "caller"
            else self.call.media_readiness.agent
        )
        participant.generation = self.generations[role]
        participant.ready = False
        return self.generations[role]

    def mark_media_ready(self, **values: object) -> None:
        role, generation = str(values["role"]), int(values["generation"])  # type: ignore[arg-type]
        self.ready.append((role, generation))
        participant = (
            self.call.media_readiness.caller
            if role == "caller"
            else self.call.media_readiness.agent
        )
        participant.ready = True

    def disconnect_media_generation(self, **values: object) -> None:
        self.disconnected.append(
            (str(values["role"]), int(values["generation"]))  # type: ignore[arg-type]
        )

    def prepare_presenter_media(self, **values: object) -> None:
        self.prepare_media(**values)

    def open_presenter_media_generation(self, **values: object) -> int:
        return self.open_media_generation(**values)

    def mark_presenter_media_ready(self, **values: object) -> None:
        self.mark_media_ready(**values)

    def disconnect_presenter_media_generation(self, **values: object) -> None:
        self.disconnect_media_generation(**values)


class _PairedAccessMustNotRun:
    def require_controller(self, *args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("presenter media must not use paired authority")

    def require_continuous_controller(self, **values: object) -> object:
        del values
        raise AssertionError("presenter media must not use paired authority")


class _BlockingGate:
    """A synchronous rendezvous a test can hold open from the main thread.

    ``asyncio.to_thread`` runs the guarded call on a real worker thread, so
    blocking here with ``threading.Event`` (never ``asyncio``) proves the
    event loop stays free to run other coroutines while the call is pending.
    A bounded wait keeps a still-synchronous call from hanging a test.
    """

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def wait(self) -> None:
        self.entered.set()
        self.release.wait(timeout=1)


class _PresenterAuthority:
    def __init__(self, call: CallRecord) -> None:
        self.call = call
        self.calls = 0
        self.error: Exception | None = None
        self.error_after_calls: int | None = None
        self.gate: _BlockingGate | None = None

    def require_call(self) -> PresenterMediaGrant:
        self.calls += 1
        if self.gate is not None:
            self.gate.wait()
        if self.error is not None and (
            self.error_after_calls is None or self.calls > self.error_after_calls
        ):
            raise self.error
        return PresenterMediaGrant(
            actor=SimpleNamespace(
                presenter_session_id="presenter-session-0001",
                controller_id="presenter-controller",
                controller_epoch=3,
                controller_lease_expires_at=NOW + timedelta(seconds=30),
            ),
            call=self.call,
            presenter_repository=SimpleNamespace(),  # type: ignore[arg-type]
        )


def _call() -> CallRecord:
    conversation_name = f"projects/demo/locations/us/conversations/{CALL_ID}"
    return CallRecord(
        id=CALL_ID,
        room_slug="demo-room",
        room_generation=1,
        owner_kind="presenter",
        presenter_session_id="presenter-session-0001",
        modality="voice",
        state="connecting",
        pair_binding_state="not_required",
        provider_setup_state="ready",
        provider_binding=ProviderBindingRecord(
            conversation_id=CALL_ID,
            conversation_name=conversation_name,
            caller_participant_id="caller-participant",
            caller_participant_name=f"{conversation_name}/participants/caller-participant",
            agent_participant_id="agent-participant",
            agent_participant_name=f"{conversation_name}/participants/agent-participant",
        ),
        media_readiness_state="not_ready",
        offer_expires_at=None,
        created_at=NOW,
        accepted_at=NOW,
        updated_at=NOW,
    )


def _hello(media_session_id: str = MEDIA_SESSION_ID) -> MediaHello:
    return MediaHello.model_validate(
        {
            "schemaVersion": "media_protocol_v1",
            "controllerId": "presenter-controller",
            "controllerEpoch": 3,
            "mediaSessionId": media_session_id,
            "clientVersion": "0.1.0",
            "lastSequence": 0,
        }
    )


@dataclass
class _Harness:
    service: MediaService
    lifecycle: MediaLifecycleCoordinator
    registry: MediaSessionRegistry
    repository: _Repository
    authority: _PresenterAuthority
    providers: list[_Provider]


async def _harness(*, provider_events: object | None = None) -> _Harness:
    call = _call()
    repository = _Repository(call)
    registry = MediaSessionRegistry()
    lifecycle = MediaLifecycleCoordinator(registry=registry)
    authority = _PresenterAuthority(call)
    providers: list[_Provider] = []

    def provider_factory(participant_name: str, *args: Any) -> _Provider:
        del args
        provider = _Provider(participant_name)
        providers.append(provider)
        return provider

    call_service = SimpleNamespace(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="demo-room",
            room_generation=1,
        ),
        repository=repository,
        get_call=lambda call_id: call if call_id == CALL_ID else None,
        fail_call=lambda **values: values,
    )
    service = MediaService(
        access_service=_PairedAccessMustNotRun(),  # type: ignore[arg-type]
        call_service=call_service,  # type: ignore[arg-type]
        registry=registry,
        lifecycle=lifecycle,
        allowed_origins={"https://console.example.com"},
        provider_stream_factory=provider_factory,
        provider_events=provider_events,  # type: ignore[arg-type]
        clock=lambda: NOW,
    )
    lifecycle.bind_runtime(service)
    await lifecycle.start()
    return _Harness(service, lifecycle, registry, repository, authority, providers)


def test_presenter_media_authority_rechecks_exact_controller_and_call_owner() -> None:
    call = _call()
    actor = SimpleNamespace(presenter_session_id="presenter-session-0001")
    presenter_service = SimpleNamespace(
        repository=SimpleNamespace(),
        require_controller=lambda cookie, **values: (
            actor
            if cookie == "signed-presenter-cookie"
            and values
            == {"controller_id": "presenter-controller", "controller_epoch": 3}
            else (_ for _ in ()).throw(AssertionError("wrong presenter authority"))
        )
    )
    call_service = SimpleNamespace(
        get_presenter_call=lambda selected_actor, **values: (
            call
            if selected_actor is actor and values == {"call_id": CALL_ID}
            else (_ for _ in ()).throw(AssertionError("wrong call authority"))
        )
    )
    authority = PresenterMediaAuthority(
        presenter_service=presenter_service,  # type: ignore[arg-type]
        call_service=call_service,  # type: ignore[arg-type]
        session_cookie="signed-presenter-cookie",
        controller_id="presenter-controller",
        controller_epoch=3,
        call_id=CALL_ID,
    )

    grant = authority.require_call()

    assert grant.actor is actor
    assert grant.call is call
    assert "signed-presenter-cookie" not in repr(authority)


def test_presenter_media_authority_rejects_terminal_or_cross_owner_call() -> None:
    call = _call()
    call.presenter_session_id = "another-presenter-session"
    actor = SimpleNamespace(presenter_session_id="presenter-session-0001")
    authority = PresenterMediaAuthority(
        presenter_service=SimpleNamespace(
            repository=SimpleNamespace(),
            require_controller=lambda *args, **kwargs: actor,
        ),  # type: ignore[arg-type]
        call_service=SimpleNamespace(get_presenter_call=lambda *args, **kwargs: call),  # type: ignore[arg-type]
        session_cookie="signed-presenter-cookie",
        controller_id="presenter-controller",
        controller_epoch=3,
        call_id=CALL_ID,
    )

    with pytest.raises(PresenterError) as denied:
        authority.require_call()

    assert denied.value.code == "PRESENTER_MEDIA_NOT_AVAILABLE"


@pytest.mark.asyncio
async def test_presenter_denial_happens_before_generation_or_provider_side_effects() -> None:
    harness = await _harness()
    harness.authority.error = PresenterError(409, "STALE_PRESENTER_CONTROLLER", "stale")

    with pytest.raises(MediaError) as denied:
        await harness.service.connect_presenter(
            authority=harness.authority,  # type: ignore[arg-type]
            call_id=CALL_ID,
            role="caller",
            origin="https://console.example.com",
            source_address="127.0.0.1",
            hello=_hello(),
            socket=_Socket(),
        )

    assert denied.value.code == "STALE_PRESENTER_CONTROLLER"
    assert harness.repository.generations == {"caller": 0, "agent": 0}
    assert harness.providers == []
    assert harness.registry.active_count == 0
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_takeover_during_claim_cannot_persist_generation_or_start_provider() -> None:
    harness = await _harness()
    harness.authority.error = PresenterError(409, "STALE_PRESENTER_CONTROLLER", "stale")
    harness.authority.error_after_calls = 1

    with pytest.raises(MediaError) as denied:
        await harness.service.connect_presenter(
            authority=harness.authority,  # type: ignore[arg-type]
            call_id=CALL_ID,
            role="caller",
            origin="https://console.example.com",
            source_address="127.0.0.1",
            hello=_hello(),
            socket=_Socket(),
        )

    assert denied.value.code == "STALE_PRESENTER_CONTROLLER"
    assert harness.repository.generations == {"caller": 0, "agent": 0}
    assert harness.providers == []
    assert harness.registry.active_count == 0
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_takeover_after_generation_fences_provider_before_start() -> None:
    harness = await _harness()
    harness.authority.error = PresenterError(409, "STALE_PRESENTER_CONTROLLER", "stale")
    harness.authority.error_after_calls = 2

    with pytest.raises(MediaError) as denied:
        await harness.service.connect_presenter(
            authority=harness.authority,  # type: ignore[arg-type]
            call_id=CALL_ID,
            role="caller",
            origin="https://console.example.com",
            source_address="127.0.0.1",
            hello=_hello(),
            socket=_Socket(),
        )

    assert denied.value.code == "STALE_PRESENTER_CONTROLLER"
    assert harness.repository.generations == {"caller": 1, "agent": 0}
    assert len(harness.providers) == 1
    assert harness.providers[0].started is False
    assert harness.providers[0].closed == 1
    assert harness.registry.active_count == 0
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_two_presenter_legs_bind_distinct_participants_and_broadcast_speak_state() -> None:
    harness = await _harness()
    caller_socket, agent_socket = _Socket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )

    assert [provider.participant_name for provider in harness.providers] == [
        harness.authority.call.provider_binding.caller_participant_name,  # type: ignore[union-attr]
        harness.authority.call.provider_binding.agent_participant_name,  # type: ignore[union-attr]
    ]
    assert caller.generation == agent.generation == 1
    assert harness.registry.registration(caller.key).muted is True  # type: ignore[union-attr]
    assert harness.registry.registration(agent.key).muted is True  # type: ignore[union-attr]

    await harness.service.handle_presenter_control(
        caller,
        PresenterSpeakSet.model_validate(
            {
                "type": "presenter.speak.set",
                "schemaVersion": "media_protocol_v1",
                "callId": CALL_ID,
                "generation": caller.generation,
                "routeSequence": 1,
                "active": True,
            }
        ),
    )

    assert caller_socket.controls[-1] == {
        "type": "presenter.speak.state",
        "schemaVersion": "media_protocol_v1",
        "callId": CALL_ID,
        "generation": caller.generation,
        "routeSequence": 1,
        "activeRole": "caller",
    }
    assert agent_socket.controls[-1] == {
        **caller_socket.controls[-1],
        "generation": agent.generation,
    }
    await harness.service.disconnect(caller)
    await harness.service.disconnect(agent)
    assert harness.registry.presenter_route_state(CALL_ID) is None
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_ready_has_no_peer_state_and_active_reaches_both_legs() -> None:
    harness = await _harness()
    caller_socket, agent_socket = _Socket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )

    assert harness.service.ready_payload(caller)["peerConnection"] == "not_required"
    assert harness.service.ready_payload(agent)["peerConnection"] == "not_required"
    harness.authority.call.state = "active"
    await harness.service.announce_ready(agent)

    assert all(control["type"] != "peer.state" for control in caller_socket.controls)
    assert all(control["type"] != "peer.state" for control in agent_socket.controls)
    assert caller_socket.controls[-1]["type"] == "call.active"
    assert agent_socket.controls[-1]["type"] == "call.active"
    await harness.service.disconnect(caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_transcript_control_is_source_leg_only() -> None:
    harness = await _harness()
    caller_socket, agent_socket = _Socket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )

    await harness.service._ingest_provider_response(
        caller,
        NormalizedBidiResponse(
            recognition=BidiRecognition(
                text="source only",
                is_final=False,
                speech_end_offset_seconds=0.5,
                speech_end_offset_sample_index=8_000,
            )
        ),
    )

    assert caller_socket.controls[-1]["type"] == "transcript.interim"
    assert all(not str(control["type"]).startswith("transcript.") for control in agent_socket.controls)
    await harness.service.disconnect(caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_blocked_route_broadcast_cannot_reach_replacement_session() -> None:
    harness = await _harness()
    blocked_socket = _BlockingSocket()
    old_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=blocked_socket,
    )
    old_agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    broadcast = asyncio.create_task(
        harness.service.handle_presenter_control(
            old_caller,
            PresenterSpeakSet.model_validate(
                {
                    "type": "presenter.speak.set",
                    "schemaVersion": "media_protocol_v1",
                    "callId": CALL_ID,
                    "generation": old_caller.generation,
                    "routeSequence": 1,
                    "active": True,
                }
            ),
        )
    )
    await blocked_socket.send_started.wait()
    await harness.service.disconnect(old_agent)
    fresh_caller_socket, fresh_agent_socket = _Socket(), _Socket()
    fresh_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_caller_socket,
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_agent_socket,
    )

    blocked_socket.send_release.set()
    with pytest.raises(MediaError) as failed_ack:
        await broadcast

    assert failed_ack.value.code == "PRESENTER_ROUTE_ACK_FAILED"
    assert fresh_caller_socket.controls == []
    assert fresh_agent_socket.controls == []
    await harness.service.disconnect(fresh_caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_hung_required_route_ack_fails_closed_and_forces_null() -> None:
    harness = await _harness()
    blocked_socket, agent_socket = _BlockingSocket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=blocked_socket,
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )
    route = asyncio.create_task(
        harness.service.handle_presenter_control(
            caller,
            PresenterSpeakSet.model_validate(
                {
                    "type": "presenter.speak.set",
                    "schemaVersion": "media_protocol_v1",
                    "callId": CALL_ID,
                    "generation": caller.generation,
                    "routeSequence": 1,
                    "active": True,
                }
            ),
        )
    )
    await blocked_socket.send_started.wait()

    with pytest.raises(MediaError) as failed_ack:
        await asyncio.wait_for(route, timeout=1.0)

    assert failed_ack.value.code == "PRESENTER_ROUTE_ACK_FAILED"
    assert harness.registry.active_count == 0
    assert blocked_socket.closed == [4409]
    assert agent_socket.closed == [4409]
    assert agent_socket.controls[-1]["type"] == "presenter.speak.state"
    assert agent_socket.controls[-1]["activeRole"] is None
    assert harness.registry.presenter_route_state(CALL_ID) is None
    assert set(harness.repository.disconnected) == {("caller", 1), ("agent", 1)}
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_blocked_durable_ingest_cannot_deliver_transcript_to_replacement() -> None:
    provider_events = _BlockingProviderEvents()
    harness = await _harness(provider_events=provider_events)
    old_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    ingest = asyncio.create_task(
        harness.service._ingest_provider_response(
            old_caller,
            NormalizedBidiResponse(
                recognition=BidiRecognition(
                    text="belongs to old generation",
                    is_final=True,
                    speech_end_offset_seconds=0.5,
                    speech_end_offset_sample_index=8_000,
                )
            ),
        )
    )
    await provider_events.ingest_started.wait()
    await harness.service.disconnect(old_caller)
    fresh_caller_socket, fresh_agent_socket = _Socket(), _Socket()
    fresh_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_caller_socket,
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_agent_socket,
    )

    provider_events.ingest_release.set()
    await ingest

    assert fresh_caller_socket.controls == []
    assert fresh_agent_socket.controls == []
    await harness.service.disconnect(fresh_caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_takeover_fences_pcm_and_provider_output_then_cleans_both_legs() -> None:
    harness = await _harness()
    caller_socket = _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    harness.authority.error = PresenterError(409, "STALE_PRESENTER_CONTROLLER", "stale")

    await harness.service._ingest_provider_response(
        caller,
        NormalizedBidiResponse(
            recognition=BidiRecognition(
                text="must not escape",
                is_final=False,
                speech_end_offset_seconds=0.5,
                speech_end_offset_sample_index=8_000,
            )
        ),
    )

    assert all(control["type"] != "transcript.interim" for control in caller_socket.controls)
    assert caller_socket.controls[-1]["type"] == "presenter.speak.state"
    assert caller_socket.controls[-1]["activeRole"] is None
    assert caller_socket.closed == [4409]
    assert harness.registry.active_count == 0
    assert harness.repository.disconnected == [("caller", 1)]
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_leg_loss_forces_null_revision_closes_both_and_allows_fresh_session() -> None:
    harness = await _harness()
    caller_socket, agent_socket = _Socket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    old_agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )
    await harness.service.handle_presenter_control(
        caller,
        PresenterSpeakSet.model_validate(
            {
                "type": "presenter.speak.set",
                "schemaVersion": "media_protocol_v1",
                "callId": CALL_ID,
                "generation": 1,
                "routeSequence": 4,
                "active": True,
            }
        ),
    )

    await harness.service.disconnect(caller)

    forced = {
        "type": "presenter.speak.state",
        "schemaVersion": "media_protocol_v1",
        "callId": CALL_ID,
        "generation": 1,
        "routeSequence": 5,
        "activeRole": None,
    }
    assert forced in caller_socket.controls
    assert forced in agent_socket.controls
    assert caller_socket.closed == [1000]
    assert agent_socket.closed == [1000]
    assert harness.registry.active_count == 0
    assert set(harness.repository.disconnected) == {("caller", 1), ("agent", 1)}
    assert harness.registry.presenter_route_state(CALL_ID) is None

    fresh_caller_socket, fresh_agent_socket = _Socket(), _Socket()
    fresh = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_caller_socket,
    )
    fresh_agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_agent_socket,
    )
    assert harness.registry.presenter_route_state(CALL_ID).route_sequence == 0  # type: ignore[union-attr]

    await harness.service.disconnect(old_agent, close_code=4409)

    assert harness.registry.active_count == 2
    assert harness.registry.registration(fresh.key).generation == fresh.generation  # type: ignore[union-attr]
    assert harness.registry.registration(fresh_agent.key).generation == fresh_agent.generation  # type: ignore[union-attr]
    assert fresh_caller_socket.closed == []
    assert fresh_agent_socket.closed == []
    await harness.service.disconnect(fresh)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_overlapping_old_disconnect_cannot_close_fresh_presenter_session() -> None:
    harness = await _harness()
    old_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    old_agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    original_cancel = harness.service._cancel_lease_guard
    cancel_started, cancel_release = asyncio.Event(), asyncio.Event()
    did_block = False

    async def block_first_old_cancel(key: object, generation: int) -> None:
        nonlocal did_block
        if not did_block and key == old_caller.key and generation == old_caller.generation:
            did_block = True
            cancel_started.set()
            await cancel_release.wait()
        await original_cancel(key, generation)  # type: ignore[arg-type]

    harness.service._cancel_lease_guard = block_first_old_cancel  # type: ignore[method-assign]
    delayed_disconnect = asyncio.create_task(harness.service.disconnect(old_caller))
    await cancel_started.wait()
    await harness.service.disconnect(old_agent)
    fresh_caller_socket, fresh_agent_socket = _Socket(), _Socket()
    fresh_caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_caller_socket,
    )
    fresh_agent = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello("fresh-media-session"),
        socket=fresh_agent_socket,
    )

    cancel_release.set()
    await delayed_disconnect

    assert harness.registry.active_count == 2
    assert harness.registry.registration(fresh_caller.key).generation == fresh_caller.generation  # type: ignore[union-attr]
    assert harness.registry.registration(fresh_agent.key).generation == fresh_agent.generation  # type: ignore[union-attr]
    assert fresh_caller_socket.closed == []
    assert fresh_agent_socket.closed == []
    await harness.service.disconnect(fresh_caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_controls_share_one_call_budget() -> None:
    harness = await _harness()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=_Socket(),
    )
    control = PresenterSpeakSet.model_validate(
        {
            "type": "presenter.speak.set",
            "schemaVersion": "media_protocol_v1",
            "callId": CALL_ID,
            "generation": 1,
            "routeSequence": 1,
            "active": True,
        }
    )
    for _ in range(20):
        await harness.service.handle_presenter_control(caller, control)

    with pytest.raises(MediaError) as limited:
        await harness.service.handle_presenter_control(caller, control)

    assert limited.value.status == 429
    assert limited.value.code == "MEDIA_RATE_EXCEEDED"
    await harness.service.disconnect(caller)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_presenter_authority_read_runs_off_loop_and_stale_result_is_refused() -> None:
    """REQ 26: the presenter authority read runs off the event loop, and a
    registration replaced while the read is in flight must not authorize or
    disrupt the replacement socket."""

    harness = await _harness()
    caller_socket, agent_socket = _Socket(), _Socket()
    caller = await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="caller",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=caller_socket,
    )
    await harness.service.connect_presenter(
        authority=harness.authority,  # type: ignore[arg-type]
        call_id=CALL_ID,
        role="agent",
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=agent_socket,
    )
    gate = _BlockingGate()
    harness.authority.gate = gate

    heartbeats = 0

    async def heartbeat() -> None:
        nonlocal heartbeats
        while True:
            heartbeats += 1
            await asyncio.sleep(0.01)

    heartbeat_task = asyncio.create_task(heartbeat())
    check_task = asyncio.create_task(harness.service.enforce_live_authority(caller))
    replacement_socket = _Socket()
    try:
        assert await asyncio.to_thread(gate.entered.wait, 1), (
            "the guarded read never started"
        )
        ticks_before = heartbeats
        await asyncio.sleep(0.05)
        assert heartbeats > ticks_before, (
            "the event loop stalled while the read was in flight"
        )
        assert check_task.done() is False

        # A fresh presenter session takes over the call while the durable
        # read is still pending, as a reconnecting tab would.
        await harness.registry.close_presenter_call(
            CALL_ID,
            expected_media_session_id=MEDIA_SESSION_ID,
            code=4409,
        )
        await harness.registry.claim_presenter(
            caller.key,
            media_session_id="replacement-media-session",
            participant_session_id="presenter-session-0001",
            controller_id="presenter-controller",
            controller_epoch=3,
        )
        await harness.registry.install(
            MediaRegistration(
                key=caller.key,
                participant_session_id="presenter-session-0001",
                controller_id="presenter-controller",
                controller_epoch=3,
                generation=caller.generation + 1,
                lease_expires_at=NOW + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="replacement-media-session",
            ),
            socket=replacement_socket,
            provider=_Provider("caller-participant"),
        )

        gate.release.set()
        assert await asyncio.wait_for(check_task, timeout=1) is False
        assert replacement_socket.closed == []
    finally:
        gate.release.set()
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
    await harness.lifecycle.aclose()
