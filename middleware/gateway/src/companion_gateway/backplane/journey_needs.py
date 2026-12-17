"""Per-journey Agent Assist check requirements (A1–A10) synced with gecx-demo-console."""

from __future__ import annotations

from companion_gateway.backplane.readiness_models import JourneyType

TEXT = ("A1", "A2", "A3")
COMPANION = ("A4", "A5", "A6")
AUDIO = ("A9", "A10")
ADVISORY = ("A7", "A8")

REQUIRED: dict[JourneyType, tuple[str, ...]] = {
    "desktop_text": TEXT,
    "desktop_voice": (*TEXT, *AUDIO),
    "paired_text": TEXT,
    "paired_voice": (*TEXT, *AUDIO),
    "phone_direct_agent": (*TEXT, *AUDIO),
    "phone_va_first": (*TEXT, *AUDIO),
}


def assist_needs(journey: JourneyType, has_companion: bool) -> tuple[list[str], list[str]]:
    """Return (required, advisory) Agent Assist check IDs for a journey in A1..A10 order."""
    if journey not in REQUIRED:
        return [], []
    required = [*REQUIRED[journey], *(COMPANION if has_companion else ())]
    return sorted(required, key=_order), list(ADVISORY)


def _order(key: str) -> int:
    return int(key[1:])
