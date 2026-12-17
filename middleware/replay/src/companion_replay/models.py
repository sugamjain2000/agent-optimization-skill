"""Strict v2 author input, separate from the still-active v1 pack parser."""

import json
import re
from typing import Annotated, Literal, Self
from urllib.parse import unquote

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

LocalKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,63}$")]
Title = Annotated[str, StringConstraints(min_length=1, max_length=200)]
Text = Annotated[str, StringConstraints(min_length=1, max_length=4_000)]
MapKey = Annotated[str, StringConstraints(min_length=1, max_length=128)]
MapValue = Annotated[str, StringConstraints(max_length=500)]
DisplayMap = Annotated[dict[MapKey, MapValue], Field(max_length=50)]
Surface = Literal[
    "transcript",
    "guidance",
    "workflow",
    "gate",
    "tools",
    "reactive",
    "replies",
    "notices",
    "sentiment",
    "summary",
]


class AuthoredModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        extra="forbid",
        strict=True,
        serialize_by_alias=True,
        validate_default=True,
    )


def validate_source_url(value: str) -> str:
    """Replay citation policy; validation never includes the rejected URL."""
    from urllib.parse import urlsplit

    message = "source URL must be safe HTTPS without credentials or provider resource names"
    try:
        parsed = urlsplit(value)
        invalid = (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or any(character.isspace() or ord(character) < 32 for character in value)
            or "\\" in value
            or re.search(
                r"(?:^|/)projects/[^/]+/(?:locations|agents|conversationProfiles)/", unquote(parsed.path)
            )
        )
        # Force validation of malformed ports, which urlsplit defers.
        _ = parsed.port
    except ValueError:
        raise ValueError(message) from None
    if invalid:
        raise ValueError(message)
    return value


class Source(AuthoredModel):
    title: Title
    url: str | None = Field(default=None, min_length=1, max_length=500)
    snippet: str | None = Field(default=None, max_length=2_000)

    @field_validator("url")
    @classmethod
    def https_only(cls, value: str | None) -> str | None:
        if value is not None:
            validate_source_url(value)
        return value


class Ask(AuthoredModel):
    question: str = Field(min_length=1, max_length=2_000)
    answer: Text


class Guidance(AuthoredModel):
    title: Title
    action: Text
    reply: str | None = Field(default=None, max_length=4_000)
    steps: list[Text] = Field(default_factory=list, max_length=8)
    when: str | None = Field(default=None, max_length=4_000)
    asks: list[Ask] = Field(default_factory=list, max_length=8)
    cites: LocalKey | None = None


class Tool(AuthoredModel):
    ref: LocalKey
    pattern: LocalKey
    name: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_-]{0,63}$")]
    label: Title
    state: Literal["needs-confirmation", "running", "completed", "failed"]
    description: str | None = Field(default=None, max_length=4_000)
    inputs: DisplayMap = Field(default_factory=dict)
    result: DisplayMap | None = None
    error: str | None = Field(default=None, min_length=1, max_length=500)
    retryable: bool | None = None
    result_preview: str | None = Field(default=None, min_length=1, max_length=2_000)
    risk: Literal["low", "medium", "high"] | None = None

    @model_validator(mode="after")
    def explicit_authored_projection(self) -> Self:
        authored = self.pattern in {"authored-tool", "authored-confirmed-tool"}
        if not authored:
            if "_" in self.name or self.result_preview is not None or self.risk is not None:
                raise ValueError("tool: authored display fields require an authored tool pattern")
            return self
        if self.result is not None:
            raise ValueError("tool.result: authored patterns use bounded text resultPreview")
        for key, value in self.inputs.items():
            if re.search(r"credential|password|secret|token|api.?key|authorization|private.?key", key, re.I):
                raise ValueError("tool.inputs: credential fields are not display parameters")
            _safe_tool_text(key)
            _safe_tool_text(value)
        for text in (self.label, self.description, self.result_preview, self.error):
            if text is not None:
                _safe_tool_text(text)
        return self


def _safe_tool_text(value: str) -> None:
    if re.search(r"\bprojects/[^/]+/(?:locations|agents|conversationProfiles|tools)/", unquote(value)):
        raise ValueError("tool display: full provider resources are not display content")
    if re.search(r"-----BEGIN .*PRIVATE KEY|Bearer\s+\S+|AIza[0-9A-Za-z_-]{20,}", value):
        raise ValueError("tool display: credentials are not display content")
    if any(ord(character) < 32 and character not in "\n\t" for character in value):
        raise ValueError("tool display: control characters are not supported")
    try:
        decoded = json.loads(value)
    except ValueError:
        return
    if isinstance(decoded, (dict, list)):
        raise ValueError("tool display: project provider objects into authored plain text")


class ChecklistMove(AuthoredModel):
    step: LocalKey
    state: Literal["active", "done"]
    collect: DisplayMap = Field(default_factory=dict)


class WorkflowStep(AuthoredModel):
    step_id: LocalKey
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=4_000)
    required_variables: list[MapKey] = Field(default_factory=list, max_length=50)


class WorkflowDefinition(AuthoredModel):
    workflow_id: LocalKey
    display_name: str = Field(min_length=1, max_length=500)
    steps: list[WorkflowStep] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_steps(self) -> Self:
        ids = [step.step_id for step in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError("checklist step IDs must be unique")
        return self


class Reply(AuthoredModel):
    text: Text
    confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


class Notice(AuthoredModel):
    stage: Literal["proactive", "reactive", "summary", "tool", "correlation"]
    state: Literal["unavailable", "failed", "unsupported", "truncated"]
    message: str | None = Field(default=None, max_length=500)


class Sentiment(AuthoredModel):
    score: float = Field(ge=-1, le=1, allow_inf_nan=False)
    label: Literal["positive", "neutral", "negative"]
    magnitude: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class Summary(AuthoredModel):
    sections: Annotated[dict[Title, Text], Field(min_length=1, max_length=20)]


class Beat(AuthoredModel):
    title: Title
    highlight: Surface
    caller: Text | None = None
    agent: Text | None = None
    ask: Text | None = None
    answer: Text | None = None
    cites: LocalKey | None = None
    guidance: Guidance | None = None
    tool: Tool | None = None
    checklist: ChecklistMove | None = None
    chips: DisplayMap | None = None
    smart_replies: list[Reply] | None = Field(default=None, max_length=8)
    statuses: list[Notice] | None = Field(default=None, max_length=8)
    sentiment: Sentiment | None = None
    summary: Summary | None = None
    agent_before_inquiry: bool = False

    @model_validator(mode="after")
    def reactive_pair(self) -> Self:
        if self.agent_before_inquiry and (self.agent is None or self.ask is None):
            raise ValueError("agentBeforeInquiry requires agent and ask in the same beat")
        if self.ask is not None:
            if self.caller is not None or self.answer is None:
                raise ValueError("ask requires answer, and cannot share a beat with caller")
        elif self.answer is not None or self.cites is not None:
            raise ValueError("answer and cites require ask")
        return self


class ClickThru(AuthoredModel):
    schema_version: Literal[2]
    sources: Annotated[dict[LocalKey, Source], Field(max_length=100)] = Field(default_factory=dict)
    beats: list[Beat] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def valid_sources(self) -> Self:
        for index, beat in enumerate(self.beats, 1):
            for field, reference in (
                ("cites", beat.cites),
                ("guidance.cites", beat.guidance.cites if beat.guidance else None),
            ):
                if reference is not None and reference not in self.sources:
                    raise ValueError(f"beat {index} {field}: unknown source {reference!r}")
        return self
