"""Agent Assist BiDi audio stream and pure response normalization."""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Protocol

from google.api_core.client_options import ClientOptions
from google.cloud import dialogflow_v2beta1

from companion_gateway.provider.bidi_assist import (
    build_suggestion_input_request_from_mapping,
    extract_intermediate_tool_calls,
)

SILENCE_PRIMER = b"\x00" * 3_200
SPEAKING_SILENCE_PRIMER = b"\x00" * 8_000
SPEAKING_KEEPALIVE_SECONDS = 0.25
IDLE_KEEPALIVE_SECONDS = 3.0
DEFAULT_IDLE_SECONDS = IDLE_KEEPALIVE_SECONDS
DEFAULT_ROTATION_SECONDS = 95.0
ROTATION_GRACE_SECONDS = 15.0
DEFAULT_CLOSE_DRAIN_SECONDS = 1.0
PROVIDER_STREAM_QUEUE_BYTES = 3_200
ROTATION_OVERLAP_BYTES = 32_000
SHED_LOG_SECONDS = 5.0
_SAMPLE_RATE_HERTZ = 16_000

_LOGGER = logging.getLogger(__name__)
_CLIENT_CACHE: dict[tuple[str, str], dialogflow_v2beta1.ParticipantsAsyncClient] = {}


class BidiResponseNormalizationError(RuntimeError):
    """Fixed, content-free failure for an invalid provider response."""

    def __init__(self) -> None:
        super().__init__("provider BiDi response is invalid")


@dataclass(frozen=True, slots=True)
class BidiStreamContext:
    """Exact audio position owned by one provider stream generation."""

    generation: int
    stream_start_sample_index: int
    overlap_end_sample_index: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.generation, bool)
            or self.generation < 0
            or isinstance(self.stream_start_sample_index, bool)
            or self.stream_start_sample_index < 0
            or isinstance(self.overlap_end_sample_index, bool)
            or self.overlap_end_sample_index < self.stream_start_sample_index
        ):
            raise ValueError("provider stream context is invalid")


@dataclass(frozen=True, slots=True)
class BidiRecognition:
    text: str
    is_final: bool
    speech_end_offset_seconds: float
    speech_end_offset_sample_index: int | None = None
    stream_generation: int = 0
    stream_start_sample_index: int = 0
    overlap_end_sample_index: int = 0

    def __post_init__(self) -> None:
        seconds = self.speech_end_offset_seconds
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("provider recognition offset is invalid")
        sample_index = self.speech_end_offset_sample_index
        if sample_index is None:
            sample_index = round(seconds * _SAMPLE_RATE_HERTZ)
            object.__setattr__(self, "speech_end_offset_sample_index", sample_index)
        context = BidiStreamContext(
            generation=self.stream_generation,
            stream_start_sample_index=self.stream_start_sample_index,
            overlap_end_sample_index=self.overlap_end_sample_index,
        )
        del context
        if isinstance(sample_index, bool) or sample_index < 0:
            raise ValueError("provider recognition sample offset is invalid")

    @property
    def call_end_sample_index(self) -> int:
        assert self.speech_end_offset_sample_index is not None
        return self.stream_start_sample_index + self.speech_end_offset_sample_index

    @property
    def from_rotation_overlap(self) -> bool:
        return (
            self.stream_generation > 0
            and self.stream_start_sample_index <= self.call_end_sample_index
            and self.call_end_sample_index <= self.overlap_end_sample_index
        )


@dataclass(frozen=True, slots=True)
class NormalizedBidiResponse:
    recognition: BidiRecognition | None = None
    message: dict[str, Any] | None = None
    suggestion_payload: dict[str, Any] | None = None


class StartedProviderAudioStream(Protocol):
    async def start(self) -> None: ...

    async def send_audio(self, value: bytes) -> None: ...

    async def close(self) -> None: ...


def _message_json(value: Any) -> dict[str, Any] | None:
    if not value or not getattr(value, "name", None):
        return None
    decoded = json.loads(type(value).to_json(value))
    return decoded if isinstance(decoded, dict) else None


