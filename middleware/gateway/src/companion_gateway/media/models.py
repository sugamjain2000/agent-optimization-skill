"""Strict ``media_protocol_v1`` controls and PCM validation."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

MEDIA_PROTOCOL_VERSION = "media_protocol_v1"
PCM_HEADER = 0x01
PCM_BYTES_PER_SECOND = 16_000 * 2
MIN_PCM_PAYLOAD_BYTES = PCM_BYTES_PER_SECOND // 100
MAX_PCM_PAYLOAD_BYTES = PCM_BYTES_PER_SECOND // 10
MAX_MEDIA_FRAME_BYTES = 4_096
MAX_MEDIA_CONTROL_BYTES = 4_096
MAX_SAFE_ROUTE_SEQUENCE = 9_007_199_254_740_991

_TRACEPARENT = re.compile(r"^00-[0-9a-f]{32}-[0-9a-f]{16}-[0-9a-f]{2}$")


class MediaHello(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["hello"] = "hello"
    schema_version: Literal["media_protocol_v1"] = Field(alias="schemaVersion")
    controller_id: str = Field(min_length=8, max_length=128, alias="controllerId")
    controller_epoch: int = Field(ge=1, alias="controllerEpoch")
    media_session_id: str = Field(
        min_length=16,
        max_length=128,
        pattern=r"^[A-Za-z0-9_-]+$",
        alias="mediaSessionId",
    )
    client_version: str = Field(min_length=1, max_length=80, alias="clientVersion")
    last_sequence: int = Field(ge=0, alias="lastSequence")
    traceparent: str | None = Field(default=None, max_length=55)

    @field_validator("traceparent")
    @classmethod
    def validate_traceparent(cls, value: str | None) -> str | None:
        if value is not None and not _TRACEPARENT.fullmatch(value):
            raise ValueError("traceparent is invalid")
        return value


class MediaMuteSet(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["mute.set"]
    schema_version: Literal["media_protocol_v1"] = Field(alias="schemaVersion")
    call_id: str = Field(min_length=1, max_length=128, alias="callId")
    generation: int = Field(ge=1)
    muted: bool


class MediaPing(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["ping"]
    schema_version: Literal["media_protocol_v1"] = Field(alias="schemaVersion")
    call_id: str = Field(min_length=1, max_length=128, alias="callId")
    generation: int = Field(ge=1)


class PresenterSpeakSet(BaseModel):
    """Presenter-only microphone routing command for one path-owned role."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    type: Literal["presenter.speak.set"]
    schema_version: Literal["media_protocol_v1"] = Field(alias="schemaVersion")
    call_id: str = Field(min_length=1, max_length=128, alias="callId")
    generation: int = Field(ge=1)
    route_sequence: int = Field(ge=1, le=MAX_SAFE_ROUTE_SEQUENCE, alias="routeSequence")
    active: bool


ClientMediaControl = Annotated[
    MediaHello | MediaMuteSet | MediaPing,
    Field(discriminator="type"),
]
_CLIENT_CONTROL: TypeAdapter[ClientMediaControl] = TypeAdapter(ClientMediaControl)
PresenterClientMediaControl = Annotated[
    MediaHello | MediaPing | PresenterSpeakSet,
    Field(discriminator="type"),
]
_PRESENTER_CLIENT_CONTROL: TypeAdapter[PresenterClientMediaControl] = TypeAdapter(
    PresenterClientMediaControl
)


def parse_client_control(value: str) -> ClientMediaControl:
    encoded = value.encode("utf-8")
    if len(encoded) > MAX_MEDIA_CONTROL_BYTES:
        raise ValueError("media control exceeds 4 KiB")
    try:
        decoded = json.loads(value)
        return _CLIENT_CONTROL.validate_python(decoded)
    except (json.JSONDecodeError, ValidationError, ValueError, TypeError) as exc:
        raise ValueError("invalid media control") from exc


def parse_presenter_client_control(value: str) -> PresenterClientMediaControl:
    encoded = value.encode("utf-8")
    if len(encoded) > MAX_MEDIA_CONTROL_BYTES:
        raise ValueError("media control exceeds 4 KiB")
    try:
        decoded = json.loads(value)
        return _PRESENTER_CLIENT_CONTROL.validate_python(decoded)
    except (json.JSONDecodeError, ValidationError, ValueError, TypeError) as exc:
        raise ValueError("invalid media control") from exc


def validate_pcm_frame(frame: bytes) -> bytes:
    if len(frame) > MAX_MEDIA_FRAME_BYTES:
        raise ValueError("media frame exceeds 4 KiB")
    if not frame or frame[0] != PCM_HEADER:
        raise ValueError("unsupported media frame type")
    payload = frame[1:]
    if len(payload) < MIN_PCM_PAYLOAD_BYTES or len(payload) > MAX_PCM_PAYLOAD_BYTES or len(payload) % 2:
        raise ValueError("PCM payload must be 10-100 ms of signed 16-bit audio")
    return payload
