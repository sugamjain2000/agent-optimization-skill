"""Signed Twilio Media Stream fork bound to one console call's two BiDi streams.

Ported from the voice pilot's ``backend/telephony/media.py``. No voice is
played back through this gateway: Twilio carries human audio between the
caller and the agent's browser leg; this fork only feeds the call's
``end_user`` and ``human_agent`` provider participant streams.

Durable control runs independently: no document wait occurs in the
steady-state Twilio receive/decode/provider-feed loop.
"""

from __future__ import annotations

import asyncio
import base64
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from fastapi import WebSocket, WebSocketDisconnect

from companion_gateway.calls.models import CallRecord
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import CompanionStatusEventPayload
from companion_gateway.media.provider_stream import (
    AgentAssistBidiStream,
    BidiStreamContext,
    NormalizedBidiResponse,
    RotatingProviderAudioStream,
    StartedProviderAudioStream,
)
from companion_gateway.provider_events.bidi import (
    BidiProviderEventAdapter,
    BidiProviderResponseError,
)
from companion_gateway.runtime.store import EventLog
from companion_gateway.telephony.audio import ParentCallAudio
from companion_gateway.telephony.models import (
    TERMINAL_CALL_STATUSES,
    PhoneCallRecord,
    TelephonyError,
)
from companion_gateway.telephony.repository import TelephonyRepository

DRAIN_SECONDS = 5.0
STATE_REFRESH_SECONDS = 0.25
AUTHORITY_REFRESH_SECONDS = 5.0
FEED_TIMEOUT_SECONDS = 10.0
ANSWER_BUFFER_BYTES = 320_000  # Five seconds across both 16 kHz PCM tracks.
DEAD_AIR_SECONDS = 15.0
ProviderRole = Literal["caller", "agent"]

ProviderStreamFactory = Callable[
    [str, Callable[[NormalizedBidiResponse], Awaitable[None]], Callable[[Exception], Awaitable[None]]],
    StartedProviderAudioStream,
]


def default_provider_stream(
    participant_name: str,
    on_response: Callable[[NormalizedBidiResponse], Awaitable[None]],
    on_failure: Callable[[Exception], Awaitable[None]],
) -> StartedProviderAudioStream:
    """Same rotating BiDi stream the browser media path composes."""

    async def open_one(context: BidiStreamContext) -> StartedProviderAudioStream:
        return AgentAssistBidiStream(
            participant_name=participant_name,
            on_response=on_response,
            on_failure=on_failure,
            stream_context=context,
        )

    return RotatingProviderAudioStream(open_stream=open_one)


