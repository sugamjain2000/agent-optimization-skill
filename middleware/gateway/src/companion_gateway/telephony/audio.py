"""Parent-call Media Stream PCMU8k to mono little-endian PCM16 at 16 kHz.

Ported unchanged from the voice pilot's ``backend/telephony/audio.py``
(``audioop-lts`` supplies ``audioop`` on Python 3.13+). Only parent-leg
inbound/outbound tracks are accepted: inbound is the customer, outbound is the
browser agent. This is transport provenance, not diarization; only ingest
after the answered bridge, so prompts/ringback never become speech.
See https://www.twilio.com/docs/voice/media-streams/websocket-messages.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Literal

import audioop

INPUT_RATE = 8000
OUTPUT_RATE = 16000
SAMPLE_WIDTH = 2
MAX_INPUT_BYTES = 8000  # One-second ceiling; websocket readers enforce their own queue bound.
MAX_OUTPUT_BYTES = 3200
Track = Literal["inbound", "outbound"]
Role = Literal["END_USER", "HUMAN_AGENT"]


@dataclass(frozen=True)
class ConvertedAudio:
    pcm: bytes
    sample_offset: int
    input_samples: int
    missing_chunks: int

    @property
    def samples(self) -> int:
        return len(self.pcm) // SAMPLE_WIDTH

    def frames(self) -> tuple[bytes, ...]:
        """Bound each provider write without changing samples or their order."""
        return tuple(
            self.pcm[index : index + MAX_OUTPUT_BYTES]
            for index in range(0, len(self.pcm), MAX_OUTPUT_BYTES)
        )


class MulawTrackDecoder:
    """One interpolation state and chunk clock per track, never global sequence.

    Gaps reset interpolation (never interpolate across missing speech) and are
    explicitly returned to the caller for degradation reporting. Duplicate or
    decreasing chunk IDs reject before changing any state. The resampler emits
    2*N-1 samples on a fresh segment; flush pads its final half-sample interval
    with the final sample once. Sample offsets count actual emitted PCM only.
    """

    def __init__(self) -> None:
        self._state: Any = None
        self._last_chunk: int | None = None
        self._tail = b""
        self._samples = 0
        self._closed = False

    def reset(self) -> None:
        """Start a new stream/segment explicitly, clearing its sample clock."""
        self._state = None
        self._last_chunk = None
        self._tail = b""
        self._samples = 0
        self._closed = False

    def decode(self, mulaw: bytes, chunk: int) -> ConvertedAudio:
        if self._closed:
            raise ValueError("Decoder was flushed; reset before starting another segment")
        if (
            isinstance(chunk, bool)
            or not isinstance(chunk, int)
            or chunk < 1
            or (self._last_chunk is not None and chunk <= self._last_chunk)
        ):
            raise ValueError("Media chunks must increase independently on each track")
        if not isinstance(mulaw, bytes) or not 1 <= len(mulaw) <= MAX_INPUT_BYTES:
            raise ValueError("PCMU payload must contain at most one second of nonempty audio")
        missing = chunk - self._last_chunk - 1 if self._last_chunk is not None else chunk - 1
        # Pad the previous segment before resetting; do not discard its tail.
        prefix = self._tail if missing and self._last_chunk is not None else b""
        state = None if missing else self._state
        linear = audioop.ulaw2lin(mulaw, SAMPLE_WIDTH)
        resampled, state = audioop.ratecv(linear, SAMPLE_WIDTH, 1, INPUT_RATE, OUTPUT_RATE, state)
        # audioop uses native-endian int16; Google's LINEAR16 wire is little-endian.
        if sys.byteorder != "little":
            resampled = audioop.byteswap(resampled, SAMPLE_WIDTH)
        pcm = prefix + resampled
        result = ConvertedAudio(pcm, self._samples, len(mulaw), missing)
        self._state, self._last_chunk = state, chunk
        self._tail = resampled[-SAMPLE_WIDTH:]
        self._samples += result.samples
        return result

    def flush(self) -> ConvertedAudio:
        """Emit the final sample interval exactly once, then require a reset."""
        result = ConvertedAudio(self._tail, self._samples, 0, 0)
        self._closed = True
        self._tail = b""
        self._samples += result.samples
        return result


@dataclass(frozen=True)
class AttributedAudio:
    parent_call_sid: str
    stream_sid: str
    track: Track
    role: Role
    audio: ConvertedAudio
    provenance: str = "twilio_parent_call_track"


class ParentCallAudio:
    """A stream must bind to the expected parent before any role is assigned."""

    def __init__(self, expected_parent_call_sid: str, start_call_sid: str, stream_sid: str):
        if not expected_parent_call_sid or start_call_sid != expected_parent_call_sid or not stream_sid:
            raise ValueError("Media Stream does not belong to the expected parent call")
        self.parent_call_sid = expected_parent_call_sid
        self.stream_sid = stream_sid
        self._tracks = {"inbound": MulawTrackDecoder(), "outbound": MulawTrackDecoder()}

    def decode(self, stream_sid: str, track: Track, chunk: int, mulaw: bytes) -> AttributedAudio:
        if stream_sid != self.stream_sid or track not in self._tracks:
            raise ValueError("Unknown Media Stream or track")
        role: Role = "END_USER" if track == "inbound" else "HUMAN_AGENT"
        return AttributedAudio(
            self.parent_call_sid,
            self.stream_sid,
            track,
            role,
            self._tracks[track].decode(mulaw, chunk),
        )

    def flush(self) -> tuple[AttributedAudio, AttributedAudio]:
        return (
            AttributedAudio(
                self.parent_call_sid,
                self.stream_sid,
                "inbound",
                "END_USER",
                self._tracks["inbound"].flush(),
            ),
            AttributedAudio(
                self.parent_call_sid,
                self.stream_sid,
                "outbound",
                "HUMAN_AGENT",
                self._tracks["outbound"].flush(),
            ),
        )


__all__ = [
    "AttributedAudio",
    "ConvertedAudio",
    "MAX_OUTPUT_BYTES",
    "MulawTrackDecoder",
    "ParentCallAudio",
    "Role",
    "Track",
]
