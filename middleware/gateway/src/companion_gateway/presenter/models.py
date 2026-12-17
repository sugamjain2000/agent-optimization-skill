"""Strict durable models and trusted results for standalone presenters."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from companion_gateway.calls.models import CallAudioTransport, CallModality, CallState

_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_DIGEST_PATTERN = r"^[0-9a-f]{64}$"


def _to_camel(value: str) -> str:
    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class PresenterApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=_to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
        strict=True,
    )


class PresenterSettings(BaseModel):
    """Fixed deployment binding for the standalone presenter host."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    namespace: str = Field(min_length=1, max_length=63, pattern=_SLUG_PATTERN)
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    runtime_revision: int = Field(ge=1)
    room_generation: int = Field(default=1, ge=1)
    browser_cookie_lifetime_seconds: int = Field(
        default=30 * 24 * 60 * 60,
        ge=60,
        le=31 * 24 * 60 * 60,
    )
    session_lifetime_seconds: int = Field(default=24 * 60 * 60, ge=60, le=7 * 24 * 60 * 60)
    controller_lease_seconds: Literal[30] = 30


class PresenterSessionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    token_digest: str = Field(pattern=_DIGEST_PATTERN)
    browser_claim_digest: str = Field(pattern=_DIGEST_PATTERN)
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    runtime_revision: int = Field(ge=1)
    created_at: AwareDatetime
    expires_at: AwareDatetime
    revoked_at: AwareDatetime | None = None


class PresenterBrowserClaimRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)


class PresenterControllerLease(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    epoch: int = Field(ge=1)
    lease_expires_at: AwareDatetime


class PresenterControllerRequest(PresenterApiModel):
    """The action signal; controller identity remains in a header."""

    take_over: bool


class PresenterControllerResponse(PresenterApiModel):
    epoch: int = Field(ge=1)
    lease_expires_at: AwareDatetime


class PresenterSessionResponse(PresenterApiModel):
    """Safe fixed binding without cookies, digests, or participant roles."""

    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    runtime_revision: int = Field(ge=1)
    state: Literal["active"] = "active"
    session_expires_at: AwareDatetime
    controller_epoch: int = Field(ge=1)
    controller_lease_expires_at: AwareDatetime


class PresenterStartCallRequest(PresenterApiModel):
    """Only caller intent crosses the presenter call boundary."""

    modality: CallModality
    # The operator's audio path for a voice call; absent keeps the browser
    # microphone default. ``paired_browser`` is rejected for presenter calls.
    audio_transport: CallAudioTransport = "browser_microphone"
    idempotency_key: str = Field(min_length=8, max_length=128)


class PresenterCallActionRequest(PresenterApiModel):
    idempotency_key: str = Field(min_length=8, max_length=128)


class PresenterCallResponse(PresenterApiModel):
    """Safe presenter projection without paired seats or provider bindings."""

    call_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    modality: CallModality
    audio_transport: CallAudioTransport
    state: CallState
    created_at: AwareDatetime
    updated_at: AwareDatetime
    accepted_at: AwareDatetime
    active_at: AwareDatetime | None = None
    ended_at: AwareDatetime | None = None
    failure_code: str | None = Field(default=None, max_length=80, pattern=r"^[A-Z0-9_]+$")


class PresenterErrorDetail(PresenterApiModel):
    code: str = Field(min_length=1, max_length=80, pattern=r"^[A-Z0-9_]+$")
    correlation_id: str = Field(min_length=32, max_length=64, pattern=r"^[0-9a-f]+$")
    message: str = Field(min_length=1, max_length=240)


class PresenterErrorResponse(PresenterApiModel):
    error: PresenterErrorDetail


@dataclass(frozen=True, slots=True)
class PresenterActor:
    """Trusted presenter principal after admission, session, and lease checks.

    The actor intentionally has no participant role. A later runtime adapter
    may recognize this type as authority to select either provider participant;
    paired request data can never manufacture it.
    """

    presenter_session_id: str
    controller_id: str
    controller_epoch: int
    tenant_slug: str
    room_slug: str
    room_generation: int
    runtime_revision: int
    session_expires_at: datetime
    controller_lease_expires_at: datetime


class PresenterError(RuntimeError):
    """A stable, redacted presenter-authority failure."""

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
