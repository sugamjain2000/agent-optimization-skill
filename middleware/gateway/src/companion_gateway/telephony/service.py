"""Inbound phone-call leg for one armed presenter call; Twilio carries all audio.

Ported from the voice pilot's ``backend/telephony/service.py``. The console
call record remains the lifecycle authority: the operator creates a presenter
call with ``audio_transport="twilio_phone"`` and arms this service's one
leased device; the next signed inbound call claims that device and binds to
the room's current connecting phone call. No parallel session model exists.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any, Literal
from xml.etree.ElementTree import Element, SubElement, tostring

from twilio.base.exceptions import TwilioRestException

from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.presenter.models import PresenterActor
from companion_gateway.telephony.client import TwilioClient
from companion_gateway.telephony.config import TwilioSettings
from companion_gateway.telephony.models import (
    TERMINAL_CALL_STATUSES,
    PhoneCallRecord,
    PhoneCallResponse,
    PhoneDeviceRecord,
    PhoneDeviceResponse,
    PhonePresenceResponse,
    PhoneSetupFailure,
    TelephonyError,
)
from companion_gateway.telephony.repository import TelephonyRepository

logger = logging.getLogger(__name__)

OFFER_SECONDS = 120
# Child lookup (15), stream creation (15), browser margin (5).
ANSWER_BUDGET_SECONDS = 35
MEDIA_BIND_SECONDS = 30
DEVICE_LEASE_SECONDS = 30
_CALL_SID = re.compile(r"^CA[0-9a-fA-F]{32}$")
_STREAM_SID = re.compile(r"^MZ[0-9a-fA-F]{32}$")


def _xml(element: Element) -> str:
    return tostring(element, encoding="unicode")


def unavailable() -> str:
    response = Element("Response")
    SubElement(response, "Say").text = (
        "The agent is unavailable. Please try your call again shortly."
    )
    SubElement(response, "Hangup")
    return _xml(response)


def phone_payload(call_id: str, phone: PhoneCallRecord | None) -> PhoneCallResponse:
    if phone is None:
        return PhoneCallResponse(
            call_id=call_id,
            phone_status="ringing",
            answer_ready=False,
            answer_confirmed=False,
            media_started=False,
            media_degraded=False,
            child_sid=None,
        )
    return PhoneCallResponse(
        call_id=call_id,
        phone_status=phone.phone_status,
        answer_ready=phone.answer_ready,
        answer_confirmed=phone.answer_confirmed,
        media_started=phone.media_started,
        media_degraded=phone.media_degraded,
        child_sid=phone.child_sid,
    )


class PhoneService:
    """Thin orchestration over the telephony repository and Twilio adapter."""

    def __init__(
        self,
        *,
        settings: TwilioSettings,
        twilio: TwilioClient,
        call_service: CallLifecycleService,
        telephony_repository: TelephonyRepository,
        media_drain: Callable[[str], Awaitable[bool]],
        clock: Callable[[], datetime],
        lease_seconds: int = DEVICE_LEASE_SECONDS,
        offer_seconds: int = OFFER_SECONDS,
        answer_budget_seconds: int = ANSWER_BUDGET_SECONDS,
        media_bind_seconds: int = MEDIA_BIND_SECONDS,
    ) -> None:
        self._settings = settings
        self._twilio = twilio
        self._calls = call_service
        self._repository = telephony_repository
        self._media_drain = media_drain
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._offer_seconds = offer_seconds
        self._answer_budget_seconds = answer_budget_seconds
        self._media_bind_seconds = media_bind_seconds

    @property
    def settings(self) -> TwilioSettings:
        """Webhook/media signature checks need the origin, token and number."""

        return self._settings

    # -- presenter-facing device + status -------------------------------------

    def reserve_device(self, actor: PresenterActor) -> PhoneDeviceResponse:
        """Reserve the one phone device for a live presenter controller.

        ``identity_for`` runs inside the reservation transaction so the minted
        Twilio identity always derives from the epoch that actually commits.
        """

        device = self._repository.reserve_device(
            actor=actor,
            identity_for=lambda epoch: "voice_"
            + hashlib.sha256(f"{actor.controller_id}:{epoch}".encode()).hexdigest()[:32],
            lease_seconds=self._lease_seconds,
            now=self._clock(),
        )
        return PhoneDeviceResponse(
            token=self._twilio.token(device.identity),
            token_ttl=self._settings.token_ttl_seconds,
            identity=device.identity,
            epoch=device.epoch,
            available=device.available,
            expires_at=device.expires_at,
        )

    def presence(
        self, actor: PresenterActor, *, available: bool | None
    ) -> PhonePresenceResponse:
        device = self._repository.heartbeat_device(
            actor=actor,
            available=available,
            lease_seconds=self._lease_seconds,
            now=self._clock(),
            number_configured=bool(self._settings.number),
        )
        return PhonePresenceResponse(
            available=device.available,
            expires_at=device.expires_at,
        )

    def status(self, actor: PresenterActor) -> dict[str, Any]:
        """Bounded presenter-facing phone surface."""

        device = self._repository.get_device()
        device_live = (
            device is not None
            and device.expires_at > self._clock()
            and device.actor.controller_id == actor.controller_id
            and device.actor.controller_epoch == actor.controller_epoch
            and device.actor.presenter_session_id == actor.presenter_session_id
        )
        call = self._calls.repository.current_call()
        if call is not None and call.audio_transport == "twilio_phone":
            self.sweep(call.id)
        phone = (
            self._repository.get_phone_call(call.id)
            if call is not None and call.audio_transport == "twilio_phone"
            else None
        )
        live = device if device_live else None
        return {
            "configured": bool(self._settings.number),
            "device": {
                "reserved": device_live,
                "available": bool(live and live.available),
                "identity": live.identity if live else None,
                "expires_at": live.expires_at.isoformat() if live else None,
            },
            "call": (
                phone_payload(call.id, phone).model_dump()
                if call is not None and phone is not None
                else None
            ),
        }

    def call_payload(self, call_id: str, actor: PresenterActor) -> PhoneCallResponse:
        """Presenter-scoped phone projection; also sweeps phone deadlines."""

        self.sweep(call_id)
        phone = self._require_phone_call(call_id, actor=actor)
        return phone_payload(call_id, phone)

    def _require_phone_call(
        self, call_id: str, *, actor: PresenterActor
    ) -> PhoneCallRecord:
        call = self._calls.repository.get_call(call_id)
        if (
            call is None
            or call.audio_transport != "twilio_phone"
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
        ):
            raise TelephonyError(404, "PHONE_CALL_NOT_FOUND", "Unknown phone call.")
        phone = self._repository.get_phone_call(call_id)
        if phone is None:
            raise TelephonyError(404, "PHONE_CALL_NOT_FOUND", "Unknown phone call.")
        return phone

    # -- signed Twilio webhooks ------------------------------------------------

    def incoming(self, parent_sid: str) -> str:
        """Bind the inbound PSTN leg to the room's armed connecting phone call."""

        if _CALL_SID.fullmatch(parent_sid) is None:
            raise TelephonyError(400, "INVALID_CALL_SID", "Invalid call SID.")
        now = self._clock()
        call = self._calls.repository.current_call()
        if (
            call is None
            or call.audio_transport != "twilio_phone"
            or call.owner_kind != "presenter"
            or call.state != "connecting"
            or call.terminal_intent is not None
        ):
            return unavailable()
        call_id = call.id

        def twiml_for(device: PhoneDeviceRecord) -> str:
            response = Element("Response")
            dial = SubElement(
                response,
                "Dial",
                # The parent must be live for REST media-stream creation before
                # browser accept. The browser still rings and requires Answer.
                answerOnBridge="false",
                timeout=str(self._offer_seconds),
                action=f"{self._settings.public_origin}/api/v1/twilio/dial-ended/{call_id}",
                method="POST",
            )
            client = SubElement(
                dial,
                "Client",
                statusCallback=f"{self._settings.public_origin}/api/v1/twilio/client-status/{call_id}",
                statusCallbackMethod="POST",
                statusCallbackEvent="initiated ringing answered completed",
            )
            SubElement(client, "Identity").text = device.identity
            SubElement(client, "Parameter", name="workspaceCallId", value=call_id)
            SubElement(client, "Parameter", name="bridgeCallId", value=call_id)
            return _xml(response)

        try:
            record, committed = self._repository.bind_incoming(
                settings=self._calls.settings,
                call_id=call_id,
                parent_sid=parent_sid,
                twiml_for=twiml_for,
                offer_expires_at=_add_seconds(now, self._offer_seconds),
                now=now,
            )
        except TelephonyError as error:
            if error.status_code == 409:
                return unavailable()
            raise
        if not committed:
            return record.twiml or unavailable()
        return record.twiml

    async def callback(
        self,
        call_id: str,
        *,
        parent_sid: str,
        child_sid: str | None,
        status: str,
    ) -> None:
        """Signed leg callbacks bind exact SIDs and end on terminal status."""

        phone = await asyncio.to_thread(
            self._repository.update_status,
            call_id,
            parent_sid=parent_sid,
            child_sid=child_sid,
            status=status,
            now=self._clock(),
        )
        if status in TERMINAL_CALL_STATUSES or phone.end_requested:
            await self.end(call_id, actor=None)

    # -- operator-facing answer/hangup ----------------------------------------

    async def answer(
        self, call_id: str, actor: PresenterActor, *, child_sid: str
    ) -> PhoneCallResponse:
        if _CALL_SID.fullmatch(child_sid) is None:
            raise TelephonyError(400, "INVALID_CALL_SID", "Invalid call SID.")
        phone = self._require_phone_call(call_id, actor=actor)
        now = self._clock()
        if (
            phone.phone_status == "ringing"
            and phone.offer_expires_at - now < _seconds(self._answer_budget_seconds)
        ):
            await self.end(call_id, actor=None)
            raise TelephonyError(
                409,
                "PHONE_OFFER_EXPIRED",
                "The ringing offer expired; ask the caller to dial again.",
            )
        try:
            child = await asyncio.wait_for(self._twilio.inspect_child(child_sid), 15)
        except Exception:
            raise TelephonyError(
                503,
                "PHONE_CHILD_UNVERIFIED",
                "Could not verify the browser call. Retry shortly.",
            ) from None
        if (
            child.get("account") != self._settings.account_sid
            or child.get("parent") != phone.parent_sid
            or child.get("to") != "client:" + phone.identity
            or child.get("status") not in {"ringing", "in-progress"}
        ):
            raise TelephonyError(
                409,
                "PHONE_CHILD_MISMATCH",
                "Browser call does not match this inbound reservation.",
            )
        token = uuid.uuid4().hex
        phone = await asyncio.to_thread(
            self._repository.claim_answer,
            call_id,
            actor=actor,
            child_sid=child_sid,
            token=token,
            now=self._clock(),
        )
        stage: Literal["provider_conversation_setup", "twilio_media_stream"] = (
            "twilio_media_stream"
        )
        try:
            stream_sid = await asyncio.wait_for(
                self._twilio.stream(
                    phone.parent_sid,
                    self._media_url(call_id),
                    call_id,
                ),
                15,
            )
            if _STREAM_SID.fullmatch(stream_sid) is None:
                raise TelephonyError(
                    503, "PHONE_STREAM_INVALID", "Twilio returned an invalid media stream."
                )
            await asyncio.to_thread(
                self._repository.mark_answer_ready,
                call_id,
                token=token,
                stream_sid=stream_sid,
                now=self._clock(),
            )
            return phone_payload(call_id, self._repository.get_phone_call(call_id))
        except Exception as error:
            failure = PhoneSetupFailure(
                stage=stage,
                http_status=(
                    error.status if isinstance(error, TwilioRestException) else None
                ),
                provider_code=(
                    error.code if isinstance(error, TwilioRestException) else None
                ),
            )
            logger.warning(
                json.dumps(
                    {
                        "event": "phone_answer_setup_failed",
                        "call_id": call_id,
                        **failure.model_dump(),
                    }
                )
            )
            await asyncio.to_thread(
                self._repository.answer_failed,
                call_id,
                token=token,
                failure=failure,
                now=self._clock(),
            )
            await self.end(call_id, actor=None)
            if isinstance(error, TelephonyError) and error.status_code == 409:
                raise TelephonyError(
                    409, "PHONE_ANSWER_EXPIRED", "Call ended or changed during setup."
                ) from None
            raise TelephonyError(
                503,
                "PHONE_SETUP_FAILED",
                f"Phone setup failed during {stage.replace('_', ' ')}; this call is ending.",
            ) from None

    async def accepted(
        self, call_id: str, actor: PresenterActor, *, child_sid: str
    ) -> PhoneCallResponse:
        """Browser reported accept; Twilio must independently confirm it."""

        if _CALL_SID.fullmatch(child_sid) is None:
            raise TelephonyError(400, "INVALID_CALL_SID", "Invalid call SID.")
        phone = self._require_phone_call(call_id, actor=actor)
        if phone.child_sid != child_sid:
            raise TelephonyError(
                409, "PHONE_CHILD_MISMATCH", "Unexpected browser call leg."
            )
        phone = await asyncio.to_thread(
            self._repository.report_browser_accept,
            call_id,
            actor=actor,
            child_sid=child_sid,
            now=self._clock(),
        )
        try:
            child = await asyncio.wait_for(self._twilio.inspect_child(child_sid), 15)
        except Exception:
            raise TelephonyError(
                503,
                "PHONE_CHILD_UNVERIFIED",
                "Could not confirm the browser answer; retry shortly.",
            ) from None
        if (
            child.get("account") != self._settings.account_sid
            or child.get("parent") != phone.parent_sid
            or child.get("to") != "client:" + phone.identity
            or child.get("status") != "in-progress"
        ):
            raise TelephonyError(
                409,
                "PHONE_ANSWER_UNCONFIRMED",
                "Twilio has not confirmed this browser answer.",
            )
        _call, phone = await asyncio.to_thread(
            self._repository.confirm_answer,
            call_id,
            parent_sid=phone.parent_sid,
            child_sid=child_sid,
            now=self._clock(),
        )
        await self._mark_agent_ready_if_media(call_id, phone)
        return phone_payload(call_id, phone)

    async def reject(self, call_id: str, actor: PresenterActor) -> PhoneCallResponse:
        await asyncio.to_thread(
            self._repository.reject_ringing,
            call_id,
            actor=actor,
            now=self._clock(),
        )
        await self.end(call_id, actor=actor)
        return phone_payload(call_id, self._repository.get_phone_call(call_id))

    async def end(
        self, call_id: str, actor: PresenterActor | None
    ) -> None:
        """Finish the PSTN leg, drain the media fork, then end the call."""

        phone = await asyncio.to_thread(self._repository.request_end, call_id)
        try:
            await asyncio.wait_for(self._twilio.finish(phone.parent_sid), 15)
        except Exception:
            raise TelephonyError(
                503,
                "PHONE_HANGUP_UNCONFIRMED",
                "Phone hangup is not confirmed; retry End call.",
            ) from None
        if not await self._media_drain(call_id):
            raise TelephonyError(
                503,
                "PHONE_DRAIN_INCOMPLETE",
                "Phone audio did not finish draining; retry shortly.",
            )
        await asyncio.to_thread(
            (
                lambda: self._calls.end_presenter_call(
                    actor,
                    call_id=call_id,
                    idempotency_key=f"twilio-end-{call_id}",
                )
            )
            if actor is not None
            else (
                lambda: self._calls.end_call_internal(
                    call_id=call_id,
                    idempotency_key=f"twilio-end-{call_id}",
                )
            )
        )

    def sweep(self, call_id: str) -> None:
        """Best-effort phone deadlines, piggybacked on presenter polling.

        The pilot ran a two-second reconciler; the console instead evaluates
        phone deadlines on every presenter heartbeat/poll and on signed
        callbacks, keeping the check durable and idempotent.
        """

        phone = self._repository.get_phone_call(call_id)
        if phone is None or phone.end_requested:
            return
        call = self._calls.repository.get_call(call_id)
        if (
            call is None
            or call.terminal_intent is not None
            or call.state in {"declined", "expired", "failed", "complete"}
        ):
            return
        now = self._clock()
        expired_offer = not phone.answer_ready and phone.offer_expires_at <= now
        expired_bind = (
            phone.answer_ready
            and not phone.media_started
            and phone.answer_ready_at is not None
            and _add_seconds(phone.answer_ready_at, self._media_bind_seconds) <= now
        )
        if expired_offer or expired_bind:
            self._repository.request_end(call_id)
            try:
                self._calls.end_call_internal(
                    call_id=call_id,
                    idempotency_key=f"twilio-expire-{call_id}",
                )
            except Exception:
                return

    async def _mark_agent_ready_if_media(
        self, call_id: str, phone: PhoneCallRecord
    ) -> None:
        generations = phone.media_generations
        if generations is None:
            return
        try:
            await asyncio.to_thread(
                self._calls.repository.mark_presenter_media_ready,
                settings=self._calls.settings,
                presenter_repository=self._repository.presenters,
                presenter=phone.actor.to_actor(),
                call_id=call_id,
                role="agent",
                generation=generations.agent,
                now=self._clock(),
            )
        except Exception:
            # A stale generation or ended call leaves the durable record
            # truthful; the media loop ends the call on its next control pass.
            return

    def _media_url(self, call_id: str) -> str:
        return (
            self._settings.public_origin.replace("https://", "wss://").replace(
                "http://", "ws://"
            )
            + f"/api/v1/twilio/media/{call_id}"
        )


def _add_seconds(value: datetime, seconds: int) -> datetime:
    return value + timedelta(seconds=seconds)


def _seconds(value: int) -> timedelta:
    return timedelta(seconds=value)


__all__ = ["PhoneService", "unavailable"]
