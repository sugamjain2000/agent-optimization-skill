"""Persisted access records and strict browser contracts."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["caller", "agent"]
Occupancy = Literal["open", "claimed"]
TabState = Literal["none", "active", "disconnected"]

_SLUG_PATTERN = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$"
_SAFE_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"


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


class AccessSettings(BaseModel):
    """The one configured room; request data cannot select another binding."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    namespace: str = Field(min_length=1, max_length=63, pattern=_SLUG_PATTERN)
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    runtime_revision: int = Field(ge=1)
    room_generation: int = Field(default=1, ge=1)
    browser_cookie_lifetime_seconds: int = Field(default=30 * 24 * 60 * 60, ge=60, le=31 * 24 * 60 * 60)
    session_lifetime_seconds: int = Field(default=24 * 60 * 60, ge=60, le=7 * 24 * 60 * 60)
    controller_lease_seconds: int = Field(default=30, ge=10, le=300)
    disconnected_release_seconds: int = Field(default=7 * 60, ge=60, le=60 * 60)


class RoomRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    generation: int = Field(ge=1)
    caller_session_id: str | None = Field(default=None, max_length=128)
    agent_session_id: str | None = Field(default=None, max_length=128)
    updated_at: datetime


class SessionRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    role: Role
    room_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    room_generation: int = Field(ge=1)
    token_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    browser_claim_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    runtime_revision: int = Field(ge=1)
    expires_at: datetime
    revoked_at: datetime | None = None
    active_call_id: str | None = Field(default=None, min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    user_email: str | None = None
    tenant_role: Literal["caller", "agent", "admin"] | None = None


class BrowserClaimRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)


class ControllerLease(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    controller_id: str | None = Field(default=None, min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    epoch: int = Field(ge=1)
    lease_expires_at: datetime


class SessionCreateOperation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    request_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    completed_at: datetime


class SessionCreateRequest(ApiModel):
    tenant_slug: str = Field(min_length=2, max_length=64, pattern=_SLUG_PATTERN)
    instance_slug: str = Field(min_length=3, max_length=64, pattern=_SLUG_PATTERN)
    role: Role
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)


class ControllerRequest(ApiModel):
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    take_over: bool = False


class ControllerResponse(ApiModel):
    epoch: int = Field(ge=1)
    lease_expires_at: datetime


class ControllerStateResponse(ApiModel):
    controlled_by_this_tab: bool
    epoch: int = Field(ge=1)
    lease_expires_at: datetime


class SessionRoomResponse(ApiModel):
    slug: str
    generation: int = Field(ge=1)
    caller_claimed: bool
    agent_claimed: bool


class SessionResponse(ApiModel):
    tenant_slug: str
    role: Role
    instance: SessionRoomResponse
    state: Literal["active"] = "active"
    runtime_revision: int = Field(ge=1)
    active_call_id: str | None = None
    controller: ControllerStateResponse


class PublicRoleStatus(ApiModel):
    occupancy: Occupancy
    tab_state: TabState
    release_at: datetime | None = None


class PublicAccessResponse(ApiModel):
    tenant_slug: str
    room_slug: str
    runtime_revision: int = Field(ge=1)
    caller_status: PublicRoleStatus
    agent_status: PublicRoleStatus


class PublicRoomResponse(ApiModel):
    slug: str
    generation: int = Field(ge=1)
    caller_status: PublicRoleStatus
    agent_status: PublicRoleStatus


class PublicRoomsResponse(ApiModel):
    instances: list[PublicRoomResponse] = Field(min_length=1, max_length=1)


class ErrorDetail(ApiModel):
    code: str = Field(min_length=1, max_length=80, pattern=r"^[A-Z0-9_]+$")
    correlation_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID_PATTERN)
    message: str = Field(min_length=1, max_length=240)


class ErrorResponse(ApiModel):
    error: ErrorDetail
