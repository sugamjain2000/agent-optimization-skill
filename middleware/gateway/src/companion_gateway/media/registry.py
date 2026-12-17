"""Process-local media sockets and bounded writer queues."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Literal, Protocol

from companion_gateway.media.models import (
    MAX_PCM_PAYLOAD_BYTES,
    MAX_SAFE_ROUTE_SEQUENCE,
    PCM_BYTES_PER_SECOND,
    validate_pcm_frame,
)

MediaRole = Literal["caller", "agent"]
MediaRoutingMode = Literal["paired", "presenter"]
PROVIDER_REGISTRY_QUEUE_BYTES = PCM_BYTES_PER_SECOND - MAX_PCM_PAYLOAD_BYTES
TERMINAL_MEDIA_DRAIN_SECONDS = 1.0
PRESENTER_CONTROLS_PER_SECOND = 20
PRESENTER_PROVIDER_SEND_SECONDS = 0.5
PRESENTER_STATE_SEND_SECONDS = 0.25
PRESENTER_CONTROL_SEND_SECONDS = 0.25
PRESENTER_EXTERNAL_CLOSE_SECONDS = 0.25
MEDIA_SHED_LOG_SECONDS = 5.0

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class PcmShed:
    """Content-free account of queued audio dropped under pressure."""

    frames: int = 0
    pcm_bytes: int = 0


class MediaBackpressure(RuntimeError):
    """A bounded writer queue cannot accept another complete PCM frame."""


class MediaRateExceeded(MediaBackpressure):
    """A publisher sent more PCM duration than real time plus the burst."""


class StaleMediaGeneration(RuntimeError):
    """The publisher is no longer the current, live, unmuted generation."""


class PresenterMediaSessionMismatch(RuntimeError):
    """Presenter role legs did not prove one shared browser media session."""


class PresenterMediaRouteConflict(RuntimeError):
    """One route sequence was reused for a different presenter intent."""


class MediaSocket(Protocol):
    async def send_bytes(self, value: bytes) -> None: ...

    async def send_json(self, value: dict[str, object]) -> None: ...

    async def close(self, code: int = 1000, reason: str | None = None) -> None: ...


class ProviderAudioStream(Protocol):
    async def send_audio(self, value: bytes) -> None: ...

    async def close(self) -> None: ...


class BoundedPcmQueue:
    def __init__(self, *, max_pcm_bytes: int) -> None:
        self.max_pcm_bytes = max_pcm_bytes
        self._queued_bytes = 0
        self._queue: asyncio.Queue[bytes] = asyncio.Queue()

    @property
    def queued_bytes(self) -> int:
        return self._queued_bytes

    def can_accept(self, value: bytes) -> bool:
        return self._queued_bytes + len(value) <= self.max_pcm_bytes

    def put_nowait(self, value: bytes) -> None:
        if not self.can_accept(value):
            raise MediaBackpressure("PCM writer queue is full")
        self._queue.put_nowait(value)
        self._queued_bytes += len(value)

    def shed_to_fit(self, value: bytes) -> PcmShed:
        """Drop the oldest queued frames until ``value`` fits, then report it.

        Queue pressure never raises here: the newest frame always wins and the
        dropped amount comes back for recording. A value larger than the whole
        queue still cannot be admitted; ``put_nowait`` keeps rejecting it.
        """

        frames = 0
        pcm_bytes = 0
        while self._queued_bytes + len(value) > self.max_pcm_bytes:
            try:
                dropped = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._queued_bytes -= len(dropped)
            self._queue.task_done()
            frames += 1
            pcm_bytes += len(dropped)
        return PcmShed(frames=frames, pcm_bytes=pcm_bytes)

    async def get(self) -> bytes:
        value = await self._queue.get()
        self._queued_bytes -= len(value)
        return value

    def task_done(self) -> None:
        self._queue.task_done()

    async def join(self) -> None:
        await self._queue.join()

    def clear(self) -> None:
        while True:
            try:
                value = self._queue.get_nowait()
            except asyncio.QueueEmpty:
                return
            self._queued_bytes -= len(value)
            self._queue.task_done()


@dataclass(frozen=True, slots=True)
class MediaSessionKey:
    call_id: str
    role: MediaRole

    def peer(self) -> MediaSessionKey:
        return MediaSessionKey(
            self.call_id,
            "agent" if self.role == "caller" else "caller",
        )


@dataclass(frozen=True, slots=True)
class MediaRegistration:
    key: MediaSessionKey
    participant_session_id: str
    controller_id: str
    controller_epoch: int
    generation: int
    lease_expires_at: datetime
    muted: bool
    routing_mode: MediaRoutingMode = "paired"
    media_session_id: str | None = None


@dataclass(frozen=True, slots=True)
class PresenterMediaRouteState:
    media_session_id: str
    participant_session_id: str = ""
    controller_id: str = ""
    controller_epoch: int = 0
    route_sequence: int = 0
    active_role: MediaRole | None = None
    last_command_role: MediaRole | None = None
    last_command_active: bool | None = None


@dataclass(slots=True)
class _PresenterMediaBudget:
    audio_tokens: float = float(PCM_BYTES_PER_SECOND)
    audio_refilled_at: datetime | None = None
    control_tokens: float = float(PRESENTER_CONTROLS_PER_SECOND)
    control_refilled_at: datetime | None = None


@dataclass(slots=True)
class _LiveSession:
    registration: MediaRegistration
    socket: MediaSocket
    provider: ProviderAudioStream
    provider_queue: BoundedPcmQueue
    provider_route_sequences: deque[int]
    peer_queue: BoundedPcmQueue
    provider_writer: asyncio.Task[None] | None = None
    peer_writer: asyncio.Task[None] | None = None
    accepting: bool = True
    closed: bool = False
    audio_bytes_received: int = 0
    provider_shed_frames: int = 0
    provider_shed_bytes: int = 0
    peer_shed_frames: int = 0
    peer_shed_bytes: int = 0
    shed_logged_at: dict[str, datetime] = field(default_factory=dict)
    opened_at: datetime | None = None
    on_provider_failure: Callable[[Exception], Awaitable[None]] | None = None
    on_peer_failure: Callable[[Exception], Awaitable[None]] | None = None


class MediaSessionRegistry:
    def __init__(self, *, max_pending_handshakes: int = 16) -> None:
        if not 1 <= max_pending_handshakes <= 256:
            raise ValueError("pending media handshake limit is invalid")
        self._sessions: dict[MediaSessionKey, _LiveSession] = {}
        self._pending: set[MediaSessionKey] = set()
        self._presenter_pending: dict[MediaSessionKey, str] = {}
        self._presenter_routes: dict[str, PresenterMediaRouteState] = {}
        self._presenter_budgets: dict[str, _PresenterMediaBudget] = {}
        self._presenter_route_locks: dict[str, asyncio.Lock] = {}
        self._max_pending_handshakes = max_pending_handshakes
        self._pending_handshakes = 0
        self._lock = asyncio.Lock()

    def has(self, key: MediaSessionKey) -> bool:
        session = self._sessions.get(key)
        return bool(session and not session.closed)

    def registration(self, key: MediaSessionKey) -> MediaRegistration | None:
        session = self._sessions.get(key)
        return session.registration if session and not session.closed else None

    def provider_stream(self, key: MediaSessionKey) -> ProviderAudioStream | None:
        session = self._sessions.get(key)
        return session.provider if session and not session.closed else None

    async def inject_provider_pcm(
        self,
        key: MediaSessionKey,
        pcm_16k: bytes,
        *,
        frame_bytes: int = 3_200,
        silence_frames: int = 8,
        pace_seconds: float = 0.0,
    ) -> int:
        """Stream synthesized 16kHz PCM frames + trailing silence into an active leg's provider stream."""
        session = self._sessions.get(key)
        if session is None or session.closed or not session.accepting:
            return 0
        total = 0
        chunks: list[bytes] = []
        for idx in range(0, len(pcm_16k), frame_bytes):
            raw_chunk = pcm_16k[idx : idx + frame_bytes]
            if not raw_chunk:
                continue
            if len(raw_chunk) < frame_bytes:
                raw_chunk = raw_chunk + (b"\x00" * (frame_bytes - len(raw_chunk)))
            chunks.append(raw_chunk)
        padding = [b"\x00" * frame_bytes for _ in range(max(0, silence_frames))]
        delay = max(0.0, float(pace_seconds))
        enqueuer = getattr(session.provider, "enqueue_audio", None)
        for chunk in chunks + padding:
            if session.closed:
                break
            if callable(enqueuer):
                await enqueuer(chunk)
            else:
                await session.provider.send_audio(chunk)
            total += len(chunk)
            if delay > 0.0:
                await asyncio.sleep(delay)
        return total

    async def claim(self, key: MediaSessionKey) -> bool:
        async with self._lock:
            if key in self._pending or self.has(key):
                return False
            self._pending.add(key)
            return True

    async def claim_presenter(
        self,
        key: MediaSessionKey,
        *,
        media_session_id: str,
        participant_session_id: str,
        controller_id: str,
        controller_epoch: int,
    ) -> bool:
        """Claim one presenter role after binding both legs to one browser session."""

        async with self._lock:
            if key in self._pending or self.has(key):
                return False
            state = self._presenter_routes.get(key.call_id)
            if state is not None and (
                state.media_session_id != media_session_id
                or state.participant_session_id != participant_session_id
                or state.controller_id != controller_id
                or state.controller_epoch != controller_epoch
            ):
                raise PresenterMediaSessionMismatch("presenter media session does not match")
            if state is None:
                self._presenter_routes[key.call_id] = PresenterMediaRouteState(
                    media_session_id=media_session_id,
                    participant_session_id=participant_session_id,
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                )
                self._presenter_route_locks[key.call_id] = asyncio.Lock()
            self._pending.add(key)
            self._presenter_pending[key] = media_session_id
            return True

    async def release_claim(self, key: MediaSessionKey) -> None:
        async with self._lock:
            self._pending.discard(key)
            self._presenter_pending.pop(key, None)
            self._discard_presenter_route_if_unused(key.call_id)

    async def claim_handshake(self) -> bool:
        async with self._lock:
            if self._pending_handshakes >= self._max_pending_handshakes:
                return False
            self._pending_handshakes += 1
            return True

    async def release_handshake(self) -> None:
        async with self._lock:
            if self._pending_handshakes > 0:
                self._pending_handshakes -= 1

    @property
    def pending_handshake_count(self) -> int:
        return self._pending_handshakes

    @property
    def active_count(self) -> int:
        return sum(not session.closed for session in self._sessions.values())

    @property
    def active_call_ids(self) -> tuple[str, ...]:
        return tuple(sorted({key.call_id for key, session in self._sessions.items() if not session.closed}))

    async def install(
        self,
        registration: MediaRegistration,
        *,
        socket: MediaSocket,
        provider: ProviderAudioStream,
        on_provider_failure: Callable[[Exception], Awaitable[None]] | None = None,
        on_peer_failure: Callable[[Exception], Awaitable[None]] | None = None,
    ) -> None:
        async with self._lock:
            if registration.routing_mode == "presenter":
                media_session_id = registration.media_session_id
                state = self._presenter_routes.get(registration.key.call_id)
                pending_session_id = self._presenter_pending.get(registration.key)
                if (
                    media_session_id is None
                    or state is None
                    or state.media_session_id != media_session_id
                    or state.participant_session_id != registration.participant_session_id
                    or state.controller_id != registration.controller_id
                    or state.controller_epoch != registration.controller_epoch
                    or pending_session_id != media_session_id
                ):
                    raise PresenterMediaSessionMismatch("presenter media session does not match")
            elif registration.media_session_id is not None:
                raise PresenterMediaSessionMismatch("paired media cannot bind a presenter session")
            existing = self._sessions.get(registration.key)
            if existing is not None and not existing.closed:
                await self._reset_peer_writer(registration.key.peer())
                await self._close_session(existing, code=4409)
            session = _LiveSession(
                registration=registration,
                socket=socket,
                provider=provider,
                provider_queue=BoundedPcmQueue(max_pcm_bytes=PROVIDER_REGISTRY_QUEUE_BYTES),
                provider_route_sequences=deque(),
                peer_queue=BoundedPcmQueue(max_pcm_bytes=PCM_BYTES_PER_SECOND // 2),
                opened_at=datetime.now(registration.lease_expires_at.tzinfo),
                on_provider_failure=on_provider_failure,
                on_peer_failure=on_peer_failure,
            )
            self._sessions[registration.key] = session
            if registration.routing_mode == "presenter":
                self._presenter_budgets.setdefault(
                    registration.key.call_id,
                    _PresenterMediaBudget(),
                )
            self._pending.discard(registration.key)
            self._presenter_pending.pop(registration.key, None)
            session.provider_writer = asyncio.create_task(self._provider_writer(session))
            session.peer_writer = asyncio.create_task(self._peer_writer(session))

    async def route_pcm(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        framed: bytes,
        now: datetime,
    ) -> None:
        payload = validate_pcm_frame(framed)
        source = self._require_current(key, generation=generation, now=now)
        if source.registration.routing_mode == "presenter":
            route_lock = self._presenter_route_locks.get(key.call_id)
            if route_lock is None:
                raise StaleMediaGeneration("presenter route is unavailable")
            async with route_lock:
                source = self._require_current(key, generation=generation, now=now)
                state = self._presenter_routes.get(key.call_id)
                budget = self._presenter_budgets.get(key.call_id)
                if state is None or budget is None:
                    raise StaleMediaGeneration("presenter route is unavailable")
                elapsed = (
                    0.0
                    if budget.audio_refilled_at is None
                    else max(0.0, (now - budget.audio_refilled_at).total_seconds())
                )
                budget.audio_tokens = min(
                    float(PCM_BYTES_PER_SECOND),
                    budget.audio_tokens + (elapsed * PCM_BYTES_PER_SECOND),
                )
                budget.audio_refilled_at = now
                if len(payload) > budget.audio_tokens:
                    raise MediaRateExceeded("presenter PCM rate exceeds one shared microphone")
                budget.audio_tokens -= len(payload)
                if source.registration.muted or state.active_role != key.role:
                    return
                self._shed_provider_queue(source, payload, now)
                source.audio_bytes_received += len(payload)
                source.provider_queue.put_nowait(payload)
                source.provider_route_sequences.append(state.route_sequence)
                return
        if source.registration.muted:
            raise StaleMediaGeneration("muted media generation")
        elapsed = max(
            0.0,
            (now - (source.opened_at or now)).total_seconds(),
        )
        allowed = int(PCM_BYTES_PER_SECOND * (elapsed + 1.0))
        if source.audio_bytes_received + len(payload) > allowed:
            raise MediaRateExceeded("PCM rate exceeds real time plus one second")
        peer = self._sessions.get(key.peer()) if source.registration.routing_mode == "paired" else None
        self._shed_provider_queue(source, payload, now)
        source.audio_bytes_received += len(payload)
        source.provider_queue.put_nowait(payload)
        source.provider_route_sequences.append(-1)
        if peer is not None and not peer.closed:
            self._shed_peer_queue(peer, framed, now)
            peer.peer_queue.put_nowait(framed)

    async def set_presenter_route(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        route_sequence: int,
        active: bool,
        now: datetime,
    ) -> PresenterMediaRouteState:
        """Apply a strictly monotonic, path-role-owned presenter routing intent."""

        route_lock = self._presenter_route_locks.get(key.call_id)
        if route_lock is None:
            raise StaleMediaGeneration("presenter route is unavailable")
        async with route_lock, self._lock:
            source = self._require_current(key, generation=generation, now=now)
            if source.registration.routing_mode != "presenter":
                raise StaleMediaGeneration("stale presenter media generation")
            state = self._presenter_routes.get(key.call_id)
            if state is None or state.media_session_id != source.registration.media_session_id:
                raise PresenterMediaSessionMismatch("presenter media session does not match")
            if route_sequence < state.route_sequence:
                return state
            if route_sequence == state.route_sequence:
                if (
                    state.last_command_role == key.role
                    and state.last_command_active == active
                ):
                    return state
                raise PresenterMediaRouteConflict("presenter route sequence was reused")

            active_role = key.role if active else state.active_role
            if not active and state.active_role == key.role:
                active_role = None
            next_state = PresenterMediaRouteState(
                media_session_id=state.media_session_id,
                participant_session_id=state.participant_session_id,
                controller_id=state.controller_id,
                controller_epoch=state.controller_epoch,
                route_sequence=route_sequence,
                active_role=active_role,
                last_command_role=key.role,
                last_command_active=active,
            )
            self._presenter_routes[key.call_id] = next_state
            for role in ("caller", "agent"):
                session = self._sessions.get(MediaSessionKey(key.call_id, role))
                if session is None or session.registration.routing_mode != "presenter":
                    continue
                self._clear_provider_queue(session)
                session.registration = replace(
                    session.registration,
                    muted=role != active_role,
                )
            return next_state

    async def consume_presenter_control(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        now: datetime,
    ) -> None:
        route_lock = self._presenter_route_locks.get(key.call_id)
        if route_lock is None:
            raise StaleMediaGeneration("presenter route is unavailable")
        async with route_lock:
            source = self._require_current(key, generation=generation, now=now)
            if source.registration.routing_mode != "presenter":
                raise StaleMediaGeneration("presenter route is unavailable")
            budget = self._presenter_budgets.get(key.call_id)
            if budget is None:
                raise StaleMediaGeneration("presenter route is unavailable")
            elapsed = (
                0.0
                if budget.control_refilled_at is None
                else max(0.0, (now - budget.control_refilled_at).total_seconds())
            )
            budget.control_tokens = min(
                float(PRESENTER_CONTROLS_PER_SECOND),
                budget.control_tokens + (elapsed * PRESENTER_CONTROLS_PER_SECOND),
            )
            budget.control_refilled_at = now
            if budget.control_tokens < 1.0:
                raise MediaRateExceeded("presenter media control rate exceeded")
            budget.control_tokens -= 1.0

    def presenter_route_state(self, call_id: str) -> PresenterMediaRouteState | None:
        return self._presenter_routes.get(call_id)

    def shed_totals(self, key: MediaSessionKey) -> dict[str, int] | None:
        """Cumulative per-queue shed accounting for one live session."""

        session = self._sessions.get(key)
        if session is None:
            return None
        return {
            "provider_frames": session.provider_shed_frames,
            "provider_pcm_bytes": session.provider_shed_bytes,
            "peer_frames": session.peer_shed_frames,
            "peer_pcm_bytes": session.peer_shed_bytes,
        }

    async def set_muted(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        muted: bool,
    ) -> None:
        session = self._sessions.get(key)
        if session is None or session.registration.generation != generation:
            raise StaleMediaGeneration("stale media generation")
        session.registration = replace(session.registration, muted=muted)
        if muted:
            self._clear_provider_queue(session)
            await self._reset_peer_writer(key.peer())

    async def update_lease(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        lease_expires_at: datetime,
    ) -> None:
        session = self._sessions.get(key)
        if session is None or session.registration.generation != generation:
            raise StaleMediaGeneration("stale media generation")
        session.registration = replace(session.registration, lease_expires_at=lease_expires_at)

    async def update_presenter_lease(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        media_session_id: str,
        lease_expires_at: datetime,
    ) -> None:
        session = self._sessions.get(key)
        if not self._matches_presenter_session(
            session,
            generation=generation,
            media_session_id=media_session_id,
        ):
            raise StaleMediaGeneration("stale presenter media generation")
        assert session is not None
        session.registration = replace(session.registration, lease_expires_at=lease_expires_at)

    async def send_control(self, key: MediaSessionKey, value: dict[str, object]) -> None:
        session = self._sessions.get(key)
        if session is not None and not session.closed:
            await session.socket.send_json(value)

    async def send_presenter_control(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        media_session_id: str,
        value: dict[str, object],
    ) -> bool:
        """Send only to the exact presenter socket captured by the caller."""

        session = self._sessions.get(key)
        if not self._matches_presenter_session(
            session,
            generation=generation,
            media_session_id=media_session_id,
        ):
            return False
        assert session is not None
        await asyncio.wait_for(
            session.socket.send_json(value),
            timeout=PRESENTER_CONTROL_SEND_SECONDS,
        )
        return self._sessions.get(key) is session and self._matches_presenter_session(
            session,
            generation=generation,
            media_session_id=media_session_id,
        )

    async def close(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        code: int,
        close_socket: bool = True,
    ) -> PresenterMediaRouteState | None:
        existing = self._sessions.get(key)
        if (
            existing is not None
            and existing.registration.generation == generation
            and existing.registration.routing_mode == "presenter"
        ):
            assert existing.registration.media_session_id is not None
            return await self.close_presenter_call(
                key.call_id,
                expected_media_session_id=existing.registration.media_session_id,
                code=code,
            )
        async with self._lock:
            session = self._sessions.get(key)
            if session is None or session.registration.generation != generation:
                return None
            await self._close_session(
                session,
                code=code,
                close_socket=close_socket,
            )
            if self._sessions.get(key) is session:
                self._sessions.pop(key, None)
            self._discard_presenter_route_if_unused(key.call_id)
            return None

    async def close_presenter_call(
        self,
        call_id: str,
        *,
        expected_media_session_id: str,
        code: int,
    ) -> PresenterMediaRouteState | None:
        """Force a monotonic null route, notify both legs, then fence the session."""

        state_before_lock = self._presenter_routes.get(call_id)
        if (
            state_before_lock is None
            or state_before_lock.media_session_id != expected_media_session_id
        ):
            return None
        for key, session in tuple(self._sessions.items()):
            if (
                key.call_id == call_id
                and session.registration.routing_mode == "presenter"
                and session.registration.media_session_id == expected_media_session_id
            ):
                session.accepting = False
                session.registration = replace(session.registration, muted=True)
                self._clear_provider_queue(session)
                if session.provider_writer is not None and session.provider_writer is not asyncio.current_task():
                    session.provider_writer.cancel()
        route_lock = self._presenter_route_locks.get(call_id)
        if route_lock is None:
            return None
        async with route_lock, self._lock:
            state = self._presenter_routes.get(call_id)
            if state is None or state.media_session_id != expected_media_session_id:
                return None
            forced = replace(
                state,
                route_sequence=min(
                    state.route_sequence + 1,
                    MAX_SAFE_ROUTE_SEQUENCE,
                ),
                active_role=None,
                last_command_role=None,
                last_command_active=None,
            )
            self._presenter_routes[call_id] = forced
            sessions = [
                session
                for key, session in self._sessions.items()
                if key.call_id == call_id
                and not session.closed
                and session.registration.routing_mode == "presenter"
                and session.registration.media_session_id == expected_media_session_id
            ]
            for session in sessions:
                session.accepting = False
                session.registration = replace(session.registration, muted=True)
                self._clear_provider_queue(session)
            for session in sessions:
                session.closed = True
                session.peer_queue.clear()
                for task in (session.provider_writer, session.peer_writer):
                    if task is not None and task is not asyncio.current_task():
                        task.cancel()
                if self._sessions.get(session.registration.key) is session:
                    self._sessions.pop(session.registration.key, None)
            self._presenter_routes.pop(call_id, None)
            self._presenter_budgets.pop(call_id, None)
            self._presenter_route_locks.pop(call_id, None)
            for key in [key for key in self._presenter_pending if key.call_id == call_id]:
                self._presenter_pending.pop(key, None)
                self._pending.discard(key)
        await asyncio.gather(
            *(
                self._notify_presenter_forced_null(
                    session,
                    call_id=call_id,
                    route_sequence=forced.route_sequence,
                )
                for session in sessions
            ),
            return_exceptions=True,
        )
        await asyncio.gather(
            *(self._close_detached_presenter_session(session, code=code) for session in sessions),
            return_exceptions=True,
        )
        return forced

    async def close_call(self, call_id: str, *, code: int = 1000) -> None:
        presenter_state = self._presenter_routes.get(call_id)
        if presenter_state is not None:
            await self.close_presenter_call(
                call_id,
                expected_media_session_id=presenter_state.media_session_id,
                code=code,
            )
            return
        keys = [key for key in list(self._sessions.keys()) if key.call_id == call_id]
        for key in keys:
            session = self._sessions.get(key)
            if session is not None:
                await self.close(
                    key,
                    generation=session.registration.generation,
                    code=code,
                )

    async def terminate_call(
        self,
        call_id: str,
        *,
        state: str,
    ) -> None:
        sessions = [
            session
            for key, session in self._sessions.items()
            if key.call_id == call_id and not session.closed
        ]
        for session in sessions:
            session.accepting = False
            if session.registration.routing_mode == "presenter":
                session.registration = replace(session.registration, muted=True)
                self._clear_provider_queue(session)
                if session.provider_writer is not None:
                    session.provider_writer.cancel()
        control: dict[str, object] = {
            "type": "call.terminal",
            "schemaVersion": "media_protocol_v1",
            "callId": call_id,
            "state": state,
        }
        await asyncio.gather(
            *(
                asyncio.wait_for(
                    session.socket.send_json(control),
                    timeout=PRESENTER_STATE_SEND_SECONDS,
                )
                for session in sessions
            ),
            return_exceptions=True,
        )
        presenter_state = self._presenter_routes.get(call_id)
        if presenter_state is not None:
            await self.close_presenter_call(
                call_id,
                expected_media_session_id=presenter_state.media_session_id,
                code=1000,
            )
            return
        try:
            await asyncio.wait_for(
                asyncio.gather(
                    *(session.provider_queue.join() for session in sessions),
                    *(session.peer_queue.join() for session in sessions),
                ),
                timeout=TERMINAL_MEDIA_DRAIN_SECONDS,
            )
        except TimeoutError:
            pass
        await self.close_call(call_id)

    async def close_participant(
        self,
        participant_session_id: str,
        *,
        current_controller_id: str,
        current_controller_epoch: int,
        code: int = 4409,
    ) -> None:
        """Revoke media that is no longer owned by the committed controller."""

        matches = [
            (key, session)
            for key, session in self._sessions.items()
            if session.registration.participant_session_id == participant_session_id
            and (
                session.registration.controller_id != current_controller_id
                or session.registration.controller_epoch != current_controller_epoch
            )
        ]
        for key, session in matches:
            await self.close(
                key,
                generation=session.registration.generation,
                code=code,
            )

    async def close_all(self) -> None:
        for key, session in list(self._sessions.items()):
            await self.close(
                key,
                generation=session.registration.generation,
                code=1000,
            )
        async with self._lock:
            self._pending.clear()
            self._presenter_pending.clear()
            self._presenter_routes.clear()
            self._presenter_budgets.clear()
            self._presenter_route_locks.clear()
            self._pending_handshakes = 0

    async def wait_idle(self) -> None:
        sessions = list(self._sessions.values())
        await asyncio.gather(
            *(session.provider_queue.join() for session in sessions),
            *(session.peer_queue.join() for session in sessions),
        )

    def _require_current(
        self,
        key: MediaSessionKey,
        *,
        generation: int,
        now: datetime,
    ) -> _LiveSession:
        session = self._sessions.get(key)
        if (
            session is None
            or session.closed
            or not session.accepting
            or session.registration.generation != generation
            or session.registration.lease_expires_at <= now
        ):
            raise StaleMediaGeneration("stale or expired media generation")
        return session

    @staticmethod
    def _matches_presenter_session(
        session: _LiveSession | None,
        *,
        generation: int,
        media_session_id: str,
    ) -> bool:
        return bool(
            session is not None
            and not session.closed
            and session.accepting
            and session.registration.routing_mode == "presenter"
            and session.registration.generation == generation
            and session.registration.media_session_id == media_session_id
        )

    async def _provider_writer(self, session: _LiveSession) -> None:
        try:
            while True:
                value = await session.provider_queue.get()
                route_sequence = session.provider_route_sequences.popleft()
                try:
                    if session.registration.routing_mode == "presenter":
                        route_lock = self._presenter_route_locks.get(
                            session.registration.key.call_id
                        )
                        if route_lock is None:
                            continue
                        async with route_lock:
                            state = self._presenter_routes.get(
                                session.registration.key.call_id
                            )
                            if (
                                not session.closed
                                and session.accepting
                                and not session.registration.muted
                                and state is not None
                                and state.active_role == session.registration.key.role
                                and state.route_sequence == route_sequence
                            ):
                                await asyncio.wait_for(
                                    session.provider.send_audio(value),
                                    timeout=PRESENTER_PROVIDER_SEND_SECONDS,
                                )
                    elif not session.closed and not session.registration.muted:
                        await session.provider.send_audio(value)
                finally:
                    session.provider_queue.task_done()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if session.on_provider_failure is not None:
                await session.on_provider_failure(exc)

    async def _peer_writer(self, session: _LiveSession) -> None:
        try:
            while True:
                value = await session.peer_queue.get()
                try:
                    if not session.closed:
                        source = self._sessions.get(session.registration.key.peer())
                        if source is not None and not source.registration.muted:
                            await session.socket.send_bytes(value)
                finally:
                    session.peer_queue.task_done()
        except asyncio.CancelledError:
            return
        except Exception as exc:
            if session.on_peer_failure is not None:
                await session.on_peer_failure(exc)

    async def _close_session(
        self,
        session: _LiveSession,
        *,
        code: int,
        close_socket: bool = True,
    ) -> None:
        if session.closed:
            return
        session.closed = True
        self._clear_provider_queue(session)
        session.peer_queue.clear()
        current = asyncio.current_task()
        tasks = [
            task
            for task in (session.provider_writer, session.peer_writer)
            if task is not None and task is not current
        ]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await session.provider.close()
        except Exception:
            pass
        if close_socket:
            try:
                await session.socket.close(code=code)
            except Exception:
                pass

    async def _notify_presenter_forced_null(
        self,
        session: _LiveSession,
        *,
        call_id: str,
        route_sequence: int,
    ) -> None:
        try:
            await asyncio.wait_for(
                session.socket.send_json(
                    {
                        "type": "presenter.speak.state",
                        "schemaVersion": "media_protocol_v1",
                        "callId": call_id,
                        "generation": session.registration.generation,
                        "routeSequence": route_sequence,
                        "activeRole": None,
                    }
                ),
                timeout=PRESENTER_STATE_SEND_SECONDS,
            )
        except Exception as error:
            _LOGGER.warning(
                "Presenter forced-null notification failed",
                extra={"error_type": type(error).__name__},
            )

    async def _close_detached_presenter_session(
        self,
        session: _LiveSession,
        *,
        code: int,
    ) -> None:
        tasks = [
            task
            for task in (session.provider_writer, session.peer_writer)
            if task is not None and task is not asyncio.current_task()
        ]
        try:
            await asyncio.wait_for(
                asyncio.gather(*tasks, return_exceptions=True),
                timeout=PRESENTER_EXTERNAL_CLOSE_SECONDS,
            )
        except TimeoutError:
            _LOGGER.warning("Presenter writer cancellation timed out")
        try:
            await asyncio.wait_for(
                session.provider.close(),
                timeout=PRESENTER_EXTERNAL_CLOSE_SECONDS,
            )
        except Exception as error:
            _LOGGER.warning(
                "Presenter provider close failed",
                extra={"error_type": type(error).__name__},
            )
        try:
            await asyncio.wait_for(
                session.socket.close(code=code),
                timeout=PRESENTER_EXTERNAL_CLOSE_SECONDS,
            )
        except Exception as error:
            _LOGGER.warning(
                "Presenter socket close failed",
                extra={"error_type": type(error).__name__},
            )

    async def _reset_peer_writer(self, key: MediaSessionKey) -> None:
        """Drop and cancel peer writes queued by a revoked source generation."""

        peer = self._sessions.get(key)
        if peer is None or peer.closed:
            return
        peer.peer_queue.clear()
        if peer.peer_writer is not None:
            peer.peer_writer.cancel()
            await asyncio.gather(peer.peer_writer, return_exceptions=True)
        peer.peer_writer = asyncio.create_task(self._peer_writer(peer))

    def _discard_presenter_route_if_unused(self, call_id: str) -> None:
        has_live = any(
            key.call_id == call_id and not session.closed
            for key, session in self._sessions.items()
        )
        has_pending = any(key.call_id == call_id for key in self._presenter_pending)
        if not has_live and not has_pending:
            self._presenter_routes.pop(call_id, None)
            self._presenter_budgets.pop(call_id, None)
            self._presenter_route_locks.pop(call_id, None)

    @staticmethod
    def _clear_provider_queue(session: _LiveSession) -> None:
        session.provider_queue.clear()
        session.provider_route_sequences.clear()

    def _shed_provider_queue(
        self,
        session: _LiveSession,
        payload: bytes,
        now: datetime,
    ) -> None:
        """Drop the oldest queued provider audio so the newest frame fits.

        Route sequences track queued frames one-for-one, so each shed frame
        drops its sequence too; the writer then skips that position instead of
        pairing a stale sequence with newer audio.
        """

        shed = session.provider_queue.shed_to_fit(payload)
        for _ in range(shed.frames):
            session.provider_route_sequences.popleft()
        self._record_shed(session, "provider", shed, now)

    def _shed_peer_queue(
        self,
        session: _LiveSession,
        framed: bytes,
        now: datetime,
    ) -> None:
        self._record_shed(session, "peer", session.peer_queue.shed_to_fit(framed), now)

    def _record_shed(
        self,
        session: _LiveSession,
        queue: str,
        shed: PcmShed,
        now: datetime,
    ) -> None:
        """Record shed counts/duration only; never audio or its contents."""

        if shed.frames == 0:
            return
        if queue == "provider":
            session.provider_shed_frames += shed.frames
            session.provider_shed_bytes += shed.pcm_bytes
        else:
            session.peer_shed_frames += shed.frames
            session.peer_shed_bytes += shed.pcm_bytes
        logged_at = session.shed_logged_at.get(queue)
        if logged_at is None or (now - logged_at).total_seconds() >= MEDIA_SHED_LOG_SECONDS:
            session.shed_logged_at[queue] = now
            _LOGGER.warning(
                "media audio shed queue=%s shed_frames=%d shed_pcm_bytes=%d",
                queue,
                shed.frames,
                shed.pcm_bytes,
            )
