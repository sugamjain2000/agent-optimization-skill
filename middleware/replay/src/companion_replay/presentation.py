"""Compile host-only choreography over an unchanged canonical event prefix."""

from typing import Annotated, Any, Literal

from pydantic import Field

from companion_replay.models import AuthoredModel

Milliseconds = Annotated[int, Field(ge=0, le=600_000)]


class TabAction(AuthoredModel):
    kind: Literal["tab"]
    target: Literal["proactive", "reactive", "summary"]


class ExpandAction(AuthoredModel):
    kind: Literal["expand"]
    target: Literal["guidance", "workflow", "sources", "tool"]


class ScrollAction(AuthoredModel):
    kind: Literal["scroll"]
    target: Literal["transcript", "assist"]
    position: Literal["top", "bottom"]


class ApproveAction(AuthoredModel):
    kind: Literal["approve"]
    execution_id: str | None = Field(default=None, min_length=1, max_length=200)


class CreateSummaryAction(AuthoredModel):
    kind: Literal["create-summary"]


Action = Annotated[TabAction | ExpandAction | ScrollAction | ApproveAction | CreateSummaryAction, Field(discriminator="kind")]


class TimedTab(TabAction):
    at_ms: Milliseconds


class TimedExpand(ExpandAction):
    at_ms: Milliseconds


class TimedScroll(ScrollAction):
    at_ms: Milliseconds


class TimedApprove(ApproveAction):
    at_ms: Milliseconds


class TimedCreateSummary(CreateSummaryAction):
    at_ms: Milliseconds


TimedAction = Annotated[TimedTab | TimedExpand | TimedScroll | TimedApprove | TimedCreateSummary, Field(discriminator="kind")]


class BeatTiming(AuthoredModel):
    beat: int = Field(ge=1, le=100)
    duration_ms: Milliseconds | None = None
    actions: list[TimedAction] = Field(default_factory=list, max_length=50)


class PresentationSource(AuthoredModel):
    schema_version: Literal[1]
    event_delay_ms: int = Field(default=500, ge=1, le=60_000)
    draft_ms: int = Field(default=800, ge=1, le=60_000)
    send_ms: int = Field(default=250, ge=1, le=60_000)
    beats: list[BeatTiming] = Field(default_factory=list, max_length=100)


def _executions(payload: dict[str, Any]) -> list[dict[str, Any]]:
    if payload["type"] == "tool_execution":
        return [payload["execution"]]
    return list(payload.get("toolExecutions", []))


def _validate_action(
    action: dict[str, Any], prefix: list[dict[str, Any]], window: list[dict[str, Any]], at_ms: int
) -> None:
    payloads = [event["payload"] for event in prefix]
    kinds = {payload["type"] for payload in payloads}
    if action["kind"] == "approve":
        execution_id = action["executionId"]
        states = {
            execution["executionId"]: execution["state"]
            for payload in payloads
            for execution in _executions(payload)
        }
        pending = any(
            payload["type"] == "gate_pending" and payload["gate"]["executionId"] == execution_id
            for payload in payloads
        )
        progression = [
            execution["state"]
            for event in window
            for execution in _executions(event["payload"])
            if execution["executionId"] == execution_id
        ]
        if (
            at_ms != 0
            or not pending
            or states.get(execution_id) != "NEEDS_CONFIRMATION"
            or progression != ["RUNNING", "COMPLETED"]
        ):
            raise ValueError(
                "approve requires a pending execution at beat start and matching running/completed window"
            )
        return
    if action["kind"] == "create-summary":
        if "summary" in kinds or not any(event["payload"]["type"] == "summary" for event in window):
            raise ValueError("create-summary requires a later summary in the same beat")
        return
    target = action["target"]
    if action["kind"] == "scroll":
        available = target == "assist" or "human_message" in kinds
    elif action["kind"] == "tab":
        available = (
            target in {"proactive", "summary"}
            or (target == "reactive" and "operator_inquiry" in kinds)
        )
    elif target == "sources":
        available = any(
            payload.get("knowledgeSources")
            or any(part.get("type") == "citation" for part in payload.get("parts", []))
            for payload in payloads
        )
    elif target == "tool":
        available = any(_executions(payload) for payload in payloads)
    else:
        available = {"guidance": "proactive_guidance", "workflow": "workflow_state"}[target] in kinds
    if not available:
        raise ValueError("action target is unavailable at its authored time")


