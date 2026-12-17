"""Journey readiness models and versioned freshness cache synced with gecx-demo-console."""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JourneyType = Literal[
    "desktop_text",
    "desktop_voice",
    "paired_text",
    "paired_voice",
    "phone_direct_agent",
    "phone_va_first",
    "replay_cockpit",
]

ALL_JOURNEYS: tuple[JourneyType, ...] = (
    "desktop_text",
    "desktop_voice",
    "paired_text",
    "paired_voice",
    "phone_direct_agent",
    "phone_va_first",
    "replay_cockpit",
)

ReadinessState = Literal["ready", "blocked", "unverified", "stale", "unchecked"]
CheckState = Literal["passed", "failed", "warning", "unknown"]
CheckStatus = Literal["ready", "missing", "wrong", "no_access", "unchecked"]
EvidenceKind = Literal["configuration", "provider_lookup", "rehearsal"]

READINESS_TTL_SECONDS = 300.0


class ReadinessCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    label: str = ""
    state: CheckState
    status: CheckStatus = "ready"
    required: bool = True
    evidence_kind: EvidenceKind = "configuration"
    message: str
    next_action: str = ""
    action_key: str = ""


def state_of(status: CheckStatus, required: bool) -> CheckState:
    if status == "ready":
        return "passed"
    if status in {"no_access", "unchecked"}:
        return "unknown"
    return "failed" if required else "warning"


def journey_state(checks: list[ReadinessCheck]) -> ReadinessState:
    """Blocked by a required check that failed; unverified while a required one could not be made; else ready."""
    required = [c for c in checks if c.required]
    if any(c.state == "failed" for c in required):
        return "blocked"
    return "unverified" if any(c.state == "unknown" for c in required) else "ready"


class JourneyReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    demo_slug: str = "default"
    workspace_version: int = 1
    journey: JourneyType
    state: ReadinessState
    checked_at: float = 0.0
    expires_at: float = 0.0
    checks: list[ReadinessCheck] = Field(default_factory=list)


class JourneyReadinessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    journey: JourneyType
    expected_version: int = Field(default=1, ge=1)
    check_providers: bool = True


class JourneyReadinessCache:
    """In-process readiness cache invalidated by profile version or TTL expiry."""

    def __init__(self, ttl_seconds: float = READINESS_TTL_SECONDS) -> None:
        self.ttl_seconds = ttl_seconds
        self._entries: dict[tuple[str, JourneyType], JourneyReadiness] = {}

    def put(self, result: JourneyReadiness) -> JourneyReadiness:
        self._entries[(result.demo_slug, result.journey)] = result
        return result

    def get(
        self,
        slug: str,
        journey: JourneyType,
        current_version: int,
        now: float | None = None,
    ) -> JourneyReadiness:
        ts = time.time() if now is None else now
        cached = self._entries.get((slug, journey))
        if cached is None:
            return JourneyReadiness(
                demo_slug=slug,
                workspace_version=current_version,
                journey=journey,
                state="unchecked",
            )
        if cached.workspace_version != current_version or ts >= cached.expires_at:
            return cached.model_copy(update={"state": "stale"})
        return cached
