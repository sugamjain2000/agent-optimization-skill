"""Typed contracts for provider events read from Pub/Sub."""

from __future__ import annotations

import hashlib
import re
from typing import Annotated, Any, Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProviderEventKind = Literal["conversation", "suggestion"]
ProviderIngressDispositionResult = Literal["delivered", "released"]

# The one fixed, privacy-safe failure the cockpit shows when the provider
# reports an error for an inquiry it accepted. Shared by the pushed-error
# path (``provider_events.repository``) and the inline analyze path
# (``kit.repository``) so both ends of one delivery say the same thing.
PROVIDER_INQUIRY_FAILURE_MESSAGE = "Agent Assist could not answer this inquiry."

_MAX_RAW_BYTES = 1_048_576
_MAX_ENCODED_BYTES = ((_MAX_RAW_BYTES + 2) // 3) * 4
_MAX_ATTRIBUTES = 100
_MAX_ATTRIBUTE_KEY = 256
_MAX_ATTRIBUTE_VALUE = 1_024
_APPLICATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{7,127}$")


def bidi_transcript_id(
    application_conversation_id: str,
    author_role: Literal["end_user", "human_agent"],
    call_end_sample_index: int,
) -> str:
    """Stable transcript identity from server call/role and exact audio position."""

    if (
        _APPLICATION_ID.fullmatch(application_conversation_id) is None
        or author_role not in {"end_user", "human_agent"}
        or isinstance(call_end_sample_index, bool)
        or call_end_sample_index < 0
    ):
        raise ValueError("BiDi transcript identity is invalid")
    material = f"{application_conversation_id}\0{author_role}\0{call_end_sample_index}"
    return f"voice-transcript-{hashlib.sha256(material.encode()).hexdigest()[:48]}"


def bidi_transcript_delivery_id(
    application_conversation_id: str,
    author_role: Literal["end_user", "human_agent"],
    stream_generation: int,
    call_end_sample_index: int,
    content_digest: str,
) -> str:
    """Immutable identity for one exact provider final delivery revision."""

    logical_id = bidi_transcript_id(
        application_conversation_id,
        author_role,
        call_end_sample_index,
    )
    if (
        isinstance(stream_generation, bool)
        or stream_generation < 0
        or re.fullmatch(r"[0-9a-f]{64}", content_digest) is None
    ):
        raise ValueError("BiDi transcript delivery identity is invalid")
    material = f"{logical_id}\0{stream_generation}\0{content_digest}"
    return f"voice-delivery-{hashlib.sha256(material.encode()).hexdigest()[:48]}"


class PubSubMessage(BaseModel):
    """Bounded subset of Google's extensible Pub/Sub message wrapper."""

    model_config = ConfigDict(
        extra="ignore",
        frozen=True,
        populate_by_name=True,
        strict=True,
    )

    data: str = Field(min_length=1, max_length=_MAX_ENCODED_BYTES)
    message_id: str = Field(alias="messageId", min_length=1, max_length=256)
    publish_time: str | None = Field(default=None, alias="publishTime", max_length=100)
    attributes: dict[str, str] = Field(default_factory=dict)

    @field_validator("attributes")
    @classmethod
    def validate_attributes(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > _MAX_ATTRIBUTES:
            raise ValueError("too many Pub/Sub attributes")
        if any(
            not key or len(key) > _MAX_ATTRIBUTE_KEY or len(attribute) > _MAX_ATTRIBUTE_VALUE
            for key, attribute in value.items()
        ):
            raise ValueError("invalid Pub/Sub attribute bounds")
        return value


class PubSubEnvelope(BaseModel):
    """Google-owned wrapper; unknown delivery metadata remains forward compatible."""

    model_config = ConfigDict(extra="ignore", frozen=True, strict=True)

    message: PubSubMessage
    subscription: str | None = Field(default=None, max_length=1_024)


class DecodedProviderEvent(BaseModel):
    """One authenticated JSON event passed to the durable ingress pipeline."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    kind: ProviderEventKind
    message_id: str
    publish_time: str | None
    subscription: str | None
    attributes: dict[str, str]
    payload: dict[str, Any]


class InternalBidiProviderDelivery(BaseModel):
    """Server-derived BiDi delivery; never an authenticated push DTO."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    purpose: Literal["internal_bidi"] = "internal_bidi"
    kind: Literal["conversation", "suggestion", "transcript"]
    delivery_id: Annotated[str, Field(min_length=8, max_length=128)]
    payload: dict[str, Any]


class ProviderEventIngress(Protocol):
    """R3A3 implements correlation, receipt, normalization, and durable commit here."""

    async def ingest(self, event: DecodedProviderEvent) -> ProviderIngressDispositionResult | None: ...


class ProviderIngressError(Exception):
    """Privacy-safe client failure without payload or resource details."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"provider ingress error {status_code}: {code}")
        self.status_code = status_code
        self.code = code
        self.message = message


class ProviderIngressRetryableError(Exception):
    """The downstream ingress did not durably complete and must be retried."""

    def __init__(self, *, reason: str | None = None) -> None:
        super().__init__("provider event requires retry")
        self.reason = reason
