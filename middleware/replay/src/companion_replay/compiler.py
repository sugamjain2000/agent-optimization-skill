"""Deterministic recording compilation for explicitly admitted shapes.

Event order within a beat: caller, workflow, guidance/tool lifecycle, reactive
thread, supplementary surfaces, summary, explicit agent speech, checkpoint.
Captured shape and pinned source-contract admissions remain distinct.
"""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, TypeAdapter

from companion_replay.authored_tools import authored_tool_events
from companion_replay.contract import CanonicalContract
from companion_replay.evidence import ShapeCatalog, canonical_json
from companion_replay.models import ClickThru, Guidance, LocalKey, Source, Tool, WorkflowDefinition
from companion_replay.workflow import AuthoredWorkflow

BASE_TIME = datetime(2000, 1, 1, tzinfo=UTC)


def _digest(value: object) -> str:
    return sha256(canonical_json(value).encode()).hexdigest()[:40]


def compile_storyboard(
    frames: ClickThru,
    *,
    package_id: str,
    catalog: ShapeCatalog,
    contract: CanonicalContract,
    checklist: WorkflowDefinition | None = None,
) -> BaseModel:
    """Compile without filesystem, network, clock, journey context, or session state.

    The caller validates files before invoking this function and caches the
    returned DTO. There is deliberately no live-service or old emitter fallback.
    """
    TypeAdapter(LocalKey).validate_python(package_id, strict=True)
    conversation_id = "script-" + _digest(
        {
            "frames": frames.model_dump(mode="json"),
            "checklist": checklist.model_dump(mode="json") if checklist else None,
            "package": package_id,
            "catalog": catalog.revision,
            "contract": contract.revision,
        }
    )
    events: list[dict[str, Any]] = []
    checkpoints: list[dict[str, Any]] = []
    executions: dict[str, Tool] = {}
    workflow_state = AuthoredWorkflow(checklist) if checklist is not None else None
    last_caller_id: str | None = None

    def identity(kind: str, value: object) -> str:
        return f"{kind}-{_digest([conversation_id, value])}"

    def emit(kind: str, payload: dict[str, Any]) -> None:
        sequence = len(events) + 1
        events.append(
            {
                "schemaVersion": "companion_event_v1",
                "eventId": identity("event", sequence),
                "conversationId": conversation_id,
                "sequence": sequence,
                "occurredAt": BASE_TIME + timedelta(milliseconds=sequence),
                "kind": kind,
                "payload": payload,
            }
        )

    def transcript(text: str, role: str) -> None:
        nonlocal last_caller_id
        message_id = identity("message", len(events) + 1)
        if role == "end_user":
            last_caller_id = message_id
        catalog.require_fields("transcript", {"caller" if role == "end_user" else "agent"})
        emit(
            "message.upsert",
            {
                "type": "human_message",
                "messageId": message_id,
                "authorRole": role,
                "text": text,
            },
        )

    for index, beat in enumerate(frames.beats, 1):
        targets: dict[str, str | None] = {}
        try:
            if beat.caller is not None:
                transcript(beat.caller, "end_user")
                targets["transcript"] = None
            if beat.checklist:
                if workflow_state is None:
                    raise ValueError("checklist: missing workflow definition")
                workflow_id = identity("workflow", workflow_state.definition.workflow_id)
                snapshot = workflow_state.apply(beat.checklist, workflow_id=workflow_id, catalog=catalog)
                emit("workflow.update", {"type": "workflow_state", "workflow": snapshot})
                targets["workflow"] = workflow_id
                if beat.checklist.collect:
                    catalog.require_contract("blackboard")
                    emit(
                        "companion.surface.upsert",
                        {"type": "blackboard_update", "variables": beat.checklist.collect},
                    )

            def inquiry(ordinal: int, question: str | None) -> tuple[str, str]:
                catalog.require_contract("reactive")
                operation_id = identity("operation", ordinal)
                inquiry_id = identity("inquiry", ordinal)
                answer_id = identity("answer", ordinal)
                emit(
                    "operator.inquiry",
                    {
                        "type": "operator_inquiry",
                        "inquiryId": inquiry_id,
                        "question": question,
                        "operationId": operation_id,
                    },
                )
                for state in ("submitted", "waiting"):
                    emit(
                        "operation.update",
                        {"type": "operation_update", "operationId": operation_id, "state": state},
                    )

                return operation_id, answer_id

            operation_id: str | None = None
            answer_id: str | None = None
            if beat.ask is not None and not beat.agent_before_inquiry:
                operation_id, answer_id = inquiry(index, beat.ask)

            tool_payloads: list[tuple[str, dict[str, Any]]] = []
            attachment = None
            reactive_attachment = None
            if beat.tool:
                tool = beat.tool
                execution_id = identity("tool", tool.ref)
                previous = executions.get(tool.ref)
                attachment, tool_payloads = _tool_events(
                    tool,
                    previous,
                    catalog,
                    execution_id,
                    BASE_TIME + timedelta(milliseconds=len(events) + 1),
                )
                if previous is None and beat.guidance is None:
                    if beat.ask is None:
                        raise ValueError(
                            "tool: initial tool shape requires attached guidance or reactive answer"
                        )
                    if tool.pattern not in {"readonly-tool", "authored-tool"}:
                        raise ValueError(
                            "tool: reactive tool attachment supports only initial readonly-tool or authored-tool; "
                            "confirmation attachment lifecycle reconciliation is not implemented"
                        )
                    catalog.require_contract("reactive-tools")
                    reactive_attachment = attachment
                if previous is not None and beat.guidance is not None:
                    raise ValueError("guidance: tool outcome attachment has no admitted recording evidence")
                executions[tool.ref] = tool
                targets["tools"] = execution_id
                if tool.state == "needs-confirmation":
                    targets["gate"] = execution_id

            if beat.guidance:
                payload = _guidance(beat.guidance, catalog, frames.sources)
                if attachment:
                    payload["toolExecutions"] = [attachment]
                # The canonical reducer replaces the same contentId with the
                # new delivery ID, so the target is the delivery just emitted.
                payload["contentId"] = "content-" + _digest(payload)
                guidance_id = identity("guidance", len(events) + 1)
                payload["guidanceId"] = guidance_id
                emit("companion.surface.upsert", payload)
                targets["guidance"] = guidance_id
            for kind, payload in tool_payloads:
                # Timestamps belong to the actual generated event ordinal.
                occurred_at = BASE_TIME + timedelta(milliseconds=len(events) + 1)
                if payload["type"] == "gate_pending":
                    payload["gate"]["timestamp"] = occurred_at
                elif (
                    payload["execution"]["state"] == "COMPLETED"
                    and beat.tool is not None
                    and beat.tool.pattern in {"confirmed-tool", "authored-confirmed-tool"}
                ):
                    payload["execution"]["executedAt"] = occurred_at
                emit(kind, payload)
            if beat.agent_before_inquiry:
                assert beat.agent is not None
                transcript(beat.agent, "human_agent")
                targets["transcript"] = None
                operation_id, answer_id = inquiry(index, beat.ask)
            if beat.ask is not None:
                assert operation_id is not None and answer_id is not None
                parts: list[dict[str, Any]] = [{"type": "text", "text": beat.answer}]
                if beat.cites is not None:
                    source = frames.sources[beat.cites]
                    parts.append(
                        {
                            "type": "citation",
                            "title": source.title,
                            "uri": source.url,
                            "snippet": source.snippet,
                        }
                    )
                emit(
                    "message.upsert",
                    {
                        "type": "companion_message",
                        "messageId": answer_id,
                        "parts": parts,
                        "operationId": operation_id,
                        "toolExecutions": [reactive_attachment] if reactive_attachment else [],
                    },
                )
                emit(
                    "operation.update",
                    {"type": "operation_update", "operationId": operation_id, "state": "completed"},
                )
                targets["reactive"] = answer_id
            if beat.chips is not None:
                catalog.require_contract("blackboard")
                if not beat.chips:
                    raise ValueError("chips: canonical blackboard update requires a nonempty variable map")
                emit("companion.surface.upsert", {"type": "blackboard_update", "variables": beat.chips})
            if beat.smart_replies is not None:
                catalog.require_contract("smart-replies")
                emit(
                    "companion.surface.upsert",
                    {
                        "type": "smart_reply",
                        "replies": [
                            {
                                "replyId": identity("reply", [index, ordinal]),
                                "text": reply.text,
                                "confidence": reply.confidence,
                            }
                            for ordinal, reply in enumerate(beat.smart_replies)
                        ],
                    },
                )
                if beat.smart_replies:
                    targets["replies"] = None
            if beat.sentiment is not None:
                catalog.require_contract("sentiment")
                if last_caller_id is None:
                    raise ValueError("sentiment: requires a preceding caller message for attribution")
                emit(
                    "companion.surface.upsert",
                    {
                        "type": "sentiment",
                        "messageId": last_caller_id,
                        "score": beat.sentiment.score,
                        "magnitude": beat.sentiment.magnitude,
                        "sentiment": beat.sentiment.label.upper(),
                    },
                )
                targets["sentiment"] = None
            if beat.statuses is not None:
                catalog.require_contract("notices")
                for notice in beat.statuses:
                    emit(
                        "companion.surface.upsert",
                        {
                            "type": "companion_status",
                            "stage": notice.stage,
                            "state": notice.state,
                            "message": notice.message,
                            "code": f"replay_{notice.stage}_{notice.state}",
                        },
                    )
                if beat.statuses:
                    targets["notices"] = None
            if beat.summary:
                evidence = catalog.require("summary")[0]
                catalog.require_fields("summary", {"summary.sections"})
                if not beat.summary.sections.keys() <= evidence["sections"].keys():
                    raise ValueError("summary.sections: keys are outside admitted recording evidence")
                emit(
                    "companion.surface.upsert",
                    {
                        "type": "summary",
                        "summaryId": identity("summary", len(events) + 1),
                        "sections": beat.summary.sections,
                        "generator": evidence.get("generator"),
                    },
                )
                targets["summary"] = None
            if beat.agent is not None and not beat.agent_before_inquiry:
                transcript(beat.agent, "human_agent")
                targets["transcript"] = None
            if beat.highlight not in targets:
                raise ValueError(f"highlight: {beat.highlight!r} is not emitted and visible in this beat")
            target: dict[str, str] = {"surface": beat.highlight}
            entity_id = targets[beat.highlight]
            if entity_id is not None:
                target["entityId"] = entity_id
            checkpoints.append(
                {
                    "id": identity("checkpoint", index),
                    "title": beat.title,
                    "afterSequence": len(events),
                    "target": target,
                }
            )
        except ValueError as error:
            raise ValueError(f"{package_id}/agent-assist/click-thru.json beat {index}: {error}") from error
    # Canonical DTO validation owns final wire bounds and payload discrimination.
    return contract.recording_type.model_validate(
        {
            "schemaVersion": "companion_recording_v1",
            "package": package_id,
            "golden": None,
            "recordedAt": BASE_TIME,
            "events": events,
            "checkpoints": checkpoints,
        }
    )


