"""Typed contracts for Live Keyword Cue Bundles (Demo Cartridges) and runtime state.

Follows the canonical 3-axis ontology defined in ``docs/guides/demo-configurations.md``:
- ``AssistSource``: ``"replay" | "cues" | "live" | "synthetic"``
- ``Seating``: ``"single-player" | "paired" | "telephony"``
- ``Modality``: ``"chat" | "voice"``
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

AssistSource = Literal["replay", "cues", "live", "synthetic"]
Seating = Literal["single-player", "paired", "telephony"]
Modality = Literal["chat", "voice"]

DEFAULT_SUPPORTED_SOURCES: tuple[AssistSource, ...] = (
    "replay",
    "cues",
    "live",
    "synthetic",
)


class CueMatchRule(BaseModel):
    """Single-word regex boundary match criteria and scripted prompt for a turn."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    word: str = Field(
        default="",
        max_length=64,
        description="Single unique anchor word matched with whole-word boundary regex (\\bword\\b).",
    )
    any_of: tuple[str, ...] = Field(
        default=(),
        max_length=25,
        description="Optional regex patterns matched case-insensitively when multi-phrase triggers are authored.",
    )
    speaker: Literal["caller", "agent", "reactive", "any"] = Field(
        default="any",
        description="Participant or channel filter ('caller', 'agent', 'reactive', or 'any').",
    )
    prompt: str | None = Field(
        default=None,
        max_length=1000,
        description="Full scripted utterance or reactive question shown on the teleprompter chip.",
    )
    after_rule_id: str | None = Field(
        default=None,
        description="Optional sequential guard: this rule only arms after the specified rule_id has fired in the current call.",
    )
    fire_once: bool = Field(
        default=True,
        description="When true, fires at most once per call unless reset.",
    )

    @field_validator("word")
    @classmethod
    def validate_single_word(cls, value: str) -> str:
        trimmed = value.strip()
        if not trimmed:
            return ""
        if len(trimmed) < 2 or " " in trimmed:
            raise ValueError("Cue trigger word must be a single word without spaces")
        return trimmed

    @model_validator(mode="after")
    def validate_trigger_present(self) -> CueMatchRule:
        if not self.word and not any(p.strip() for p in self.any_of):
            raise ValueError("CueMatchRule requires either word or any_of patterns")
        for pat in self.any_of:
            re.compile(pat, re.IGNORECASE)
        return self

    def matches_text(self, text: str) -> bool:
        """Case-insensitive whole-word or regex check."""
        if self.word:
            pattern = re.compile(rf"\b{re.escape(self.word)}\b", re.IGNORECASE)
            if pattern.search(text) is not None:
                return True
        for pat in self.any_of:
            if pat.strip() and re.search(pat, text, re.IGNORECASE) is not None:
                return True
        return False


class CueEmitItem(BaseModel):
    """One canonical event pushed to SSE and UIM when a cue rule triggers."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    kind: Literal[
        "guidance.upsert",
        "workflow.update",
        "tool.execution",
        "reactive.answer",
    ]
    payload: dict[str, Any]


class CueRule(BaseModel):
    """One named single-word trigger rule inside a Cue Bundle (Demo Cartridge)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=256)
    match: CueMatchRule
    emit: list[CueEmitItem] = Field(min_length=1, max_length=10)


class CueBundle(BaseModel):
    """A self-contained Demo Cartridge bundle of rules, prompts, and ontology axes."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    bundle_id: str = Field(min_length=1, max_length=128)
    display_name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=1000)
    recommended_mode: AssistSource = Field(
        default="cues",
        description="Primary AssistSource axis value ('replay' | 'cues' | 'live' | 'synthetic').",
    )
    supported_modes: list[AssistSource] = Field(
        default_factory=lambda: list(DEFAULT_SUPPORTED_SOURCES),
        description="Compatible AssistSource values supported by this cartridge.",
    )
    rules: list[CueRule] = Field(default_factory=list, max_length=50)


class CueApiModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        serialize_by_alias=True,
        extra="forbid",
    )


class CueRuleSummary(CueApiModel):
    """Lightweight summary of a cue rule for teleprompter chips & quick-pick."""

    id: str
    label: str
    word: str
    speaker: Literal["caller", "agent", "reactive", "any"]
    prompt: str | None = None
    after_rule_id: str | None
    fired: bool


class CueBundleSummary(CueApiModel):
    """Lightweight summary of a cue bundle and its canonical AssistSource modes."""

    bundle_id: str
    display_name: str
    description: str
    recommended_mode: AssistSource = "cues"
    supported_modes: list[AssistSource] = Field(
        default_factory=lambda: list(DEFAULT_SUPPORTED_SOURCES)
    )
    rule_count: int


class CueServiceStateResponse(CueApiModel):
    """Current runtime state of the Live Keyword Cue Service."""

    enabled: bool
    active_bundle_id: str
    available_bundles: list[CueBundleSummary]
    active_rules: list[CueRuleSummary]
    fired_rule_ids: list[str]


class UpdateCueServiceStateRequest(CueApiModel):
    """PATCH/PUT payload to toggle cueService ON/OFF or switch active bundle."""

    enabled: bool | None = None
    active_bundle_id: str | None = None


class WorkflowActionRequest(CueApiModel):
    """Interactive workflow step transition or UIM workflowState override."""

    action: str | None = None
    workflow_id: str | None = None
    step_id: str | None = None
    variables: dict[str, Any] = Field(default_factory=dict)
    reason: str | None = None
    companion_suggestion_input: dict[str, Any] | None = None
    workflow_state: dict[str, Any] | None = None
