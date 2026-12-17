"""Typed records for the one-room call lifecycle seam."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Role = Literal["caller", "agent"]
CallOwnerKind = Literal["paired", "presenter"]
PresenceState = Literal["offline", "available", "reserved", "active"]
PresenceTarget = Literal["offline", "available"]
CallModality = Literal["chat", "voice"]
# One call uses one audio path (REQ: uim-connector-transport work package D).
# ``browser_microphone`` is the standalone presenter's BiDi mic legs,
# ``paired_browser`` the two-browser paired host, and ``twilio_phone`` the
# Twilio phone-in leg. ``None`` marks documents written before the field
# existed; the effective transport is then derived from ownership.
CallAudioTransport = Literal["browser_microphone", "paired_browser", "twilio_phone"]
CallState = Literal[
    "offering",
    "connecting",
    "active",
    "reconnecting",
    "declined",
    "expired",
    "failed",
    "complete",
]
PairBindingState = Literal["not_started", "pending", "uncertain", "ready", "not_required"]
ProviderSetupState = Literal["not_started", "pending", "uncertain", "ready"]
MediaReadinessState = Literal["not_required", "not_ready", "ready"]
CleanupState = Literal["not_required", "requested", "in_progress", "uncertain", "complete", "exhausted"]
CleanupTarget = Literal["provider", "media", "access"]
TerminalReason = Literal["end", "failure", "reset"]
ProviderDeliveryPolicy = Literal["accept", "retry_later", "drop_terminal"]

_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_DIGEST_PATTERN = r"^[0-9a-f]{64}$"
_PROVIDER_CONVERSATION_PATTERN = r"^projects/[^/]{1,128}/locations/[^/]{1,64}/conversations/[^/]{1,128}$"
_PROVIDER_PARTICIPANT_PATTERN = (
    r"^projects/[^/]{1,128}/locations/[^/]{1,64}/conversations/[^/]{1,128}/"
    r"participants/[^/]{1,128}$"
)


def _to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


class CallLifecycleError(RuntimeError):
    """Typed failure with a bounded message safe for a browser adapter."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after_seconds = retry_after_seconds


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CallLifecycleSettings(_StrictModel):
    """Fixed deployment binding; browsers cannot select another room."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    namespace: str = Field(min_length=1, max_length=63, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    max_call_seconds: int = Field(default=1800, ge=60, le=14_400)
    offer_lifetime_seconds: int = Field(default=60, ge=5, le=120)
    presence_lease_seconds: int = Field(default=45, ge=10, le=300)
    pair_binding_attempt_seconds: int = Field(default=10, ge=5, le=60)
    provider_setup_attempt_seconds: int = Field(default=10, ge=5, le=60)
    cleanup_attempt_seconds: int = Field(default=10, ge=5, le=60)
    max_attempts: int = Field(default=5, ge=1)


class AuthorizedActor(_StrictModel):
    """Server-derived participant and exact tab-controller authority."""

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    role: Role
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_epoch: int = Field(ge=1)
    active_call_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )


class RoomPair(_StrictModel):
    """Current room pointers and the Agent controller checked by access."""

    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    caller_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    agent_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    agent_controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    agent_controller_epoch: int = Field(ge=1)


class PairedBinding(_StrictModel):
    """Result returned by the accepted paired AccessService binding seam."""

    conversation_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    caller_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    agent_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)


class ProviderBindingRecord(_StrictModel):
    """Server-only provider binding; omitted from public call projections and reprs."""

    conversation_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
        repr=False,
    )
    conversation_name: str = Field(
        min_length=1,
        max_length=512,
        pattern=_PROVIDER_CONVERSATION_PATTERN,
        repr=False,
    )
    agent_participant_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
        repr=False,
    )
    agent_participant_name: str = Field(
        min_length=1,
        max_length=768,
        pattern=_PROVIDER_PARTICIPANT_PATTERN,
        repr=False,
    )
    caller_participant_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
        repr=False,
    )
    caller_participant_name: str = Field(
        min_length=1,
        max_length=768,
        pattern=_PROVIDER_PARTICIPANT_PATTERN,
        repr=False,
    )

    @model_validator(mode="after")
    def validate_resource_family(self) -> ProviderBindingRecord:
        conversation_suffix = f"/conversations/{self.conversation_id}"
        if not self.conversation_name.endswith(conversation_suffix):
            raise ValueError("provider binding resource family mismatch")
        participant_parent = f"{self.conversation_name}/participants/"
        if self.agent_participant_name != f"{participant_parent}{self.agent_participant_id}":
            raise ValueError("provider binding resource family mismatch")
        if self.caller_participant_name != f"{participant_parent}{self.caller_participant_id}":
            raise ValueError("provider binding resource family mismatch")
        if self.agent_participant_id == self.caller_participant_id:
            raise ValueError("provider binding resource family mismatch")
        return self


class CleanupProgressRecord(_StrictModel):
    state: CleanupState = "not_required"
    attempt_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    attempts: int = Field(default=0, ge=0)
    exhausted: bool = False
    retry_at: datetime | None = None
    completed_at: datetime | None = None
    failure_code: str | None = Field(default=None, max_length=80, pattern=r"^[A-Z0-9_]+$")


class TerminalIntentRecord(_StrictModel):
    reason: TerminalReason
    requested_at: datetime


class ParticipantMediaReadinessRecord(_StrictModel):
    """Durable current generation for one server-derived participant role."""

    generation: int = Field(default=0, ge=0)
    ready: bool = False

    @model_validator(mode="after")
    def validate_generation(self) -> ParticipantMediaReadinessRecord:
        if self.ready and self.generation == 0:
            raise ValueError("ready media generation missing")
        return self


class MediaReadinessRecord(_StrictModel):
    caller: ParticipantMediaReadinessRecord = Field(default_factory=ParticipantMediaReadinessRecord)
    agent: ParticipantMediaReadinessRecord = Field(default_factory=ParticipantMediaReadinessRecord)


class AgentPresenceRecord(_StrictModel):
    agent_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    state: PresenceState
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_epoch: int = Field(ge=1)
    lease_expires_at: datetime
    available_since: datetime | None = None
    reserved_call_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    version: int = Field(ge=1)
    updated_at: datetime


class CallRecord(_StrictModel):
    id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    # Documents written before presenter support have no discriminator. That
    # exact legacy shape is paired; every subsequent write persists the tag.
    owner_kind: CallOwnerKind = "paired"
    caller_session_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    agent_session_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    presenter_session_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    modality: CallModality
    # Recorded once at call creation; immutable for the life of the call.
    # New writes always set it; ``None`` only survives on pre-field documents
    # and derives to the owning path's transport.
    audio_transport: CallAudioTransport | None = None
    state: CallState
    pair_binding_state: PairBindingState = "not_started"
    pair_binding_retry_at: datetime | None = None
    provider_setup_state: ProviderSetupState = "not_started"
    provider_setup_retry_at: datetime | None = None
    provider_binding: ProviderBindingRecord | None = Field(default=None, repr=False)
    media_readiness_state: MediaReadinessState = "not_required"
    media_readiness: MediaReadinessRecord = Field(default_factory=MediaReadinessRecord)
    media_setup_started: bool = False
    terminal_intent: TerminalIntentRecord | None = None
    provider_cleanup: CleanupProgressRecord = Field(default_factory=CleanupProgressRecord)
    media_cleanup: CleanupProgressRecord = Field(default_factory=CleanupProgressRecord)
    access_cleanup: CleanupProgressRecord = Field(default_factory=CleanupProgressRecord)
    offer_expires_at: datetime | None
    created_at: datetime
    updated_at: datetime
    accepted_at: datetime | None = None
    active_at: datetime | None = None
    ended_at: datetime | None = None
    failure_code: str | None = Field(default=None, max_length=80, pattern=r"^[A-Z0-9_]+$")

    @model_validator(mode="after")
    def validate_runtime_fences(self) -> CallRecord:
        if self.owner_kind == "paired":
            if (
                self.caller_session_id is None
                or self.agent_session_id is None
                or self.presenter_session_id is not None
                or self.offer_expires_at is None
                or self.pair_binding_state == "not_required"
            ):
                raise ValueError("paired call ownership mismatch")
        elif (
            self.presenter_session_id is None
            or self.caller_session_id is not None
            or self.agent_session_id is not None
            or self.offer_expires_at is not None
            or self.pair_binding_state != "not_required"
            or self.pair_binding_retry_at is not None
            or self.state in {"offering", "declined", "expired"}
            or self.accepted_at is None
            or self.accepted_at != self.created_at
            or self.access_cleanup.state != "not_required"
        ):
            raise ValueError("presenter call ownership mismatch")
        if (self.provider_setup_state == "ready") != (self.provider_binding is not None):
            raise ValueError("provider setup readiness mismatch")
        if self.modality == "chat" and (
            self.media_readiness_state != "not_required"
            or self.media_setup_started
            or self.media_readiness != MediaReadinessRecord()
        ):
            raise ValueError("chat media readiness mismatch")
        if self.audio_transport is not None:
            if self.owner_kind == "paired" and self.audio_transport != "paired_browser":
                raise ValueError("paired call audio transport mismatch")
            if self.owner_kind == "presenter" and self.audio_transport == "paired_browser":
                raise ValueError("presenter call audio transport mismatch")
            if self.audio_transport == "twilio_phone" and self.modality != "voice":
                raise ValueError("twilio phone transport requires a voice call")
        if self.modality == "voice" and self.media_readiness_state == "not_required":
            raise ValueError("voice media readiness mismatch")
        both_media_ready = self.media_readiness.caller.ready and self.media_readiness.agent.ready
        if self.modality == "voice" and ((self.media_readiness_state == "ready") != both_media_ready):
            raise ValueError("voice role media readiness mismatch")
        access_ready = self.pair_binding_state in {"ready", "not_required"}
        if self.state == "active" and (
            not access_ready
            or self.provider_setup_state != "ready"
            or self.media_readiness_state not in {"not_required", "ready"}
        ):
            raise ValueError("active call readiness mismatch")
        if self.state == "reconnecting" and (
            not access_ready
            or self.provider_setup_state != "ready"
            or self.media_readiness_state not in {"not_required", "not_ready", "ready"}
        ):
            raise ValueError("reconnecting call readiness mismatch")
        if self.terminal_intent is not None and self.state not in {"complete", "failed"}:
            raise ValueError("terminal intent state mismatch")
        if self.state in {"complete", "failed"} and self.terminal_intent is None:
            raise ValueError("terminal call intent missing")
        return self

    @property
    def effective_audio_transport(self) -> CallAudioTransport:
        """The call's one audio path; legacy documents derive from ownership."""

        if self.audio_transport is not None:
            return self.audio_transport
        return "paired_browser" if self.owner_kind == "paired" else "browser_microphone"


