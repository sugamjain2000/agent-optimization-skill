"""Tests for media registry, bounded queues, and peer routing."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.media.models import MAX_SAFE_ROUTE_SEQUENCE
from companion_gateway.media.registry import (
    BoundedPcmQueue,
    MediaBackpressure,
    MediaRateExceeded,
    MediaRegistration,
    MediaSessionKey,
    MediaSessionRegistry,
    PresenterMediaRouteConflict,
    PresenterMediaSessionMismatch,
)


@dataclass
class FakeSocket:
    sent_bytes: list[bytes] = field(default_factory=list)
    sent_json: list[dict[str, object]] = field(default_factory=list)
    closed: list[int] = field(default_factory=list)

    async def send_bytes(self, value: bytes) -> None:
        self.sent_bytes.append(value)

    async def send_json(self, value: dict[str, object]) -> None:
        self.sent_json.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.closed.append(code)


@dataclass
class FakeProviderStream:
    audio: list[bytes] = field(default_factory=list)
    closed: int = 0

    async def send_audio(self, value: bytes) -> None:
        self.audio.append(value)

    async def close(self) -> None:
        self.closed += 1


class BlockingProviderStream(FakeProviderStream):
    def __init__(self) -> None:
        super().__init__()
        self.send_started = asyncio.Event()
        self.send_release = asyncio.Event()

    async def send_audio(self, value: bytes) -> None:
        self.send_started.set()
        await self.send_release.wait()
        await super().send_audio(value)


class HangingJsonSocket(FakeSocket):
    async def send_json(self, value: dict[str, object]) -> None:
        del value
        await asyncio.Event().wait()


class HangingBytesSocket(FakeSocket):
    """A peer socket whose audio writes stall like a slow network."""

    def __init__(self) -> None:
        super().__init__()
        self.send_started = asyncio.Event()

    async def send_bytes(self, value: bytes) -> None:
        del value
        self.send_started.set()
        await asyncio.Event().wait()


class HangingCloseSocket(FakeSocket):
    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del code, reason
        await asyncio.Event().wait()


class RaisingCloseProvider(FakeProviderStream):
    async def close(self) -> None:
        raise ConnectionError("provider close failed")


@pytest.mark.asyncio
async def test_bounded_pcm_queue_enforces_capacity() -> None:
    queue = BoundedPcmQueue(max_pcm_bytes=640)
    assert queue.can_accept(b"\x00" * 640)
    assert not queue.can_accept(b"\x00" * 642)

    queue.put_nowait(b"\x00" * 320)
    assert queue.queued_bytes == 320

    with pytest.raises(MediaBackpressure, match="PCM writer queue is full"):
        queue.put_nowait(b"\x00" * 322)

    val = await queue.get()
    assert len(val) == 320
    assert queue.queued_bytes == 0


@pytest.mark.asyncio
async def test_bounded_pcm_queue_sheds_oldest_frames_to_fit() -> None:
    queue = BoundedPcmQueue(max_pcm_bytes=640)
    queue.put_nowait(b"\x01" * 320)
    queue.put_nowait(b"\x02" * 320)

    shed = queue.shed_to_fit(b"\x03" * 640)
    assert shed.frames == 2
    assert shed.pcm_bytes == 640
    assert queue.queued_bytes == 0

    queue.put_nowait(b"\x03" * 640)
    assert await queue.get() == b"\x03" * 640
    queue.task_done()
    await queue.join()

    # A frame larger than the whole queue still cannot be admitted.
    with pytest.raises(MediaBackpressure, match="PCM writer queue is full"):
        queue.put_nowait(b"\x04" * 641)


@pytest.mark.asyncio
async def test_full_provider_queue_sheds_oldest_audio_and_keeps_socket_open() -> None:
    """REQ 43: queue pressure sheds the oldest queued audio instead of
    closing the media socket, and records the shed amount only."""

    registry = MediaSessionRegistry()
    caller_key = MediaSessionKey(call_id="call-shed-provider", role="caller")
    agent_key = MediaSessionKey(call_id="call-shed-provider", role="agent")
    now = datetime.now(UTC)
    caller_socket, agent_socket = FakeSocket(), FakeSocket()
    caller_provider = BlockingProviderStream()  # never released: writer stalls
    agent_provider = FakeProviderStream()
    for key, socket, provider in (
        (caller_key, caller_socket, caller_provider),
        (agent_key, agent_socket, agent_provider),
    ):
        assert await registry.claim(key) is True
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id=f"{key.role}-session",
                controller_id=f"{key.role}-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=False,
            ),
            socket=socket,
            provider=provider,
        )

    frame = b"\x01" + (b"\x00\x01" * 320)  # 641-byte frame, 640-byte payload
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await caller_provider.send_started.wait()  # writer holds one frame, blocked

    # The provider queue bound is 28,800 bytes: exactly 45 queued payloads.
    # Yield between frames so the healthy peer writer drains while the
    # stalled provider writer keeps its queue full.
    for _ in range(45):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
        await asyncio.sleep(0)
    for _ in range(3):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
        await asyncio.sleep(0)

    assert caller_socket.closed == []
    assert agent_socket.closed == []
    assert registry.shed_totals(caller_key) == {
        "provider_frames": 3,
        "provider_pcm_bytes": 1_920,
        "peer_frames": 0,
        "peer_pcm_bytes": 0,
    }
    assert registry.shed_totals(agent_key) == {
        "provider_frames": 0,
        "provider_pcm_bytes": 0,
        "peer_frames": 0,
        "peer_pcm_bytes": 0,
    }

    # The newest queued audio still reaches the provider once it resumes.
    caller_provider.send_release.set()
    await registry.wait_idle()
    assert caller_provider.audio[-1] == b"\x00\x01" * 320
    await registry.close_all()


@pytest.mark.asyncio
async def test_full_peer_queue_sheds_oldest_audio_and_keeps_socket_open() -> None:
    """REQ 43: a stalled peer socket sheds its oldest queued audio too."""

    registry = MediaSessionRegistry()
    caller_key = MediaSessionKey(call_id="call-shed-peer", role="caller")
    agent_key = MediaSessionKey(call_id="call-shed-peer", role="agent")
    now = datetime.now(UTC)
    caller_socket = FakeSocket()
    agent_socket = HangingBytesSocket()
    for key, socket in ((caller_key, caller_socket), (agent_key, agent_socket)):
        assert await registry.claim(key) is True
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id=f"{key.role}-session",
                controller_id=f"{key.role}-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=False,
            ),
            socket=socket,
            provider=FakeProviderStream(),
        )

    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await agent_socket.send_started.wait()  # peer writer holds one frame

    # The peer queue bound is 16,000 bytes: 24 queued 641-byte frames fill it.
    for _ in range(24):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    for _ in range(3):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)

    assert caller_socket.closed == []
    assert agent_socket.closed == []
    assert registry.shed_totals(agent_key) == {
        "provider_frames": 0,
        "provider_pcm_bytes": 0,
        "peer_frames": 3,
        "peer_pcm_bytes": 1_923,
    }
    await registry.close_all()


@pytest.mark.asyncio
async def test_presenter_full_provider_queue_sheds_oldest_audio() -> None:
    """REQ 43 applies to the shared-microphone presenter leg as well."""

    registry = MediaSessionRegistry()
    caller_key = MediaSessionKey(call_id="presenter-call-shed", role="caller")
    agent_key = MediaSessionKey(call_id="presenter-call-shed", role="agent")
    now = datetime.now(UTC)
    caller_socket, agent_socket = FakeSocket(), FakeSocket()
    caller_provider = BlockingProviderStream()
    for key, socket, provider in (
        (caller_key, caller_socket, caller_provider),
        (agent_key, agent_socket, FakeProviderStream()),
    ):
        assert await registry.claim_presenter(
            key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="shared-media-session",
            ),
            socket=socket,
            provider=provider,
        )
    await registry.set_presenter_route(
        caller_key, generation=1, route_sequence=1, active=True, now=now
    )

    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await caller_provider.send_started.wait()
    # The stalled send hits the bounded provider-send deadline and the writer
    # exits; queued frames then pile up exactly like a provider that fell
    # behind on a live socket.
    await asyncio.sleep(0.6)
    for _ in range(45):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    for _ in range(3):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)

    assert caller_socket.closed == []
    assert agent_socket.closed == []
    assert registry.shed_totals(caller_key) == {
        "provider_frames": 3,
        "provider_pcm_bytes": 1_920,
        "peer_frames": 0,
        "peer_pcm_bytes": 0,
    }
    await registry.close_all()


@pytest.mark.asyncio
async def test_media_session_registry_claim_and_peer_routing() -> None:
    registry = MediaSessionRegistry()
    caller_key = MediaSessionKey(call_id="call-001", role="caller")
    agent_key = MediaSessionKey(call_id="call-001", role="agent")

    assert await registry.claim(caller_key) is True
    assert await registry.claim(caller_key) is False  # duplicate claim rejected

    now = datetime.now(UTC)
    caller_sock = FakeSocket()
    caller_stream = FakeProviderStream()
    agent_sock = FakeSocket()
    agent_stream = FakeProviderStream()

    await registry.install(
        MediaRegistration(
            key=caller_key,
            participant_session_id="caller-sess-1",
            controller_id="ctrl-caller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=False,
        ),
        socket=caller_sock,
        provider=caller_stream,
    )

    await registry.install(
        MediaRegistration(
            key=agent_key,
            participant_session_id="agent-sess-1",
            controller_id="ctrl-agent",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=False,
        ),
        socket=agent_sock,
        provider=agent_stream,
    )

    assert registry.active_count == 2

    # Send a 20ms PCM frame from caller
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)

    # Wait for writer queues to flush
    await registry.wait_idle()

    # Provider should receive payload (640 bytes)
    assert len(caller_stream.audio) == 1
    assert caller_stream.audio[0] == b"\x00\x01" * 320

    # Peer socket (agent) should receive full framed bytes
    assert len(agent_sock.sent_bytes) == 1
    assert agent_sock.sent_bytes[0] == frame

    # Terminate call
    await registry.terminate_call("call-001", state="complete")
    assert registry.active_count == 0
    assert caller_sock.closed == [1000]
    assert agent_sock.closed == [1000]


@pytest.mark.asyncio
async def test_pending_media_handshakes_are_globally_bounded_and_releasable() -> None:
    registry = MediaSessionRegistry(max_pending_handshakes=1)

    assert await registry.claim_handshake() is True
    assert registry.pending_handshake_count == 1
    assert await registry.claim_handshake() is False

    await registry.release_handshake()

    assert registry.pending_handshake_count == 0
    assert await registry.claim_handshake() is True
    await registry.close_all()
    assert registry.pending_handshake_count == 0


@pytest.mark.asyncio
async def test_presenter_routes_share_session_and_never_loop_pcm_to_peer() -> None:
    registry = MediaSessionRegistry()
    caller_key = MediaSessionKey(call_id="presenter-call-1", role="caller")
    agent_key = MediaSessionKey(call_id="presenter-call-1", role="agent")
    now = datetime.now(UTC)
    caller_socket, agent_socket = FakeSocket(), FakeSocket()
    caller_provider, agent_provider = FakeProviderStream(), FakeProviderStream()

    assert await registry.claim_presenter(
        caller_key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=caller_key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=caller_socket,
        provider=caller_provider,
    )
    with pytest.raises(PresenterMediaSessionMismatch):
        await registry.claim_presenter(
            agent_key,
            media_session_id="different-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
    with pytest.raises(PresenterMediaSessionMismatch):
        await registry.claim_presenter(
            agent_key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="taken-over-controller",
            controller_epoch=2,
        )
    assert await registry.claim_presenter(
        agent_key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=agent_key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=agent_socket,
        provider=agent_provider,
    )

    state = await registry.set_presenter_route(
        caller_key,
        generation=1,
        route_sequence=1,
        active=True,
        now=now,
    )
    assert state.route_sequence == 1
    assert state.active_role == "caller"
    preserved = await registry.set_presenter_route(
        agent_key,
        generation=1,
        route_sequence=2,
        active=False,
        now=now,
    )
    assert preserved.route_sequence == 2
    assert preserved.active_role == "caller"
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await registry.route_pcm(agent_key, generation=1, framed=frame, now=now)
    await registry.wait_idle()

    assert caller_provider.audio == [b"\x00\x01" * 320]
    assert agent_provider.audio == []
    assert caller_socket.sent_bytes == []
    assert agent_socket.sent_bytes == []
    await registry.close_all()


@pytest.mark.asyncio
async def test_late_inactive_pcm_after_role_switch_is_bounded_and_dropped() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    caller_key = MediaSessionKey(call_id="presenter-call-role-switch", role="caller")
    agent_key = MediaSessionKey(call_id="presenter-call-role-switch", role="agent")
    caller_provider, agent_provider = FakeProviderStream(), FakeProviderStream()
    sockets = [FakeSocket(), FakeSocket()]
    for key, socket, provider in zip(
        (caller_key, agent_key),
        sockets,
        (caller_provider, agent_provider),
        strict=True,
    ):
        assert await registry.claim_presenter(
            key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="shared-media-session",
            ),
            socket=socket,
            provider=provider,
        )
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.set_presenter_route(
        caller_key,
        generation=1,
        route_sequence=1,
        active=True,
        now=now,
    )
    await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await registry.wait_idle()
    await registry.set_presenter_route(
        agent_key,
        generation=1,
        route_sequence=2,
        active=True,
        now=now,
    )

    for _ in range(48):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await registry.route_pcm(agent_key, generation=1, framed=frame, now=now)
    await registry.wait_idle()

    assert caller_provider.audio == [b"\x00\x01" * 320]
    assert agent_provider.audio == [b"\x00\x01" * 320]
    assert registry.active_count == 2
    assert registry.presenter_route_state(caller_key.call_id).active_role == "agent"  # type: ignore[union-attr]
    assert all(socket.closed == [] for socket in sockets)
    with pytest.raises(MediaRateExceeded):
        await registry.route_pcm(caller_key, generation=1, framed=frame, now=now)
    await registry.close_all()


@pytest.mark.asyncio
async def test_presenter_route_sequence_is_monotonic_and_release_is_role_safe() -> None:
    registry = MediaSessionRegistry()
    key = MediaSessionKey(call_id="presenter-call-2", role="caller")
    now = datetime.now(UTC)
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=4,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=FakeSocket(),
        provider=FakeProviderStream(),
    )

    selected = await registry.set_presenter_route(
        key, generation=4, route_sequence=5, active=True, now=now
    )
    stale = await registry.set_presenter_route(
        key, generation=4, route_sequence=4, active=False, now=now
    )
    duplicate = await registry.set_presenter_route(
        key, generation=4, route_sequence=5, active=True, now=now
    )

    assert stale == selected
    assert duplicate == selected
    with pytest.raises(PresenterMediaRouteConflict):
        await registry.set_presenter_route(
            key, generation=4, route_sequence=5, active=False, now=now
        )
    released = await registry.set_presenter_route(
        key, generation=4, route_sequence=6, active=False, now=now
    )
    assert released.active_role is None
    await registry.close_all()


@pytest.mark.asyncio
async def test_presenter_route_ack_barrier_drops_queued_old_role_audio() -> None:
    registry = MediaSessionRegistry()
    key = MediaSessionKey(call_id="presenter-call-3", role="caller")
    now = datetime.now(UTC)
    provider = BlockingProviderStream()
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=FakeSocket(),
        provider=provider,
    )
    await registry.set_presenter_route(
        key, generation=1, route_sequence=1, active=True, now=now
    )
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(key, generation=1, framed=frame, now=now)
    await provider.send_started.wait()

    cutover = asyncio.create_task(
        registry.set_presenter_route(
            key, generation=1, route_sequence=2, active=False, now=now
        )
    )
    await asyncio.sleep(0)
    assert cutover.done() is False
    provider.send_release.set()
    state = await cutover
    await registry.wait_idle()

    assert state.active_role is None
    assert provider.audio == [b"\x00\x01" * 320]
    await registry.close_all()


@pytest.mark.asyncio
async def test_hung_presenter_provider_send_cannot_hold_route_cutover_forever() -> None:
    registry = MediaSessionRegistry()
    key = MediaSessionKey(call_id="presenter-call-timeout", role="caller")
    now = datetime.now(UTC)
    provider = BlockingProviderStream()
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=FakeSocket(),
        provider=provider,
    )
    await registry.set_presenter_route(
        key, generation=1, route_sequence=1, active=True, now=now
    )
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(key, generation=1, framed=frame, now=now)
    await provider.send_started.wait()

    state = await asyncio.wait_for(
        registry.set_presenter_route(
            key, generation=1, route_sequence=2, active=False, now=now
        ),
        timeout=1.5,
    )

    assert state.active_role is None
    assert provider.audio == []
    await registry.close_all()


@pytest.mark.asyncio
async def test_presenter_forced_null_notification_is_bounded_and_cleanup_continues() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    providers: list[FakeProviderStream] = []
    sockets = [HangingJsonSocket(), FakeSocket()]
    keys = [
        MediaSessionKey(call_id="presenter-call-hanging-socket", role="caller"),
        MediaSessionKey(call_id="presenter-call-hanging-socket", role="agent"),
    ]
    for key, socket in zip(keys, sockets, strict=True):
        provider = FakeProviderStream()
        providers.append(provider)
        assert await registry.claim_presenter(
            key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="shared-media-session",
            ),
            socket=socket,
            provider=provider,
        )

    forced = await asyncio.wait_for(
        registry.close_presenter_call(
            keys[0].call_id,
            expected_media_session_id="shared-media-session",
            code=4409,
        ),
        timeout=0.9,
    )

    assert forced is not None
    assert forced.active_role is None
    assert registry.active_count == 0
    assert [provider.closed for provider in providers] == [1, 1]
    assert [socket.closed for socket in sockets] == [[4409], [4409]]
    assert sockets[1].sent_json[-1]["activeRole"] is None


@pytest.mark.asyncio
async def test_presenter_forced_null_stays_within_javascript_safe_sequence() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    key = MediaSessionKey(call_id="presenter-call-max-sequence", role="caller")
    socket = FakeSocket()
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=socket,
        provider=FakeProviderStream(),
    )
    await registry.set_presenter_route(
        key,
        generation=1,
        route_sequence=MAX_SAFE_ROUTE_SEQUENCE,
        active=True,
        now=now,
    )

    forced = await registry.close_presenter_call(
        key.call_id,
        expected_media_session_id="shared-media-session",
        code=1000,
    )

    assert forced is not None
    assert forced.route_sequence == MAX_SAFE_ROUTE_SEQUENCE
    assert forced.active_role is None
    assert socket.sent_json[-1]["routeSequence"] == MAX_SAFE_ROUTE_SEQUENCE
    assert socket.sent_json[-1]["activeRole"] is None


@pytest.mark.asyncio
async def test_presenter_close_failures_do_not_strand_registry_or_reconnect() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    keys = [
        MediaSessionKey(call_id="presenter-call-close-failure", role="caller"),
        MediaSessionKey(call_id="presenter-call-close-failure", role="agent"),
    ]
    for key, socket, provider in zip(
        keys,
        (HangingCloseSocket(), FakeSocket()),
        (RaisingCloseProvider(), FakeProviderStream()),
        strict=True,
    ):
        assert await registry.claim_presenter(
            key,
            media_session_id="old-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="old-media-session",
            ),
            socket=socket,
            provider=provider,
        )

    await asyncio.wait_for(
        registry.close_presenter_call(
            keys[0].call_id,
            expected_media_session_id="old-media-session",
            code=4409,
        ),
        timeout=0.9,
    )

    assert registry.active_count == 0
    assert registry.presenter_route_state(keys[0].call_id) is None
    assert await registry.claim_presenter(
        keys[0],
        media_session_id="fresh-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    fresh_socket, fresh_provider = FakeSocket(), FakeProviderStream()
    await registry.install(
        MediaRegistration(
            key=keys[0],
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=2,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="fresh-media-session",
        ),
        socket=fresh_socket,
        provider=fresh_provider,
    )
    assert registry.active_count == 1
    await registry.close_all()


@pytest.mark.asyncio
async def test_presenter_terminal_cancels_inflight_pcm_without_paired_drain() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    key = MediaSessionKey(call_id="presenter-call-terminal", role="caller")
    provider = BlockingProviderStream()
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=FakeSocket(),
        provider=provider,
    )
    await registry.set_presenter_route(
        key,
        generation=1,
        route_sequence=1,
        active=True,
        now=now,
    )
    await registry.route_pcm(
        key,
        generation=1,
        framed=b"\x01" + (b"\x00\x01" * 320),
        now=now,
    )
    await provider.send_started.wait()

    await asyncio.wait_for(
        registry.terminate_call(key.call_id, state="complete"),
        timeout=0.9,
    )

    assert provider.audio == []
    assert registry.active_count == 0


@pytest.mark.asyncio
async def test_presenter_terminal_notification_is_bounded() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    key = MediaSessionKey(call_id="presenter-call-terminal-hang", role="caller")
    assert await registry.claim_presenter(
        key,
        media_session_id="shared-media-session",
        participant_session_id="presenter-session-1",
        controller_id="presenter-controller",
        controller_epoch=1,
    )
    await registry.install(
        MediaRegistration(
            key=key,
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
            generation=1,
            lease_expires_at=now + timedelta(seconds=30),
            muted=True,
            routing_mode="presenter",
            media_session_id="shared-media-session",
        ),
        socket=HangingJsonSocket(),
        provider=FakeProviderStream(),
    )

    await asyncio.wait_for(
        registry.terminate_call(key.call_id, state="failed"),
        timeout=0.9,
    )

    assert registry.active_count == 0


@pytest.mark.asyncio
async def test_presenter_token_buckets_do_not_accrue_unbounded_idle_credit() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    keys = [
        MediaSessionKey(call_id="presenter-call-token-bucket", role="caller"),
        MediaSessionKey(call_id="presenter-call-token-bucket", role="agent"),
    ]
    for key in keys:
        assert await registry.claim_presenter(
            key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(days=1),
                muted=True,
                routing_mode="presenter",
                media_session_id="shared-media-session",
            ),
            socket=FakeSocket(),
            provider=FakeProviderStream(),
        )
    frame = b"\x01" + (b"\x00\x01" * 320)
    await registry.route_pcm(keys[0], generation=1, framed=frame, now=now)
    await registry.consume_presenter_control(keys[0], generation=1, now=now)
    after_idle = now + timedelta(hours=1)
    for index in range(50):
        await registry.route_pcm(
            keys[index % 2],
            generation=1,
            framed=frame,
            now=after_idle,
        )
    with pytest.raises(MediaRateExceeded):
        await registry.route_pcm(keys[0], generation=1, framed=frame, now=after_idle)

    for index in range(20):
        await registry.consume_presenter_control(
            keys[index % 2],
            generation=1,
            now=after_idle,
        )
    with pytest.raises(MediaRateExceeded):
        await registry.consume_presenter_control(keys[0], generation=1, now=after_idle)
    much_later = after_idle + timedelta(hours=1)
    for index in range(20):
        await registry.consume_presenter_control(
            keys[index % 2],
            generation=1,
            now=much_later,
        )
    with pytest.raises(MediaRateExceeded):
        await registry.consume_presenter_control(keys[0], generation=1, now=much_later)
    await registry.close_all()


@pytest.mark.asyncio
async def test_inactive_presenter_frames_are_validated_and_share_one_audio_budget() -> None:
    registry = MediaSessionRegistry()
    now = datetime.now(UTC)
    keys = [
        MediaSessionKey(call_id="presenter-call-4", role="caller"),
        MediaSessionKey(call_id="presenter-call-4", role="agent"),
    ]
    for key in keys:
        assert await registry.claim_presenter(
            key,
            media_session_id="shared-media-session",
            participant_session_id="presenter-session-1",
            controller_id="presenter-controller",
            controller_epoch=1,
        )
        await registry.install(
            MediaRegistration(
                key=key,
                participant_session_id="presenter-session-1",
                controller_id="presenter-controller",
                controller_epoch=1,
                generation=1,
                lease_expires_at=now + timedelta(seconds=30),
                muted=True,
                routing_mode="presenter",
                media_session_id="shared-media-session",
            ),
            socket=FakeSocket(),
            provider=FakeProviderStream(),
        )
    frame = b"\x01" + (b"\x00\x01" * 320)
    for index in range(60):
        try:
            await registry.route_pcm(keys[index % 2], generation=1, framed=frame, now=now)
        except MediaRateExceeded:
            break
    else:
        pytest.fail("aggregate presenter audio budget was not enforced")

    assert index == 50
    with pytest.raises(ValueError, match="unsupported media frame type"):
        await registry.route_pcm(keys[0], generation=1, framed=b"invalid", now=now)
    await registry.close_all()
