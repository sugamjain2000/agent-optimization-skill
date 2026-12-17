"""Contract tests for the API-only two-seat Companion runner."""

from __future__ import annotations

from typing import Any, cast

import pytest

from companion_gateway.acceptance.headless.capture import capture_events, missing_event_types
from companion_gateway.acceptance.headless.client import RunnerRequestError, SeatClient
from companion_gateway.acceptance.headless.runner import RunnerConfig, _preflight
from companion_gateway.acceptance.headless.scenario import validate_scenario


def test_capture_reports_companion_surfaces_without_provider_or_session_data() -> None:
    events = [
        {
            "sequence": 1,
            "payload": {
                "type": "human_message",
                "authorRole": "caller",
                "text": "I need help with a neutral request.",
            },
        },
        {
            "sequence": 2,
            "payload": {
                "type": "proactive_guidance",
                "guidanceId": "guidance-neutral-0001",
                "title": "Verify the request",
            },
        },
        {
            "sequence": 3,
            "payload": {
                "type": "companion_message",
                "operationId": "operation-neutral-0001",
                "parts": [{"type": "text", "text": "Use the approved process."}],
            },
        },
        {
            "sequence": 4,
            "payload": {
                "type": "tool_execution",
                "execution": {
                    "displayName": "Policy lookup",
                    "tool": "policy_lookup",
                    "state": "COMPLETED",
                    "result": {"private": "must not be copied"},
                },
            },
        },
    ]

    captured = capture_events(events)

    assert captured["eventTypes"] == [
        "human_message",
        "proactive_guidance",
        "companion_message",
        "tool_execution",
    ]
    assert captured["guidance"] == [
        {"sequence": 2, "title": "Verify the request", "guidanceId": "guidance-neutral-0001"}
    ]
    assert captured["messages"] == [
        {"sequence": 3, "text": "Use the approved process.", "operationId": "operation-neutral-0001"}
    ]
    assert captured["tools"] == [
        {
            "sequence": 4,
            "displayName": "Policy lookup",
            "tool": "policy_lookup",
            "state": "COMPLETED",
        }
    ]
    assert "private" not in repr(captured)
    assert missing_event_types(captured, ["companion_message", "proactive_guidance"]) == []


def test_missing_event_types_preserves_requested_order() -> None:
    captured = {"eventTypes": ["human_message", "operator_inquiry"]}

    assert missing_event_types(
        captured,
        ["proactive_guidance", "companion_message"],
    ) == ["proactive_guidance", "companion_message"]


def test_neutral_scenario_contract_accepts_messages_and_reactive_inquiry() -> None:
    scenario = {
        "schemaVersion": 1,
        "id": "neutral-support",
        "title": "Neutral support request",
        "turns": [
            {"speaker": "caller", "text": "I need help with a request."},
            {"speaker": "agent", "text": "I can help with that."},
            {"speaker": "agent", "inquiry": "What should I do next?"},
        ],
        "requireEventTypes": ["companion_message"],
    }

    assert validate_scenario(scenario) == []


def test_scenario_contract_rejects_ambiguous_turn_and_unknown_event_type() -> None:
    scenario = {
        "schemaVersion": 1,
        "id": "broken",
        "title": "Broken",
        "turns": [{"speaker": "caller", "text": "hello", "inquiry": "also ask"}],
        "requireEventTypes": ["provider_secret"],
    }

    errors = validate_scenario(scenario)

    assert "turns[0] must contain exactly one of text or inquiry" in errors
    assert "requireEventTypes[0] is not a supported Companion event type" in errors


class _ReadyClient:
    def __init__(self, capabilities: dict[str, str]) -> None:
        self._capabilities = capabilities

    def require(self, *_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return {"capabilities": {"paired_text": "configured", **self._capabilities}}


@pytest.mark.parametrize(
    ("capabilities", "hermetic", "refusal"),
    [
        ({"provider_pull": "ready"}, False, None),
        ({"provider_pull": "disabled"}, False, "CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS"),
        ({"provider_pull": "disabled"}, True, None),
    ],
)
def test_preflight_requires_pull_except_for_the_hermetic_run(
    capabilities: dict[str, str], hermetic: bool, refusal: str | None
) -> None:
    config = RunnerConfig(
        origin="http://127.0.0.1:8181",
        tenant_slug="demo-tenant",
        room_slug="demo-room",
        hermetic=hermetic,
    )
    client = cast(SeatClient, _ReadyClient(capabilities))
    if refusal is None:
        _preflight(client, config)
        return
    with pytest.raises(RunnerRequestError, match=refusal):
        _preflight(client, config)
