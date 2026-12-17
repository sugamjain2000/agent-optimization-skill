"""Two-seat API orchestration for proving Companion events without a frontend."""

from __future__ import annotations

import base64
import json
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from companion_gateway.acceptance.headless.capture import capture_events, missing_event_types
from companion_gateway.acceptance.headless.client import RunnerRequestError, SeatClient


@dataclass(frozen=True, slots=True)
class RunnerConfig:
    origin: str
    tenant_slug: str
    room_slug: str
    deadline_seconds: float = 45.0
    poll_interval_seconds: float = 1.0
    hermetic: bool = False


@dataclass(frozen=True, slots=True)
class HeadlessRunResult:
    scenario_id: str
    scenario_title: str
    passed: bool
    missing_event_types: list[str]
    captured: dict[str, Any]

    def report(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "scenarioId": self.scenario_id,
            "scenarioTitle": self.scenario_title,
            "passed": self.passed,
            "missingEventTypes": self.missing_event_types,
            "captured": self.captured,
        }


def _preflight(client: SeatClient, config: RunnerConfig) -> None:
    parsed = urlparse(config.origin)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise RunnerRequestError("origin must be one absolute HTTP(S) origin")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment or parsed.username:
        raise RunnerRequestError("origin must not contain a path, credentials, query, or fragment")
    if config.hermetic and parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise RunnerRequestError("the hermetic run is loopback-only")

    ready = client.require("GET", "/api/readyz", controller=False, label="runtime readiness")
    capabilities = ready.get("capabilities")
    if not isinstance(capabilities, dict) or capabilities.get("paired_text") != "configured":
        raise RunnerRequestError("paired text runtime is not configured")
    # The hermetic run has no Pub/Sub; it posts its one synthetic event to a test-only route.
    if not config.hermetic and capabilities.get("provider_pull") != "ready":
        raise RunnerRequestError(
            "Companion events need Pub/Sub pull; set CONSOLE_PROVIDER_PULL_SUBSCRIPTIONS on the gateway"
        )


def _open_session(client: SeatClient, config: RunnerConfig) -> None:
    client.require(
        "GET",
        f"/api/v1/tenants/{config.tenant_slug}/public",
        controller=False,
        label=f"{client.role} browser prime",
    )
    session = client.require(
        "POST",
        "/api/v1/sessions",
        {
            "tenantSlug": config.tenant_slug,
            "instanceSlug": config.room_slug,
            "role": client.role,
            "controllerId": client.controller_id,
        },
        statuses=frozenset({201}),
        controller=False,
        label=f"{client.role} session create",
    )
    controller = session.get("controller")
    if isinstance(controller, dict):
        client.controller_epoch = int(controller.get("epoch", 1))


def _replay(client: SeatClient, call_id: str) -> dict[str, Any]:
    client.claim_control()
    return client.require(
        "GET",
        f"/api/v1/calls/{call_id}/events?afterSequence=0&limit=200",
        label=f"{client.role} event replay",
    )


def _latest_sequence(client: SeatClient, call_id: str) -> int:
    return int(_replay(client, call_id).get("latestSequence", 0) or 0)


def _inject_hermetic_companion_event(agent: SeatClient, call_id: str) -> None:
    correlation = agent.require(
        "GET",
        f"/api/__acceptance/calls/{call_id}/provider-correlation",
        controller=False,
        label="hermetic provider correlation",
    )
    conversation = correlation.get("conversationName")
    latest_message = correlation.get("latestMessageName")
    if not isinstance(conversation, str) or not isinstance(latest_message, str):
        raise RunnerRequestError("hermetic provider correlation is unavailable")
    provider_payload = {
        "conversation": conversation,
        "suggestionResults": [
            {
                "generateCompanionSuggestionsResponse": {
                    "latestMessage": latest_message,
                    "companionSuggestion": {
                        "guidances": [
                            {
                                "guidanceId": "guidance-headless-smoke-0001",
                                "displayTitle": "Verify the request",
                                "suggestedAction": "Follow the approved neutral process.",
                            }
                        ],
                        "reactiveResponse": {
                            "response": "Use the approved neutral process.",
                        },
                    },
                }
            }
        ],
    }
    envelope = {
        "message": {
            "data": base64.b64encode(json.dumps(provider_payload).encode()).decode(),
            "messageId": f"hermetic-headless-{secrets.token_hex(8)}",
            "publishTime": "2026-08-30T12:00:00Z",
            "attributes": {"source": "hermetic-headless-acceptance"},
        },
        "subscription": "projects/neutral-project/subscriptions/hermetic-headless-acceptance",
    }
    agent.require(
        "POST",
        "/api/__acceptance/provider-events/suggestions",
        envelope,
        statuses=frozenset({204}),
        controller=False,
        label="hermetic provider event",
    )


