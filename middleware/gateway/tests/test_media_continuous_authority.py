from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest

from companion_gateway.access.errors import AccessError
from companion_gateway.calls.models import CallLifecycleSettings, CallRecord, ProviderBindingRecord
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.models import MediaHello
from companion_gateway.media.registry import (
    MediaRegistration,
    MediaSessionKey,
    MediaSessionRegistry,
)
from companion_gateway.media.service import (
    MEDIA_AUTHORITY_CHECK_SECONDS,
    MediaAuthorityObservation,
    MediaConnectionContext,
    MediaError,
    MediaService,
)

NOW = datetime(2026, 8, 29, 20, 0, tzinfo=UTC)
CALL_ID = "call-00000001"
TOKEN_DIGEST = "a" * 64


class _Clock:
    def __init__(self) -> None:
        self.current = NOW

    def __call__(self) -> datetime:
        return self.current


@dataclass
class _Socket:
    closed: list[int] = field(default_factory=list)
    controls: list[dict[str, object]] = field(default_factory=list)

    async def send_bytes(self, value: bytes) -> None:
        del value

    async def send_json(self, value: dict[str, object]) -> None:
        self.controls.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.closed.append(code)


@dataclass
class _Provider:
    started: bool = False
    closed: int = 0

    async def start(self) -> None:
        self.started = True

    async def send_audio(self, value: bytes) -> None:
        del value

    async def close(self) -> None:
        self.closed += 1


class _BlockingProvider(_Provider):
    def __init__(self) -> None:
        super().__init__()
        self.start_entered = asyncio.Event()
        self.start_release = asyncio.Event()

    async def start(self) -> None:
        self.start_entered.set()
        await self.start_release.wait()
        self.started = True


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


class _Access:
    def __init__(self) -> None:
        self.lease_expires_at = NOW + timedelta(seconds=30)
        self.continuous_error: Exception | None = None
        self.continuous_calls: list[dict[str, object]] = []
        self.continuous_gate: _BlockingGate | None = None

    def _state(self, controller_id: str = "caller-controller") -> object:
        role = "agent" if controller_id == "agent-controller" else "caller"
        return SimpleNamespace(
            session=SimpleNamespace(
                id=f"{role}-session-0001",
                role=role,
                token_digest=TOKEN_DIGEST,
                active_call_id=CALL_ID,
            ),
            controller=SimpleNamespace(lease_expires_at=self.lease_expires_at),
        )

    def require_controller(self, *args: object, **kwargs: object) -> object:
        del args
        return self._state(str(kwargs["controller_id"]))

    def require_continuous_controller(self, **values: object) -> object:
        self.continuous_calls.append(values)
        if self.continuous_gate is not None:
            self.continuous_gate.wait()
        if self.continuous_error is not None:
            raise self.continuous_error
        return self._state(str(values["controller_id"]))


class _Repository:
    def __init__(self) -> None:
        self.generation = 0
        self.call: CallRecord | None = None

    def prepare_media(self, **values: object) -> None:
        del values

    def open_media_generation(self, **values: object) -> int:
        self.generation += 1
        assert self.call is not None
        role = str(values["role"])
        participant = (
            self.call.media_readiness.caller if role == "caller" else self.call.media_readiness.agent
        )
        participant.generation = self.generation
        participant.ready = False
        return self.generation

    def mark_media_ready(self, **values: object) -> None:
        assert self.call is not None
        role = str(values["role"])
        participant = (
            self.call.media_readiness.caller if role == "caller" else self.call.media_readiness.agent
        )
        participant.ready = True

    def disconnect_media_generation(self, **values: object) -> None:
        del values


