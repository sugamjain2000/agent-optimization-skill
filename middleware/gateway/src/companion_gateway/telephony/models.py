"""Durable phone-leg records and typed route payloads for the Twilio leg.

The console call record stays the single authority for call lifecycle; these
documents hold only the phone leg's own state (Twilio SIDs, the offer TwiML,
answer confirmation, media drain) plus the presenter actor snapshot needed to
recheck authority on signed Twilio callbacks, where no browser cookie exists.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

from companion_gateway.calls.models import ApiModel
from companion_gateway.presenter.models import PresenterActor, PresenterError

_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
_PARENT_SID_PATTERN = r"^CA[0-9a-fA-F]{32}$"
_STREAM_SID_PATTERN = r"^MZ[0-9a-fA-F]{32}$"

TERMINAL_CALL_STATUSES = frozenset({"completed", "busy", "failed", "no-answer", "canceled"})


class TelephonyError(PresenterError):
    """A stable, redacted telephony failure; same wire shape as PresenterError."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmbeddedPresenterActor(_StrictModel):
    """Authority snapshot replayed on signed Twilio callbacks.

    ``to_actor`` rebuilds the exact ``PresenterActor`` the presenter
    repository rechecks; the durable lease timestamp must never exceed the
    live controller's, so an expired snapshot fails closed.
    """

    presenter_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_epoch: int = Field(ge=1)
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    runtime_revision: int = Field(ge=1)
    session_expires_at: AwareDatetime
    controller_lease_expires_at: AwareDatetime

    def to_actor(self) -> PresenterActor:
        return PresenterActor(
            presenter_session_id=self.presenter_session_id,
            controller_id=self.controller_id,
            controller_epoch=self.controller_epoch,
            tenant_slug=self.tenant_slug,
            room_slug=self.room_slug,
            room_generation=self.room_generation,
            runtime_revision=self.runtime_revision,
            session_expires_at=self.session_expires_at,
            controller_lease_expires_at=self.controller_lease_expires_at,
        )

    @classmethod
    def from_actor(cls, actor: PresenterActor) -> EmbeddedPresenterActor:
        return cls(
            presenter_session_id=actor.presenter_session_id,
            controller_id=actor.controller_id,
            controller_epoch=actor.controller_epoch,
            tenant_slug=actor.tenant_slug,
            room_slug=actor.room_slug,
            room_generation=actor.room_generation,
            runtime_revision=actor.runtime_revision,
            session_expires_at=actor.session_expires_at,
            controller_lease_expires_at=actor.controller_lease_expires_at,
        )


class PhoneDeviceRecord(_StrictModel):
    """The one reserved browser device that may receive inbound phone calls."""

    actor: EmbeddedPresenterActor
    identity: str = Field(min_length=8, max_length=64, pattern=_SAFE_ID_PATTERN)
    epoch: int = Field(ge=1)
    expires_at: datetime
    available: bool = False
    updated_at: datetime


class PhoneSetupFailure(_StrictModel):
    """Bounded answer-setup diagnostics; never provider bodies or URLs."""

    stage: Literal["provider_conversation_setup", "twilio_media_stream"]
    http_status: int | None = Field(default=None, ge=100, le=599)
    provider_code: int | None = None


class PhoneMediaGenerations(_StrictModel):
    caller: int = Field(ge=1)
    agent: int = Field(ge=1)


class PhoneCallRecord(_StrictModel):
    """One inbound PSTN leg bound to exactly one console call."""

    call_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    parent_sid: str = Field(pattern=_PARENT_SID_PATTERN, repr=False)
    child_sid: str | None = Field(default=None, pattern=_PARENT_SID_PATTERN, repr=False)
    stream_sid: str | None = Field(default=None, pattern=_STREAM_SID_PATTERN, repr=False)
    identity: str = Field(min_length=8, max_length=64, pattern=_SAFE_ID_PATTERN)
    # The committed offer TwiML answers signed webhook retries exactly.
    twiml: str = Field(default="", max_length=4_000, repr=False)
    actor: EmbeddedPresenterActor
    phone_status: Literal["ringing", "connecting", "active", "ended"] = "ringing"
    call_status: str = "ringing"
    offer_expires_at: datetime
    end_requested: bool = False
    answer_ready: bool = False
    answer_ready_at: datetime | None = None
    answer_attempt_token: str | None = Field(default=None, max_length=64, repr=False)
    browser_accept_reported: bool = False
    answer_confirmed: bool = False
    media_started: bool = False
    media_drained: bool = False
    media_generations: PhoneMediaGenerations | None = None
    media_degraded: bool = False
    media_error: str | None = Field(default=None, max_length=240)
    setup_failure: PhoneSetupFailure | None = None
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="after")
    def validate_phone_shape(self) -> PhoneCallRecord:
        if self.answer_confirmed and not self.answer_ready:
            raise ValueError("phone answer confirmation requires a ready answer")
        if self.media_started and not self.answer_ready:
            raise ValueError("phone media requires a ready answer")
        if self.media_generations is not None and not self.media_started:
            raise ValueError("phone media generations require started media")
        if self.phone_status == "ended" and not self.end_requested:
            raise ValueError("ended phone leg requires end intent")
        return self


class PhoneAvailabilityRequest(ApiModel):
    available: bool


class PhoneAnswerRequest(ApiModel):
    child_sid: str = Field(pattern=_PARENT_SID_PATTERN)


class PhoneEndRequest(ApiModel):
    idempotency_key: str = Field(min_length=8, max_length=128)


class PhoneDeviceResponse(ApiModel):
    """The device reservation plus a browser-scoped Voice SDK token."""

    token: str = Field(min_length=1, repr=False)
    token_ttl: int = Field(ge=60, le=3600)
    identity: str = Field(min_length=8, max_length=64)
    epoch: int = Field(ge=1)
    available: bool
    expires_at: AwareDatetime


class PhonePresenceResponse(ApiModel):
    available: bool
    expires_at: AwareDatetime


class PhoneCallResponse(ApiModel):
    """Safe presenter projection of the phone leg bound to their call."""

    call_id: str
    phone_status: Literal["ringing", "connecting", "active", "ended"]
    answer_ready: bool
    answer_confirmed: bool
    media_started: bool
    media_degraded: bool
    child_sid: str | None = Field(default=None, repr=False)


class PhoneDeviceStatus(ApiModel):
    """Bounded device snapshot; nothing durable or secret crosses."""

    reserved: bool
    available: bool
    identity: str | None = None
    expires_at: AwareDatetime | None = None


class PhoneStatusResponse(ApiModel):
    """The presenter-facing phone surface poll."""

    configured: bool
    device: PhoneDeviceStatus
    call: PhoneCallResponse | None = None


__all__ = [
    "EmbeddedPresenterActor",
    "PhoneAnswerRequest",
    "PhoneAvailabilityRequest",
    "PhoneCallRecord",
    "PhoneCallResponse",
    "PhoneDeviceRecord",
    "PhoneDeviceResponse",
    "PhoneDeviceStatus",
    "PhoneEndRequest",
    "PhoneMediaGenerations",
    "PhonePresenceResponse",
    "PhoneSetupFailure",
    "PhoneStatusResponse",
    "TERMINAL_CALL_STATUSES",
    "TelephonyError",
]
