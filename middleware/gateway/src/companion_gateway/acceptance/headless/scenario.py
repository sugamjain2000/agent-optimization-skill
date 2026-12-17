"""Small, dependency-free contract for headless Companion scenarios."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

_SAFE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
_SUPPORTED_EVENT_TYPES = frozenset(
    {
        "companion_message",
        "companion_status",
        "proactive_guidance",
        "smart_reply",
        "summary",
        "tool_execution",
        "workflow_state",
    }
)


def validate_scenario(scenario: object) -> list[str]:
    errors: list[str] = []
    if not isinstance(scenario, dict):
        return ["scenario must be a JSON object"]
    allowed = {"schemaVersion", "id", "title", "turns", "requireEventTypes"}
    unknown = sorted(set(scenario) - allowed)
    if unknown:
        errors.append(f"scenario contains unsupported fields: {', '.join(unknown)}")
    if scenario.get("schemaVersion") != 1:
        errors.append("schemaVersion must be 1")
    scenario_id = scenario.get("id")
    if not isinstance(scenario_id, str) or _SAFE_ID.fullmatch(scenario_id) is None:
        errors.append("id must be a lowercase slug")
    if not isinstance(scenario.get("title"), str) or not scenario["title"].strip():
        errors.append("title must be a non-empty string")

    turns = scenario.get("turns")
    if not isinstance(turns, list) or not turns:
        errors.append("turns must be a non-empty array")
    else:
        for index, turn in enumerate(turns):
            if not isinstance(turn, dict):
                errors.append(f"turns[{index}] must be an object")
                continue
            unknown_turn = sorted(set(turn) - {"speaker", "text", "inquiry", "waitMs"})
            if unknown_turn:
                errors.append(f"turns[{index}] contains unsupported fields: {', '.join(unknown_turn)}")
            if turn.get("speaker") not in {"caller", "agent"}:
                errors.append(f"turns[{index}].speaker must be caller or agent")
            has_text = isinstance(turn.get("text"), str) and bool(turn["text"].strip())
            has_inquiry = isinstance(turn.get("inquiry"), str) and bool(turn["inquiry"].strip())
            if has_text == has_inquiry:
                errors.append(f"turns[{index}] must contain exactly one of text or inquiry")
            if has_inquiry and turn.get("speaker") != "agent":
                errors.append(f"turns[{index}] inquiry must be authored by the agent")
            wait_ms = turn.get("waitMs", 0)
            if isinstance(wait_ms, bool) or not isinstance(wait_ms, int) or wait_ms < 0:
                errors.append(f"turns[{index}].waitMs must be a non-negative integer")

    required = scenario.get("requireEventTypes")
    if not isinstance(required, list) or not required:
        errors.append("requireEventTypes must be a non-empty array")
    else:
        for index, event_type in enumerate(required):
            if event_type not in _SUPPORTED_EVENT_TYPES:
                errors.append(
                    f"requireEventTypes[{index}] is not a supported Companion event type"
                )
    return errors


def load_scenario(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as handle:
        scenario = json.load(handle)
    errors = validate_scenario(scenario)
    if errors:
        raise ValueError("; ".join(errors))
    return cast(dict[str, Any], scenario)


__all__ = ["load_scenario", "validate_scenario"]