class _CallService:
    def __init__(self, repository: _Repository) -> None:
        self.settings = CallLifecycleSettings(
            namespace="demo",
            room_slug="demo-room",
            room_generation=1,
        )
        self.repository = repository
        self.call = _call()
        self.repository.call = self.call
        self.media_lifecycle: MediaLifecycleCoordinator | None = None
        self.failures: list[tuple[str, str, str]] = []
        self.skip_media_cleanup = False
        self.get_call_gate: _BlockingGate | None = None
        self.get_call_calls = 0

    def get_call(self, call_id: str) -> CallRecord | None:
        self.get_call_calls += 1
        if self.get_call_gate is not None:
            self.get_call_gate.wait()
        return self.call if call_id == self.call.id else None

    def fail_call(self, *, call_id: str, failure_code: str, idempotency_key: str) -> CallRecord:
        self.failures.append((call_id, failure_code, idempotency_key))
        assert self.media_lifecycle is not None
        if not self.skip_media_cleanup:
            self.media_lifecycle.cleanup(call_id=call_id, terminal_state="failed")
        return self.call


def _call() -> CallRecord:
    conversation_name = "projects/demo-project/locations/us/conversations/provider-call-0001"
    return CallRecord(
        id=CALL_ID,
        room_slug="demo-room",
        room_generation=1,
        caller_session_id="caller-session-0001",
        agent_session_id="agent-session-0001",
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
        created_at=NOW - timedelta(seconds=20),
        accepted_at=NOW,
        updated_at=NOW,
    )


def _hello(role: str = "caller") -> MediaHello:
    controller_id = f"{role}-controller"
    return MediaHello.model_validate(
        {
            "schemaVersion": "media_protocol_v1",
            "controllerId": controller_id,
            "controllerEpoch": 1,
            "mediaSessionId": f"{role}-media-0000001",
            "clientVersion": "0.1.0",
            "lastSequence": 0,
        }
    )


@dataclass
class _Harness:
    service: MediaService
    registry: MediaSessionRegistry
    lifecycle: MediaLifecycleCoordinator
    access: _Access
    calls: _CallService
    clock: _Clock
    providers: list[_Provider]
    observations: list[MediaAuthorityObservation]


async def _harness() -> _Harness:
    registry = MediaSessionRegistry(max_pending_handshakes=2)
    lifecycle = MediaLifecycleCoordinator(registry=registry)
    repository = _Repository()
    calls = _CallService(repository)
    calls.media_lifecycle = lifecycle
    access = _Access()
    clock = _Clock()
    providers: list[_Provider] = []
    observations: list[MediaAuthorityObservation] = []

    def provider_factory(*args: Any) -> _Provider:
        del args
        provider = _Provider()
        providers.append(provider)
        return provider

    service = MediaService(
        access_service=access,  # type: ignore[arg-type]
        call_service=calls,  # type: ignore[arg-type]
        registry=registry,
        lifecycle=lifecycle,
        allowed_origins={"https://console.example.com"},
        provider_stream_factory=provider_factory,
        clock=clock,
        max_call_seconds=60,
        observe=observations.append,
    )
    lifecycle.bind_runtime(service)
    await lifecycle.start()
    return _Harness(service, registry, lifecycle, access, calls, clock, providers, observations)


async def _connect(
    harness: _Harness,
    socket: _Socket | None = None,
    *,
    role: str = "caller",
) -> tuple[MediaConnectionContext, _Socket]:
    resolved_socket = socket or _Socket()
    context = await harness.service.connect(
        cookie_value="signed-cookie",
        call_id=CALL_ID,
        origin="https://console.example.com",
        source_address="127.0.0.1",
        hello=_hello(role),
        socket=resolved_socket,
    )
    return context, resolved_socket