def compile_presentation(source: PresentationSource, recording: dict[str, Any]) -> dict[str, Any]:
    """Timing never creates transcript or tool events; reveal advances a prefix."""
    overrides = {item.beat: item for item in source.beats}
    if len(overrides) != len(source.beats):
        raise ValueError("presentation.beats: duplicate beat override")
    if any(number > len(recording["checkpoints"]) for number in overrides):
        raise ValueError("presentation.beats: beat override exceeds recording")
    beats = []
    previous_sequence = 0
    events = recording["events"]
    for number, checkpoint in enumerate(recording["checkpoints"], 1):
        window = [
            event for event in events if previous_sequence < event["sequence"] <= checkpoint["afterSequence"]
        ]
        cues: list[dict[str, Any]] = []
        time = 0
        for event in window:
            time += source.event_delay_ms
            payload = event["payload"]
            if payload["type"] == "human_message" and payload["authorRole"] == "human_agent":
                cues.append(
                    {
                        "atMs": time,
                        "kind": "draft",
                        "messageId": payload["messageId"],
                        "text": payload["text"],
                    }
                )
                time += source.draft_ms
                cues.append({"atMs": time, "kind": "send", "messageId": payload["messageId"]})
                time += source.send_ms
            cues.append({"atMs": time, "kind": "reveal", "throughSequence": event["sequence"]})
        override = overrides.get(number)
        seen_approvals: set[str] = set()
        for authored in override.actions if override else []:
            action = authored.model_dump(mode="json", exclude={"at_ms"})
            prefix_sequence = max(
                [previous_sequence]
                + [
                    cue["throughSequence"]
                    for cue in cues
                    if cue["kind"] == "reveal" and cue["atMs"] <= authored.at_ms
                ]
            )
            if action["kind"] == "approve" and action["executionId"] is None:
                candidates = {
                    execution["executionId"]
                    for event in window
                    for execution in _executions(event["payload"])
                }
                eligible = []
                for candidate in sorted(candidates):
                    try:
                        _validate_action(
                            {"kind": "approve", "executionId": candidate},
                            [event for event in events if event["sequence"] <= previous_sequence],
                            window,
                            authored.at_ms,
                        )
                        eligible.append(candidate)
                    except ValueError:
                        pass
                if len(eligible) != 1:
                    raise ValueError(
                        f"presentation beat {number}: approve requires exactly one eligible pending execution or an explicit executionId"
                    )
                action["executionId"] = eligible[0]
            try:
                _validate_action(
                    action,
                    [event for event in events if event["sequence"] <= prefix_sequence],
                    window,
                    authored.at_ms,
                )
                if action["kind"] == "approve":
                    if action["executionId"] in seen_approvals:
                        raise ValueError("duplicate approval in one beat")
                    seen_approvals.add(action["executionId"])
            except ValueError as error:
                raise ValueError(f"presentation beat {number}: {error}") from None
            cues.append({"atMs": authored.at_ms, "kind": "action", "action": action})
        cues.sort(key=lambda cue: cue["atMs"])
        last_time = max((cue["atMs"] for cue in cues), default=0)
        duration = override.duration_ms if override and override.duration_ms is not None else last_time + 500
        if duration < last_time or duration > 600_000:
            raise ValueError(
                f"presentation beat {number}: duration must contain every cue and be at most 600000 ms"
            )
        beats.append({"checkpointId": checkpoint["id"], "durationMs": duration, "cues": cues})
        previous_sequence = checkpoint["afterSequence"]
    return {"schemaVersion": 1, "beats": beats}
