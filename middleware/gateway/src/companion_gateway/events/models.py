"""The ``companion_event_v1`` browser contract — the kit's wire contract.

The canonical definition lives in ``@gecx/companion-kit``
(``middleware/client/src/core/types.ts``); this backend is its reference
server, and these models mirror the kit's payload union field-for-field
plus this console's ``host.*`` extension payloads (G10). The retired
``console_event_v1`` is preserved in git history only. Semantics and
bounds are documented in ``docs/reference/event-contract.md``; provider-schema
questions are settled against the live service, never by guessed fields.

Wire format is camelCase (``serialize_by_alias``); Python stays
snake_case. Every model rejects unknown fields so contract drift fails
loudly. DLP rules (source-extraction spec): bounded text-only
``result_preview`` (≤2000 chars) with ``truncated``; server-projected
gate ``parameter_summary``; tool ``tool``/``action`` carry short opaque
names, never full provider resource names; raw tool arguments and raw
provider payloads never appear in any model.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


Speaker = Literal["end_user", "human_agent"]
MediaSpeaker = Literal["CALLER", "ADVOCATE"]
Modality = Literal["text", "voice"]
ConversationStage = Literal[
    "starting",
    "active_text",
    "active_voice",
    "ending",
    "ended",
    "failed",
]
ToolExecutionState = Literal[
    "TRIGGERED",
    "RUNNING",
    "NEEDS_CONFIRMATION",
    "COMPLETED",
    "FAILED",
    "CANCELLED",
]
SuggestionFeedbackRating = Literal[
    "HELPFUL",
    "UNHELPFUL",
    "CLICKED_AND_COPIED",
    "DISMISSED",
]
SuggestionFeedbackReason = Literal[
    "INCORRECT_POLICY",
    "OUTDATED_INFO",
    "IRRELEVANT",
    "INAPPROPRIATE",
    "TOO_SLOW",
    "WRONG_SOP_STEP",
]
StepState = Literal["NOT_STARTED", "ACTIVE", "DONE", "FAILED", "SKIPPED"]

# Kit kinds plus the namespaced host-extension kinds (G10). The kind is
# informational routing; consumers switch on ``payload.type``.
EVENT_KIND_PATTERN = (
    r"^(conversation\.state|participant\.media|message\.upsert"
    r"|companion\.surface\.upsert|translation|operation\.update"
    r"|operator\.inquiry|workflow\.update|gate\.pending|tool\.execution"
    r"|(host|custom)\.[a-z0-9_.-]+)$"
)


class ConversationStateEventPayload(ApiModel):
    type: Literal["conversation_state"] = "conversation_state"
    stage: ConversationStage
    modality: Modality | None = None
    failure_code: str | None = Field(default=None, max_length=80)


class ParticipantMediaEventPayload(ApiModel):
    type: Literal["participant_media"] = "participant_media"
    speaker: MediaSpeaker
    state: Literal["connecting", "live", "muted", "closed"]
    muted: bool


class HumanMessageEventPayload(ApiModel):
    type: Literal["human_message"] = "human_message"
    message_id: str = Field(min_length=1, max_length=128)
    author_role: Speaker
    text: str = Field(min_length=1, max_length=4_000)


class TextPart(ApiModel):
    type: Literal["text"] = "text"
    text: str = Field(min_length=1, max_length=16_000)


class CitationPart(ApiModel):
    type: Literal["citation"] = "citation"
    title: str = Field(min_length=1, max_length=500)
    uri: str | None = Field(default=None, max_length=4_000)
    snippet: str | None = Field(default=None, max_length=8_000)
    source_kind: Literal["web", "document"] | None = None


MessagePart = Annotated[TextPart | CitationPart, Field(discriminator="type")]


class ToolExecutionRecordPayload(ApiModel):
    """Kit ``ToolExecutionRecord``: A1-normalized tool telemetry.

    ``result_preview`` is the bounded, text-only projection for the
    tool-history view — never raw provider JSON, never tool arguments.
    ``tool``/``action`` are short opaque names, never resource names.
    """

    execution_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=500)
    tool: str = Field(default="", max_length=200)
    action: str = Field(default="", max_length=200)
    state: ToolExecutionState
    # What the module renders as ``toolDisplayDetails`` / ``inputParameters``
    # (REQ-D4): the tool's static description, and the same server-projected,
    # bounded key→value view the confirmation gate carries — never raw tool
    # arguments (G2).
    tool_description: str | None = Field(default=None, max_length=4_000)
    parameter_summary: dict[str, str] = Field(default_factory=dict)
    # Real editable values, limited to the tool owner's server-side declaration.
    review_parameters: dict[
        Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,79}$")],
        Annotated[str, Field(max_length=200)],
    ] = Field(default_factory=dict, max_length=10, json_schema_extra={"additionalProperties": False})
    result_preview: str | None = Field(default=None, max_length=2_000)
    result_receipt: str | None = Field(default=None, max_length=2_000)
    truncated: bool = False
    error: str | None = Field(default=None, max_length=500)
    retryable: bool | None = None
    confirmation_prompt: str | None = Field(default=None, max_length=4_000)
    executed_at: datetime | None = None


class CompanionMessageEventPayload(ApiModel):
    type: Literal["companion_message"] = "companion_message"
    message_id: str = Field(min_length=1, max_length=128)
    role: Literal["companion"] = "companion"
    parts: list[MessagePart] = Field(min_length=1, max_length=50)
    operation_id: str | None = Field(default=None, max_length=128)
    tool_executions: list[ToolExecutionRecordPayload] = Field(default_factory=list, max_length=20)


class SuggestedReplyPayload(ApiModel):
    text: str = Field(min_length=1, max_length=4_000)
    # Wire truth 2026-08-27: live guidance carries a bare reply string —
    # confidence exists only where a scorer provides one.
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class SuggestedActionPayload(ApiModel):
    guideline: str = Field(min_length=1, max_length=8_000)
    goal_id: str | None = Field(default=None, max_length=128)
    is_checklist: bool | None = None
    state: StepState


class InstructionSourcePayload(ApiModel):
    condition: str | None = Field(default=None, max_length=4_000)
    actions: list[str] = Field(default_factory=list, max_length=50)
    playbook_name: str | None = Field(default=None, max_length=500)
    rule_id: str | None = Field(default=None, max_length=128)
    step_index: int | None = Field(default=None, ge=0)


class KnowledgeSourcePayload(ApiModel):
    """A grounding source exactly as the wire carries it (title/uri/snippet
    from grounding chunks). Provenance/approval vocabulary was never wire
    truth (G13); demo-data disclaimers are portal chrome."""

    title: str = Field(min_length=1, max_length=500)
    uri: str | None = Field(default=None, max_length=4_000)
    source_kind: Literal["web", "document"] | None = None
    snippets: list[str] = Field(default_factory=list, max_length=20)


class SuggestedQuestionPayload(ApiModel):
    query: str = Field(min_length=1, max_length=4_000)
    answer: str = Field(default="", max_length=8_000)


WorkflowStepType = Literal[
    "SYSTEM_ACTION",
    "INFORMATION_COLLECTION",
    "MANUAL_ACTION",
    "INFORMATIONAL_MESSAGE",
    "END_WORKFLOW",
    "STEP_TYPE_UNSPECIFIED",
]


class WorkflowStepPayload(ApiModel):
    step_id: str = Field(min_length=1, max_length=128)
    step_title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=4_000)
    state: StepState
    step_type: WorkflowStepType = "STEP_TYPE_UNSPECIFIED"
    suggested_reply: str | None = Field(default=None, max_length=4_000)
    verbatim: bool = False
    tool_execution_id: str | None = Field(default=None, max_length=128)
    outcome: str | None = Field(default=None, max_length=4_000)
    required_variables: list[str] = Field(default_factory=list, max_length=50)
    collected_variables: dict[str, str] = Field(default_factory=dict)


WorkflowStepView = WorkflowStepPayload


class WorkflowStatePayload(ApiModel):
    workflow_id: str = Field(min_length=1, max_length=128)
    workflow_display_name: str = Field(min_length=1, max_length=500)
    execution_state: Literal[
        "EXECUTION_STATE_UNSPECIFIED",
        "RUNNING",
        "COMPLETED",
        "FAILED",
        "PAUSED",
        "MANUALLY_EXITED",
    ]
    active_step_id: str = Field(min_length=1, max_length=128)
    # The durable run this snapshot came from — "{call_id}:{run_index}".
    # The native stepper dedups its history on workflow + executionId; a
    # relaunched SOP must not collapse into the earlier run's entry.
    run_id: str | None = Field(default=None, max_length=300)
    steps: list[WorkflowStepPayload] = Field(default_factory=list, max_length=100)


class ConfirmationGatePayload(ApiModel):
    """Kit ``ConfirmationGate``. ``parameter_summary`` is the
    server-projected, bounded key→value view — never raw tool arguments
    (G2)."""

    id: str = Field(min_length=1, max_length=128)
    gate_id: str = Field(min_length=1, max_length=128)
    execution_id: str = Field(min_length=1, max_length=128)
    action_description: str = Field(min_length=1, max_length=4_000)
    parameter_summary: dict[str, str] = Field(default_factory=dict)
    risk_level: Literal["LOW", "MEDIUM", "HIGH"] | None = None
    status: Literal["PENDING", "CONFIRMED", "REJECTED"]
    timestamp: datetime


class ProactiveGuidanceEventPayload(ApiModel):
    type: Literal["proactive_guidance"] = "proactive_guidance"
    guidance_id: str = Field(min_length=1, max_length=128)
    content_id: str | None = Field(default=None, min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=500)
    suggested_reply: SuggestedReplyPayload | None = None
    suggested_action: SuggestedActionPayload | None = None
    instruction_source: InstructionSourcePayload | None = None
    knowledge_sources: list[KnowledgeSourcePayload] = Field(default_factory=list, max_length=50)
    suggested_questions: list[SuggestedQuestionPayload] = Field(default_factory=list, max_length=50)
    workflow_state: WorkflowStatePayload | None = None
    tool_executions: list[ToolExecutionRecordPayload] = Field(default_factory=list, max_length=20)


class CompanionStatusEventPayload(ApiModel):
    type: Literal["companion_status"] = "companion_status"
    stage: Literal["proactive", "reactive", "summary", "tool", "correlation"]
    state: Literal["unavailable", "failed", "unsupported", "truncated"]
    code: str = Field(min_length=1, max_length=80)
    message: str | None = Field(default=None, max_length=500)


class SmartReplyEntryPayload(ApiModel):
    reply_id: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=4_000)
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class SmartReplyEventPayload(ApiModel):
    type: Literal["smart_reply"] = "smart_reply"
    # Canonical app-owned batch replacement: [] explicitly clears Replay state.
    # The live provider normalizer still emits nothing for an empty response.
    replies: list[SmartReplyEntryPayload] = Field(max_length=20)


class SentimentEventPayload(ApiModel):
    type: Literal["sentiment"] = "sentiment"
    message_id: str | None = Field(default=None, max_length=128)
    score: float = Field(ge=-1, le=1, allow_inf_nan=False)
    magnitude: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    sentiment: Literal["POSITIVE", "NEUTRAL", "NEGATIVE"]


class SummaryEventPayload(ApiModel):
    type: Literal["summary"] = "summary"
    summary_id: str = Field(min_length=1, max_length=128)
    sections: dict[str, str] = Field(min_length=1)
    generator: str | None = Field(default=None, max_length=200)


class TranslationEventPayload(ApiModel):
    """Live translation: correlated to
    its source utterance by ``message_id``; pending is client-inferred (turn
    present, translation absent); re-emissions are latest-wins upserts."""

    type: Literal["translation"] = "translation"
    message_id: str | None = Field(default=None, max_length=128)
    original_text: str | None = Field(default=None, max_length=4_000)
    translated_text: str = Field(min_length=1, max_length=4_000)
    source_language: str | None = Field(default=None, max_length=35)
    target_language: str = Field(min_length=1, max_length=35)
    author_role: Literal["end_user", "human_agent", "automated_agent"] | None = None


class WorkflowStateEventPayload(ApiModel):
    type: Literal["workflow_state"] = "workflow_state"
    workflow: WorkflowStatePayload


class GatePendingEventPayload(ApiModel):
    type: Literal["gate_pending"] = "gate_pending"
    gate: ConfirmationGatePayload


class ToolExecutionEventPayload(ApiModel):
    type: Literal["tool_execution"] = "tool_execution"
    execution: ToolExecutionRecordPayload


class BlackboardUpdateEventPayload(ApiModel):
    type: Literal["blackboard_update"] = "blackboard_update"
    variables: dict[str, str] = Field(min_length=1)


class OperatorInquiryEventPayload(ApiModel):
    """The operator's reactive question (``operator.inquiry``), replayable
    on the stream since kit gap G15 closed."""

    type: Literal["operator_inquiry"] = "operator_inquiry"
    inquiry_id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=1, max_length=4_000)
    operation_id: str | None = Field(default=None, max_length=128)
    occurred_at: datetime | None = None


class OperationUpdateEventPayload(ApiModel):
    """Reactive-operation lifecycle (``operation.update``), kit-canonical
    since G15. The question travels on the inquiry, not here."""

    type: Literal["operation_update"] = "operation_update"
    operation_id: str = Field(min_length=1, max_length=128)
    state: Literal["submitted", "waiting", "completed", "failed"]
    question: str | None = Field(default=None, max_length=4_000)
    error_message: str | None = Field(default=None, max_length=2_000)


class HostFeedbackEventPayload(ApiModel):
    """Agent-only host echo; no note, principal, or provider metadata."""

    type: Literal["host_feedback"] = "host_feedback"
    feedback_id: str = Field(min_length=1, max_length=128)
    suggestion_id: str = Field(min_length=1, max_length=128)
    rating: SuggestionFeedbackRating
    reason_code: SuggestionFeedbackReason | None = None
    sequence: int = Field(ge=1)


class HostDeliveryFailureEventPayload(ApiModel):
    """Host notice when a persisted message failed provider delivery."""

    type: Literal["host_delivery_failure"] = "host_delivery_failure"
    message_id: str = Field(min_length=1, max_length=128)
    failure_status: int = Field(ge=400, le=599)
    failure_code: str = Field(min_length=1, max_length=80)


CompanionEventPayload = Annotated[
    ConversationStateEventPayload
    | ParticipantMediaEventPayload
    | HumanMessageEventPayload
    | CompanionMessageEventPayload
    | ProactiveGuidanceEventPayload
    | CompanionStatusEventPayload
    | SmartReplyEventPayload
    | SentimentEventPayload
    | SummaryEventPayload
    | TranslationEventPayload
    | WorkflowStateEventPayload
    | GatePendingEventPayload
    | ToolExecutionEventPayload
    | BlackboardUpdateEventPayload
    | OperatorInquiryEventPayload
    | OperationUpdateEventPayload
    | HostFeedbackEventPayload
    | HostDeliveryFailureEventPayload,
    Field(discriminator="type"),
]


class CompanionEvent(ApiModel):
    """One ordered, privacy-safe ``companion_event_v1`` envelope."""

    schema_version: Literal["companion_event_v1"] = "companion_event_v1"
    event_id: str = Field(min_length=1, max_length=128)
    conversation_id: str = Field(min_length=1, max_length=128)
    sequence: int = Field(ge=1)
    occurred_at: datetime
    kind: str = Field(pattern=EVENT_KIND_PATTERN, max_length=80)
    payload: CompanionEventPayload


class EventReplayResponse(ApiModel):
    conversation_id: str
    events: list[CompanionEvent]
    latest_sequence: int = Field(ge=0)
    next_sequence: int = Field(ge=0)
    replay_complete: bool


class CurrentConversationResponse(ApiModel):
    conversation_id: str | None = None
    stage: ConversationStage | None = None
    modality: Modality | None = None
    latest_sequence: int = Field(default=0, ge=0)


class IdempotentRequest(ApiModel):
    idempotency_key: str = Field(min_length=8, max_length=128)


class StartConversationRequest(IdempotentRequest):
    modality: Modality


class HumanTurnRequest(IdempotentRequest):
    message_id: str = Field(min_length=8, max_length=128)
    author_role: Speaker
    text: str = Field(min_length=1, max_length=4_000)

    @field_validator("text")
    @classmethod
    def reject_blank_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message text must not be blank")
        return normalized


class ReactiveQueryRequest(IdempotentRequest):
    operation_id: str = Field(min_length=8, max_length=128)
    # Client-generated (G15-R1a): the stream's operator_inquiry echoes
    # this id verbatim so the client reconciles its optimistic message
    # by exact id.
    inquiry_id: str | None = Field(default=None, min_length=8, max_length=128)
    question: str = Field(min_length=1, max_length=4_000)

    @field_validator("question")
    @classmethod
    def reject_blank_question(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("question must not be blank")
        return normalized


class SummaryRequest(IdempotentRequest):
    pass


class OperationAcceptedResponse(ApiModel):
    operation_id: str
    state: Literal["submitted", "waiting", "completed", "failed", "timed_out"]