@pytest.mark.asyncio
async def test_same_controller_renewal_extends_existing_generation_without_reconnect() -> None:
    harness = await _harness()
    context, socket = await _connect(harness)
    original_generation = context.generation
    harness.access.lease_expires_at = NOW + timedelta(seconds=90)
    harness.clock.current = NOW + timedelta(seconds=29)

    assert await harness.service.enforce_live_authority(context) is True

    registration = harness.registry.registration(context.key)
    assert registration is not None
    assert registration.generation == original_generation
    assert registration.lease_expires_at == NOW + timedelta(seconds=90)
    assert context.lease_expires_at == NOW + timedelta(seconds=90)
    assert socket.closed == []
    assert TOKEN_DIGEST not in repr(context)
    assert harness.access.continuous_calls[-1] == {
        "session_id": "caller-session-0001",
        "token_digest": TOKEN_DIGEST,
        "controller_id": "caller-controller",
        "controller_epoch": 1,
        "conversation_id": CALL_ID,
    }
    await harness.service.disconnect(context)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("durable_change", ["generation_replaced", "call_ended"])
async def test_durable_call_or_generation_change_revokes_live_media(
    durable_change: str,
) -> None:
    harness = await _harness()
    context, socket = await _connect(harness)
    if durable_change == "generation_replaced":
        harness.calls.call.media_readiness.caller.generation += 1
    else:
        harness.calls.call.state = "complete"

    assert await harness.service.enforce_live_authority(context) is False

    assert harness.registry.active_count == 0
    assert socket.closed == [4409]
    assert harness.observations[-1].reason == "authority_revoked"
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("CONTROLLER_LEASE_EXPIRED", "authority_expired"),
        ("CONTROLLER_TAKEN_OVER", "authority_takeover"),
        ("MEDIA_AUTHORITY_REVOKED", "authority_revoked"),
    ],
)
async def test_durable_authority_loss_closes_generation_with_private_observation(
    code: str,
    reason: str,
) -> None:
    harness = await _harness()
    context, socket = await _connect(harness)
    harness.access.continuous_error = AccessError(409, code, "Private durable authority failure.")

    assert await harness.service.enforce_live_authority(context) is False

    assert harness.registry.active_count == 0
    assert socket.closed == [4409]
    assert harness.providers[0].closed == 1
    observation = harness.observations[-1]
    assert observation == MediaAuthorityObservation(outcome="closed", reason=reason)
    assert CALL_ID not in repr(observation)
    assert "caller-session" not in repr(observation)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_durable_authority_store_failure_fails_closed_without_details() -> None:
    harness = await _harness()
    context, socket = await _connect(harness)
    harness.access.continuous_error = RuntimeError(f"private store failure for {CALL_ID}")

    assert await harness.service.enforce_live_authority(context) is False

    assert harness.registry.active_count == 0
    assert socket.closed == [4409]
    observation = harness.observations[-1]
    assert observation == MediaAuthorityObservation(
        outcome="closed",
        reason="authority_revoked",
    )
    assert CALL_ID not in repr(observation)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_authority_guard_uses_explicit_one_second_maximum_stale_window() -> None:
    harness = await _harness()
    delays: list[float] = []

    async def revoke_after_one_check(delay: float) -> None:
        delays.append(delay)
        harness.access.continuous_error = AccessError(
            409,
            "CONTROLLER_TAKEN_OVER",
            "Private durable authority failure.",
        )
        await asyncio.sleep(0)

    harness.service.sleep = revoke_after_one_check
    _context, socket = await _connect(harness)

    for _ in range(50):
        if socket.closed:
            break
        await asyncio.sleep(0.005)

    assert delays
    assert 0 < delays[0] <= MEDIA_AUTHORITY_CHECK_SECONDS == 1.0
    assert socket.closed == [4409]
    assert harness.service.lease_task_count == 0
    assert harness.service.duration_task_count == 0
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_duration_guard_uses_accepted_time_and_cannot_cancel_its_own_cleanup() -> None:
    harness = await _harness()
    release_guards = asyncio.Event()
    guards_waiting = 0

    async def wait_for_deadline(delay: float) -> None:
        nonlocal guards_waiting
        assert 0 < delay <= MEDIA_AUTHORITY_CHECK_SECONDS
        guards_waiting += 1
        await release_guards.wait()

    harness.service.sleep = wait_for_deadline
    caller_context, caller_socket = await _connect(harness)
    _agent_context, agent_socket = await _connect(harness, role="agent")
    assert caller_context.call_deadline == NOW + timedelta(seconds=60)
    for _ in range(10):
        if guards_waiting == 2:
            break
        await asyncio.sleep(0)
    assert guards_waiting == 2

    duration_dispatched = asyncio.Event()
    dispatch_tasks: list[asyncio.Task[None]] = []
    original_dispatch = harness.service._dispatch_duration_failure

    async def observe_duration_dispatch(call_id: str) -> None:
        current = asyncio.current_task()
        assert current is not None
        dispatch_tasks.append(current)
        assert current not in harness.service._lease_tasks.values()
        try:
            await original_dispatch(call_id)
        finally:
            duration_dispatched.set()

    harness.service._dispatch_duration_failure = observe_duration_dispatch  # type: ignore[method-assign]
    harness.clock.current = NOW + timedelta(seconds=60)
    release_guards.set()

    await asyncio.wait_for(duration_dispatched.wait(), timeout=1)
    for _ in range(10):
        if harness.service.duration_task_count == 0:
            break
        await asyncio.sleep(0)

    assert harness.calls.failures == [
        (CALL_ID, "CALL_DURATION_EXCEEDED", "media-duration-limit"),
    ]
    assert len(dispatch_tasks) == 1
    assert harness.registry.active_count == 0
    assert caller_socket.closed == [1000]
    assert agent_socket.closed == [1000]
    assert harness.providers[0].closed == 1
    assert harness.providers[1].closed == 1
    assert harness.service.lease_task_count == 0
    assert harness.service.duration_task_count == 0
    assert harness.observations[-1] == MediaAuthorityObservation(
        outcome="closed",
        reason="duration_exceeded",
    )
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_duration_guard_closes_both_local_legs_when_composed_cleanup_is_unavailable() -> None:
    harness = await _harness()
    caller_context, caller_socket = await _connect(harness)
    _agent_context, agent_socket = await _connect(harness, role="agent")
    harness.calls.skip_media_cleanup = True
    harness.clock.current = NOW + timedelta(seconds=60)

    assert await harness.service.enforce_live_authority(caller_context) is False

    assert harness.registry.active_count == 0
    assert caller_socket.closed
    assert agent_socket.closed
    assert harness.providers[0].closed == 1
    assert harness.providers[1].closed == 1
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_cancelled_duration_waiter_does_not_leak_the_shielded_dispatch_task() -> None:
    harness = await _harness()
    dispatch_started = asyncio.Event()
    release_dispatch = asyncio.Event()

    async def blocked_dispatch(call_id: str) -> None:
        assert call_id == CALL_ID
        dispatch_started.set()
        await release_dispatch.wait()

    harness.service._dispatch_duration_failure = blocked_dispatch  # type: ignore[method-assign]
    waiter = asyncio.create_task(harness.service._fail_duration(CALL_ID))
    await dispatch_started.wait()
    waiter.cancel()
    with pytest.raises(asyncio.CancelledError):
        await waiter
    assert harness.service.duration_task_count == 1

    release_dispatch.set()
    for _ in range(10):
        if harness.service.duration_task_count == 0:
            break
        await asyncio.sleep(0)

    assert harness.service.duration_task_count == 0
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_pending_exhaustion_is_observed_without_connection_identifiers() -> None:
    harness = await _harness()
    assert await harness.service.claim_handshake() is True
    assert await harness.service.claim_handshake() is True

    assert await harness.service.claim_handshake() is False

    observation = harness.observations[-1]
    assert observation == MediaAuthorityObservation(
        outcome="rejected",
        reason="pending_exhausted",
    )
    assert CALL_ID not in repr(observation)
    await harness.service.release_handshake()
    await harness.service.release_handshake()
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_takeover_during_provider_start_is_fenced_before_media_becomes_ready() -> None:
    harness = await _harness()
    blocking = _BlockingProvider()

    def provider_factory(*args: Any) -> _BlockingProvider:
        del args
        harness.providers.append(blocking)
        return blocking

    harness.service.provider_stream_factory = provider_factory
    socket = _Socket()
    connecting = asyncio.create_task(_connect(harness, socket))
    await blocking.start_entered.wait()
    harness.access.continuous_error = AccessError(
        409,
        "CONTROLLER_TAKEN_OVER",
        "Private durable authority failure.",
    )
    blocking.start_release.set()

    with pytest.raises(MediaError):
        await connecting

    assert harness.registry.active_count == 0
    assert blocking.closed == 1
    assert socket.closed == [4409]
    assert harness.observations[-1].reason == "authority_takeover"
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_connect_cancellation_releases_role_claim_and_provider_stream() -> None:
    harness = await _harness()
    blocking = _BlockingProvider()

    def provider_factory(*args: Any) -> _BlockingProvider:
        del args
        harness.providers.append(blocking)
        return blocking

    harness.service.provider_stream_factory = provider_factory
    connecting = asyncio.create_task(_connect(harness))
    await blocking.start_entered.wait()

    connecting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await connecting

    assert harness.registry.active_count == 0
    assert blocking.closed == 1
    key = MediaSessionKey(call_id=CALL_ID, role="caller")
    assert await harness.registry.claim(key) is True
    await harness.registry.release_claim(key)
    assert harness.service.lease_task_count == 0
    await harness.lifecycle.aclose()


