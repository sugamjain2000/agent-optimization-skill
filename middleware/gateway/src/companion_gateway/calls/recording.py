"""``companion_recording_v1`` — the exported click-through recording.

Companion design library L6. ``GET /api/v1/calls/{id}/export`` returns this
shape with empty ``checkpoints``; the author adds checkpoints offline (a
step's ``afterSequence`` and current-target ``surface``/``entityId``) and
commits the file under ``demo-build/03-build/companion-replay/recordings/``. ``events`` is exactly
the agent-audience ``companion_event_v1`` envelopes the events/replay route
would serialize for the same call — the same G2 masking, unchanged: no
provider names, arguments, or raw results.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from companion_gateway.events.models import ApiModel, CompanionEvent


class RecordingFocusTarget(ApiModel):
    """Mirrors the kit's ``DemoFocusTarget`` shape: what a checkpoint highlights."""

    surface: str = Field(min_length=1, max_length=80)
    entity_id: str | None = Field(default=None, min_length=1, max_length=128)


class RecordingCheckpoint(ApiModel):
    id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=500)
    after_sequence: int = Field(ge=0)
    target: RecordingFocusTarget


class CompanionRecordingV1(ApiModel):
    schema_version: Literal["companion_recording_v1"] = "companion_recording_v1"
    package: str = Field(min_length=1, max_length=128)
    golden: str | None = Field(default=None, min_length=1, max_length=128)
    recorded_at: datetime
    events: list[CompanionEvent]
    checkpoints: list[RecordingCheckpoint] = Field(default_factory=list)


__all__ = ["CompanionRecordingV1", "RecordingCheckpoint", "RecordingFocusTarget"]
