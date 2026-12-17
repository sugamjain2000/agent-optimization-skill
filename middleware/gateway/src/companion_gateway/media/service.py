"""Application service for authenticated browser media generations."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from companion_gateway.access.errors import AccessError
from companion_gateway.access.service import AccessService
from companion_gateway.calls.models import CallLifecycleError, Role
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import Speaker
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.models import (
    ClientMediaControl,
    MediaHello,
    MediaMuteSet,
    MediaPing,
    PresenterClientMediaControl,
    PresenterSpeakSet,
)
from companion_gateway.media.presenter_authority import PresenterMediaAuthority
from companion_gateway.media.provider_stream import (
    AgentAssistBidiStream,
    BidiStreamContext,
    NormalizedBidiResponse,
    RotatingProviderAudioStream,
    StartedProviderAudioStream,
)
from companion_gateway.media.registry import (
    MediaRateExceeded,
    MediaRegistration,
    MediaSessionKey,
    MediaSessionRegistry,
    MediaSocket,
    PresenterMediaRouteConflict,
    PresenterMediaRouteState,
    PresenterMediaSessionMismatch,
    StaleMediaGeneration,
)
from companion_gateway.presenter.models import PresenterError
from companion_gateway.provider_events.bidi import BidiProviderEventAdapter
from companion_gateway.provider_events.models import bidi_transcript_id

ProviderStreamFactory = Callable[
    [
        str,
        Callable[[NormalizedBidiResponse], Awaitable[None]],
        Callable[[Exception], Awaitable[None]],
    ],
    StartedProviderAudioStream,
]
MEDIA_AUTHORITY_CHECK_SECONDS = 1.0
MediaAuthorityOutcome = Literal["closed", "rejected"]
MediaAuthorityReason = Literal[
    "authority_expired",
    "authority_takeover",
    "authority_revoked",
    "duration_exceeded",
    "pending_exhausted",
]

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class MediaAuthorityObservation:
    """Identifier-free authority and abuse-bound observation."""

    outcome: MediaAuthorityOutcome
    reason: MediaAuthorityReason
    check_interval_seconds: float = MEDIA_AUTHORITY_CHECK_SECONDS


ObservationHook = Callable[[MediaAuthorityObservation], None]


def _log_observation(observation: MediaAuthorityObservation) -> None:
    _LOGGER.warning(
        "media authority outcome=%s reason=%s check_interval_seconds=%.1f",
        observation.outcome,
        observation.reason,
        observation.check_interval_seconds,
    )


class MediaError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(slots=True)
class MediaConnectionContext:
    key: MediaSessionKey
    participant_session_id: str
    session_token_digest: str | None = field(repr=False)
    controller_id: str
    controller_epoch: int
    generation: int
    lease_expires_at: datetime
    call_deadline: datetime
    authority_check_at: datetime
    role: Role
    provider_conversation_name: str
    provider_stream: StartedProviderAudioStream
    authority_kind: Literal["paired", "presenter"] = "paired"
    presenter_authority: PresenterMediaAuthority | None = field(default=None, repr=False)
    media_session_id: str | None = field(default=None, repr=False)


def _default_provider_stream(
    participant_name: str,
    on_response: Callable[[NormalizedBidiResponse], Awaitable[None]],
    on_failure: Callable[[Exception], Awaitable[None]],
) -> StartedProviderAudioStream:
    async def open_one(
        context: BidiStreamContext,
        *,
        language_code: str = "en-US",
    ) -> StartedProviderAudioStream:
        return AgentAssistBidiStream(
            participant_name=participant_name,
            on_response=on_response,
            on_failure=on_failure,
            stream_context=context,
            language_code=language_code,
        )

    return RotatingProviderAudioStream(open_stream=open_one)


class MediaService:
    def __init__(
        self,
        *,
        access_service: AccessService,
        call_service: CallLifecycleService,
        registry: MediaSessionRegistry,
        lifecycle: MediaLifecycleCoordinator,
        provider_events: BidiProviderEventAdapter | None = None,
        allowed_origins: set[str],
        provider_stream_factory: ProviderStreamFactory = _default_provider_stream,
        clock: Callable[[], datetime] | None = None,
        max_call_seconds: int = 1800,
        observe: ObservationHook = _log_observation,
        on_final_transcript: Callable[[str, Role, str, str], Awaitable[None]] | None = None,
    ) -> None:
        if not 60 <= max_call_seconds <= 14_400:
            raise ValueError("media call duration limit is invalid")
        self.access_service = access_service
        self.call_service = call_service
        self.registry = registry
        self.lifecycle = lifecycle
        self.provider_events = provider_events
        self.allowed_origins = allowed_origins
        self.provider_stream_factory = provider_stream_factory
        self.clock = clock or (lambda: datetime.now(UTC))
        self.max_call_seconds = max_call_seconds
        self._observe_hook = observe
        self.on_final_transcript = on_final_transcript
        self.sleep = asyncio.sleep
        self._lease_tasks: dict[tuple[MediaSessionKey, int], asyncio.Task[None]] = {}
        self._duration_tasks: dict[str, asyncio.Task[None]] = {}

    async def send_agent_suggestion_input(
        self,
        call_id: str,
        *,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str] | None = None,
        send_time: datetime | None = None,
    ) -> bool:
        """Send priority ``TurnInput.suggestion_input`` on an active HUMAN_AGENT voice stream if open."""
        stream = self.registry.provider_stream(MediaSessionKey(call_id=call_id, role="agent"))
        if stream is None:
            return False
        sender = getattr(stream, "send_suggestion_input", None)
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

    async def set_caller_language(self, call_id: str, language_code: str) -> bool:
        """Update live STT language on an active END_USER voice stream and rotate seamlessly."""
        stream = self.registry.provider_stream(MediaSessionKey(call_id=call_id, role="caller"))
        if stream is None:
            return False
        setter = getattr(stream, "set_language_code", None)
        if not callable(setter):
            return False
        return bool(await setter(language_code))

    async def inject_caller_pcm(
        self,
        call_id: str,
        pcm_16k: bytes,
        *,
        frame_bytes: int = 3_200,
        silence_frames: int = 8,
        pace_seconds: float = 0.0,
    ) -> int:
        """Inject synthesized 16kHz PCM caller audio + trailing silence into the active caller stream."""
        return await self.registry.inject_provider_pcm(
            MediaSessionKey(call_id=call_id, role="caller"),
            pcm_16k,
            frame_bytes=frame_bytes,
            silence_frames=silence_frames,
            pace_seconds=pace_seconds,
        )

    @property
    def lease_task_count(self) -> int:
        return len(self._lease_tasks)

    @property
    def duration_task_count(self) -> int:
        return len(self._duration_tasks)

    async def claim_handshake(self) -> bool:
        claimed = await self.registry.claim_handshake()
        if not claimed:
            self._observe("rejected", reason="pending_exhausted")
        return claimed

    async def release_handshake(self) -> None:
        await self.registry.release_handshake()

    async def connect(
        self,
        *,
        cookie_value: str | None,
        call_id: str,
        origin: str | None,
        source_address: str,
        hello: MediaHello,
        socket: MediaSocket,
    ) -> MediaConnectionContext:
        del source_address
        if origin is None or origin not in self.allowed_origins:
            raise MediaError(403, "ORIGIN_NOT_ALLOWED", "This media origin is not allowed.")

        try:
            session_state = await asyncio.to_thread(
                self.access_service.require_controller,
                cookie_value,
                controller_id=hello.controller_id,
                controller_epoch=hello.controller_epoch,
                conversation_id=call_id,
            )
        except AccessError as exc:
            raise MediaError(exc.status_code, exc.code, exc.message) from exc

        call = await asyncio.to_thread(self.call_service.get_call, call_id)
        if (
            call is None
            or call.modality != "voice"
            or call.state not in {"connecting", "active", "reconnecting"}
            or call.provider_binding is None
            or call.accepted_at is None
        ):
            raise MediaError(409, "MEDIA_NOT_AVAILABLE", "Voice media is not ready for this call.")

        now = self.clock()
        call_deadline = call.accepted_at + timedelta(seconds=self.max_call_seconds)
        if now >= call_deadline:
            self._observe("closed", reason="duration_exceeded")
            await self._fail_duration(call.id)
            raise MediaError(429, "CALL_DURATION_EXCEEDED", "This call reached its duration limit.")

        role = session_state.session.role
        key = MediaSessionKey(call_id=call_id, role=role)
        if not await self.registry.claim(key):
            raise MediaError(
                409, "MEDIA_GENERATION_ACTIVE", "This participant already has an active media connection."
            )

        try:
            if not call.media_setup_started:
                await asyncio.to_thread(
                    self.call_service.repository.prepare_media,
                    settings=self.call_service.settings,
                    call_id=call_id,
                    now=self.clock(),
                )
            generation = await asyncio.to_thread(
                self.call_service.repository.open_media_generation,
                settings=self.call_service.settings,
                call_id=call_id,
                role=role,
                now=self.clock(),
            )
        except CallLifecycleError as error:
            await self.registry.release_claim(key)
            raise MediaError(error.status_code, error.code, error.message) from error
        lease_expires_at = session_state.controller.lease_expires_at

        participant_name = (
            call.provider_binding.caller_participant_name
            if role == "caller"
            else call.provider_binding.agent_participant_name
        )

        holder: dict[str, MediaConnectionContext] = {}

        async def on_response(event: NormalizedBidiResponse) -> None:
            ctx = holder.get("context")
            if ctx is not None:
                await self._ingest_provider_response(ctx, event)

        async def on_failure(_error: Exception) -> None:
            ctx = holder.get("context")
            if ctx is not None:
                await self.disconnect(
                    ctx,
                    close_code=1011,
                    failure_code="PROVIDER_STREAM_FAILED",
                )

        async def on_peer_failure(_error: Exception) -> None:
            ctx = holder.get("context")
            if ctx is not None:
                await self.disconnect(
                    ctx,
                    close_code=1011,
                    failure_code="MEDIA_PEER_WRITE_FAILED",
                )

        try:
            provider_stream = self.provider_stream_factory(participant_name, on_response, on_failure)
        except Exception:
            await self.registry.release_claim(key)
            raise
        context = MediaConnectionContext(
            key=key,
            participant_session_id=session_state.session.id,
            session_token_digest=session_state.session.token_digest,
            controller_id=hello.controller_id,
            controller_epoch=hello.controller_epoch,
            generation=generation,
            lease_expires_at=lease_expires_at,
            call_deadline=call_deadline,
            authority_check_at=min(
                lease_expires_at,
                call_deadline,
                now + timedelta(seconds=MEDIA_AUTHORITY_CHECK_SECONDS),
            ),
            role=role,
            provider_conversation_name=call.provider_binding.conversation_name,
            provider_stream=provider_stream,
        )
        holder["context"] = context

        installed = False
        try:
            await provider_stream.start()
            await self.registry.install(
                MediaRegistration(
                    key=key,
                    participant_session_id=session_state.session.id,
                    controller_id=hello.controller_id,
                    controller_epoch=hello.controller_epoch,
                    generation=generation,
                    lease_expires_at=lease_expires_at,
                    muted=False,
                ),
                socket=socket,
                provider=provider_stream,
                on_provider_failure=on_failure,
                on_peer_failure=on_peer_failure,
            )
            installed = True
            if not await self.enforce_live_authority(context):
                raise MediaError(
                    409,
                    "SESSION_CONTROLLED_ELSEWHERE",
                    "This participant session is controlled by another tab.",
                )
            await asyncio.to_thread(
                self.call_service.repository.mark_media_ready,
                settings=self.call_service.settings,
                call_id=call_id,
                role=role,
                generation=generation,
                now=self.clock(),
            )
            self._schedule_lease_guard(context)
        except (Exception, asyncio.CancelledError):
            await self.registry.release_claim(key)
            if installed:
                await self.registry.close(key, generation=generation, code=1011)
            else:
                await provider_stream.close()
            raise
        return context

    async def connect_presenter(
        self,
        *,
        authority: PresenterMediaAuthority,
        call_id: str,
        role: Role,
        origin: str | None,
        source_address: str,
        hello: MediaHello,
        socket: MediaSocket,
    ) -> MediaConnectionContext:
        """Connect one path-selected presenter role without paired credentials."""

        del source_address
        if origin is None or origin not in self.allowed_origins:
            raise MediaError(403, "ORIGIN_NOT_ALLOWED", "This media origin is not allowed.")
        try:
            grant = await asyncio.to_thread(authority.require_call)
        except PresenterError as error:
            raise MediaError(error.status_code, error.code, error.message) from error
        call = grant.call
        actor = grant.actor
        if (
            call.id != call_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
            or hello.controller_id != actor.controller_id
            or hello.controller_epoch != actor.controller_epoch
            or call.provider_binding is None
            or call.accepted_at is None
        ):
            raise MediaError(403, "PRESENTER_MEDIA_AUTHORITY_DENIED", "Media authority was denied.")

        now = self.clock()
        provider_binding = call.provider_binding
        accepted_at = call.accepted_at
        call_deadline = accepted_at + timedelta(seconds=self.max_call_seconds)
        if now >= call_deadline:
            self._observe("closed", reason="duration_exceeded")
            await self._fail_duration(call.id)
            raise MediaError(429, "CALL_DURATION_EXCEEDED", "This call reached its duration limit.")

        key = MediaSessionKey(call_id=call_id, role=role)
        try:
            claimed = await self.registry.claim_presenter(
                key,
                media_session_id=hello.media_session_id,
                participant_session_id=actor.presenter_session_id,
                controller_id=actor.controller_id,
                controller_epoch=actor.controller_epoch,
            )
        except PresenterMediaSessionMismatch as error:
            raise MediaError(
                409,
                "PRESENTER_MEDIA_SESSION_MISMATCH",
                "Presenter media legs must share one media session.",
            ) from error
        if not claimed:
            raise MediaError(
                409,
                "MEDIA_GENERATION_ACTIVE",
                "This participant already has an active media connection.",
            )

        try:
            refreshed_grant = await asyncio.to_thread(authority.require_call)
        except PresenterError as error:
            await self.registry.release_claim(key)
            raise MediaError(error.status_code, error.code, error.message) from error
        if (
            refreshed_grant.actor.presenter_session_id != actor.presenter_session_id
            or refreshed_grant.actor.controller_id != actor.controller_id
            or refreshed_grant.actor.controller_epoch != actor.controller_epoch
            or refreshed_grant.call.id != call.id
        ):
            await self.registry.release_claim(key)
            raise MediaError(403, "PRESENTER_MEDIA_AUTHORITY_DENIED", "Media authority was denied.")

        try:
            if not call.media_setup_started:
                await asyncio.to_thread(
                    self.call_service.repository.prepare_presenter_media,
                    settings=self.call_service.settings,
                    presenter_repository=grant.presenter_repository,
                    presenter=actor,
                    call_id=call_id,
                    now=self.clock(),
                )
            generation = await asyncio.to_thread(
                self.call_service.repository.open_presenter_media_generation,
                settings=self.call_service.settings,
                presenter_repository=grant.presenter_repository,
                presenter=actor,
                call_id=call_id,
                role=role,
                now=self.clock(),
            )
        except CallLifecycleError as error:
            await self.registry.release_claim(key)
            raise MediaError(error.status_code, error.code, error.message) from error

        participant_name = (
            provider_binding.caller_participant_name
            if role == "caller"
            else provider_binding.agent_participant_name
        )
        holder: dict[str, MediaConnectionContext] = {}

        async def on_response(event: NormalizedBidiResponse) -> None:
            context = holder.get("context")
            if context is not None:
                await self._ingest_provider_response(context, event)

        async def on_failure(_error: Exception) -> None:
            context = holder.get("context")
            if context is not None:
                await self.disconnect(
                    context,
                    close_code=1011,
                    failure_code="PROVIDER_STREAM_FAILED",
                )

        try:
            provider_stream = self.provider_stream_factory(participant_name, on_response, on_failure)
        except Exception:
            await self.registry.release_claim(key)
            raise

        try:
            prestart_grant = await asyncio.to_thread(authority.require_call)
        except PresenterError as error:
            await self.registry.release_claim(key)
            await provider_stream.close()
            raise MediaError(error.status_code, error.code, error.message) from error
        if (
            prestart_grant.actor.presenter_session_id != actor.presenter_session_id
            or prestart_grant.actor.controller_id != actor.controller_id
            or prestart_grant.actor.controller_epoch != actor.controller_epoch
            or prestart_grant.call.id != call.id
        ):
            await self.registry.release_claim(key)
            await provider_stream.close()
            raise MediaError(403, "PRESENTER_MEDIA_AUTHORITY_DENIED", "Media authority was denied.")

        context = MediaConnectionContext(
            key=key,
            participant_session_id=actor.presenter_session_id,
            session_token_digest=None,
            controller_id=actor.controller_id,
            controller_epoch=actor.controller_epoch,
            generation=generation,
            lease_expires_at=actor.controller_lease_expires_at,
            call_deadline=call_deadline,
            authority_check_at=min(
                actor.controller_lease_expires_at,
                call_deadline,
                now + timedelta(seconds=MEDIA_AUTHORITY_CHECK_SECONDS),
            ),
            role=role,
            provider_conversation_name=provider_binding.conversation_name,
            provider_stream=provider_stream,
            authority_kind="presenter",
            presenter_authority=authority,
            media_session_id=hello.media_session_id,
        )
        holder["context"] = context

        installed = False
        try:
            await provider_stream.start()
            await self.registry.install(
                MediaRegistration(
                    key=key,
                    participant_session_id=actor.presenter_session_id,
                    controller_id=actor.controller_id,
                    controller_epoch=actor.controller_epoch,
                    generation=generation,
                    lease_expires_at=actor.controller_lease_expires_at,
                    muted=True,
                    routing_mode="presenter",
                    media_session_id=hello.media_session_id,
                ),
                socket=socket,
                provider=provider_stream,
                on_provider_failure=on_failure,
            )
            installed = True
            if not await self.enforce_live_authority(context):
                raise MediaError(
                    409,
                    "STALE_PRESENTER_CONTROLLER",
                    "This tab no longer controls the presenter session.",
                )
            await asyncio.to_thread(
                self.call_service.repository.mark_presenter_media_ready,
                settings=self.call_service.settings,
                presenter_repository=grant.presenter_repository,
                presenter=actor,
                call_id=call_id,
                role=role,
                generation=generation,
                now=self.clock(),
            )
            self._schedule_lease_guard(context)
        except (Exception, asyncio.CancelledError):
            await self.registry.release_claim(key)
            if installed:
                try:
                    await self._disconnect_presenter(context, close_code=1011)
                except MediaError:
                    pass
            else:
                await provider_stream.close()
            raise
        return context

    async def handle_pcm(self, context: MediaConnectionContext, framed: bytes) -> None:
        if self.clock() >= context.authority_check_at:
            await self._require_live_controller(context)
        await self.registry.route_pcm(
            context.key,
            generation=context.generation,
            framed=framed,
            now=self.clock(),
        )

    async def handle_control(
        self,
        context: MediaConnectionContext,
        control: ClientMediaControl,
    ) -> None:
        if isinstance(control, (MediaMuteSet, MediaPing)):
            if control.call_id != context.key.call_id or control.generation != context.generation:
                raise MediaError(409, "MEDIA_GENERATION_STALE", "This media generation is no longer current.")
        await self._require_live_controller(context)
        if isinstance(control, MediaPing):
            await self.registry.send_control(
                context.key,
                {
                    "type": "pong",
                    "schemaVersion": "media_protocol_v1",
                    "callId": context.key.call_id,
                    "generation": context.generation,
                },
            )
            return
        if isinstance(control, MediaMuteSet):
            await self.registry.set_muted(
                context.key,
                generation=context.generation,
                muted=control.muted,
            )
            await self._send_peer_state(
                recipient=context.key.peer(),
                changed_role=context.role,
                connection="live",
                muted=control.muted,
            )

    async def handle_presenter_control(
        self,
        context: MediaConnectionContext,
        control: PresenterClientMediaControl,
    ) -> None:
        if context.authority_kind != "presenter":
            raise MediaError(403, "PRESENTER_MEDIA_AUTHORITY_DENIED", "Media authority was denied.")
        await self._require_live_controller(context)
        try:
            await self.registry.consume_presenter_control(
                context.key,
                generation=context.generation,
                now=self.clock(),
            )
        except MediaRateExceeded as error:
            raise MediaError(
                429,
                "MEDIA_RATE_EXCEEDED",
                "Presenter media controls are arriving too quickly.",
            ) from error
        except StaleMediaGeneration as error:
            raise MediaError(
                409,
                "MEDIA_GENERATION_STALE",
                "This media generation is no longer current.",
            ) from error
        if isinstance(control, MediaPing):
            await self.registry.send_presenter_control(
                context.key,
                generation=context.generation,
                media_session_id=self._presenter_media_session_id(context),
                value={
                    "type": "pong",
                    "schemaVersion": "media_protocol_v1",
                    "callId": context.key.call_id,
                    "generation": context.generation,
                },
            )
            return
        if not isinstance(control, PresenterSpeakSet):
            raise MediaError(422, "INVALID_MEDIA_CONTROL", "This presenter media control is invalid.")
        if control.call_id != context.key.call_id or control.generation != context.generation:
            raise MediaError(409, "MEDIA_GENERATION_STALE", "This media generation is no longer current.")
        try:
            state = await self.registry.set_presenter_route(
                context.key,
                generation=context.generation,
                route_sequence=control.route_sequence,
                active=control.active,
                now=self.clock(),
            )
        except PresenterMediaRouteConflict as error:
            raise MediaError(
                409,
                "PRESENTER_ROUTE_SEQUENCE_CONFLICT",
                "This presenter route sequence was already used.",
            ) from error
        except (PresenterMediaSessionMismatch, StaleMediaGeneration) as error:
            raise MediaError(
                409,
                "MEDIA_GENERATION_STALE",
                "This media generation is no longer current.",
            ) from error
        await self._broadcast_presenter_speak_state(context, state)

    async def _broadcast_presenter_speak_state(
        self,
        context: MediaConnectionContext,
        state: PresenterMediaRouteState,
    ) -> None:
        call_id = context.key.call_id
        targets: list[MediaRegistration] = []
        for role in ("caller", "agent"):
            key = MediaSessionKey(call_id=call_id, role=role)
            registration = self.registry.registration(key)
            if (
                registration is not None
                and registration.routing_mode == "presenter"
                and registration.media_session_id == state.media_session_id
            ):
                targets.append(registration)
        results = await asyncio.gather(
            *(
                self.registry.send_presenter_control(
                    registration.key,
                    generation=registration.generation,
                    media_session_id=state.media_session_id,
                    value={
                        "type": "presenter.speak.state",
                        "schemaVersion": "media_protocol_v1",
                        "callId": call_id,
                        "generation": registration.generation,
                        "routeSequence": state.route_sequence,
                        "activeRole": state.active_role,
                    },
                )
                for registration in targets
            ),
            return_exceptions=True,
        )
        if len(targets) != 2 or any(result is not True for result in results):
            try:
                await self._disconnect_presenter(context, close_code=4409)
            except MediaError:
                pass
            raise MediaError(
                409,
                "PRESENTER_ROUTE_ACK_FAILED",
                "Presenter audio routing could not be confirmed on both media paths.",
            )

    async def _announce_presenter_active(
        self,
        context: MediaConnectionContext,
    ) -> None:
        media_session_id = self._presenter_media_session_id(context)
        targets = [
            registration
            for role in ("caller", "agent")
            if (
                registration := self.registry.registration(
                    MediaSessionKey(call_id=context.key.call_id, role=role)
                )
            )
            is not None
            and registration.routing_mode == "presenter"
            and registration.media_session_id == media_session_id
        ]
        await asyncio.gather(
            *(
                self.registry.send_presenter_control(
                    registration.key,
                    generation=registration.generation,
                    media_session_id=media_session_id,
                    value={
                        "type": "call.active",
                        "schemaVersion": "media_protocol_v1",
                        "callId": context.key.call_id,
                        "generation": registration.generation,
                    },
                )
                for registration in targets
            ),
            return_exceptions=True,
        )

    async def announce_ready(self, context: MediaConnectionContext) -> None:
        call = await asyncio.to_thread(self.call_service.get_call, context.key.call_id)
        if call is None:
            return
        if context.authority_kind == "paired":
            peer_reg = self.registry.registration(context.key.peer())
            await self._send_peer_state(
                recipient=context.key,
                changed_role=context.key.peer().role,
                connection="live" if peer_reg else "connecting",
                muted=peer_reg.muted if peer_reg else False,
            )
            await self._send_peer_state(
                recipient=context.key.peer(),
                changed_role=context.role,
                connection="live",
                muted=False,
            )
        if call.state == "active":
            if context.authority_kind == "presenter":
                await self._announce_presenter_active(context)
                return
            await asyncio.gather(
                *(
                    self._send_media_control(
                        MediaSessionKey(call_id=context.key.call_id, role=r),
                        {"type": "call.active"},
                    )
                    for r in ("caller", "agent")
                ),
                return_exceptions=True,
            )

    async def disconnect(
        self,
        context: MediaConnectionContext,
        *,
        close_code: int = 1000,
        failure_code: str | None = None,
        disconnected_at: datetime | None = None,
        close_socket: bool = True,
    ) -> None:
        del failure_code, disconnected_at
        if context.authority_kind == "presenter":
            await self._disconnect_presenter(context, close_code=close_code)
            return
        persistence_error: MediaError | None = None
        try:
            await asyncio.to_thread(
                self.call_service.repository.disconnect_media_generation,
                settings=self.call_service.settings,
                call_id=context.key.call_id,
                role=context.role,
                generation=context.generation,
                now=self.clock(),
            )
        except CallLifecycleError as error:
            persistence_error = MediaError(error.status_code, error.code, error.message)
        finally:
            try:
                await self.registry.close(
                    context.key,
                    generation=context.generation,
                    code=close_code,
                    close_socket=close_socket,
                )
            finally:
                await self._cancel_lease_guard(context.key, context.generation)
        if persistence_error is not None:
            raise persistence_error
        await self._send_peer_state(
            recipient=context.key.peer(),
            changed_role=context.role,
            connection="disconnected",
            muted=True,
        )

    async def _disconnect_presenter(
        self,
        context: MediaConnectionContext,
        *,
        close_code: int,
    ) -> None:
        registration = self.registry.registration(context.key)
        if (
            registration is None
            or registration.generation != context.generation
            or registration.routing_mode != "presenter"
            or registration.participant_session_id != context.participant_session_id
            or registration.controller_id != context.controller_id
            or registration.controller_epoch != context.controller_epoch
            or registration.media_session_id != context.media_session_id
        ):
            await self._cancel_lease_guard(context.key, context.generation)
            return
        registrations = [
            registration
            for role in ("caller", "agent")
            if (
                registration := self.registry.registration(
                    MediaSessionKey(call_id=context.key.call_id, role=role)
                )
            )
            is not None
            and registration.routing_mode == "presenter"
        ]
        persistence_error: MediaError | None = None
        for registration in registrations:
            try:
                await asyncio.to_thread(
                    self.call_service.repository.disconnect_presenter_media_generation,
                    settings=self.call_service.settings,
                    presenter_session_id=context.participant_session_id,
                    call_id=context.key.call_id,
                    role=registration.key.role,
                    generation=registration.generation,
                    now=self.clock(),
                )
            except CallLifecycleError as error:
                persistence_error = persistence_error or MediaError(
                    error.status_code,
                    error.code,
                    error.message,
                )
        for registration in registrations:
            await self._cancel_lease_guard(
                registration.key,
                registration.generation,
            )
        await self.registry.close_presenter_call(
            context.key.call_id,
            expected_media_session_id=self._presenter_media_session_id(context),
            code=close_code,
        )
        if persistence_error is not None:
            raise persistence_error

    def ready_payload(self, context: MediaConnectionContext) -> dict[str, Any]:
        peer_reg = self.registry.registration(context.key.peer())
        own_reg = self.registry.registration(context.key)
        return {
            "type": "ready",
            "schemaVersion": "media_protocol_v1",
            "callId": context.key.call_id,
            "role": context.role,
            "generation": context.generation,
            "sampleRateHertz": 16_000,
            "frameDurationMs": 20,
            "peerConnection": (
                "not_required"
                if context.authority_kind == "presenter"
                else "live" if peer_reg else "connecting"
            ),
            "muted": own_reg.muted if own_reg else False,
        }

    @staticmethod
    def _presenter_media_session_id(context: MediaConnectionContext) -> str:
        if context.authority_kind != "presenter" or context.media_session_id is None:
            raise RuntimeError("presenter media context is incomplete")
        return context.media_session_id

    def _presenter_context_is_current(self, context: MediaConnectionContext) -> bool:
        registration = self.registry.registration(context.key)
        return bool(
            registration is not None
            and registration.routing_mode == "presenter"
            and registration.generation == context.generation
            and registration.participant_session_id == context.participant_session_id
            and registration.controller_id == context.controller_id
            and registration.controller_epoch == context.controller_epoch
            and registration.media_session_id == context.media_session_id
        )

    async def _ingest_provider_response(
        self,
        context: MediaConnectionContext,
        event: NormalizedBidiResponse,
    ) -> None:
        durable_delivery = (
            (event.recognition is not None and event.recognition.is_final)
            or event.message is not None
            or event.suggestion_payload is not None
        )
        if (context.authority_kind == "presenter" or durable_delivery) and not await self.enforce_live_authority(
            context
        ):
            return
        call = await asyncio.to_thread(self.call_service.get_call, context.key.call_id)
        # The call read ran off the loop; fetch the registration only after
        # it returns so a stale, pre-read snapshot cannot authorize a
        # generation this response's connection no longer owns.
        registration = self.registry.registration(context.key)
        if (
            registration is None
            or registration.generation != context.generation
            or registration.controller_id != context.controller_id
            or registration.controller_epoch != context.controller_epoch
            or call is None
            or call.modality != "voice"
            or call.state not in {"connecting", "active", "reconnecting"}
            or call.provider_binding is None
            or call.provider_binding.conversation_name != context.provider_conversation_name
        ):
            return

        if event.recognition is not None:
            author_role: Speaker = "end_user" if context.role == "caller" else "human_agent"
            transcript_id = bidi_transcript_id(
                context.key.call_id,
                author_role,
                event.recognition.call_end_sample_index,
            )
            if event.recognition.is_final and self.provider_events is not None:
                committed_transcript_id = await self.provider_events.ingest(
                    application_conversation_id=context.key.call_id,
                    provider_conversation_name=context.provider_conversation_name,
                    participant_role=context.role,
                    response=event,
                )
                if committed_transcript_id is None:
                    raise RuntimeError("provider transcript commit returned no identity")
                if context.authority_kind == "presenter":
                    if not await self.enforce_live_authority(context):
                        return
                    if not self._presenter_context_is_current(context):
                        return
                transcript_id = committed_transcript_id
                if hasattr(context.provider_stream, "note_final_sample_index"):
                    context.provider_stream.note_final_sample_index(event.recognition.call_end_sample_index)
                if self.on_final_transcript is not None:
                    try:
                        await self.on_final_transcript(
                            context.key.call_id,
                            context.role,
                            transcript_id,
                            event.recognition.text,
                        )
                    except Exception:
                        _LOGGER.debug("on_final_transcript hook failed", exc_info=True)
            control: dict[str, object] = {
                "type": (
                    "transcript.provisional-final" if event.recognition.is_final else "transcript.interim"
                ),
                "schemaVersion": "media_protocol_v1",
                "callId": context.key.call_id,
                "generation": context.generation,
                "role": context.role,
                "text": event.recognition.text,
                "transcriptId": transcript_id,
            }
            if context.authority_kind == "presenter":
                await self.registry.send_presenter_control(
                    context.key,
                    generation=context.generation,
                    media_session_id=self._presenter_media_session_id(context),
                    value=control,
                )
            else:
                await self.registry.send_control(context.key, control)
                await self.registry.send_control(context.key.peer(), control)
            if event.recognition.is_final:
                return
        if self.provider_events is not None and (
            event.message is not None or event.suggestion_payload is not None
        ):
            await self.provider_events.ingest(
                application_conversation_id=context.key.call_id,
                provider_conversation_name=context.provider_conversation_name,
                participant_role=context.role,
                response=event,
            )

    async def _send_peer_state(
        self,
        *,
        recipient: MediaSessionKey,
        changed_role: str,
        connection: str,
        muted: bool,
    ) -> None:
        await self._send_media_control(
            recipient,
            {
                "type": "peer.state",
                "role": changed_role,
                "connection": connection,
                "muted": muted,
            },
        )

    async def _send_media_control(
        self,
        recipient: MediaSessionKey,
        values: dict[str, Any],
    ) -> None:
        registration = self.registry.registration(recipient)
        if registration is None:
            return
        payload: dict[str, object] = {
            **values,
            "schemaVersion": "media_protocol_v1",
            "callId": recipient.call_id,
            "generation": registration.generation,
        }
        try:
            await self.registry.send_control(recipient, payload)
        except Exception:
            return

    def _schedule_lease_guard(self, context: MediaConnectionContext) -> None:
        identity = (context.key, context.generation)
        task = asyncio.create_task(self._lease_guard(context))
        self._lease_tasks[identity] = task

        def discard(completed: asyncio.Task[None]) -> None:
            if self._lease_tasks.get(identity) is completed:
                self._lease_tasks.pop(identity, None)

        task.add_done_callback(discard)

    async def _cancel_lease_guard(self, key: MediaSessionKey, generation: int) -> None:
        task = self._lease_tasks.pop((key, generation), None)
        if task is None or task is asyncio.current_task():
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    async def terminate_call(self, call_id: str, *, state: str) -> None:
        """Cancel call-owned guards, drain queues, and close both role streams."""

        identities = [(key, generation) for key, generation in self._lease_tasks if key.call_id == call_id]
        for key, generation in identities:
            await self._cancel_lease_guard(key, generation)
        await self.registry.terminate_call(call_id, state=state)

    def _connection_generation_is_current(self, context: MediaConnectionContext) -> bool:
        """False once this role's registry generation no longer matches.

        A blocking Firestore read moved off the event loop can return after
        a replacement connection has already taken this key, so callers must
        recheck the live registration rather than trust a pre-read snapshot.
        """

        registration = self.registry.registration(context.key)
        return (
            registration is not None
            and registration.generation == context.generation
            and registration.controller_id == context.controller_id
            and registration.controller_epoch == context.controller_epoch
        )

    async def enforce_live_authority(self, context: MediaConnectionContext) -> bool:
        """Recheck durable session/controller/call truth for one live generation."""

        if not self._connection_generation_is_current(context):
            return False
        if context.authority_kind == "presenter" and not self._presenter_context_is_current(context):
            return False
        now = self.clock()
        if now >= context.call_deadline:
            self._observe("closed", reason="duration_exceeded")
            identity = (context.key, context.generation)
            current = asyncio.current_task()
            if current is not None and self._lease_tasks.get(identity) is current:
                self._lease_tasks.pop(identity, None)
            await self._fail_duration(context.key.call_id)
            return False
        if context.authority_kind == "presenter":
            return await self._enforce_presenter_authority(context, now=now)
        if context.session_token_digest is None:
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="MEDIA_AUTHORITY_UNAVAILABLE",
            )
        try:
            state = await asyncio.to_thread(
                self.access_service.require_continuous_controller,
                session_id=context.participant_session_id,
                token_digest=context.session_token_digest,
                controller_id=context.controller_id,
                controller_epoch=context.controller_epoch,
                conversation_id=context.key.call_id,
            )
        except AccessError as error:
            reason: MediaAuthorityReason
            if error.code == "CONTROLLER_LEASE_EXPIRED":
                reason = "authority_expired"
            elif error.code == "CONTROLLER_TAKEN_OVER":
                reason = "authority_takeover"
            else:
                reason = "authority_revoked"
            return await self._close_for_authority_loss(
                context,
                reason=reason,
                failure_code=error.code,
            )
        except Exception:
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="MEDIA_AUTHORITY_UNAVAILABLE",
            )
        # The controller read ran off the loop; this generation's socket may
        # have been replaced while it was in flight. Refuse a stale result
        # instead of authorizing a connection that is no longer current.
        if not self._connection_generation_is_current(context):
            return False
        try:
            call = await asyncio.to_thread(self.call_service.get_call, context.key.call_id)
        except Exception:
            call = None
        if not self._connection_generation_is_current(context):
            return False
        expected_session_id: str | None = None
        participant_media = None
        if call is not None:
            if context.role == "caller":
                expected_session_id = call.caller_session_id
                participant_media = call.media_readiness.caller
            else:
                expected_session_id = call.agent_session_id
                participant_media = call.media_readiness.agent
        if (
            call is None
            or call.modality != "voice"
            or call.state not in {"connecting", "active", "reconnecting"}
            or call.terminal_intent is not None
            or expected_session_id != context.participant_session_id
            or participant_media is None
            or participant_media.generation != context.generation
        ):
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="MEDIA_AUTHORITY_REVOKED",
            )
        context.lease_expires_at = state.controller.lease_expires_at
        context.authority_check_at = min(
            state.controller.lease_expires_at,
            context.call_deadline,
            now + timedelta(seconds=MEDIA_AUTHORITY_CHECK_SECONDS),
        )
        try:
            await self.registry.update_lease(
                context.key,
                generation=context.generation,
                lease_expires_at=state.controller.lease_expires_at,
            )
        except StaleMediaGeneration:
            return False
        return True

    async def _enforce_presenter_authority(
        self,
        context: MediaConnectionContext,
        *,
        now: datetime,
    ) -> bool:
        authority = context.presenter_authority
        if authority is None:
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="PRESENTER_MEDIA_AUTHORITY_MISSING",
            )
        try:
            grant = await asyncio.to_thread(authority.require_call)
        except PresenterError as error:
            reason: MediaAuthorityReason = (
                "authority_expired"
                if error.code in {"PRESENTER_SESSION_REQUIRED", "PRESENTER_SESSION_EXPIRED"}
                else "authority_takeover"
                if error.code == "STALE_PRESENTER_CONTROLLER"
                else "authority_revoked"
            )
            return await self._close_for_authority_loss(
                context,
                reason=reason,
                failure_code=error.code,
            )
        except Exception:
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="PRESENTER_MEDIA_AUTHORITY_UNAVAILABLE",
            )
        # The authority read ran off the loop; a replacement presenter leg may
        # own this key by now, so the grant below can only authorize while the
        # live registration still matches this context.
        if not self._presenter_context_is_current(context):
            return False
        call = grant.call
        participant_media = (
            call.media_readiness.caller if context.role == "caller" else call.media_readiness.agent
        )
        if (
            grant.actor.presenter_session_id != context.participant_session_id
            or grant.actor.controller_id != context.controller_id
            or grant.actor.controller_epoch != context.controller_epoch
            or call.id != context.key.call_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != context.participant_session_id
            or call.provider_binding is None
            or call.provider_binding.conversation_name != context.provider_conversation_name
            or participant_media.generation != context.generation
        ):
            return await self._close_for_authority_loss(
                context,
                reason="authority_revoked",
                failure_code="PRESENTER_MEDIA_AUTHORITY_REVOKED",
            )
        context.lease_expires_at = grant.actor.controller_lease_expires_at
        context.authority_check_at = min(
            grant.actor.controller_lease_expires_at,
            context.call_deadline,
            now + timedelta(seconds=MEDIA_AUTHORITY_CHECK_SECONDS),
        )
        try:
            await self.registry.update_presenter_lease(
                context.key,
                generation=context.generation,
                media_session_id=self._presenter_media_session_id(context),
                lease_expires_at=grant.actor.controller_lease_expires_at,
            )
        except StaleMediaGeneration:
            return False
        return self._presenter_context_is_current(context)

    async def _close_for_authority_loss(
        self,
        context: MediaConnectionContext,
        *,
        reason: MediaAuthorityReason,
        failure_code: str,
    ) -> bool:
        self._observe("closed", reason=reason)
        try:
            await self.disconnect(
                context,
                close_code=4409,
                failure_code=failure_code,
            )
        except MediaError:
            pass
        return False

    async def _require_live_controller(self, context: MediaConnectionContext) -> None:
        if await self.enforce_live_authority(context):
            return
        raise MediaError(
            409,
            "SESSION_CONTROLLED_ELSEWHERE",
            "This participant session is controlled by another tab.",
        )

    async def _lease_guard(self, context: MediaConnectionContext) -> None:
        while self.registry.registration(context.key) is not None:
            now = self.clock()
            delay = max(
                0.0,
                min(
                    MEDIA_AUTHORITY_CHECK_SECONDS,
                    (context.lease_expires_at - now).total_seconds(),
                    (context.call_deadline - now).total_seconds(),
                ),
            )
            await self.sleep(delay)
            if not await self.enforce_live_authority(context):
                return

    async def _fail_duration(self, call_id: str) -> None:
        task = self._duration_tasks.get(call_id)
        if task is None:
            task = asyncio.create_task(self._dispatch_duration_failure(call_id))
            self._duration_tasks[call_id] = task

            def discard(completed: asyncio.Task[None]) -> None:
                if self._duration_tasks.get(call_id) is completed:
                    self._duration_tasks.pop(call_id, None)

            task.add_done_callback(discard)
        try:
            await asyncio.shield(task)
        finally:
            if task.done() and self._duration_tasks.get(call_id) is task:
                self._duration_tasks.pop(call_id, None)

    async def _dispatch_duration_failure(self, call_id: str) -> None:
        try:
            await asyncio.to_thread(
                self.call_service.fail_call,
                call_id=call_id,
                failure_code="CALL_DURATION_EXCEEDED",
                idempotency_key="media-duration-limit",
            )
        except Exception:
            pass
        finally:
            # The durable lifecycle normally performs this composed cleanup.
            # Repeat it locally so a persistence/coordinator failure cannot
            # leave either process-owned media leg beyond the hard deadline.
            await self.terminate_call(call_id, state="failed")

    def _observe(
        self,
        outcome: MediaAuthorityOutcome,
        *,
        reason: MediaAuthorityReason,
    ) -> None:
        try:
            self._observe_hook(MediaAuthorityObservation(outcome=outcome, reason=reason))
        except Exception:
            return