def _duration_sample_index(value: object) -> int:
    seconds = getattr(value, "seconds", None)
    nanos = getattr(value, "nanos", None)
    if (
        not isinstance(seconds, bool)
        and isinstance(seconds, int)
        and not isinstance(nanos, bool)
        and isinstance(nanos, int)
        and seconds >= 0
        and 0 <= nanos < 1_000_000_000
    ):
        return seconds * _SAMPLE_RATE_HERTZ + (nanos * _SAMPLE_RATE_HERTZ + 500_000_000) // 1_000_000_000
    total_seconds = getattr(value, "total_seconds", None)
    if not callable(total_seconds):
        raise BidiResponseNormalizationError()
    try:
        numeric = float(total_seconds())
    except (TypeError, ValueError, OverflowError):
        raise BidiResponseNormalizationError() from None
    if not math.isfinite(numeric) or numeric < 0:
        raise BidiResponseNormalizationError()
    return round(numeric * _SAMPLE_RATE_HERTZ)


def normalize_bidi_response(response: Any) -> NormalizedBidiResponse:
    recognition = None
    raw_recognition = getattr(response, "recognition_result", None)
    raw_text = str(getattr(raw_recognition, "transcript", "")).strip()
    if len(raw_text) > 4_000:
        raise BidiResponseNormalizationError()
    if raw_recognition is not None and raw_text:
        offset = getattr(raw_recognition, "speech_end_offset", None)
        sample_index = _duration_sample_index(offset) if offset is not None else 0
        seconds = sample_index / _SAMPLE_RATE_HERTZ
        recognition = BidiRecognition(
            text=raw_text,
            is_final=bool(raw_recognition.is_final),
            speech_end_offset_seconds=seconds,
            speech_end_offset_sample_index=sample_index,
        )

    message = None
    human_suggestions: list[dict[str, Any]] = []
    end_user_suggestions: list[dict[str, Any]] = []
    analyze = getattr(response, "analyze_content_response", None)
    if analyze:
        message = _message_json(getattr(analyze, "message", None))
        has_human = bool(getattr(analyze, "human_agent_suggestion_results", None))
        has_end_user = bool(getattr(analyze, "end_user_suggestion_results", None))
        if has_human or has_end_user:
            decoded = json.loads(type(analyze).to_json(analyze))
            if has_human:
                accepted = decoded.get("humanAgentSuggestionResults") or []
                human_suggestions.extend(item for item in accepted if isinstance(item, dict))
            if has_end_user:
                accepted_eu = decoded.get("endUserSuggestionResults") or []
                end_user_suggestions.extend(item for item in accepted_eu if isinstance(item, dict))

    intermediate_tools = extract_intermediate_tool_calls(response)
    if intermediate_tools:
        human_suggestions.append(
            {
                "generateCompanionSuggestionsResponse": {
                    "companionSuggestion": {
                        "toolCalls": intermediate_tools,
                    }
                }
            }
        )

    suggestion_payload: dict[str, Any] | None = None
    if human_suggestions or end_user_suggestions:
        suggestion_payload = {}
        if human_suggestions:
            suggestion_payload["humanAgentSuggestionResults"] = human_suggestions
        if end_user_suggestions:
            suggestion_payload["endUserSuggestionResults"] = end_user_suggestions

    return NormalizedBidiResponse(
        recognition=recognition,
        message=message,
        suggestion_payload=suggestion_payload,
    )


def build_voice_session_config(
    phrase_hints: Sequence[str] = (),
    *,
    language_code: str = "",
) -> dict[str, Any]:
    """Build ``voice_session_config`` dict with optional language code and phrase hints."""
    cfg: dict[str, Any] = {
        "input_audio_encoding": dialogflow_v2beta1.AudioEncoding.AUDIO_ENCODING_LINEAR_16,
        "input_audio_sample_rate_hertz": 16_000,
    }
    lang = str(language_code or "").strip()
    if lang:
        cfg["language_code"] = lang
    cleaned_hints: list[str] = []
    for hint in phrase_hints or ():
        text = str(hint or "").strip()
        if text and text not in cleaned_hints:
            cleaned_hints.append(text[:120])
    if cleaned_hints:
        cfg["phrase_hints"] = cleaned_hints[:100]
    return cfg


def _config_request(
    participant_name: str,
    *,
    language_code: str = "",
    phrase_hints: Sequence[str] = (),
) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    voice_cfg = build_voice_session_config(phrase_hints, language_code=language_code)
    try:
        return dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
            config={
                "participant": participant_name,
                "voice_session_config": voice_cfg,
            }
        )
    except (TypeError, ValueError):
        return dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
            config={
                "participant": participant_name,
                "voice_session_config": {
                    key: val
                    for key, val in voice_cfg.items()
                    if key not in {"language_code", "phrase_hints"}
                },
            }
        )