def _guidance(guidance: Guidance, catalog: ShapeCatalog, sources: dict[str, Source]) -> dict[str, Any]:
    evidence = catalog.require("guidance")
    catalog.require_fields(
        "guidance",
        {
            f"guidance.{field}"
            for field in guidance.model_fields_set
            if field not in {"cites", "asks"}
            and getattr(guidance, field) is not None
            and getattr(guidance, field) != []
        },
    )
    if guidance.cites is not None or guidance.asks:
        catalog.require_contract("guidance-details")
    if guidance.reply is not None and not any(item.get("suggestedReply") for item in evidence):
        raise ValueError("guidance.reply: recording evidence has not been admitted")
    if guidance.reply == "":
        raise ValueError("guidance.reply: empty reply has no admitted recording evidence")
    if (guidance.steps or guidance.when is not None) and not any(
        item.get("instructionSource") for item in evidence
    ):
        raise ValueError("guidance.steps/when: recording evidence has not been admitted")
    return {
        "type": "proactive_guidance",
        "title": guidance.title,
        "suggestedAction": {"guideline": guidance.action, "state": "NOT_STARTED"},
        "suggestedReply": {"text": guidance.reply} if guidance.reply is not None else None,
        "instructionSource": {
            "condition": guidance.when,
            "actions": guidance.steps,
            "playbookName": guidance.title,
        }
        if guidance.steps or guidance.when is not None
        else None,
        "knowledgeSources": [
            {
                "title": sources[guidance.cites].title,
                "uri": sources[guidance.cites].url,
                "snippets": [sources[guidance.cites].snippet] if sources[guidance.cites].snippet else [],
            }
        ]
        if guidance.cites
        else [],
        "suggestedQuestions": [{"query": ask.question, "answer": ask.answer} for ask in guidance.asks],
        "toolExecutions": [],
    }


