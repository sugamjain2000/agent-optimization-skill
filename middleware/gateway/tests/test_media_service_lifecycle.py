from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from companion_gateway.calls.models import (
    CallLifecycleError,
    CallLifecycleSettings,
    CallRecord,
    ProviderBindingRecord,
)
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.models import MediaHello
from companion_gateway.media.provider_stream import BidiRecognition, NormalizedBidiResponse
from companion_gateway.media.registry import (
    MediaRegistration,
    MediaSessionKey,
    MediaSessionRegistry,
)
from companion_gateway.media.service import MediaError, MediaService

NOW = datetime(2026, 8, 29, 18, 0, tzinfo=UTC)
CALL_ID = "call-00000001"


@dataclass
class _Socket:
    controls: list[dict[str, object]] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)

    async def send_bytes(self, value: bytes) -> None:
        del value

    async def send_json(self, value: dict[str, object]) -> None:
        self.controls.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.closed.append(code)


@dataclass
class _Provider:
    fail_start: bool = False
    started: bool = False
    closed: int = 0
    final_sample_indices: list[int] = field(default_factory=list)

    async def start(self) -> None:
        if self.fail_start:
            raise RuntimeError("synthetic provider start failure")
        self.started = True

    async def send_audio(self, value: bytes) -> None:
        del value

    async def close(self) -> None:
        self.closed += 1

    def note_final_sample_index(self, sample_index: int) -> None:
        self.final_sample_indices.append(sample_index)


class _Repository:
    def __init__(self) -> None:
        self.generation = 0
        self.fail_ready = False
        self.fail_disconnect = False
        self.call = _call()

    def prepare_media(self, **values: object) -> None:
        del values

    def open_media_generation(self, **values: object) -> int:
        self.generation += 1
        role = str(values["role"])
        participant = (
            self.call.media_readiness.caller if role == "caller" else self.call.media_readiness.agent
        )
        participant.generation = self.generation
        participant.ready = False
        return self.generation

    def mark_media_ready(self, **values: object) -> None:
        if self.fail_ready:
            raise CallLifecycleError(409, "LIFECYCLE_STATE_CONFLICT", "Call state is unavailable.")
        role = str(values["role"])
        participant = (
            self.call.media_readiness.caller if role == "caller" else self.call.media_readiness.agent
        )
        participant.ready = True

    def disconnect_media_generation(self, **values: object) -> None:
        del values
        if self.fail_disconnect:
            raise CallLifecycleError(503, "CALL_STATE_UNAVAILABLE", "Call state is unavailable.")


class _BlockingGate:
    """A synchronous rendezvous a test can hold open from the main thread.

    ``asyncio.to_thread`` runs the guarded call on a real worker thread, so
    blocking here with ``threading.Event`` (never ``asyncio``) proves the
    event loop stays free to run other coroutines while the call is pending.
    A bounded wait keeps a still-buggy synchronous call from hanging a test.
    """

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def wait(self) -> None:
        self.entered.set()
        self.release.wait(timeout=1)


class _GetCall:
    """Stand-in for ``CallLifecycleService.get_call`` that a test can gate."""

    def __init__(self, repository: _Repository) -> None:
        self._repository = repository
        self.gate: _BlockingGate | None = None
        self.calls = 0

    def __call__(self, call_id: str) -> CallRecord | None:
        self.calls += 1
        if self.gate is not None:
            self.gate.wait()
        return self._repository.call if call_id == self._repository.call.id else None


class _Access:
    @staticmethod
    def _state() -> object:
        return SimpleNamespace(
            session=SimpleNamespace(
                role="caller",
                id="caller-session-0001",
                token_digest="a" * 64,
            ),
            controller=SimpleNamespace(lease_expires_at=NOW + timedelta(seconds=30)),
        )

    def require_controller(self, *args: object, **kwargs: object) -> object:
        del args, kwargs
        return self._state()

    def require_continuous_controller(self, **values: object) -> object:
        del values
        return self._state()


@dataclass
class _ProviderEvents:
    calls: list[dict[str, object]] = field(default_factory=list)
    socket: _Socket | None = None
    control_counts: list[int] = field(default_factory=list)
    fail_ingest: bool = False

    async def ingest(self, **values: object) -> str:
        self.calls.append(values)
        self.control_counts.append(len(self.socket.controls) if self.socket is not None else -1)
        if self.fail_ingest:
            raise RuntimeError("synthetic durable ingress failure")
        return "voice-transcript-server-canonical"