def _audio_request(value: bytes) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    return dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
        input=dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.Input(audio=value)
    )


def _resolve_api_endpoint(location_or_endpoint: str) -> str:
    if "dialogflow.googleapis.com" in location_or_endpoint:
        return location_or_endpoint
    host = (
        "dialogflow.googleapis.com"
        if location_or_endpoint == "global"
        else f"{location_or_endpoint}-dialogflow.googleapis.com"
    )
    return f"{host}:443"


def get_participants_client(
    location_or_endpoint: str,
    quota_project_id: str = "",
) -> dialogflow_v2beta1.ParticipantsAsyncClient:
    """Return a cached ParticipantsAsyncClient keyed by (endpoint, quota_project_id)."""
    api_endpoint = _resolve_api_endpoint(location_or_endpoint)
    cache_key = (api_endpoint, quota_project_id)
    cached = _CLIENT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    options = ClientOptions(
        api_endpoint=api_endpoint,
        quota_project_id=quota_project_id or None,
    )
    client = dialogflow_v2beta1.ParticipantsAsyncClient(client_options=options)
    _CLIENT_CACHE[cache_key] = client
    return client


async def close_cached_clients() -> None:
    """Close all cached ParticipantsAsyncClient gRPC transports and clear cache."""
    clients = list(_CLIENT_CACHE.values())
    _CLIENT_CACHE.clear()
    for client in clients:
        transport = getattr(client, "transport", None)
        close_fn = getattr(transport, "close", None)
        if callable(close_fn):
            result = close_fn()
            if asyncio.iscoroutine(result):
                await result


def _default_client(api_endpoint: str, quota_project_id: str) -> dialogflow_v2beta1.ParticipantsAsyncClient:
    return get_participants_client(api_endpoint, quota_project_id)


def _provider_request_target(participant_name: str) -> tuple[str, str]:
    parts = participant_name.split("/")
    if (
        len(parts) < 6
        or parts[0] != "projects"
        or parts[2] != "locations"
        or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", parts[1]) is None
        or re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", parts[3]) is None
    ):
        raise ValueError("provider resource has an invalid project or location")
    project_id = parts[1]
    location_id = parts[3]
    host = (
        "dialogflow.googleapis.com" if location_id == "global" else f"{location_id}-dialogflow.googleapis.com"
    )
    return f"{host}:443", project_id


