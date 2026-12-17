"""Full BiDi streaming assist manager for text turns and HITL suggestion input (GDC-017).

Drives ``ParticipantsAsyncClient.bidi_streaming_analyze_content`` for persistent
per-participant text sessions (``TextSessionConfig``, proto field ``6`` on
``BidiStreamingAnalyzeContentRequest.Config``) and HITL tool confirmations
(``TurnInput.suggestion_input``, proto field ``6``), eliminating Pub/Sub fan-out
as a runtime requirement while gracefully falling back to REST ``analyzeContent``
whenever ``TextSessionConfig`` is unavailable on a given project/region.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Mapping
from dataclasses import replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from google.cloud import dialogflow_v2beta1

if TYPE_CHECKING:
    from companion_gateway.provider.dialogflow import ProviderMessageSubmission

BidiClientFactory = Callable[[str, str], Any]

_LOGGER = logging.getLogger(__name__)

# Protobuf wire tags for newer v2beta1 fields omitted from older PyPI stubs:
#   Config.text_session_config = field 6, length-delimited (wire type 2) -> 0x32
#   TurnInput.suggestion_input = field 6, length-delimited (wire type 2) -> 0x32
#   BidiStreamingAnalyzeContentResponse.intermediate_tool_call_events = field 6
_FIELD_6_LEN_TAG = b"\x32"
TEXT_STREAM_ROTATION_SECONDS = 270.0
DEFAULT_TURN_TIMEOUT_SECONDS = 30.0
_UNSUPPORTED_TEXT_SESSION_MARKERS = (
    "text_session_config",
    "textsessionconfig",
    "unimplemented",
    "not supported",
    "permission_denied",
    "invalid_argument",
)


def encode_varint(value: int) -> bytes:
    """Encode a non-negative integer as a protobuf base-128 varint."""
    if value < 0:
        raise ValueError("varint must be non-negative")
    out = bytearray()
    remaining = value
    while True:
        byte = remaining & 0x7F
        remaining >>= 7
        if remaining:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def decode_varint(raw: bytes, offset: int = 0) -> tuple[int, int]:
    """Decode one protobuf varint starting at ``offset`` -> ``(value, next_offset)``."""
    result = 0
    shift = 0
    idx = offset
    length = len(raw)
    while idx < length:
        byte = raw[idx]
        idx += 1
        result |= (byte & 0x7F) << shift
        if not (byte & 0x80):
            return result, idx
        shift += 7
        if shift >= 64:
            raise ValueError("malformed protobuf varint")
    raise ValueError("truncated protobuf varint")


def iter_wire_fields(raw: bytes) -> Iterator[tuple[int, int, bytes | int]]:
    """Yield ``(field_number, wire_type, payload)`` across a serialized protobuf message."""
    offset = 0
    total = len(raw)
    while offset < total:
        tag, offset = decode_varint(raw, offset)
        field_number = tag >> 3
        wire_type = tag & 0x07
        if field_number <= 0:
            raise ValueError("invalid protobuf field number")
        if wire_type == 0:
            val, offset = decode_varint(raw, offset)
            yield field_number, wire_type, val
        elif wire_type == 1:
            if offset + 8 > total:
                raise ValueError("truncated fixed64 field")
            yield field_number, wire_type, raw[offset : offset + 8]
            offset += 8
        elif wire_type == 2:
            size, offset = decode_varint(raw, offset)
            if offset + size > total:
                raise ValueError("truncated length-delimited field")
            yield field_number, wire_type, raw[offset : offset + size]
            offset += size
        elif wire_type == 5:
            if offset + 4 > total:
                raise ValueError("truncated fixed32 field")
            yield field_number, wire_type, raw[offset : offset + 4]
            offset += 4
        else:
            raise ValueError(f"unsupported protobuf wire type {wire_type}")


def iter_length_delimited_fields(raw: bytes, field_number: int) -> Iterator[bytes]:
    """Yield raw bytes for every length-delimited occurrence of ``field_number``."""
    for fnum, wtype, payload in iter_wire_fields(raw):
        if fnum == field_number and wtype == 2 and isinstance(payload, bytes):
            yield payload


def build_text_config_request(
    participant_name: str,
) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    """Build config-first ``BidiStreamingAnalyzeContentRequest`` with ``TextSessionConfig`` (field 6)."""
    req = dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
        config={"participant": participant_name}
    )
    type(req).pb(req).config.MergeFromString(_FIELD_6_LEN_TAG + b"\x00")
    return req


def build_text_turn_request(
    text: str,
) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    """Build a ``TurnInput.text`` frame for ``BidiStreamingAnalyzeContent``."""
    return dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
        input=dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.Input(
            turn=dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.TurnInput(text=text)
        )
    )


def build_suggestion_input_request(
    suggestion_input: dialogflow_v2beta1.SuggestionInput,
) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    """Encode ``TurnInput.suggestion_input`` (field 6) onto a ``BidiStreamingAnalyzeContentRequest``."""
    si_bytes = dialogflow_v2beta1.SuggestionInput.serialize(suggestion_input)
    req = dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest(
        input=dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.Input(
            turn=dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest.TurnInput()
        )
    )
    wire = _FIELD_6_LEN_TAG + encode_varint(len(si_bytes)) + si_bytes
    type(req).pb(req).input.turn.MergeFromString(wire)
    return req


def build_suggestion_input_request_from_mapping(
    *,
    action: str,
    answer_record: str,
    parameters: Mapping[str, str] | None = None,
    send_time: datetime | None = None,
) -> dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest:
    """Build a ``TurnInput.suggestion_input`` frame from validated action/answerRecord/parameters."""
    effective_time = send_time or datetime.now(UTC)
    action_enum = getattr(
        dialogflow_v2beta1.SuggestionInput.Action,
        action.upper(),
        dialogflow_v2beta1.SuggestionInput.Action.ACTION_UNSPECIFIED,
    )
    payload_kwargs: dict[str, Any] = {
        "action": action_enum,
        "answer_record": answer_record,
        "send_time": effective_time,
    }
    if parameters:
        # SuggestionInput.parameters is google.protobuf.Struct on v2beta1
        payload_kwargs["parameters"] = dict(parameters)
    try:
        si = dialogflow_v2beta1.SuggestionInput(**payload_kwargs)
    except (TypeError, ValueError):
        payload_kwargs.pop("parameters", None)
        si = dialogflow_v2beta1.SuggestionInput(**payload_kwargs)
    return build_suggestion_input_request(si)


def extract_intermediate_tool_calls(response: Any) -> list[dict[str, Any]]:
    """Decode ``BidiStreamingAnalyzeContentResponse.intermediate_tool_call_events`` (field 6).

    Handles both direct attribute access (newer stubs / test doubles) and raw
    unknown protobuf wire bytes preserved by ``proto-plus``.
    """
    results: list[dict[str, Any]] = []
    direct = getattr(response, "intermediate_tool_call_events", None)
    if direct is not None:
        suggestions = getattr(direct, "tool_call_suggestions", None) or ()
        for item in suggestions:
            if isinstance(item, Mapping):
                info_map = item.get("toolCallInfo") or item.get("tool_call_info") or item
                if isinstance(info_map, Mapping):
                    results.append(dict(info_map))
                continue
            info_obj = getattr(item, "tool_call_info", None)
            if info_obj is not None:
                decoded = json.loads(type(info_obj).to_json(info_obj))
                if isinstance(decoded, dict):
                    results.append(decoded)
        if results:
            return results

    serialize_fn = getattr(type(response), "serialize", None)
    if not callable(serialize_fn):
        return results
    try:
        raw_bytes = serialize_fn(response)
        if not isinstance(raw_bytes, (bytes, bytearray)) or not raw_bytes:
            return results
        for events_bytes in iter_length_delimited_fields(bytes(raw_bytes), 6):
            # ToolCallEvents { repeated ToolCallSuggestion tool_call_suggestions = 1; }
            for suggestion_bytes in iter_length_delimited_fields(events_bytes, 1):
                # ToolCallSuggestion { GeneratorSuggestion.ToolCallInfo tool_call_info = 1; string text_update = 2; }
                for info_bytes in iter_length_delimited_fields(suggestion_bytes, 1):
                    info_msg = dialogflow_v2beta1.GeneratorSuggestion.ToolCallInfo.deserialize(info_bytes)
                    decoded = json.loads(
                        dialogflow_v2beta1.GeneratorSuggestion.ToolCallInfo.to_json(info_msg)
                    )
                    if isinstance(decoded, dict) and decoded:
                        results.append(decoded)
    except Exception:
        _LOGGER.debug("intermediate_tool_call_events wire decode skipped", exc_info=True)
    return results


def _is_unsupported_text_session_error(exc: BaseException) -> bool:
    code_attr = getattr(exc, "code", None)
    code_val = code_attr() if callable(code_attr) else code_attr
    code_name = str(getattr(code_val, "name", code_val) or "").upper()
    if code_name in {"UNIMPLEMENTED", "PERMISSION_DENIED", "INVALID_ARGUMENT"}:
        return True
    text = str(exc).lower()
    return any(marker in text for marker in _UNSUPPORTED_TEXT_SESSION_MARKERS)


class BidiTextParticipantStream:
    """Persistent gRPC ``BidiStreamingAnalyzeContent`` stream for one text participant."""

    def __init__(
        self,
        *,
        call_id: str,
        provider_conversation_name: str,
        participant_name: str,
        participant_role: Literal["caller", "agent"],
        client_factory: Callable[[str, str], Any],
        on_normalized_response: Callable[[Any], Awaitable[None]],
        monotonic: Callable[[], float] = time.monotonic,
        rotation_seconds: float = TEXT_STREAM_ROTATION_SECONDS,
    ) -> None:
        self.call_id = call_id
        self.provider_conversation_name = provider_conversation_name
        self.participant_name = participant_name
        self.participant_role = participant_role
        self._client_factory = client_factory
        self._on_normalized_response = on_normalized_response
        self._monotonic = monotonic
        self._rotation_seconds = rotation_seconds
        self._requests: asyncio.Queue[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest | None] = (
            asyncio.Queue()
        )
        self._turn_lock = asyncio.Lock()
        self._pending_turn: asyncio.Future[ProviderMessageSubmission] | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._opened_at = 0.0
        self._started = False
        self._closed = False
        self._failed: BaseException | None = None

    @property
    def is_healthy(self) -> bool:
        return (
            self._started
            and not self._closed
            and self._failed is None
            and self._reader_task is not None
            and not self._reader_task.done()
        )

    def needs_rotation(self) -> bool:
        if not self._started:
            return False
        return (self._monotonic() - self._opened_at) >= self._rotation_seconds

    async def start(self) -> None:
        if self._started:
            return
        from companion_gateway.media.provider_stream import _provider_request_target

        api_endpoint, project_id = _provider_request_target(self.participant_name)
        client = self._client_factory(api_endpoint, project_id)
        responses = await client.bidi_streaming_analyze_content(requests=self._request_iterator())
        self._opened_at = self._monotonic()
        self._started = True
        self._reader_task = asyncio.create_task(self._read_responses(responses))

    async def send_turn(
        self,
        text: str,
        *,
        timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
    ) -> ProviderMessageSubmission:
        async with self._turn_lock:
            if not self.is_healthy:
                if self._failed is not None:
                    raise self._failed
                raise RuntimeError("BiDi text stream is not active")
            loop = asyncio.get_running_loop()
            waiter: asyncio.Future[ProviderMessageSubmission] = loop.create_future()
            self._pending_turn = waiter
            await self._requests.put(build_text_turn_request(text))
            try:
                return await asyncio.wait_for(waiter, timeout=timeout_seconds)
            finally:
                if self._pending_turn is waiter:
                    self._pending_turn = None

    async def send_suggestion_input(
        self,
        *,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str] | None = None,
        send_time: datetime | None = None,
    ) -> bool:
        if not self.is_healthy:
            return False
        req = build_suggestion_input_request_from_mapping(
            action=action,
            answer_record=answer_record,
            parameters=parameters,
            send_time=send_time,
        )
        await self._requests.put(req)
        return True

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        await self._requests.put(None)
        if self._pending_turn is not None and not self._pending_turn.done():
            self._pending_turn.set_exception(RuntimeError("BiDi text stream closed"))
        if self._reader_task is not None and self._reader_task is not asyncio.current_task():
            try:
                await asyncio.wait_for(asyncio.shield(self._reader_task), timeout=1.0)
            except (TimeoutError, Exception):
                self._reader_task.cancel()
                await asyncio.gather(self._reader_task, return_exceptions=True)

    async def _request_iterator(
        self,
    ) -> AsyncIterator[dialogflow_v2beta1.BidiStreamingAnalyzeContentRequest]:
        yield build_text_config_request(self.participant_name)
        while True:
            item = await self._requests.get()
            if item is None:
                return
            yield item

    async def _read_responses(self, responses: Any) -> None:
        from companion_gateway.media.provider_stream import normalize_bidi_response
        from companion_gateway.provider.dialogflow import ProviderMessageSubmission

        try:
            async for raw_response in responses:
                normalized = normalize_bidi_response(raw_response)
                # Text turns are already appended to the transcript by the message service;
                # clear any stray recognition field while preserving message correlation & suggestions.
                if normalized.recognition is not None:
                    normalized = replace(normalized, recognition=None)

                matched_waiter = False
                if normalized.message is not None and self._pending_turn is not None and not self._pending_turn.done():
                    msg_name = str(normalized.message.get("name") or "")
                    if msg_name:
                        suggestion_list: list[Mapping[str, Any]] = []
                        if normalized.suggestion_payload is not None:
                            for key in ("humanAgentSuggestionResults", "endUserSuggestionResults"):
                                raw_list = normalized.suggestion_payload.get(key)
                                if isinstance(raw_list, list):
                                    suggestion_list.extend(
                                        entry for entry in raw_list if isinstance(entry, Mapping)
                                    )
                        submission = ProviderMessageSubmission(
                            provider_conversation_name=self.provider_conversation_name,
                            provider_message_name=msg_name,
                            suggestion_results=tuple(suggestion_list),
                        )
                        self._pending_turn.set_result(submission)
                        matched_waiter = True

                if normalized.message is not None or normalized.suggestion_payload is not None:
                    if matched_waiter:
                        # Yield once so the caller commits & publishes message.upsert (seq N)
                        # before suggestions/tool calls commit as seq N+1.
                        await asyncio.sleep(0)
                    await self._on_normalized_response(normalized)
        except asyncio.CancelledError:
            raise
        except BaseException as exc:
            self._failed = exc
            if self._pending_turn is not None and not self._pending_turn.done():
                self._pending_turn.set_exception(exc)


class BidiAssistManager:
    """Manages persistent BiDi text streams across active calls with automatic REST fallback."""

    def __init__(
        self,
        *,
        bidi_events: Any,
        client_factory: Callable[[str, str], Any] | None = None,
        monotonic: Callable[[], float] = time.monotonic,
        rotation_seconds: float = TEXT_STREAM_ROTATION_SECONDS,
        turn_timeout_seconds: float = DEFAULT_TURN_TIMEOUT_SECONDS,
    ) -> None:
        from companion_gateway.media.provider_stream import get_participants_client

        self._bidi_events = bidi_events
        self._client_factory = client_factory or get_participants_client
        self._monotonic = monotonic
        self._rotation_seconds = rotation_seconds
        self._turn_timeout_seconds = turn_timeout_seconds
        self._streams: dict[tuple[str, str], BidiTextParticipantStream] = {}
        self._lock = asyncio.Lock()
        self._text_session_unsupported = False

    @property
    def text_session_supported(self) -> bool:
        return not self._text_session_unsupported

    def bind_bidi_events(self, bidi_events: Any) -> None:
        self._bidi_events = bidi_events

    async def send_turn(
        self,
        *,
        call_id: str,
        provider_conversation_name: str,
        participant_name: str,
        participant_role: Literal["caller", "agent"],
        text: str,
    ) -> ProviderMessageSubmission | None:
        """Send one text turn over BiDi streaming, returning ``None`` when REST fallback should run."""
        if self._text_session_unsupported or self._bidi_events is None:
            return None
        from companion_gateway.provider.dialogflow import ProviderError

        for attempt in range(2):
            stream = await self._get_or_open_stream(
                call_id=call_id,
                provider_conversation_name=provider_conversation_name,
                participant_name=participant_name,
                participant_role=participant_role,
            )
            if stream is None:
                return None
            try:
                return await stream.send_turn(text, timeout_seconds=self._turn_timeout_seconds)
            except ProviderError:
                raise
            except BaseException as exc:
                await self._evict_stream(call_id, participant_name, stream)
                if _is_unsupported_text_session_error(exc):
                    _LOGGER.info(
                        "TextSessionConfig unavailable on provider endpoint; falling back to REST analyzeContent"
                    )
                    self._text_session_unsupported = True
                    return None
                if attempt == 1:
                    _LOGGER.warning(
                        "BiDi text stream failed twice for call %s; falling back to REST for this turn",
                        call_id,
                    )
                    return None
        return None

    async def send_suggestion_input(
        self,
        *,
        call_id: str,
        participant_name: str,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str] | None = None,
        send_time: datetime | None = None,
    ) -> bool:
        """Send ``TurnInput.suggestion_input`` on an active HUMAN_AGENT BiDi text stream if open."""
        if self._text_session_unsupported:
            return False
        async with self._lock:
            stream = self._streams.get((call_id, participant_name))
        if stream is None or not stream.is_healthy:
            return False
        return await stream.send_suggestion_input(
            action=action,
            answer_record=answer_record,
            parameters=parameters,
            send_time=send_time,
        )

    async def close_call(self, call_id: str) -> None:
        async with self._lock:
            matching = [
                (key, stream)
                for key, stream in self._streams.items()
                if key[0] == call_id
            ]
            for key, _ in matching:
                self._streams.pop(key, None)
        for _, stream in matching:
            await stream.close()

    async def aclose(self) -> None:
        async with self._lock:
            streams = list(self._streams.values())
            self._streams.clear()
        for stream in streams:
            await stream.close()

    async def _get_or_open_stream(
        self,
        *,
        call_id: str,
        provider_conversation_name: str,
        participant_name: str,
        participant_role: Literal["caller", "agent"],
    ) -> BidiTextParticipantStream | None:
        key = (call_id, participant_name)
        to_close: BidiTextParticipantStream | None = None
        async with self._lock:
            existing = self._streams.get(key)
            if existing is not None and existing.is_healthy and not existing.needs_rotation():
                return existing
            if existing is not None:
                self._streams.pop(key, None)
                to_close = existing

            async def _on_response(normalized: Any) -> None:
                if self._bidi_events is None:
                    return
                try:
                    await self._bidi_events.ingest(
                        application_conversation_id=call_id,
                        provider_conversation_name=provider_conversation_name,
                        participant_role=participant_role,
                        response=normalized,
                    )
                except Exception:
                    _LOGGER.warning("BiDi text response ingest failed for call %s", call_id, exc_info=True)

            created = BidiTextParticipantStream(
                call_id=call_id,
                provider_conversation_name=provider_conversation_name,
                participant_name=participant_name,
                participant_role=participant_role,
                client_factory=self._client_factory,
                on_normalized_response=_on_response,
                monotonic=self._monotonic,
                rotation_seconds=self._rotation_seconds,
            )
            try:
                await created.start()
            except BaseException as exc:
                await created.close()
                if _is_unsupported_text_session_error(exc):
                    self._text_session_unsupported = True
                    return None
                raise
            self._streams[key] = created
        if to_close is not None:
            await to_close.close()
        return created

    async def _evict_stream(
        self,
        call_id: str,
        participant_name: str,
        stream: BidiTextParticipantStream,
    ) -> None:
        key = (call_id, participant_name)
        async with self._lock:
            if self._streams.get(key) is stream:
                self._streams.pop(key, None)
        await stream.close()


__all__ = [
    "BidiAssistManager",
    "BidiClientFactory",
    "BidiTextParticipantStream",
    "DEFAULT_TURN_TIMEOUT_SECONDS",
    "TEXT_STREAM_ROTATION_SECONDS",
    "build_suggestion_input_request",
    "build_suggestion_input_request_from_mapping",
    "build_text_config_request",
    "build_text_turn_request",
    "decode_varint",
    "encode_varint",
    "extract_intermediate_tool_calls",
    "iter_length_delimited_fields",
    "iter_wire_fields",
]
