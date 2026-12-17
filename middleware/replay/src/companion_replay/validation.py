"""Strict recording admission and checkpoint target validation before readiness."""

import json
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from companion_replay.contract import CanonicalContract
from companion_replay.models import validate_source_url

RFC3339 = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})$")


def _browser_fields(model: BaseModel, raw: dict[str, Any], path: str) -> None:
    for name, field in type(model).model_fields.items():
        key = field.alias or name
        value = getattr(model, name)
        supplied = raw.get(key)
        location = f"{path}.{key}"
        if name == "uri" and isinstance(value, str):
            try:
                validate_source_url(value)
            except ValueError:
                raise ValueError(
                    f"{location}: source URL must be safe HTTPS without credentials or provider resource names"
                ) from None
        if isinstance(value, datetime):
            if not isinstance(supplied, str) or not RFC3339.fullmatch(supplied) or value.tzinfo is None:
                raise ValueError(f"{location}: an RFC 3339 timestamp with timezone is required")
        elif isinstance(value, BaseModel) and isinstance(supplied, dict):
            _browser_fields(value, supplied, location)
        elif isinstance(value, list) and isinstance(supplied, list):
            for index, (item, original) in enumerate(zip(value, supplied, strict=True)):
                if isinstance(item, BaseModel) and isinstance(original, dict):
                    _browser_fields(item, original, f"{location}.{index}")


def _reject_constant(_value: str) -> None:
    raise ValueError("recording: non-finite JSON numbers are not supported")


def validate_recording(raw: bytes, *, contract: CanonicalContract) -> BaseModel:
    """Validate imported or compiled bytes without rewriting a recording.

    The index below checks checkpoint identities and retention only; presentation
    state remains exclusively owned by the shared canonical TypeScript reducer.
    Its guidance fallback matches canonical-reducer.generateGuidanceContentId.
    """
    value = json.loads(raw, parse_constant=_reject_constant)
    model = contract.recording_type.model_validate_json(raw, strict=True)
    if value.get("schemaVersion") != "companion_recording_v1":
        raise ValueError("recording.schemaVersion: companion_recording_v1 is required")
    _browser_fields(model, value, "recording")
    events: list[dict[str, Any]] = value["events"]
    checkpoints: list[dict[str, Any]] = value.get("checkpoints", [])
    if not events or not checkpoints:
        raise ValueError("recording: nonempty events and checkpoints are required for playback")
    sequences = [event["sequence"] for event in events]
    if sequences != sorted(set(sequences)):
        raise ValueError("recording.events: sequences must be unique and strictly increasing")
    ids = [event["eventId"] for event in events]
    if len(ids) != len(set(ids)):
        raise ValueError("recording.events: event IDs must be unique")
    if len({event["conversationId"] for event in events}) != 1:
        raise ValueError("recording.events: one conversation identity is required")
    if any(event.get("schemaVersion") != "companion_event_v1" for event in events):
        raise ValueError("recording.events.schemaVersion: companion_event_v1 is required")
    if checkpoints[-1]["afterSequence"] != sequences[-1]:
        raise ValueError("recording.checkpoints: checkpoints must cover every event")
    index = _TargetIndex()
    cursor = 0
    previous = 0
    checkpoint_ids: set[str] = set()
    for ordinal, checkpoint in enumerate(checkpoints, 1):
        after = checkpoint["afterSequence"]
        where = f"recording.checkpoints.{ordinal - 1}"
        if checkpoint["id"] in checkpoint_ids:
            raise ValueError(f"{where}.id: checkpoint IDs must be unique")
        checkpoint_ids.add(checkpoint["id"])
        if after <= previous or after not in sequences:
            raise ValueError(f"{where}.afterSequence: each checkpoint must end at a new event sequence")
        while cursor < len(events) and events[cursor]["sequence"] <= after:
            index.observe(events[cursor]["payload"])
            cursor += 1
        if not index.contains(checkpoint["target"]):
            raise ValueError(f"{where}.target: target is unsupported or not retained at this checkpoint")
        previous = after
    return model


class _TargetIndex:
    def __init__(self) -> None:
        self.guidance: dict[str, str] = {}
        self.workflow: str | None = None
        self.gates: dict[str, str] = {}
        self.tools: set[str] = set()
        self.reactive: set[str] = set()
        self.regions: set[str] = set()
        self.operation_questions: set[str] = set()

    def observe(self, payload: dict[str, Any]) -> None:
        kind = payload["type"]
        if kind == "human_message":
            self.regions.add("transcript")
        elif kind == "proactive_guidance":
            reply = payload.get("suggestedReply") or {}
            action = payload.get("suggestedAction") or {}
            content = payload.get("contentId") or "|".join(
                [
                    payload["title"],
                    reply.get("text", ""),
                    action.get("guideline", ""),
                    action.get("state", ""),
                ]
            )
            self.guidance[content] = payload["guidanceId"]
            if workflow := payload.get("workflowState"):
                self.workflow = workflow["workflowId"]
        elif kind == "workflow_state":
            self.workflow = payload["workflow"]["workflowId"]
        elif kind == "gate_pending":
            gate = payload["gate"]
            self.gates[gate.get("gateId") or gate["id"]] = gate["executionId"]
        elif kind == "tool_execution":
            execution = payload["execution"]
            self.tools.add(execution["executionId"])
            if execution["state"] in {"COMPLETED", "FAILED", "CANCELLED"}:
                # Canonical reducer removes the pending-gate map entry keyed by
                # executionId, not unrelated gate identities.
                self.gates.pop(execution["executionId"], None)
        elif kind in {"operator_inquiry", "companion_message"}:
            self.reactive.add(payload["inquiryId"] if kind == "operator_inquiry" else payload["messageId"])
            if kind == "operator_inquiry" and payload.get("operationId"):
                self.operation_questions.add(payload["operationId"])
        elif kind == "operation_update" and payload.get("question"):
            operation_id = payload["operationId"]
            if operation_id not in self.operation_questions:
                self.reactive.add(f"q_{operation_id}")
                self.operation_questions.add(operation_id)
        elif kind == "smart_reply":
            if payload["replies"]:
                self.regions.add("replies")
            else:
                self.regions.discard("replies")
        elif kind in {"summary", "sentiment", "companion_status"}:
            self.regions.add("notices" if kind == "companion_status" else kind)

    def contains(self, target: dict[str, Any]) -> bool:
        surface = target["surface"]
        entity = target.get("entityId")
        if surface in {"transcript", "replies", "sentiment", "summary", "notices"}:
            return entity is None and surface in self.regions
        if not isinstance(entity, str):
            return False
        if surface == "guidance":
            return entity in self.guidance.values()
        if surface == "workflow":
            return entity == self.workflow
        if surface == "gate":
            return entity in self.gates
        if surface == "tools":
            return entity in self.tools
        if surface == "reactive":
            return entity in self.reactive
        return False