async def _assert_off_loop_read_rechecks_generation(
    harness: _Harness,
    context: MediaConnectionContext,
    gate: _BlockingGate,
) -> None:
    """Shared proof for REQ 26.

    The guarded durable read must not block the event loop, and its result
    must be refused once this generation's media socket is replaced while
    the read is still pending (a stale read cannot authorize it).
    """

    heartbeats = 0

    async def heartbeat() -> None:
        nonlocal heartbeats
        while True:
            heartbeats += 1
            await asyncio.sleep(0.01)

    heartbeat_task = asyncio.create_task(heartbeat())
    check_task = asyncio.create_task(harness.service.enforce_live_authority(context))
    try:
        assert await asyncio.to_thread(gate.entered.wait, 1), "the guarded read never started"
        ticks_before = heartbeats
        await asyncio.sleep(0.05)
        assert heartbeats > ticks_before, "the event loop stalled while the read was in flight"
        assert check_task.done() is False

        # A new connection replaces this one under the same key while the
        # read is still pending, as a fresh media socket would on reconnect.
        replacement_socket = _Socket()
        await harness.registry.install(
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
            provider=_Provider(),
        )

        gate.release.set()
        result = await asyncio.wait_for(check_task, timeout=1)

        assert result is False
        replacement = harness.registry.registration(context.key)
        assert replacement is not None
        assert replacement.generation == context.generation + 1
        assert replacement_socket.closed == []
    finally:
        gate.release.set()
        heartbeat_task.cancel()
        try:
            await heartbeat_task
        except asyncio.CancelledError:
            pass


@pytest.mark.asyncio
async def test_continuous_controller_read_runs_off_loop_and_stale_result_is_refused() -> None:
    harness = await _harness()
    context, _socket = await _connect(harness)
    gate = _BlockingGate()
    harness.access.continuous_gate = gate

    await _assert_off_loop_read_rechecks_generation(harness, context, gate)
    await harness.lifecycle.aclose()


@pytest.mark.asyncio
async def test_call_state_read_runs_off_loop_and_stale_result_is_refused() -> None:
    harness = await _harness()
    context, _socket = await _connect(harness)
    gate = _BlockingGate()
    harness.calls.get_call_gate = gate

    await _assert_off_loop_read_rechecks_generation(harness, context, gate)
    await harness.lifecycle.aclose()