class PhoneMediaBridge:
    """Registry for preauthorized signed WSS connections and explicit drain.

    The WebSocket owner performs the bounded drain; terminal callbacks that
    reach a different process signal the owner durably through the phone
    record and wait at most ``remote_drain_seconds``. ``False`` leaves cleanup
    pending; the caller must retry before completing provider cleanup.
    """

    def __init__(
        self,
        *,
        call_service: CallLifecycleService,
        telephony_repository: TelephonyRepository,
        provider_events: BidiProviderEventAdapter,
        event_log_factory: Callable[[str], EventLog],
        account_sid: str,
        provider_stream_factory: ProviderStreamFactory = default_provider_stream,
        finish_parent_call: Callable[[str], Awaitable[None]] | None = None,
        remote_drain_seconds: float = 7.0,
        state_refresh_seconds: float = STATE_REFRESH_SECONDS,
    ) -> None:
        self._call_service = call_service
        self._repository = telephony_repository
        self._provider_events = provider_events
        self._event_log_factory = event_log_factory
        self._account_sid = account_sid
        self._provider_stream_factory = provider_stream_factory
        self._finish_parent_call = finish_parent_call
        self._remote_drain_seconds = remote_drain_seconds
        self._state_refresh_seconds = state_refresh_seconds
        self.sessions: dict[str, dict[str, Any]] = {}
        self.drains: dict[str, asyncio.Task[bool]] = {}

    async def _gap(self, call_id: str, message: str) -> None:
        try:
            await asyncio.to_thread(
                self._repository.mark_media_error,
                call_id,
                message=message,
                now=self._call_service.clock(),
            )
            await asyncio.to_thread(
                self._event_log_factory(call_id).append,
                "companion.surface.upsert",
                CompanionStatusEventPayload(
                    stage="proactive",
                    state="failed",
                    code="VOICE_MEDIA_GAP",
                    message=message,
                ),
            )
        except Exception:
            # Gap reporting must never fault the media worker itself.
            return

    async def _response(
        self,
        call_id: str,
        role: ProviderRole,
        provider_conversation_name: str,
        event: NormalizedBidiResponse,
        stream: StartedProviderAudioStream,
    ) -> None:
        # Provider responses may beat the signed answered callback. Preserve
        # validated finals without inferring a phone lifecycle transition; the
        # durable commit path re-checks call liveness atomically.
        if event.recognition is not None and event.recognition.is_final:
            note = getattr(stream, "note_final_sample_index", None)
            if callable(note):
                note(event.recognition.call_end_sample_index)
        try:
            await self._provider_events.ingest(
                application_conversation_id=call_id,
                provider_conversation_name=provider_conversation_name,
                participant_role=role,
                response=event,
            )
        except BidiProviderResponseError:
            await self._gap(call_id, "Provider response was rejected; transcript may be incomplete.")
            raise
        except Exception:
            await self._gap(
                call_id,
                "Provider transcript delivery failed; transcript may be incomplete.",
            )
            raise

    def _load_durable(self, call_id: str) -> tuple[CallRecord | None, PhoneCallRecord | None]:
        call = self._call_service.repository.get_call(call_id)
        phone = self._repository.get_phone_call(call_id)
        return call, phone

    async def _start(
        self, call_id: str, frame: dict[str, Any]
    ) -> tuple[dict[str, Any], PhoneCallRecord]:
        start = frame.get("start") or {}
        stream_sid = start.get("streamSid")
        if (
            start.get("accountSid") != self._account_sid
            or not isinstance(stream_sid, str)
            or not stream_sid
            or frame.get("streamSid") != stream_sid
            or set(start.get("tracks", [])) != {"inbound", "outbound"}
            or start.get("mediaFormat")
            != {"encoding": "audio/x-mulaw", "sampleRate": 8000, "channels": 1}
        ):
            raise ValueError("Unexpected Twilio start frame")
        call_sid = start.get("callSid")
        if not isinstance(call_sid, str) or not call_sid:
            raise ValueError("Unexpected Twilio start frame")
        call, phone = await asyncio.to_thread(
            self._repository.bind_media,
            settings=self._call_service.settings,
            call_id=call_id,
            parent_sid=call_sid,
            stream_sid=stream_sid,
            now=self._call_service.clock(),
        )
        binding = call.provider_binding
        if binding is None:
            raise ValueError("Media Stream is not bound to this phone call")

        now = self._call_service.clock()
        repository = self._call_service.repository
        actor = phone.actor.to_actor()
        if not call.media_setup_started:
            await asyncio.to_thread(
                repository.prepare_presenter_media,
                settings=self._call_service.settings,
                presenter_repository=self._repository.presenters,
                presenter=actor,
                call_id=call_id,
                now=now,
            )
        caller_generation = await asyncio.to_thread(
            repository.open_presenter_media_generation,
            settings=self._call_service.settings,
            presenter_repository=self._repository.presenters,
            presenter=actor,
            call_id=call_id,
            role="caller",
            now=now,
        )
        agent_generation = await asyncio.to_thread(
            repository.open_presenter_media_generation,
            settings=self._call_service.settings,
            presenter_repository=self._repository.presenters,
            presenter=actor,
            call_id=call_id,
            role="agent",
            now=now,
        )
        await asyncio.to_thread(
            self._repository.mark_media_generations,
            call_id,
            caller_generation=caller_generation,
            agent_generation=agent_generation,
        )

        state: dict[str, Any] = {
            "audio": ParentCallAudio(phone.parent_sid, call_sid, stream_sid),
            "inputs": {},
            "chunk_bases": {},
            "opened": time.monotonic(),
            "closing": False,
            "generations": {"caller": caller_generation, "agent": agent_generation},
            "conversation": binding.conversation_name,
        }
        legs: tuple[tuple[ProviderRole, str], ...] = (
            ("caller", binding.caller_participant_name),
            ("agent", binding.agent_participant_name),
        )
        for provider_role, participant in legs:
            stream_holder: dict[str, StartedProviderAudioStream] = {}

            async def response(
                event: NormalizedBidiResponse,
                provider_role: ProviderRole = provider_role,
                stream_holder: dict[str, StartedProviderAudioStream] = stream_holder,
            ) -> None:
                stream = stream_holder.get("stream")
                if stream is not None:
                    await self._response(
                        call_id,
                        provider_role,
                        binding.conversation_name,
                        event,
                        stream,
                    )

            async def failure(_error: Exception) -> None:
                await self._gap(
                    call_id,
                    "Provider audio feed failed; transcript may be incomplete.",
                )

            stream = self._provider_stream_factory(participant, response, failure)
            stream_holder["stream"] = stream
            state["inputs"][provider_role] = stream
        return state, phone

    async def _open_started(
        self, call_id: str, state: dict[str, Any], phone: PhoneCallRecord
    ) -> PhoneCallRecord:
        """Start provider streams, then commit role readiness in order."""

        for stream in state["inputs"].values():
            await stream.start()
        repository = self._call_service.repository
        actor = phone.actor.to_actor()
        await asyncio.to_thread(
            repository.mark_presenter_media_ready,
            settings=self._call_service.settings,
            presenter_repository=self._repository.presenters,
            presenter=actor,
            call_id=call_id,
            role="caller",
            generation=state["generations"]["caller"],
            now=self._call_service.clock(),
        )
        refreshed = await asyncio.to_thread(self._repository.get_phone_call, call_id)
        if refreshed is not None and refreshed.answer_confirmed:
            await asyncio.to_thread(
                repository.mark_presenter_media_ready,
                settings=self._call_service.settings,
                presenter_repository=self._repository.presenters,
                presenter=actor,
                call_id=call_id,
                role="agent",
                generation=state["generations"]["agent"],
                now=self._call_service.clock(),
            )
        return refreshed or phone

    async def _feed(
        self,
        state: dict[str, Any],
        role: ProviderRole,
        pcm: bytes,
    ) -> bool:
        stream = state["inputs"].get(role)
        if stream is None:
            return False
        try:
            await asyncio.wait_for(stream.send_audio(pcm), FEED_TIMEOUT_SECONDS)
            return True
        except Exception:
            return False

    async def _end_call_and_parent(self, call_id: str, parent_sid: str) -> None:
        try:
            await asyncio.to_thread(
                self._call_service.end_call_internal,
                call_id=call_id,
                idempotency_key=f"twilio-media-{call_id}",
            )
        except Exception:
            pass
        if self._finish_parent_call is not None:
            try:
                await self._finish_parent_call(parent_sid)
            except Exception:
                pass

    async def handle(self, websocket: WebSocket, call_id: str) -> None:
        # Caller verified the Twilio signature against the configured WSS URL
        # before this.
        if call_id in self.sessions:
            await websocket.close(code=1008)
            return
        state: dict[str, Any] = {"closing": False}
        self.sessions[call_id] = state
        await websocket.accept()
        saw_stop = False
        last_frame = time.monotonic()
        durable: tuple[CallRecord | None, PhoneCallRecord | None] = (None, None)
        last_authority_check = 0.0

        async def refresh_control() -> None:
            nonlocal durable
            try:
                while not state["closing"]:
                    await asyncio.sleep(self._state_refresh_seconds)
                    durable = await asyncio.wait_for(
                        asyncio.to_thread(self._load_durable, call_id), 2
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                state["control_error"] = True
                state["closing"] = True

        control_task: asyncio.Task[None] | None = None
        try:
            durable = await asyncio.to_thread(self._load_durable, call_id)
            control_task = asyncio.create_task(refresh_control())
            while not state["closing"]:
                phone, call = durable[1], durable[0]
                if phone is not None and (
                    phone.end_requested
                    or call is None
                    or call.terminal_intent is not None
                    or call.state in {"declined", "expired", "failed", "complete"}
                ):
                    break
                if (
                    "audio" in state
                    and phone is not None
                    and time.monotonic() - last_authority_check >= AUTHORITY_REFRESH_SECONDS
                ):
                    last_authority_check = time.monotonic()
                    try:
                        await asyncio.to_thread(
                            self._repository.require_live_authority,
                            actor=phone.actor.to_actor(),
                            now=self._call_service.clock(),
                        )
                    except TelephonyError:
                        # Dead authority ends the call, but only after the
                        # provider streams drain in the finally block.
                        await asyncio.to_thread(self._repository.request_end, call_id)
                        state["end_call"] = True
                        break
                try:
                    frame = await asyncio.wait_for(websocket.receive_json(), 1)
                except TimeoutError:
                    if time.monotonic() - last_frame >= DEAD_AIR_SECONDS:
                        raise
                    continue
                last_frame = time.monotonic()
                event = frame.get("event")
                if event == "connected":
                    continue
                if event == "start":
                    if "audio" in state:
                        raise ValueError("Duplicate start frame")
                    prepared, bound_phone = await self._start(call_id, frame)
                    state.update(prepared)
                    if state["closing"]:
                        break
                    durable = await asyncio.to_thread(self._load_durable, call_id)
                    await self._open_started(call_id, state, bound_phone)
                    continue
                if "audio" not in state:
                    raise ValueError("Media before start")
                if event == "stop":
                    if frame.get("streamSid") != state["audio"].stream_sid:
                        raise ValueError("Stop stream mismatch")
                    saw_stop = True
                    break
                if event != "media":
                    continue
                phone, call = durable[1], durable[0]
                if phone is None or call is None:
                    continue
                confirming = (
                    call.state == "connecting"
                    and phone.answer_ready
                    and (phone.browser_accept_reported or phone.answer_confirmed)
                )
                live = call.state == "active" and phone.answer_confirmed
                if not live and not confirming:
                    continue  # No audio after hangup intent or before answer.
                if live:
                    state["audio_active"] = True
                media = frame.get("media") or {}
                raw = base64.b64decode(media.get("payload", ""), validate=True)
                track, chunk = media.get("track"), int(media.get("chunk", 0))
                if track not in {"inbound", "outbound"} or chunk < 1:
                    raise ValueError("Invalid track or chunk")
                # Frames discarded before answer are not transcript gaps.
                base = state["chunk_bases"].setdefault(track, chunk - 1)
                converted = state["audio"].decode(
                    frame.get("streamSid"), track, chunk - base, raw
                )
                if converted.audio.missing_chunks:
                    await self._gap(
                        call_id,
                        "Twilio audio chunks were missing; transcript may be incomplete.",
                    )
                role: ProviderRole = "caller" if converted.role == "END_USER" else "agent"
                for pcm in converted.audio.frames():
                    if confirming:
                        # At most five seconds buffered across both 16 kHz PCM
                        # tracks while independent Twilio verification lands.
                        pending = state.setdefault("answer_audio", [])
                        pending.append((role, pcm))
                        state["answer_audio_bytes"] = (
                            state.get("answer_audio_bytes", 0) + len(pcm)
                        )
                        while state["answer_audio_bytes"] > ANSWER_BUFFER_BYTES:
                            _, discarded = pending.pop(0)
                            state["answer_audio_bytes"] -= len(discarded)
                            state["answer_audio_dropped"] = True
                        continue
                    if state.pop("answer_audio_dropped", False):
                        await self._gap(
                            call_id,
                            "Answer confirmation was delayed; initial audio may be incomplete.",
                        )
                    for pending_role, pending_pcm in state.pop("answer_audio", []):
                        if not await self._feed(state, pending_role, pending_pcm):
                            await self._gap(
                                call_id,
                                "Provider audio queue stalled; initial audio may be incomplete.",
                            )
                    state["answer_audio_bytes"] = 0
                    if not await self._feed(state, role, pcm):
                        await self._gap(
                            call_id,
                            "Provider audio queue stalled; transcript may be incomplete. End this call and retry.",
                        )
        except (WebSocketDisconnect, TimeoutError):
            if not state["closing"]:
                await self._gap(
                    call_id, "Twilio media disconnected; transcript may be incomplete."
                )
        except (ValueError, TypeError, KeyError, AttributeError):
            await self._gap(call_id, "Invalid or mismatched Twilio media was rejected.")
            try:
                await websocket.close(code=1008)
            except Exception:
                pass
        finally:
            if control_task is not None:
                control_task.cancel()
                await asyncio.gather(control_task, return_exceptions=True)
            if state.get("control_error"):
                await self._gap(
                    call_id, "Call control could not be verified; assistance audio stopped."
                )
            if saw_stop:
                state["closing"] = True
            if "audio" in state:
                await self.drain(call_id)
            self.sessions.pop(call_id, None)
            # A terminal console call always drops the PSTN leg: the fork may
            # be the only thing still holding the parent call up.
            final_call, final_phone = await asyncio.to_thread(
                self._load_durable, call_id
            )
            if (
                final_call is not None
                and final_phone is not None
                and (
                    state.get("end_call")
                    or final_call.terminal_intent is not None
                    or final_call.state in {"complete", "failed"}
                )
                and final_phone.call_status not in TERMINAL_CALL_STATUSES
            ):
                await self._end_call_and_parent(call_id, final_phone.parent_sid)
            if websocket.client_state.name == "CONNECTED":
                try:
                    await websocket.close(code=1000)
                except Exception:
                    pass

    async def drain(self, call_id: str) -> bool:
        """True only when the owning media worker finished draining its inputs.

        Terminal callbacks can reach a different process/revision from the WSS
        owner. Signal that owner durably and wait at most seven seconds. False
        leaves cleanup pending; the caller must retry before completing
        the provider conversation. A worker crash never masquerades as a drain.
        """
        if call_id in self.drains:
            return await asyncio.shield(self.drains[call_id])
        try:
            phone = await asyncio.to_thread(self._repository.request_end, call_id)
        except TelephonyError:
            return True
        if call_id in self.drains:
            return await asyncio.shield(self.drains[call_id])
        state = self.sessions.get(call_id)
        if state is None or ("audio" not in state and phone.media_started):
            deadline = time.monotonic() + self._remote_drain_seconds
            while not phone.media_drained:
                if time.monotonic() >= deadline:
                    return False
                await asyncio.sleep(min(0.2, max(0, deadline - time.monotonic())))
                refreshed = await asyncio.to_thread(
                    self._repository.get_phone_call, call_id
                )
                if refreshed is None:
                    return False
                phone = refreshed
            return True

        async def finish() -> bool:
            state["closing"] = True
            if "audio" in state:
                # A verified answer followed immediately by stop may have no
                # subsequent media frame to trigger the normal buffer release.
                confirmed = (
                    state.get("audio_active")
                    or phone.call_status == "in-progress"
                    or phone.answer_confirmed
                )
                for pending_role, pending_pcm in state.pop("answer_audio", []):
                    if confirmed and not await self._feed(
                        state, pending_role, pending_pcm
                    ):
                        await self._gap(
                            call_id,
                            "Final audio buffer overflow; initial audio may be incomplete.",
                        )
                for tail in state["audio"].flush():
                    tail_role: ProviderRole = (
                        "caller" if tail.role == "END_USER" else "agent"
                    )
                    if (
                        confirmed
                        and tail.audio.pcm
                        and not await self._feed(state, tail_role, tail.audio.pcm)
                    ):
                        await self._gap(
                            call_id,
                            "Final audio buffer overflow; last utterance may be incomplete.",
                        )
                await asyncio.gather(
                    *(stream.close() for stream in state["inputs"].values())
                )
            await asyncio.to_thread(
                self._repository.mark_media_drained,
                call_id,
                now=self._call_service.clock(),
            )
            return True

        task = asyncio.create_task(finish())
        self.drains[call_id] = task
        try:
            return await asyncio.shield(task)
        finally:
            self.drains.pop(call_id, None)
