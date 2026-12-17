"""Authored display projections using existing Kit fields, never provider captures."""

from datetime import datetime
from typing import Any

from companion_replay.models import Tool


def authored_tool_events(
    tool: Tool,
    previous: Tool | None,
    execution_id: str,
    timestamp: datetime,
) -> tuple[dict[str, Any] | None, list[tuple[str, dict[str, Any]]]]:
    if previous and (tool.pattern, tool.name, tool.label) != (
        previous.pattern,
        previous.name,
        previous.label,
    ):
        raise ValueError("tool.ref: pattern, action and label cannot change within one execution")
    execution: dict[str, Any] = {
        "executionId": execution_id,
        "displayName": tool.label,
        "tool": "",
        "action": tool.name,
        "state": tool.state.upper().replace("-", "_"),
        "toolDescription": tool.description,
        "parameterSummary": tool.inputs,
    }
    if tool.state == "failed":
        if not tool.error or tool.result_preview is not None:
            raise ValueError("tool: failed authored execution requires error and no resultPreview")
        execution.update(error=tool.error, retryable=tool.retryable)
    elif tool.error is not None or tool.retryable is not None:
        raise ValueError("tool: error/retryable require failed execution")
    if tool.pattern == "authored-tool":
        if previous is not None or tool.state not in {"completed", "failed"} or tool.risk is not None:
            raise ValueError("tool: authored-tool admits one completed/failed display without gate risk")
        if tool.state == "completed":
            execution.update(resultPreview=tool.result_preview, executedAt=timestamp.isoformat())
        return execution, [("tool.execution", {"type": "tool_execution", "execution": execution})]
    if previous is None:
        if tool.state != "needs-confirmation" or tool.result_preview is not None or not tool.description:
            raise ValueError("tool: authored-confirmed-tool begins pending with description and no result")
        gate = {
            "id": execution_id,
            "gateId": execution_id,
            "executionId": execution_id,
            "actionDescription": tool.description,
            "parameterSummary": tool.inputs,
            "riskLevel": tool.risk.upper() if tool.risk else None,
            "status": "PENDING",
            "timestamp": timestamp,
        }
        return execution, [
            ("tool.execution", {"type": "tool_execution", "execution": execution}),
            ("gate.pending", {"type": "gate_pending", "gate": gate}),
        ]
    if previous.state != "needs-confirmation" or tool.state not in {"completed", "failed"}:
        raise ValueError("tool: authored confirmation requires pending then terminal outcome")
    if tool.inputs or tool.description is not None or tool.risk is not None:
        raise ValueError("tool: authored outcome omits inputs, description and risk")
    if tool.state == "completed":
        if tool.result_preview is None:
            raise ValueError("tool: authored completion requires an explicit resultPreview")
        execution.update(resultPreview=tool.result_preview, executedAt=timestamp.isoformat())
    running = {
        key: value
        for key, value in execution.items()
        if key not in {"error", "retryable", "resultPreview", "executedAt"}
    }
    running["state"] = "RUNNING"
    return None, [
        ("tool.execution", {"type": "tool_execution", "execution": running}),
        ("tool.execution", {"type": "tool_execution", "execution": execution}),
    ]
