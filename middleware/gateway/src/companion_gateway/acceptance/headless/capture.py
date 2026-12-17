"""Privacy-bounded projections of browser-safe Companion event envelopes."""

from __future__ import annotations

from typing import Any


def _text_parts(payload: dict[str, Any]) -> str:
    parts = payload.get("parts")
    if not isinstance(parts, list):
        return ""
    return " ".join(
        str(part.get("text", "")).strip()
        for part in parts
        if isinstance(part, dict) and part.get("type") == "text" and part.get("text")
    )


def capture_events(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Return only UI-relevant, browser-safe fields in event sequence order.

    Provider payloads, cookies, resource names, tool arguments, and tool results
    are deliberately outside this projection.
    """

    ordered = sorted(
        (event for event in events if isinstance(event, dict)),
        key=lambda event: int(event.get("sequence", 0) or 0),
    )
    event_types: list[str] = []
    guidance: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []
    tools: list[dict[str, Any]] = []
    workflows: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []

    for event in ordered:
        sequence = int(event.get("sequence", 0) or 0)
        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        event_type = payload.get("type")
        if not isinstance(event_type, str) or not event_type:
            continue
        event_types.append(event_type)

        if event_type == "proactive_guidance":
            guidance.append(
                {
                    "sequence": sequence,
                    "title": payload.get("title"),
                    "guidanceId": payload.get("guidanceId") or payload.get("guidance_id"),
                }
            )
        elif event_type == "companion_message":
            messages.append(
                {
                    "sequence": sequence,
                    "text": _text_parts(payload),
                    "operationId": payload.get("operationId") or payload.get("operation_id"),
                }
            )
        elif event_type == "tool_execution":
            execution = payload.get("execution")
            if not isinstance(execution, dict):
                execution = {}
            tools.append(
                {
                    "sequence": sequence,
                    "displayName": execution.get("displayName") or execution.get("display_name"),
                    "tool": execution.get("tool"),
                    "state": execution.get("state"),
                }
            )
        elif event_type == "workflow_state":
            workflow = payload.get("workflow")
            if not isinstance(workflow, dict):
                workflow = {}
            workflows.append(
                {
                    "sequence": sequence,
                    "displayName": workflow.get("workflowDisplayName")
                    or workflow.get("workflow_display_name"),
                    "state": workflow.get("executionState") or workflow.get("execution_state"),
                }
            )
        elif event_type == "companion_status":
            statuses.append(
                {
                    "sequence": sequence,
                    "stage": payload.get("stage"),
                    "state": payload.get("state"),
                    "code": payload.get("code"),
                }
            )

    return {
        "eventTypes": event_types,
        "guidance": guidance,
        "messages": messages,
        "tools": tools,
        "workflows": workflows,
        "statuses": statuses,
    }


def missing_event_types(captured: dict[str, Any], required: list[str]) -> list[str]:
    observed = set(captured.get("eventTypes", []))
    return [event_type for event_type in required if event_type not in observed]


__all__ = ["capture_events", "missing_event_types"]
