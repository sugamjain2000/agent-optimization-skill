"""Tests for Dialogflow BiDi audio streaming, response normalization, and rotation."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import pytest

from companion_gateway.media.provider_stream import (
    AgentAssistBidiStream,
    BidiResponseNormalizationError,
    BidiStreamContext,
    RotatingProviderAudioStream,
    StartedProviderAudioStream,
    normalize_bidi_response,
)


def test_normalize_bidi_response_interim_and_final() -> None:
    # Interim recognition
    interim_resp = SimpleNamespace(
        recognition_result=SimpleNamespace(
            transcript="hello world",
            is_final=False,
            speech_end_offset=None,
        )
    )
    normalized = normalize_bidi_response(interim_resp)
    assert normalized.recognition is not None
    assert normalized.recognition.text == "hello world"
    assert normalized.recognition.is_final is False
    assert normalized.recognition.speech_end_offset_seconds == 0.0

    # Final recognition
    final_resp = SimpleNamespace(
        recognition_result=SimpleNamespace(
            transcript="I need help with my policy.",
            is_final=True,
            speech_end_offset=SimpleNamespace(seconds=3, nanos=500_062_500),
        )
    )
    normalized_final = normalize_bidi_response(final_resp)
    assert normalized_final.recognition is not None
    assert normalized_final.recognition.text == "I need help with my policy."
    assert normalized_final.recognition.is_final is True
    assert normalized_final.recognition.speech_end_offset_sample_index == 56_001

    with pytest.raises(BidiResponseNormalizationError):
        normalize_bidi_response(
            SimpleNamespace(
                recognition_result=SimpleNamespace(
                    transcript="X" * 4_001,
                    is_final=True,
                    speech_end_offset=None,
                )
            )
        )


@dataclass
class MockStream:
    audio: list[bytes] = field(default_factory=list)
    closed: bool = False
    started: bool = False
    fail_start: bool = False
    fail_send: bool = False

    async def start(self) -> None:
        if self.fail_start:
            raise RuntimeError("synthetic replacement start failure")
        self.started = True

    async def send_audio(self, value: bytes) -> None:
        if self.fail_send:
            raise RuntimeError("synthetic replacement replay failure")
        self.audio.append(value)

    async def close(self) -> None:
        self.closed = True


class _FakeBidiClient:
    """Consumes the request iterator the way the real gRPC machinery does."""

    def __init__(self) -> None:
        self.requests: list[Any] = []
        self.pause = asyncio.Event()
        self.pause.set()
        self.responses_done = asyncio.Event()
        self.consumer: asyncio.Task[None] | None = None

    async def bidi_streaming_analyze_content(
        self,
        *,
        requests: AsyncIterator[Any],
    ) -> AsyncIterator[Any]:
        async def consume() -> None:
            async for request in requests:
                self.requests.append(request)
                await self.pause.wait()

        self.consumer = asyncio.create_task(consume())

        async def responses() -> AsyncIterator[Any]:
            await self.responses_done.wait()
            if False:
                yield None

        return responses()


@pytest.mark.asyncio
async def test_full_provider_stream_queue_sheds_oldest_frame_and_records_it() -> None:
    """REQ 43: a stalled provider never blocks or closes media; the newest
    frame is admitted, the shed amount is recorded, and close still works."""

    client = _FakeBidiClient()
    stream = AgentAssistBidiStream(
        participant_name="projects/p1/locations/global/conversations/c1/participants/p1",
        on_response=lambda _event: asyncio.sleep(0),
        client_factory=lambda *_args: client,
        idle_seconds=60.0,
        close_drain_seconds=0.25,
    )
    await stream.start()

    # The request consumer stalls behind the queue like a slow provider does.
    client.pause.clear()
    await stream.send_audio(b"\x00" * 640)
    await stream.send_audio(b"\x01" * 640)
    await stream.send_audio(b"\x02" * 640)

    assert stream.shed_frames == 2
    assert stream.shed_pcm_bytes == 1_280

    # Once the provider catches up it hears only the audio that was admitted.
    client.pause.set()
    for _ in range(20):
        if len(client.requests) >= 3:
            break
        await asyncio.sleep(0.01)
    assert [request.input.audio for request in client.requests[1:]] == [
        b"\x00" * 3_200,  # silence primer
        b"\x02" * 640,
    ]

    # The end-of-stream sentinel still terminates a stalled stream cleanly.
    client.responses_done.set()
    await stream.close()
    assert stream.shed_frames == 2


@pytest.mark.asyncio
async def test_rotating_provider_audio_stream_rotates_at_deadline() -> None:
    streams: list[MockStream] = []
    contexts: list[BidiStreamContext] = []
    fake_time = 1000.0

    async def open_stream(context: BidiStreamContext) -> StartedProviderAudioStream:
        contexts.append(context)
        stream = MockStream()
        streams.append(stream)
        return stream

    rotating = RotatingProviderAudioStream(
        open_stream=open_stream,
        monotonic=lambda: fake_time,
        rotation_seconds=60.0,
    )

    await rotating.start()
    assert len(streams) == 1
    assert contexts == [
        BidiStreamContext(
            generation=0,
            stream_start_sample_index=0,
            overlap_end_sample_index=0,
        )
    ]
    assert streams[0].started is True

    # Send 1 second of audio (32,000 bytes)
    await rotating.send_audio(b"\x00" * 32_000)
    assert len(streams[0].audio) == 1

    # Advance time past rotation deadline (e.g. +65 seconds)
    fake_time += 65.0

    # Send another frame, triggering seamless rotation
    await rotating.send_audio(b"\x01" * 320)

    assert len(streams) == 2
    assert contexts[1].generation == 1
    assert streams[0].closed is True  # old stream closed
    assert streams[1].started is True  # replacement opened
    assert len(streams[1].audio) > 0  # replacement received buffered overlap + new audio

    await rotating.close()
    assert streams[1].closed is True


@pytest.mark.asyncio
async def test_rotation_passes_exact_replayed_sample_window_to_replacement() -> None:
    contexts: list[BidiStreamContext] = []
    fake_time = 1000.0

    async def open_stream(context: BidiStreamContext) -> StartedProviderAudioStream:
        contexts.append(context)
        return MockStream()

    rotating = RotatingProviderAudioStream(
        open_stream=open_stream,
        monotonic=lambda: fake_time,
        rotation_seconds=60.0,
    )
    await rotating.start()
    for _ in range(50):
        await rotating.send_audio(b"\x00" * 640)
    rotating.note_final_sample_index(12_800)

    fake_time += 65
    await rotating.send_audio(b"\x01" * 640)

    assert contexts[1] == BidiStreamContext(
        generation=1,
        stream_start_sample_index=12_800,
        overlap_end_sample_index=16_000,
    )
    await rotating.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure_point", ["start", "replay"])
async def test_failed_replacement_reuses_adjacent_generation_and_closes_candidate(
    failure_point: str,
) -> None:
    contexts: list[BidiStreamContext] = []
    streams: list[MockStream] = []
    fake_time = 1000.0

    async def open_stream(context: BidiStreamContext) -> StartedProviderAudioStream:
        contexts.append(context)
        attempt = len(contexts)
        stream = MockStream(
            fail_start=attempt == 2 and failure_point == "start",
            fail_send=attempt == 2 and failure_point == "replay",
        )
        streams.append(stream)
        return stream

    rotating = RotatingProviderAudioStream(
        open_stream=open_stream,
        monotonic=lambda: fake_time,
        rotation_seconds=60.0,
    )
    await rotating.start()
    await rotating.send_audio(b"\x00" * 640)
    fake_time += 65

    with pytest.raises(RuntimeError):
        await rotating.send_audio(b"\x01" * 640)

    assert streams[1].closed is True
    assert streams[0].closed is False
    await rotating.send_audio(b"\x01" * 640)
    assert [context.generation for context in contexts] == [0, 1, 1]
    assert streams[0].closed is True
    assert streams[2].started is True
    await rotating.close()