def _tool_events(
    tool: Tool,
    previous: Tool | None,
    catalog: ShapeCatalog,
    execution_id: str,
    timestamp: datetime,
) -> tuple[dict[str, Any] | None, list[tuple[str, dict[str, Any]]]]:
    if tool.pattern in {"authored-tool", "authored-confirmed-tool"}:
        catalog.require_contract("authored-tool-display")
        return authored_tool_events(tool, previous, execution_id, timestamp)
    if tool.pattern not in {"readonly-tool", "confirmed-tool"}:
        raise ValueError(f"tool.pattern: {tool.pattern!r} has no admitted recording evidence")
    evidence = catalog.require(tool.pattern)
    # A missing result remains absent for masked read-only evidence, including
    # when parsed models include an explicit null default.
    supplied_fields = {
        f"tool.{field}"
        for field in tool.model_fields_set
        if field not in {"error", "retryable", "result_preview", "risk"} and (field != "result" or tool.result is not None)
    }
    catalog.require_fields(tool.pattern, supplied_fields)
    observed = next(item["execution"] for item in evidence if item["type"] == "tool_execution")
    if not tool.inputs.keys() <= observed["parameterSummary"].keys():
        raise ValueError("tool.inputs: keys exceed the admitted safe projection")
    for key, value in tool.inputs.items():
        if observed["parameterSummary"][key] == "•••" and value != "•••":
            raise ValueError(f"tool.inputs.{key}: admitted pattern masks this value")
    if previous and (tool.pattern, tool.name, tool.label) != (
        previous.pattern,
        previous.name,
        previous.label,
    ):
        raise ValueError("tool.ref: pattern, action and label cannot change within one execution")
    execution = {
        "executionId": execution_id,
        "displayName": tool.label,
        "tool": "",
        "action": tool.name,
        "state": tool.state.upper().replace("-", "_"),
        "toolDescription": tool.description,
        "parameterSummary": tool.inputs,
    }
    if tool.state == "failed":
        catalog.require_contract("tool-failure")
        if tool.error is None or tool.result is not None:
            raise ValueError("tool.error: failed execution requires bounded error text and no result")
        failed = {**execution, "error": tool.error, "retryable": tool.retryable}
        if tool.pattern == "readonly-tool":
            if previous is not None:
                raise ValueError("tool: read-only failure admits one execution")
            return failed, [("tool.execution", {"type": "tool_execution", "execution": failed})]
        if previous is None or previous.state != "needs-confirmation" or tool.inputs or tool.description:
            raise ValueError(
                "tool: confirmed failure must follow its pending execution and omit inputs/description"
            )
        return None, [
            ("tool.execution", {"type": "tool_execution", "execution": {**execution, "state": "RUNNING"}}),
            ("tool.execution", {"type": "tool_execution", "execution": failed}),
        ]
    if tool.error is not None or tool.retryable is not None:
        raise ValueError("tool.error/retryable: only failed executions carry failure fields")
    if tool.pattern == "readonly-tool":
        if previous is not None or tool.state != "completed" or tool.result is not None:
            raise ValueError("tool: read-only pattern admits one completed execution with absent result")
        return execution, [("tool.execution", {"type": "tool_execution", "execution": execution})]
    if previous is None:
        if tool.state != "needs-confirmation" or tool.result is not None:
            raise ValueError("tool: confirmed pattern must begin needs-confirmation without result")
        if not tool.description:
            raise ValueError("tool.description: confirmed pattern requires a gate description")
        return execution, [
            ("tool.execution", {"type": "tool_execution", "execution": execution}),
            (
                "gate.pending",
                {
                    "type": "gate_pending",
                    "gate": {
                        "id": execution_id,
                        "gateId": execution_id,
                        "executionId": execution_id,
                        "actionDescription": tool.description,
                        "parameterSummary": tool.inputs,
                        "status": "PENDING",
                        "timestamp": timestamp,
                    },
                },
            ),
        ]
    if previous.state != "needs-confirmation" or tool.state != "completed":
        raise ValueError(
            "tool.state: only the recorded needs-confirmation → running → completed progression is admitted"
        )
    if tool.description is not None or tool.inputs:
        raise ValueError("tool: recorded outcome omits description and inputs")
    observed_result = next(
        item["execution"]["resultPreview"] for item in reversed(evidence) if item["type"] == "tool_execution"
    )
    import json

    keys = json.loads(observed_result).keys()
    if tool.result is None or not tool.result.keys() <= keys or tool.result.get("status") != "preview":
        raise ValueError("tool.result: requires recorded safe keys and preview-only status")
    preview = canonical_json(tool.result)
    if len(preview) > 2_000:
        raise ValueError("tool.result: serialized preview exceeds 2000 characters")
    running = {**execution, "state": "RUNNING"}
    completed = {**execution, "resultPreview": preview}
    return None, [
        ("tool.execution", {"type": "tool_execution", "execution": running}),
        ("tool.execution", {"type": "tool_execution", "execution": completed}),
    ]
