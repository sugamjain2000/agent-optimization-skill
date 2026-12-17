"""Separate admission of captured shapes and pinned source-owned contracts.

Both paths use explicit compiler mappings. Contract evidence never becomes a
fabricated capture, and capture import remains governed by original byte hash.
"""

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from companion_replay.contract import CanonicalContract
from companion_replay.contract_evidence import ContractShape, ContractSource, validate_contract_sources

ORIGINS = {
    "transcript": "provider",
    "guidance": "provider",
    "summary": "provider",
    "workflow-start": "gateway",
    "confirmed-tool": "gateway",
    "readonly-tool": "provider",
}

FRAME_FIELDS = {
    "transcript": ["caller", "agent"],
    "guidance": ["guidance"],
    "summary": ["summary"],
    "workflow-start": ["checklist"],
    "confirmed-tool": ["tool"],
    "readonly-tool": ["tool"],
}


class CatalogShape(BaseModel):
    """Closed admission metadata, separate from authored customer frames."""

    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", strict=True)
    id: str
    origin: Literal["provider", "gateway"]
    frame_fields: list[str]
    evidence_file: str
    source_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    source_recording: str
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    sequences: list[int] = Field(min_length=1)
    allowed_fields: list[str]
    fixed_values: dict[str, str | int | float | bool | None]
    substitutions: list[str]
    pattern: str | None = None
    state_transitions: list[list[str]] | None = None
    safe_input_keys: list[str] | None = None
    safe_result_keys: list[str] | None = None
    masking: Literal["preserve-observed"] | None = None
    attached_guidance: bool | None = None


