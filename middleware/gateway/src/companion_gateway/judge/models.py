"""Pydantic schemas for post-call archive bundles and Gemini QA evaluations."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class TranscriptTurnRecord(BaseModel):
    speaker: Literal["CALLER", "AGENT", "SYSTEM"] = "CALLER"
    text: str
    timestamp: datetime | None = None


class JudgeFinding(BaseModel):
    category: Literal["guidance_relevance", "grounding_faithfulness", "tool_accuracy", "agent_adherence"]
    severity: Literal["pass", "info", "warning", "critical"] = "info"
    observation: str


class CallEvaluation(BaseModel):
    overall_score: int = Field(ge=1, le=5)
    guidance_relevance_score: int = Field(ge=1, le=5)
    grounding_faithfulness_score: int = Field(ge=1, le=5)
    tool_accuracy_score: int = Field(ge=1, le=5)
    passed: bool
    summary_rationale: str
    findings: list[JudgeFinding] = Field(default_factory=list)
    evaluated_at: datetime | None = None
    model: str = "gemini-3.8-flash"


class CompletedCallBundle(BaseModel):
    call_id: str
    started_at: datetime | None = None
    ended_at: datetime
    modality: Literal["chat", "voice"] = "chat"
    seating: Literal["single-player", "paired", "telephony"] = "single-player"
    agent_email: str | None = None
    caller_email: str | None = None
    transcript: list[TranscriptTurnRecord] = Field(default_factory=list)
    companion_guidances: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    summary: dict[str, Any] | None = None
    feedback: list[dict[str, Any]] = Field(default_factory=list)
    evaluation: CallEvaluation | None = None
