"""Standalone Agent Assist warm-handoff board and routes."""

from companion_gateway.handoff.board import (
    HandoffBoard,
    HandoffOrigin,
    HandoffRecord,
    HandoffSource,
    HandoffStatus,
    clean_details,
    clip_reason,
    synthesize_handoff_whisper,
    truncate_whisper_words,
)
from companion_gateway.handoff.routes import build_handoff_router

__all__ = [
    "HandoffBoard",
    "HandoffOrigin",
    "HandoffRecord",
    "HandoffSource",
    "HandoffStatus",
    "build_handoff_router",
    "clean_details",
    "clip_reason",
    "synthesize_handoff_whisper",
    "truncate_whisper_words",
]
