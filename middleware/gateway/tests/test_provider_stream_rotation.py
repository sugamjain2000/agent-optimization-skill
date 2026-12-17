from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from companion_gateway.media.provider_stream import (
    DEFAULT_ROTATION_SECONDS,
    IDLE_KEEPALIVE_SECONDS,
    ROTATION_GRACE_SECONDS,
    SPEAKING_KEEPALIVE_SECONDS,
    SPEAKING_SILENCE_PRIMER,
    AgentAssistBidiStream,
    BidiStreamContext,
    RotatingProviderAudioStream,
    close_cached_clients,
    get_participants_client,
)


def test_rotation_and_keepalive_constants() -> None:
    assert DEFAULT_ROTATION_SECONDS == 95.0
    assert ROTATION_GRACE_SECONDS == 15.0
    assert DEFAULT_ROTATION_SECONDS + ROTATION_GRACE_SECONDS == 110.0
    assert SPEAKING_KEEPALIVE_SECONDS == 0.25
    assert IDLE_KEEPALIVE_SECONDS == 3.0


@pytest.mark.asyncio
async def test_get_participants_client_caches_by_endpoint_and_project() -> None:
    await close_cached_clients()
    with patch(
        "companion_gateway.media.provider_stream.dialogflow_v2beta1.ParticipantsAsyncClient"
    ) as mock_cls:
        instances: list[MagicMock] = []

        def make_instance(*args: Any, **kwargs: Any) -> MagicMock:
            inst = MagicMock()
            inst.transport = MagicMock()
            inst.transport.close = MagicMock(return_value=None)
            instances.append(inst)
            return inst

        mock_cls.side_effect = make_instance

        c1 = get_participants_client("us-central1", "proj-a")
        c2 = get_participants_client("us-central1-dialogflow.googleapis.com:443", "proj-a")
        c3 = get_participants_client("us-central1", "proj-b")

        assert c1 is c2
        assert c1 is not c3
        assert len(instances) == 2

        await close_cached_clients()
        for inst in instances:
            inst.transport.close.assert_called_once()


@pytest.mark.asyncio
async def test_rotating_stream_rotates_at_95_seconds_and_replays_overlap() -> None:
    now = 0.0

    def fake_monotonic() -> float:
        return now

    opened: list[tuple[BidiStreamContext, list[bytes]]] = []

    class FakeInnerStream:
        def __init__(self, ctx: BidiStreamContext) -> None:
            self.ctx = ctx
            self.frames: list[bytes] = []
            self.started = False
            self.closed = False

        async def start(self) -> None:
            self.started = True

        async def send_audio(self, value: bytes) -> None:
            self.frames.append(value)

        async def close(self) -> None:
            self.closed = True

    streams: list[FakeInnerStream] = []

    async def open_stream(ctx: BidiStreamContext) -> FakeInnerStream:
        s = FakeInnerStream(ctx)
        streams.append(s)
        opened.append((ctx, s.frames))
        return s

    rotating = RotatingProviderAudioStream(
        open_stream=open_stream,
        monotonic=fake_monotonic,
    )
    await rotating.start()
    assert len(streams) == 1

    frame1 = b"\x01\x00" * 160
    await rotating.send_audio(frame1)
    assert streams[0].frames == [frame1]

    # Advance past 95s rotation window
    now = 95.5
    frame2 = b"\x02\x00" * 160
    await rotating.send_audio(frame2)

    assert len(streams) == 2
    assert streams[0].closed is True
    assert streams[1].ctx.generation == 1
    assert streams[1].frames == [frame1, frame2]


@pytest.mark.asyncio
async def test_bidi_stream_emits_speaking_keepalive_primer_when_speaking() -> None:
    sent_requests: list[Any] = []
    keepalive_seen = asyncio.Event()

    class FakeClient:
        async def bidi_streaming_analyze_content(self, requests: Any) -> Any:
            async def consume() -> None:
                async for req in requests:
                    sent_requests.append(req)
                    if len(sent_requests) >= 3:
                        keepalive_seen.set()

            asyncio.create_task(consume())

            async def response_gen() -> Any:
                await keepalive_seen.wait()
                if False:
                    yield None

            return response_gen()

    stream = AgentAssistBidiStream(
        participant_name="projects/p1/locations/us-central1/conversations/c1/participants/u1",
        on_response=lambda _r: asyncio.sleep(0),
        client_factory=lambda _ep, _proj: FakeClient(),
        speaking_keepalive_seconds=0.05,
        idle_seconds=5.0,
    )
    stream.set_speaking(True)
    await stream.start()
    await asyncio.wait_for(keepalive_seen.wait(), timeout=1.0)
    await stream.close()

    assert len(sent_requests) >= 3
    assert sent_requests[2].input.audio == SPEAKING_SILENCE_PRIMER