def _call() -> CallRecord:
    conversation_name = "projects/demo-project/locations/us/conversations/provider-call-0001"
    return CallRecord(
        id=CALL_ID,
        room_slug="demo-room",
        room_generation=1,
        caller_session_id="caller-session-0001",
        agent_session_id="agent-session-00001",
        modality="voice",
        state="connecting",
        pair_binding_state="ready",
        provider_setup_state="ready",
        provider_binding=ProviderBindingRecord(
            conversation_id="provider-call-0001",
            conversation_name=conversation_name,
            caller_participant_id="caller-participant",
            caller_participant_name=f"{conversation_name}/participants/caller-participant",
            agent_participant_id="agent-participant",
            agent_participant_name=f"{conversation_name}/participants/agent-participant",
        ),
        media_readiness_state="not_ready",
        media_setup_started=True,
        offer_expires_at=NOW + timedelta(seconds=30),
        created_at=NOW,
        accepted_at=NOW,
        updated_at=NOW,
    )


def _hello() -> MediaHello:
    return MediaHello.model_validate(
        {
            "schemaVersion": "media_protocol_v1",
            "controllerId": "caller-controller",
            "controllerEpoch": 1,
            "mediaSessionId": "caller-media-0001",
            "clientVersion": "0.1.0",
            "lastSequence": 0,
        }
    )


async def _service(
    repository: _Repository,
    providers: list[_Provider],
    *,
    fail_start: bool = False,
    provider_events: _ProviderEvents | None = None,
) -> tuple[MediaService, MediaSessionRegistry, MediaLifecycleCoordinator]:
    registry = MediaSessionRegistry()
    lifecycle = MediaLifecycleCoordinator(registry=registry)
    call_service = SimpleNamespace(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="demo-room",
            room_generation=1,
        ),
        repository=repository,
        get_call=_GetCall(repository),
    )

    def provider_factory(*args: Any) -> _Provider:
        del args
        provider = _Provider(fail_start=fail_start)
        providers.append(provider)
        return provider

    service = MediaService(
        access_service=_Access(),  # type: ignore[arg-type]
        call_service=call_service,  # type: ignore[arg-type]
        registry=registry,
        lifecycle=lifecycle,
        provider_events=provider_events,  # type: ignore[arg-type]
        allowed_origins={"https://console.example.com"},
        provider_stream_factory=provider_factory,
        clock=lambda: NOW,
    )
    lifecycle.bind_runtime(service)
    await lifecycle.start()
    return service, registry, lifecycle


@pytest.mark.asyncio
async def test_final_provider_response_uses_server_bound_bidi_adapter_before_control() -> None:
    repository = _Repository()
    providers: list[_Provider] = []
    provider_events = _ProviderEvents()
    service, _registry, lifecycle = await _service(
        repository,
        providers,
        provider_events=provider_events,
    )
    socket = _Socket()
    provider_events.socket = socket
    context = await service.connect(
        cookie_value="signed-cookie",
        call_id=CALL_ID,
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=socket,
    )
    response = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="A durable final.",
            is_final=True,
            speech_end_offset_seconds=1.0,
            speech_end_offset_sample_index=16_000,
        )
    )
    controls_before_response = len(socket.controls)

    await service._ingest_provider_response(context, response)

    assert provider_events.calls == [
        {
            "application_conversation_id": CALL_ID,
            "provider_conversation_name": (
                "projects/demo-project/locations/us/conversations/provider-call-0001"
            ),
            "participant_role": "caller",
            "response": response,
        }
    ]
    assert provider_events.control_counts == [controls_before_response]
    assert socket.controls[-1]["type"] == "transcript.provisional-final"
    transcript_id = socket.controls[-1]["transcriptId"]
    assert isinstance(transcript_id, str)
    assert transcript_id == "voice-transcript-server-canonical"
    assert providers[0].final_sample_indices == [16_000]
    await service.disconnect(context)
    await lifecycle.aclose()


@pytest.mark.asyncio
async def test_failed_durable_final_does_not_acknowledge_provider_overlap() -> None:
    repository = _Repository()
    providers: list[_Provider] = []
    provider_events = _ProviderEvents(fail_ingest=True)
    service, _registry, lifecycle = await _service(
        repository,
        providers,
        provider_events=provider_events,
    )
    socket = _Socket()
    provider_events.socket = socket
    context = await service.connect(
        cookie_value="signed-cookie",
        call_id=CALL_ID,
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=socket,
    )
    response = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="This final must remain replayable.",
            is_final=True,
            speech_end_offset_seconds=1.0,
            speech_end_offset_sample_index=16_000,
        )
    )
    controls_before_response = list(socket.controls)

    with pytest.raises(RuntimeError, match="synthetic durable ingress failure"):
        await service._ingest_provider_response(context, response)

    assert providers[0].final_sample_indices == []
    assert socket.controls == controls_before_response
    await service.disconnect(context)
    await lifecycle.aclose()