class AgentAssistBidiStream:
    """One participant stream with config-first framing and silence keepalive."""

    def __init__(
        self,
        *,
        participant_name: str,
        on_response: Callable[[NormalizedBidiResponse], Awaitable[None]],
        client_factory: Callable[[str, str], Any] = _default_client,
        idle_seconds: float = DEFAULT_IDLE_SECONDS,
        speaking_keepalive_seconds: float = SPEAKING_KEEPALIVE_SECONDS,
        is_speaking: Callable[[], bool] | None = None,
        close_drain_seconds: float = DEFAULT_CLOSE_DRAIN_SECONDS,
        on_failure: Callable[[Exception], Awaitable[None]] | None = None,
        stream_context: BidiStreamContext | None = None,
        language_code: str = "",
        phrase_hints: Sequence[str] = (),
    ) -> None:
        self.participant_name = participant_name
        self.language_code = str(language_code or "").strip()
        self.phrase_hints = tuple(phrase_hints or ())
        self._on_response = on_response
        self._client_factory = client_factory
        self._idle_seconds = idle_seconds
        self._speaking_keepalive_seconds = speaking_keepalive_seconds
        self._is_speaking_cb = is_speaking
        self._speaking = False
        self._close_drain_seconds = close_drain_seconds
        self._on_failure = on_failure or (lambda _error: asyncio.sleep(0))
        self._stream_context = stream_context or BidiStreamContext(0, 0, 0)
        self._audio: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=1)
        self._injected_audio: asyncio.Queue[bytes] = asyncio.Queue()
        self._control: asyncio.Queue[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest] = asyncio.Queue()
        self._primer_consumed = asyncio.Event()
        self._failure_event = asyncio.Event()
        self._failure: Exception | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._started = False
        self._closed = False
        self.shed_frames = 0
        self.shed_pcm_bytes = 0
        self._shed_logged_at = 0.0

    def set_speaking(self, speaking: bool) -> None:
        self._speaking = bool(speaking)

    def _is_currently_speaking(self) -> bool:
        if self._is_speaking_cb is not None:
            return bool(self._is_speaking_cb())
        return self._speaking

    async def start(self) -> None:
        if self._started:
            return
        api_endpoint, project_id = _provider_request_target(self.participant_name)
        client = self._client_factory(api_endpoint, project_id)
        responses = await client.bidi_streaming_analyze_content(requests=self._request_iterator())
        self._reader_task = asyncio.create_task(self._read_responses(responses))
        try:
            await asyncio.wait_for(self._primer_consumed.wait(), timeout=5)
        except TimeoutError:
            await self.close()
            raise RuntimeError("provider did not consume the voice primer") from None
        if self._reader_task.done():
            await self._reader_task
            raise RuntimeError("provider stream ended before media readiness") from self._failure
        self._started = True

    async def send_suggestion_input(
        self,
        *,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str] | None = None,
        send_time: datetime | None = None,
    ) -> bool:
        """Enqueue priority ``TurnInput.suggestion_input`` without audio queue shedding."""
        if not self._started or self._closed or self._failure is not None:
            return False
        req = build_suggestion_input_request_from_mapping(
            action=action,
            answer_record=answer_record,
            parameters=parameters,
            send_time=send_time,
        )
        self._control.put_nowait(req)
        return True

    async def send_audio(self, value: bytes) -> None:
        if not self._started or self._closed:
            raise RuntimeError("provider stream is not active")
        if len(value) > PROVIDER_STREAM_QUEUE_BYTES:
            raise RuntimeError("provider audio frame exceeds the stream bound")
        if self._failure is not None:
            raise RuntimeError("provider stream failed") from self._failure
        # Queue pressure sheds the stale queued frame so the newest audio is
        # always admitted and this send never blocks the caller or the socket.
        while True:
            try:
                dropped = self._audio.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._audio.task_done()
            if dropped is None:
                # The close sentinel is not audio; restore it and stop.
                self._audio.put_nowait(None)
                raise RuntimeError("provider stream is not active")
            self.shed_frames += 1
            self.shed_pcm_bytes += len(dropped)
            self._log_shed()
        self._audio.put_nowait(value)

    async def enqueue_audio(self, value: bytes) -> None:
        """Losslessly enqueue pre-rendered or rotation-replayed PCM frames in FIFO order."""
        if not self._started or self._closed:
            raise RuntimeError("provider stream is not active")
        if len(value) > PROVIDER_STREAM_QUEUE_BYTES:
            raise RuntimeError("provider audio frame exceeds the stream bound")
        if self._failure is not None:
            raise RuntimeError("provider stream failed") from self._failure
        self._injected_audio.put_nowait(value)

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._audio.put_nowait(None)
        except asyncio.QueueFull:
            while not self._audio.empty():
                self._audio.get_nowait()
                self._audio.task_done()
            self._audio.put_nowait(None)
        await asyncio.sleep(0)
        if self._reader_task is not None and self._reader_task is not asyncio.current_task():
            try:
                await asyncio.wait_for(
                    asyncio.shield(self._reader_task),
                    timeout=self._close_drain_seconds,
                )
            except TimeoutError:
                self._reader_task.cancel()
                await asyncio.gather(
                    self._reader_task,
                    return_exceptions=True,
                )

    async def _request_iterator(
        self,
    ) -> AsyncIterator[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest]:
        yield _config_request(
            self.participant_name,
            language_code=self.language_code,
            phrase_hints=self.phrase_hints,
        )
        yield _audio_request(SILENCE_PRIMER)
        self._primer_consumed.set()
        while True:
            while not self._control.empty():
                ctrl_req = self._control.get_nowait()
                self._control.task_done()
                yield ctrl_req

            while not self._closed and not self._injected_audio.empty():
                while not self._control.empty():
                    ctrl_req = self._control.get_nowait()
                    self._control.task_done()
                    yield ctrl_req
                inj_val = self._injected_audio.get_nowait()
                try:
                    yield _audio_request(inj_val)
                finally:
                    self._injected_audio.task_done()

            timeout = (
                self._speaking_keepalive_seconds
                if self._is_currently_speaking()
                else self._idle_seconds
            )
            audio_task = asyncio.create_task(self._audio.get())
            injected_task = asyncio.create_task(self._injected_audio.get())
            ctrl_task = asyncio.create_task(self._control.get())
            done, pending = await asyncio.wait(
                {audio_task, injected_task, ctrl_task},
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p in pending:
                p.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

            if ctrl_task in done:
                ctrl_req = ctrl_task.result()
                self._control.task_done()
                yield ctrl_req

            if injected_task in done:
                inj_val = injected_task.result()
                try:
                    yield _audio_request(inj_val)
                finally:
                    self._injected_audio.task_done()

            if audio_task in done:
                value = audio_task.result()
                if value is None:
                    self._audio.task_done()
                    return
                try:
                    yield _audio_request(value)
                finally:
                    self._audio.task_done()
            elif ctrl_task not in done and injected_task not in done:
                keepalive = (
                    SPEAKING_SILENCE_PRIMER
                    if self._is_currently_speaking()
                    else SILENCE_PRIMER
                )
                yield _audio_request(keepalive)

    def _log_shed(self) -> None:
        """Record shed counts/duration only; never audio or its contents."""

        now = time.monotonic()
        if now - self._shed_logged_at < SHED_LOG_SECONDS:
            return
        self._shed_logged_at = now
        _LOGGER.warning(
            "provider audio shed total_frames=%d total_pcm_bytes=%d",
            self.shed_frames,
            self.shed_pcm_bytes,
        )

    async def _read_responses(self, responses: Any) -> None:
        try:
            async for response in responses:
                normalized = normalize_bidi_response(response)
                recognition = normalized.recognition
                if recognition is not None:
                    recognition = replace(
                        recognition,
                        stream_generation=self._stream_context.generation,
                        stream_start_sample_index=self._stream_context.stream_start_sample_index,
                        overlap_end_sample_index=self._stream_context.overlap_end_sample_index,
                    )
                    normalized = replace(normalized, recognition=recognition)
                await self._on_response(normalized)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._failure = exc
            self._failure_event.set()
            await self._on_failure(exc)
        else:
            if not self._closed:
                error = RuntimeError("provider response stream ended")
                self._failure = error
                self._failure_event.set()
                await self._on_failure(error)


@dataclass(frozen=True, slots=True)
class _BufferedAudio:
    start_sample_index: int
    end_sample_index: int
    value: bytes


class RotatingProviderAudioStream:
    """Open the replacement before closing a stream at the rotation boundary."""

    def __init__(
        self,
        *,
        open_stream: Callable[..., Awaitable[StartedProviderAudioStream]],
        monotonic: Callable[[], float] = time.monotonic,
        rotation_seconds: float = DEFAULT_ROTATION_SECONDS,
        language_code: str = "en-US",
    ) -> None:
        self._open_stream = open_stream
        self._monotonic = monotonic
        self._rotation_seconds = rotation_seconds
        self.language_code = str(language_code or "en-US").strip() or "en-US"
        self.rotations = 0
        self._current: StartedProviderAudioStream | None = None
        self._opened_at = 0.0
        self._lock = asyncio.Lock()
        self._audio_sample_index = 0
        self._latest_final_sample_index = 0
        self._stream_generation = 0
        self._overlap: deque[_BufferedAudio] = deque()
        self._overlap_bytes = 0

    async def _invoke_open_stream(self, context: BidiStreamContext) -> StartedProviderAudioStream:
        try:
            return await self._open_stream(context, language_code=self.language_code)
        except TypeError:
            return await self._open_stream(context)

    async def start(self) -> None:
        async with self._lock:
            if self._current is not None:
                return
            candidate = await self._invoke_open_stream(BidiStreamContext(0, 0, 0))
            try:
                await candidate.start()
            except BaseException:
                await self._close_failed_candidate(candidate)
                raise
            self._current = candidate
            self._opened_at = self._monotonic()

    async def _rotate_locked(self) -> None:
        assert self._current is not None
        replay = self._rotation_replay()
        previous = self._current
        stream_start = replay[0].start_sample_index if replay else self._audio_sample_index
        next_generation = self._stream_generation + 1
        replacement = await self._invoke_open_stream(
            BidiStreamContext(
                generation=next_generation,
                stream_start_sample_index=stream_start,
                overlap_end_sample_index=self._audio_sample_index,
            )
        )
        try:
            await replacement.start()
            enqueuer = getattr(replacement, "enqueue_audio", None)
            for buffered in replay:
                if callable(enqueuer):
                    await enqueuer(buffered.value)
                else:
                    await replacement.send_audio(buffered.value)
        except BaseException:
            await self._close_failed_candidate(replacement)
            raise
        self._stream_generation = next_generation
        self.rotations += 1
        self._current = replacement
        self._opened_at = self._monotonic()
        await previous.close()

    async def set_language_code(self, language_code: str) -> bool:
        """Switch live STT language code and immediately rotate an active audio stream."""
        normalized = str(language_code or "en-US").strip() or "en-US"
        async with self._lock:
            if normalized == self.language_code:
                return False
            self.language_code = normalized
            if self._current is not None:
                if self._overlap and self._overlap[0].start_sample_index > self._latest_final_sample_index:
                    self._latest_final_sample_index = self._overlap[0].start_sample_index
                await self._rotate_locked()
            return True

    async def send_suggestion_input(
        self,
        *,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str] | None = None,
        send_time: datetime | None = None,
    ) -> bool:
        async with self._lock:
            current = self._current
        if current is None:
            return False
        sender = getattr(current, "send_suggestion_input", None)
        if not callable(sender):
            return False
        return bool(
            await sender(
                action=action,
                answer_record=answer_record,
                parameters=parameters,
                send_time=send_time,
            )
        )

    async def send_audio(self, value: bytes) -> None:
        async with self._lock:
            if self._current is None:
                raise RuntimeError("provider stream is not active")
            if self._monotonic() - self._opened_at >= self._rotation_seconds:
                await self._rotate_locked()
            if not value or len(value) % 2:
                raise RuntimeError("provider audio frame is not whole PCM samples")
            sample_count = len(value) // 2
            buffered = _BufferedAudio(
                start_sample_index=self._audio_sample_index,
                end_sample_index=self._audio_sample_index + sample_count,
                value=value,
            )
            self._audio_sample_index = buffered.end_sample_index
            self._overlap.append(buffered)
            self._overlap_bytes += len(value)
            self._trim_overlap()
            await self._current.send_audio(value)

    async def enqueue_audio(self, value: bytes) -> None:
        """Losslessly enqueue pre-rendered PCM while maintaining sample indices and overlap."""
        async with self._lock:
            if self._current is None:
                raise RuntimeError("provider stream is not active")
            if self._monotonic() - self._opened_at >= self._rotation_seconds:
                await self._rotate_locked()
            if not value or len(value) % 2:
                raise RuntimeError("provider audio frame is not whole PCM samples")
            sample_count = len(value) // 2
            buffered = _BufferedAudio(
                start_sample_index=self._audio_sample_index,
                end_sample_index=self._audio_sample_index + sample_count,
                value=value,
            )
            self._audio_sample_index = buffered.end_sample_index
            self._overlap.append(buffered)
            self._overlap_bytes += len(value)
            self._trim_overlap()
            enqueuer = getattr(self._current, "enqueue_audio", None)
            if callable(enqueuer):
                await enqueuer(value)
            else:
                await self._current.send_audio(value)

    @staticmethod
    async def _close_failed_candidate(candidate: StartedProviderAudioStream) -> None:
        try:
            await candidate.close()
        except Exception:
            # Preserve the setup failure; the candidate is never installed.
            return

    def note_final_sample_index(self, sample_index: int) -> None:
        if isinstance(sample_index, bool) or sample_index < 0:
            raise ValueError("provider final sample offset is invalid")
        self._latest_final_sample_index = max(
            self._latest_final_sample_index,
            min(sample_index, self._audio_sample_index),
        )
        self._trim_overlap()

    def note_final_offset(self, seconds: float) -> None:
        """Compatibility adapter for callers that have only an absolute offset."""

        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError("provider final offset is invalid")
        self.note_final_sample_index(round(seconds * _SAMPLE_RATE_HERTZ))

    async def close(self) -> None:
        async with self._lock:
            if self._current is None:
                return
            current = self._current
            self._current = None
            await current.close()

    def _trim_overlap(self) -> None:
        while self._overlap and (self._overlap[0].end_sample_index <= self._latest_final_sample_index):
            removed = self._overlap.popleft()
            self._overlap_bytes -= len(removed.value)
        while self._overlap and self._overlap_bytes > ROTATION_OVERLAP_BYTES:
            removed = self._overlap.popleft()
            self._overlap_bytes -= len(removed.value)

    def _rotation_replay(self) -> list[_BufferedAudio]:
        if self._overlap and self._overlap[0].start_sample_index > self._latest_final_sample_index:
            raise RuntimeError("provider rotation overlap no longer covers the latest final offset")
        return [value for value in self._overlap if value.end_sample_index > self._latest_final_sample_index]