class ProviderSetupPreparation(_StrictModel):
    call: CallRecord
    action: Literal["none", "setup", "reconcile"]


class CleanupClaim(_StrictModel):
    call: CallRecord
    target: CleanupTarget
    attempt_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)


class RoomLifecycleRecord(_StrictModel):
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    active_call_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    updated_at: datetime


class LifecycleOperationRecord(_StrictModel):
    action: Literal["presence", "start", "accept", "decline", "end", "reset", "failure"]
    request_digest: str = Field(pattern=_DIGEST_PATTERN)
    result_call_id: str | None = Field(
        default=None,
        min_length=8,
        max_length=128,
        pattern=_SAFE_ID_PATTERN,
    )
    result_presence: AgentPresenceRecord | None = None
    created_at: datetime


class StartCallResult(_StrictModel):
    call: CallRecord
    created: bool


class AcceptPreparation(_StrictModel):
    call: CallRecord
    should_bind: bool


class PresenceChangeRequest(ApiModel):
    state: PresenceTarget
    idempotency_key: str = Field(min_length=8, max_length=128)


class StartCallRequest(ApiModel):
    modality: CallModality
    idempotency_key: str = Field(min_length=8, max_length=128)


class IdempotentCallRequest(ApiModel):
    idempotency_key: str = Field(min_length=8, max_length=128)


class PresenceResponse(ApiModel):
    state: PresenceState
    available_since: datetime | None = None
    lease_expires_at: datetime


class CallResponse(ApiModel):
    call_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    modality: CallModality
    audio_transport: CallAudioTransport
    state: CallState
    offer_expires_at: datetime
    created_at: datetime
    updated_at: datetime
    accepted_at: datetime | None = None
    active_at: datetime | None = None
    ended_at: datetime | None = None
    failure_code: str | None = Field(default=None, max_length=80, pattern=r"^[A-Z0-9_]+$")