class CatalogManifest(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", strict=True)
    schema_version: Literal[1]
    shapes: list[CatalogShape] = Field(min_length=1, max_length=100)
    contract_sources: list[ContractSource] = Field(default_factory=list, max_length=100)
    contract_shapes: list[ContractShape] = Field(default_factory=list, max_length=100)


def canonical_json(value: object) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def validate_relative_path(value: str) -> None:
    path = PurePosixPath(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value or ":" in value:
        raise ValueError(f"unsafe evidence source path: {value!r}")


@dataclass(frozen=True)
class ShapeCatalog:
    """Immutable validated selections; revision includes metadata and actual bytes.

    ``from_recording`` supports a bounded admission review of one recording. It
    does not infer admission from DTO type membership, a catalog flag, or prose.
    ``load_catalog`` admits the source-owned catalog after verifying its bytes.
    """

    revision: str
    source_commit: str
    source_recording: str
    selections: tuple[tuple[str, tuple[str, ...]], ...]
    field_admissions: tuple[tuple[str, tuple[str, ...]], ...]
    source_sha256: str
    contract_admissions: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def require_contract(self, shape: str) -> None:
        if shape not in dict(self.contract_admissions):
            raise ValueError(f"{shape}: pinned contract evidence has not been admitted")

    @classmethod
    def from_recording(
        cls,
        recording: bytes,
        *,
        contract: CanonicalContract,
        source_commit: str,
        source_recording: str,
        admissions: dict[str, list[int]],
    ) -> "ShapeCatalog":
        if not re.fullmatch(r"[0-9a-f]{40}", source_commit):
            raise ValueError("shape evidence sourceCommit must be a full Git commit")
        validate_relative_path(source_recording)
        parsed = contract.recording_type.model_validate_json(recording).model_dump(mode="json", by_alias=True)
        events = parsed["events"]
        sequences = [event["sequence"] for event in events]
        ids = [event["eventId"] for event in events]
        if sequences != sorted(set(sequences)) or len(ids) != len(set(ids)):
            raise ValueError("shape evidence needs unique IDs and strictly increasing sequences")
        if len({event["conversationId"] for event in events}) != 1:
            raise ValueError("shape evidence must contain one conversation")
        by_sequence = {event["sequence"]: event["payload"] for event in events}
        selections = []
        for shape, selected in sorted(admissions.items()):
            if shape not in ORIGINS:
                raise ValueError(f"shape {shape!r} has no implemented evidence mapping")
            if not selected or selected != sorted(set(selected)):
                raise ValueError(f"shape {shape}: evidence sequences must be nonempty, unique and ordered")
            try:
                payloads = [by_sequence[sequence] for sequence in selected]
            except KeyError as error:
                raise ValueError(f"shape {shape}: evidence sequence {error.args[0]} missing") from error
            _validate_shape(shape, payloads)
            selections.append((shape, tuple(canonical_json(payload) for payload in payloads)))
        revision = sha256(
            recording
            + canonical_json(
                {
                    "sourceCommit": source_commit,
                    "sourceRecording": source_recording,
                    "admissions": admissions,
                    "origins": ORIGINS,
                }
            ).encode()
        ).hexdigest()
        return cls(
            revision,
            source_commit,
            source_recording,
            tuple(selections),
            tuple((name, tuple(_supported_fields(name))) for name, _ in selections),
            sha256(recording).hexdigest(),
        )

    def require(self, shape: str) -> list[dict[str, Any]]:
        for name, payloads in self.selections:
            if name == shape:
                return [json.loads(payload) for payload in payloads]
        raise ValueError(f"{shape}: recording evidence has not been admitted")

    def require_fields(self, shape: str, fields: set[str]) -> None:
        self.require(shape)
        allowed = dict(self.field_admissions)[shape]
        if unsupported := fields - set(allowed):
            raise ValueError(f"{shape}: fields {sorted(unsupported)} have no admitted recording evidence")


def _supported_fields(shape: str) -> list[str]:
    if shape == "guidance":
        return [
            "guidance.title",
            "guidance.action",
            "guidance.reply",
            "guidance.steps",
            "guidance.when",
        ]
    if shape in {"confirmed-tool", "readonly-tool"}:
        fields = [
            "tool.ref",
            "tool.pattern",
            "tool.name",
            "tool.label",
            "tool.state",
            "tool.description",
            "tool.inputs",
        ]
        return fields + (["tool.result"] if shape == "confirmed-tool" else [])
    if shape == "summary":
        return ["summary.sections"]
    if shape == "workflow-start":
        return ["checklist.step", "checklist.state", "checklist.collect"]
    return FRAME_FIELDS[shape]


def load_catalog(path: Path, *, contract: CanonicalContract) -> ShapeCatalog:
    """Read a checked-in catalog and verify checksums, provenance and behavior.

    The initial catalog deliberately admits one reviewed capture. Multiple
    capture merging is deferred until another structure has live evidence.
    Every evidence path must stay beneath the catalog, including symlinks.
    """
    raw = path.read_bytes()
    manifest = CatalogManifest.model_validate_json(raw)
    root = path.parent.resolve()
    contract_admissions = validate_contract_sources(root, manifest.contract_sources, manifest.contract_shapes)
    selections: list[tuple[str, tuple[str, ...]]] = []
    field_admissions: list[tuple[str, tuple[str, ...]]] = []
    provenance: set[tuple[str, str, str]] = set()
    revisions = []
    seen: set[str] = set()
    for entry in manifest.shapes:
        if entry.id in seen:
            raise ValueError(f"catalog shape {entry.id}: duplicate ID")
        seen.add(entry.id)
        if entry.id not in ORIGINS or entry.origin != ORIGINS[entry.id]:
            raise ValueError(f"catalog shape {entry.id}: unsupported shape or incorrect origin")
        if entry.frame_fields != FRAME_FIELDS[entry.id]:
            raise ValueError(f"catalog shape {entry.id}: unsupported frameFields")
        validate_relative_path(entry.evidence_file)
        evidence_path = (root / entry.evidence_file).resolve()
        if not evidence_path.is_relative_to(root):
            raise ValueError(f"catalog shape {entry.id}: unsafe evidence path")
        evidence = evidence_path.read_bytes()
        if sha256(evidence).hexdigest() != entry.source_sha256:
            raise ValueError(f"catalog shape {entry.id}: evidence checksum mismatch")
        selected = ShapeCatalog.from_recording(
            evidence,
            contract=contract,
            source_commit=entry.source_commit,
            source_recording=entry.source_recording,
            admissions={entry.id: entry.sequences},
        )
        if not set(entry.allowed_fields) <= set(_supported_fields(entry.id)):
            raise ValueError(f"catalog shape {entry.id}: allowedFields exceed implemented evidence mapping")
        payloads = selected.require(entry.id)
        _validate_metadata(entry, payloads)
        selections.extend(selected.selections)
        field_admissions.append((entry.id, tuple(entry.allowed_fields)))
        provenance.add((entry.source_commit, entry.source_recording, entry.source_sha256))
        revisions.append(selected.revision)
    if len(provenance) != 1:
        raise ValueError("catalog: this compiler slice supports one reviewed source recording")
    commit, recording, source_sha256 = next(iter(provenance))
    revision = sha256(raw + canonical_json(sorted(revisions)).encode()).hexdigest()
    return ShapeCatalog(
        revision,
        commit,
        recording,
        tuple(sorted(selections)),
        tuple(sorted(field_admissions)),
        source_sha256,
        contract_admissions,
    )


def _validate_metadata(entry: CatalogShape, payloads: list[dict[str, Any]]) -> None:
    """Metadata cannot assert a new behavior absent from the selected events."""

    # fixedValues are payload property paths. They describe observations only;
    # compiler mappings remain Python code, with no executable template grammar.
    def lookup(payload: dict[str, Any], path: str) -> object:
        value: object = payload
        for key in path.split("."):
            if not isinstance(value, dict) or key not in value:
                return _MISSING
            value = value[key]
        return value

    for path, expected in entry.fixed_values.items():
        values = [lookup(payload, path) for payload in payloads]
        observed = [value for value in values if value is not _MISSING]
        if not observed or any(value != expected for value in observed):
            raise ValueError(f"catalog shape {entry.id}: fixedValues.{path} disagrees with evidence")
    # Each substituted path must actually exist; a new field cannot be admitted
    # by naming it in metadata. Identities and authored content are generated.
    for path in entry.substitutions:
        if not any(lookup(payload, path) is not _MISSING for payload in payloads):
            raise ValueError(f"catalog shape {entry.id}: substitution {path} is absent from evidence")
    if entry.id in {"readonly-tool", "confirmed-tool"}:
        executions = [payload["execution"] for payload in payloads if payload["type"] == "tool_execution"]
        states = [execution["state"] for execution in executions]
        transitions = [[left, right] for left, right in pairwise(states)]
        input_keys = sorted({key for execution in executions for key in execution["parameterSummary"]})
        result = executions[-1]["resultPreview"]
        result_keys = sorted(json.loads(result)) if result is not None else []
        if (
            entry.pattern != entry.id
            or entry.state_transitions != transitions
            or entry.safe_input_keys != input_keys
            or entry.safe_result_keys != result_keys
            or entry.masking != "preserve-observed"
            or entry.attached_guidance is not True
        ):
            raise ValueError(f"catalog shape {entry.id}: tool metadata disagrees with recorded execution")


_MISSING = object()


def _validate_shape(shape: str, payloads: list[dict[str, Any]]) -> None:
    def require(condition: bool, reason: str) -> None:
        if not condition:
            raise ValueError(f"shape {shape}: evidence does not prove {reason}")

    types = [payload["type"] for payload in payloads]
    if shape == "transcript":
        require(all(kind == "human_message" for kind in types), "human transcript")
        require(
            {item["authorRole"] for item in payloads} == {"end_user", "human_agent"},
            "both transcript speakers",
        )
    elif shape == "guidance":
        require(all(kind == "proactive_guidance" for kind in types), "guidance")
        require(
            all(item.get("suggestedAction", {}).get("state") == "NOT_STARTED" for item in payloads),
            "NOT_STARTED action",
        )
    elif shape == "summary":
        require(types == ["summary"], "one structured summary")
    elif shape == "workflow-start":
        require(types == ["workflow_state"], "initial workflow")
        workflow = payloads[0]["workflow"]
        steps = workflow["steps"]
        require(bool(steps), "workflow steps")
        require(
            workflow["executionState"] == "RUNNING" and workflow["activeStepId"] == steps[0]["stepId"],
            "initial active step",
        )
        require(
            [step["state"] for step in steps] == ["ACTIVE"] + ["NOT_STARTED"] * (len(steps) - 1),
            "initial step states",
        )
        require(
            all(not step["collectedVariables"] for step in steps),
            "empty initial variables",
        )
    elif shape == "readonly-tool":
        require(
            types == ["proactive_guidance", "tool_execution"],
            "attached read-only execution",
        )
        execution = payloads[1]["execution"]
        require(
            execution["state"] == "COMPLETED" and execution["resultPreview"] is None,
            "masked read-only result",
        )
        require(execution in payloads[0]["toolExecutions"], "matching guidance attachment")
    elif shape == "confirmed-tool":
        require(
            types
            == [
                "proactive_guidance",
                "tool_execution",
                "gate_pending",
                "tool_execution",
                "tool_execution",
            ],
            "guidance, pending, gate, running, completed order",
        )
        executions = [payloads[index]["execution"] for index in (1, 3, 4)]
        require(
            [item["state"] for item in executions] == ["NEEDS_CONFIRMATION", "RUNNING", "COMPLETED"],
            "confirmation lifecycle",
        )
        execution_id = executions[0]["executionId"]
        gate = payloads[2]["gate"]
        require(
            all(item["executionId"] == execution_id for item in executions),
            "one execution identity",
        )
        require(
            all(gate[key] == execution_id for key in ("id", "gateId", "executionId"))
            and gate["status"] == "PENDING",
            "matching gate identity",
        )
        require(gate["riskLevel"] is None, "unclassified risk")
        require(
            executions[0] in payloads[0]["toolExecutions"],
            "matching guidance attachment",
        )
        preview = json.loads(executions[-1]["resultPreview"] or "null")
        require(
            isinstance(preview, dict) and preview.get("status") == "preview",
            "bounded preview-only outcome",
        )
        require(
            all(isinstance(value, str) for value in preview.values()),
            "text display projection",
        )