@pytest.mark.asyncio
async def test_disconnect_persistence_failure_still_closes_local_media_and_lease_guard() -> None:
    repository = _Repository()
    providers: list[_Provider] = []
    service, registry, lifecycle = await _service(repository, providers)
    socket = _Socket()
    context = await service.connect(
        cookie_value="signed-cookie",
        call_id=CALL_ID,
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=socket,
    )
    repository.fail_disconnect = True

    with pytest.raises(MediaError) as failed:
        await service.disconnect(context)

    assert failed.value.code == "CALL_STATE_UNAVAILABLE"
    assert registry.active_count == 0
    assert providers[0].closed == 1
    assert socket.closed == [1000]
    assert service._lease_tasks == {}
    await lifecycle.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_point", ["provider_start", "durable_ready"])
async def test_connect_failure_after_generation_never_strands_provider_or_registry(
    failure_point: str,
) -> None:
    repository = _Repository()
    repository.fail_ready = failure_point == "durable_ready"
    providers: list[_Provider] = []
    service, registry, lifecycle = await _service(
        repository,
        providers,
        fail_start=failure_point == "provider_start",
    )

    with pytest.raises((CallLifecycleError, RuntimeError)):
        await service.connect(
            cookie_value="signed-cookie",
            call_id=CALL_ID,
            origin="https://console.example.com",
            source_address="127.0.0.1",
            hello=_hello(),
            socket=_Socket(),
        )

    assert repository.generation == 1
    assert registry.active_count == 0
    assert providers[0].closed == 1
    assert service._lease_tasks == {}
    key = MediaSessionKey(call_id=CALL_ID, role="caller")
    assert await registry.claim(key)
    await registry.release_claim(key)
    await lifecycle.aclose()


@pytest.mark.asyncio
async def test_interim_response_call_read_runs_off_loop_and_stale_result_is_refused() -> None:
    """REQ 26: interim provider output also reads the call off the loop, and

    a result that returns after this generation's socket was replaced must
    be refused rather than delivered to the (no longer current) sockets.
    """

    repository = _Repository()
    providers: list[_Provider] = []
    service, registry, lifecycle = await _service(repository, providers)
    socket = _Socket()
    context = await service.connect(
        cookie_value="signed-cookie",
        call_id=CALL_ID,
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(),
        socket=socket,
    )
    gate = _BlockingGate()
    service.call_service.get_call.gate = gate  # type: ignore[attr-defined]
    interim = NormalizedBidiResponse(
        recognition=BidiRecognition(
            text="An interim fragment.",
            is_final=False,
            speech_end_offset_seconds=1.0,
            speech_end_offset_sample_index=16_000,
        )
    )

    heartbeats = 0

    async def heartbeat() -> None:
        nonlocal heartbeats
        while True:
            heartbeats += 1
            await asyncio.sleep(0.01)

    heartbeat_task = asyncio.create_task(heartbeat())
    response_task = asyncio.create_task(service._ingest_provider_response(context, interim))
    try:
        assert await asyncio.to_thread(gate.entered.wait, 1), "the guarded read never started"
        ticks_before = heartbeats
        await asyncio.sleep(0.05)
        assert heartbeats > ticks_before, "the event loop stalled while the call read was in flight"
        assert response_task.done() is False

        # A new connection replaces this one under the same key while the
        # read is still pending, as a fresh media socket would on reconnect.
        replacement_socket = _Socket()
        await registry.install(
            MediaRegistration(
                key=context.key,
                participant_session_id=context.participant_session_id,
                controller_id=context.controller_id,
                controller_epoch=context.controller_epoch,
                generation=context.generation + 1,
                lease_expires_at=NOW + timedelta(seconds=30),
                muted=False,
            ),
            socket=replacement_socket,
            provider=providers[0],
        )

        gate.release.set()
        await asyncio.wait_for(response_task, timeout=1)

        # The stale generation must not have delivered the interim control
        # to either the (already replaced) old socket or the new one.
        assert socket.controls == []
        assert replacement_socket.controls == []
    finally:
        gate.release.set()
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass
        await lifecycle.aclose()
