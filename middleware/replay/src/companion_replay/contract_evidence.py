"""Pinned source-contract admission, separate from captured recording evidence."""

import re
from pathlib import Path, PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

SUPPORTED_FIELDS = {
    "authored-tool-display": {"tool.inputs", "tool.resultPreview", "tool.risk", "tool.name"},
    "guidance-details": {"guidance.cites", "guidance.asks"},
    "reactive": {"ask", "answer", "cites"},
    "reactive-tools": {"ask", "answer", "tool"},
    "workflow-progression": {"checklist.step", "checklist.state", "checklist.collect"},
    "blackboard": {"chips"},
    "smart-replies": {"smartReplies"},
    "sentiment": {"sentiment"},
    "notices": {"statuses"},
    "tool-failure": {"tool.error", "tool.retryable", "tool.state"},
}
EXPECTED_ORIGINS = {
    "authored-tool-display": "kit-owned",
    "guidance-details": "module-contract",
    "reactive": "kit-owned",
    "reactive-tools": "kit-owned",
    "workflow-progression": "gateway-owned",
    "blackboard": "kit-owned",
    "smart-replies": "kit-owned",
    "sentiment": "kit-owned",
    "notices": "kit-owned",
    "tool-failure": "module-contract",
}
REQUIRED_CLASSES = {
    "authored-tool-display": {"owned-contract"},
    "guidance-details": {"module-live-probe", "module-bundle"},
    "reactive": {"module-live-probe", "module-bundle", "owned-contract"},
    "reactive-tools": {"module-live-probe", "provider-probe", "owned-contract"},
    "workflow-progression": {"module-live-probe", "owned-contract"},
    "blackboard": {"owned-contract"},
    "smart-replies": {"owned-contract"},
    "sentiment": {"owned-contract"},
    "notices": {"owned-contract"},
    "tool-failure": {"module-live-probe", "provider-probe"},
}


class EvidenceModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra="forbid", strict=True)


class ContractSource(EvidenceModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    evidence_class: Literal["module-live-probe", "module-bundle", "owned-contract", "provider-probe"]
    evidence_file: str
    source_file: str
    source_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    selectors: list[str] = Field(min_length=1, max_length=30)


class ContractShape(EvidenceModel):
    id: str
    origin: Literal["module-contract", "kit-owned", "gateway-owned"]
    source_ids: list[str] = Field(min_length=1)
    allowed_fields: list[str] = Field(min_length=1)


def validate_contract_sources(
    root: Path, sources: list[ContractSource], shapes: list[ContractShape]
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    from hashlib import sha256

    known: set[str] = set()
    for source in sources:
        if source.id in known:
            raise ValueError("contract evidence: duplicate source ID")
        known.add(source.id)
        for name in (source.source_file, source.evidence_file):
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or re.search(r"[:\\]", name):
                raise ValueError("contract evidence: unsafe source path")
        evidence = (root / source.evidence_file).resolve()
        if not evidence.is_relative_to(root.resolve()):
            raise ValueError("contract evidence: unsafe source symlink")
        raw = evidence.read_bytes()
        if sha256(raw).hexdigest() != source.source_sha256:
            raise ValueError(f"contract evidence {source.id}: source checksum mismatch")
        text = raw.decode("utf-8")
        if any(not selector.strip() or selector not in text for selector in source.selectors):
            raise ValueError(f"contract evidence {source.id}: source selector is absent")
    admissions: dict[str, tuple[str, ...]] = {}
    classes = {source.id: source.evidence_class for source in sources}
    for shape in shapes:
        if shape.id in admissions or shape.id not in SUPPORTED_FIELDS:
            raise ValueError("contract evidence: duplicate or unsupported mapping")
        if not set(shape.source_ids) <= known:
            raise ValueError(f"contract evidence {shape.id}: unresolved source reference")
        if shape.origin != EXPECTED_ORIGINS[shape.id]:
            raise ValueError(f"contract evidence {shape.id}: origin disagrees with implemented mapping")
        if not REQUIRED_CLASSES[shape.id] <= {classes[source] for source in shape.source_ids}:
            raise ValueError(f"contract evidence {shape.id}: required evidence classes are missing")
        if set(shape.allowed_fields) != SUPPORTED_FIELDS[shape.id]:
            raise ValueError(f"contract evidence {shape.id}: fields disagree with implemented mapping")
        admissions[shape.id] = tuple(sorted(shape.allowed_fields))
    used = {source_id for shape in shapes for source_id in shape.source_ids}
    if used != known:
        raise ValueError("contract evidence: every pinned source must be used")
    return tuple(sorted(admissions.items()))
