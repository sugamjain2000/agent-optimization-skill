"""Strict browser and application models for outbound Kit mutations."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from companion_gateway.events.models import SummaryEventPayload
from companion_gateway.provider.dialogflow import (
    MAX_BUSINESS_PARAMETERS,
    MAX_PARAMETER_KEY_LENGTH,
    MAX_PARAMETER_VALUE_LENGTH,
)

_INQUIRY_PREFIX = "HUMAN_AGENT_INQUIRY:"
# Bounded like the companion tools' workflow variables
# (companion_gateway.companion_tools.models.VARIABLE_KEY_PATTERN and neighbours):
# gate overrides become the provider's suggestionInput.parameters, so they
# get the same flat, bounded string->string shape, bounded by the shared limits.
_GATE_PARAMETER_KEY = re.compile(r"^[a-z][a-z0-9_]*$")
_MAX_GATE_PARAMETERS = MAX_BUSINESS_PARAMETERS
_MAX_GATE_PARAMETER_KEY = MAX_PARAMETER_KEY_LENGTH
_MAX_GATE_PARAMETER_VALUE = MAX_PARAMETER_VALUE_LENGTH


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


class KitError(RuntimeError):
    """Bounded browser-safe failure; it never carries request or provider data."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retry_after_seconds: int | None = None,
    ) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retry_after_seconds = retry_after_seconds
        super().__init__(code)


class KitMutationRequest(ApiModel):
    conversation: str = Field(min_length=1, max_length=128)


class KitReplayMutationRequest(KitMutationRequest):
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=128)
    last_sequence: int | None = Field(default=None, ge=0)


class KitInquiryRequest(KitReplayMutationRequest):
    query: str = Field(min_length=1, max_length=4_200)
    inquiry_id: str | None = Field(default=None, min_length=1, max_length=128)
    operation_id: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("query")
    @classmethod
    def normalize_query(cls, value: str) -> str:
        normalized = value.strip()
        if normalized.upper().startswith(_INQUIRY_PREFIX):
            normalized = normalized[len(_INQUIRY_PREFIX) :].strip()
        if not normalized:
            raise ValueError("query must not be blank")
        return normalized[:4_000]

    @model_validator(mode="after")
    def require_stable_identity(self) -> KitInquiryRequest:
        if self.idempotency_key is None and self.operation_id is None and self.inquiry_id is None:
            raise ValueError("a stable caller mutation identity is required")
        return self


class KitSummaryRequest(KitReplayMutationRequest):
    sections: list[str] | None = Field(default=None, max_length=20)


FeedbackRating = Literal[
    "HELPFUL",
    "UNHELPFUL",
    "CLICKED_AND_COPIED",
    "DISMISSED",
]
FeedbackReason = Literal[
    "INCORRECT_POLICY",
    "OUTDATED_INFO",
    "IRRELEVANT",
    "INAPPROPRIATE",
    "TOO_SLOW",
    "WRONG_SOP_STEP",
]


class KitFeedbackRequest(KitMutationRequest):
    suggestion_id: str = Field(min_length=1, max_length=128)
    rating: FeedbackRating
    reason_code: FeedbackReason | None = None
    edited_text: str | None = Field(default=None, max_length=4_000)
    sequence: int = Field(default=0, ge=0)
    turn_index: int | None = Field(default=None, ge=0)

    @field_validator("edited_text")
    @classmethod
    def normalize_edited_text(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def bind_reason_to_unhelpful(self) -> KitFeedbackRequest:
        if self.reason_code is not None and self.rating != "UNHELPFUL":
            raise ValueError("feedback reasons require an UNHELPFUL rating")
        return self


class KitGateRequest(KitMutationRequest):
    tool_call_id: str = Field(min_length=1, max_length=128)
    action: Literal["CONFIRM", "REJECT"]
    # Becomes the provider's suggestionInput.parameters on CONFIRM — a flat,
    # bounded string->string map, validated like a workflow variable set.
    overrides: dict[str, str] | None = Field(default=None, max_length=_MAX_GATE_PARAMETERS)

    @field_validator("overrides")
    @classmethod
    def bound_overrides(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        for key, item in value.items():
            if _GATE_PARAMETER_KEY.fullmatch(key) is None or len(key) > _MAX_GATE_PARAMETER_KEY:
                raise ValueError(f"override key {key!r} is not a bounded identifier")
            if not item or not item.strip():
                raise ValueError(f"override {key!r} value cannot be blank")
            if len(item) > _MAX_GATE_PARAMETER_VALUE:
                raise ValueError(f"override {key!r} value exceeds {_MAX_GATE_PARAMETER_VALUE} characters")
        return value


WorkflowActionName = Literal[
    "start_workflow",
    "complete_step",
    "skip_step",
    "revert_step",
    "edit_variables",
    "exit_workflow",
]


class KitWorkflowRequest(KitMutationRequest):
    action: WorkflowActionName
    workflow_id: str = Field(min_length=1, max_length=256)
    step_id: str | None = Field(default=None, min_length=1, max_length=128)
    variables: dict[str, str] | None = Field(default=None, max_length=_MAX_GATE_PARAMETERS)

    @field_validator("variables")
    @classmethod
    def bound_variables(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None
        for key, item in value.items():
            if not key.strip() or len(key) > _MAX_GATE_PARAMETER_KEY:
                raise ValueError(f"variable key {key!r} exceeds bounds")
            if len(item) > _MAX_GATE_PARAMETER_VALUE:
                raise ValueError(f"variable {key!r} value exceeds {_MAX_GATE_PARAMETER_VALUE} characters")
        return value


class KitOperationResponse(ApiModel):
    operation_id: str = Field(min_length=8, max_length=128)
    state: Literal["submitted", "waiting", "completed", "failed"] = "submitted"


class ErrorDetail(ApiModel):
    code: str
    correlation_id: str
    message: str


class ErrorResponse(ApiModel):
    error: ErrorDetail


@dataclass(frozen=True, slots=True)
class AuthorizedKitCall:
    """Server-derived authority for the human-Agent surface of one call.

    ``feedback_principal_id`` is a server-owned stable principal. Paired calls
    use the exact signed Agent session; presenter calls use a purpose-prefixed
    presenter session. It must never be accepted from browser input.
    """

    conversation_id: str
    role: Literal["agent"]
    state: str
    feedback_principal_id: str | None = None

    @property
    def rate_principal_id(self) -> str | None:
        principal = self.feedback_principal_id
        if principal is None or principal.startswith("presenter:"):
            return principal
        return f"paired:{principal}"


@dataclass(frozen=True, slots=True)
class ProviderInquirySubmission:
    """Internal provider correlation; never serialized to a browser."""

    provider_conversation_name: str
    provider_message_name: str
    # The provider's inline response reported an error result for this exact
    # inquiry message. When true the service fails the operation durably and
    # registers the correlation with resolution="failed" so the pushed twin
    # can never re-fail or resurrect it (REQ 19).
    reported_error: bool = False


@dataclass(frozen=True, slots=True)
class ProviderSummarySubmission:
    """One validated immediate summary from the configured generator."""

    summary: SummaryEventPayload


__all__ = [
    "AuthorizedKitCall",
    "ErrorResponse",
    "KitError",
    "KitFeedbackRequest",
    "KitGateRequest",
    "KitInquiryRequest",
    "KitOperationResponse",
    "KitSummaryRequest",
    "KitWorkflowRequest",
    "ProviderInquirySubmission",
    "ProviderSummarySubmission",
]