def _drive_turn(client: SeatClient, call_id: str, turn: dict[str, Any]) -> None:
    last_sequence = _latest_sequence(client, call_id)
    if "inquiry" in turn:
        identity = secrets.token_hex(12)
        client.require(
            "POST",
            "/api/v1/kit/inquiry",
            {
                "conversation": call_id,
                "query": turn["inquiry"],
                "inquiryId": f"inquiry-{identity}",
                "operationId": f"operation-{identity}",
                "idempotencyKey": f"inquiry-key-{identity}",
                "lastSequence": last_sequence,
            },
            statuses=frozenset({202}),
            label="reactive Companion inquiry",
        )
        return
    identity = secrets.token_hex(12)
    client.require(
        "POST",
        f"/api/v1/calls/{call_id}/messages",
        {
            "messageId": f"message-{identity}",
            "text": turn["text"],
            "idempotencyKey": f"message-key-{identity}",
            "lastSequence": last_sequence,
        },
        statuses=frozenset({200, 201}),
        label=f"{client.role} text turn",
    )


def run_scenario(scenario: dict[str, Any], config: RunnerConfig) -> HeadlessRunResult:
    """Run one scenario sequentially and always release the call and both seats."""

    caller = SeatClient("caller", config.origin)
    agent = SeatClient("agent", config.origin)
    call_id = ""
    sessions: list[SeatClient] = []
    captured: dict[str, Any] = capture_events([])
    try:
        _preflight(agent, config)
        for seat in (agent, caller):
            _open_session(seat, config)
            sessions.append(seat)

        agent.claim_control()
        agent.require(
            "PUT",
            "/api/v1/agent/presence",
            {"state": "available", "idempotencyKey": f"presence-{secrets.token_hex(12)}"},
            label="agent availability",
        )
        caller.claim_control()
        started = caller.require(
            "POST",
            "/api/v1/calls",
            {"modality": "chat", "idempotencyKey": f"call-{secrets.token_hex(12)}"},
            statuses=frozenset({200, 201}),
            label="text call start",
        )
        call_id = str(started.get("callId") or "")
        if not call_id:
            raise RunnerRequestError("text call start returned no call identifier")
        agent.claim_control()
        agent.require(
            "POST",
            f"/api/v1/calls/{call_id}/accept",
            {"idempotencyKey": f"accept-{secrets.token_hex(12)}"},
            label="agent call accept",
        )

        for turn in scenario["turns"]:
            seat = caller if turn["speaker"] == "caller" else agent
            seat.claim_control()
            _drive_turn(seat, call_id, turn)
            wait_ms = int(turn.get("waitMs", 0) or 0)
            if wait_ms:
                time.sleep(wait_ms / 1000.0)

        if config.hermetic:
            _inject_hermetic_companion_event(agent, call_id)

        required = list(scenario["requireEventTypes"])
        deadline = time.monotonic() + config.deadline_seconds
        while True:
            replay = _replay(agent, call_id)
            events = replay.get("events")
            captured = capture_events(events if isinstance(events, list) else [])
            missing = missing_event_types(captured, required)
            if not missing or time.monotonic() >= deadline:
                return HeadlessRunResult(
                    scenario_id=scenario["id"],
                    scenario_title=scenario["title"],
                    passed=not missing,
                    missing_event_types=missing,
                    captured=captured,
                )
            time.sleep(config.poll_interval_seconds)
    finally:
        if call_id:
            for seat in (agent, caller):
                try:
                    seat.claim_control()
                    seat.require(
                        "POST",
                        f"/api/v1/calls/{call_id}/end",
                        {"idempotencyKey": f"end-{secrets.token_hex(12)}"},
                        label="call cleanup",
                    )
                    break
                except RunnerRequestError:
                    continue
        for seat in reversed(sessions):
            try:
                seat.claim_control()
                seat.require(
                    "DELETE",
                    "/api/v1/session",
                    statuses=frozenset({204}),
                    label=f"{seat.role} session cleanup",
                )
            except RunnerRequestError:
                continue


__all__ = ["HeadlessRunResult", "RunnerConfig", "run_scenario"]
