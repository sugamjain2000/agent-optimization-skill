"""Standalone Agent Assist warm-handoff intake and whisper board.

Accepts upstream virtual-agent or telephony handoff envelopes (``session_start`` /
``POST /api/v1/handoff``), strips inline TTS control tags, scrubs secret-like
fields from arbitrary details, synthesizes bounded whisper notes without quoting
raw caller PII, claims records onto an Agent Assist conversation (optionally
seeding warm handoff via ``DialogflowClient.warm_handoff_to_human_assist``), and
completes/clears records on wrap-up (``end_session``).
"""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from companion_gateway.provider.tts_tags import strip_tts_inline_tags
from companion_gateway.provider.warm_handoff import WarmHandoffTurn, normalize_warm_handoff_turns
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction

UNCLAIMED_TTL_SECONDS = 30 * 60
MAX_REASON_CHARS = 200
DETAILS_MAX_BYTES = 4096
MAX_DEPTH = 3
MAX_KEYS = 40
MAX_ITEMS = 20
MAX_KEY_CHARS = 64
MAX_TEXT_CHARS = 500
NO_AGENT_REASON = "Customer asked for a person"

_SECRET_KEY = re.compile(
    r"password|passwd|passcode|passphrase|secret|token|api[_-]?key|authori[sz]ation|credential|(?<![a-z])ssn(?![a-z])",
    re.IGNORECASE,
)

HandoffSource = Literal["live", "demo"]
HandoffOrigin = Literal["va", "phone", "demo", "external"]
HandoffStatus = Literal["pending", "claimed", "completed", "expired"]


def clean_details(value: Any) -> dict[str, Any]:
    """Return ``value`` as a bounded JSON-safe dict with secret keys scrubbed."""

    cleaned = _clean_object(value, 0) if isinstance(value, Mapping) else {}
    while cleaned and len(json.dumps(cleaned, ensure_ascii=False).encode("utf-8")) > DETAILS_MAX_BYTES:
        cleaned.popitem()
    return cleaned


def _clean_object(value: Mapping[Any, Any], depth: int) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for raw_key, raw in value.items():
        key = " ".join(str(raw_key).split())[:MAX_KEY_CHARS]
        if not key or _SECRET_KEY.search(key) or len(cleaned) >= MAX_KEYS:
            continue
        item = _clean_value(raw, depth + 1)
        if item is not None:
            cleaned[key] = item
    return cleaned


def _clean_value(value: Any, depth: int) -> Any:
    if value is None or isinstance(value, bytes | bytearray):
        return None
    if isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, Mapping):
        return _clean_object(value, depth) if depth <= MAX_DEPTH else None
    if isinstance(value, list | tuple):
        if depth > MAX_DEPTH:
            return None
        items = (_clean_value(item, depth + 1) for item in list(value)[:MAX_ITEMS])
        return [item for item in items if item is not None]
    text = strip_tts_inline_tags(value if isinstance(value, str) else str(value))
    return text if len(text) <= MAX_TEXT_CHARS else text[: MAX_TEXT_CHARS - 1].rstrip() + "…"


def clip_reason(reason: str) -> str:
    text = " ".join(strip_tts_inline_tags(reason).split())
    if not text:
        return NO_AGENT_REASON
    return text if len(text) <= MAX_REASON_CHARS else text[: MAX_REASON_CHARS - 1].rstrip() + "…"


def truncate_whisper_words(summary: str, max_words: int = 55) -> str:
    cleaned = strip_tts_inline_tags(summary).replace("[Virtual Agent Handoff Note]", "").replace("|", "·").strip()
    words = cleaned.split()
    limit = max(10, int(max_words or 55))
    if len(words) <= limit:
        return " ".join(words)
    clipped = " ".join(words[:limit]).rstrip(",;:")
    return clipped if clipped.endswith(".") else f"{clipped}."


def synthesize_handoff_whisper(
    *,
    customer_id: str | None,
    customer_name: str | None,
    verified: bool,
    reason: str,
    summary: str,
    max_words: int = 55,
) -> tuple[str | None, str | None, bool, str, str]:
    """Build customer-neutral whisper summary fields without quoting caller PII."""

    effective_reason = clip_reason(reason or NO_AGENT_REASON)
    if summary.strip():
        note = truncate_whisper_words(summary, max_words=max_words)
    elif verified and customer_name and customer_id:
        note = truncate_whisper_words(
            f"{customer_name} ({customer_id}) is identity verified. "
            "Upstream virtual agent completed initial intake and verified account records. "
            "Greet the customer by name without re-verifying and assist with their escalated request.",
            max_words=max_words,
        )
    elif customer_name and customer_id:
        note = truncate_whisper_words(
            f"Caller identified as {customer_name} ({customer_id}), but identity verification is incomplete. "
            "Please complete standard verification before disclosing account details.",
            max_words=max_words,
        )
    else:
        note = truncate_whisper_words(
            "Unverified caller requested transfer to a live agent. "
            "Please verify caller identity before accessing account records.",
            max_words=max_words,
        )
    return (
        customer_id if verified else None,
        customer_name if verified else None,
        verified,
        effective_reason,
        note,
    )


class HandoffRecord(BaseModel):
    """Durable handoff card displayed in the Agent Desktop whisper banner."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: f"hoff_{uuid.uuid4().hex[:12]}")
    source: HandoffSource = "live"
    origin: HandoffOrigin = "va"
    status: HandoffStatus = "pending"
    reason: str = NO_AGENT_REASON
    summary: str = ""
    customer_id: str | None = None
    customer_name: str | None = None
    verified: bool = False
    recorded_at: float = Field(default_factory=time.time)
    claimed_at: float | None = None
    completed_at: float | None = None
    upstream_session_id: str | None = None
    conversation_id: str | None = None
    va_turns: list[dict[str, str]] = Field(default_factory=list)
    context_references: dict[str, str] = Field(default_factory=dict)
    details: dict[str, Any] = Field(default_factory=dict)

    @field_validator("details", mode="before")
    @classmethod
    def _validate_details(cls, value: Any) -> dict[str, Any]:
        return clean_details(value)

    def to_whisper_payload(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": self.source,
            "origin": self.origin,
            "status": self.status,
            "reason": self.reason,
            "summary": self.summary,
            "customerId": self.customer_id,
            "customerName": self.customer_name,
            "verified": self.verified,
            "recordedAt": self.recorded_at,
            "claimedAt": self.claimed_at,
            "completedAt": self.completed_at,
            "upstreamSessionId": self.upstream_session_id,
            "conversationId": self.conversation_id,
            "turnCount": len(self.va_turns),
            "details": dict(self.details),
        }


class HandoffBoard:
    """Durable standalone Agent Assist handoff board backed by ``DocumentBackend``."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str = "demo-console",
        clock: Callable[[], float] = time.time,
        ttl_seconds: float = UNCLAIMED_TTL_SECONDS,
    ) -> None:
        self._backend = backend
        self._collection = f"namespaces/{namespace}/handoffs"
        self._clock = clock
        self._ttl_seconds = ttl_seconds

    def _doc_path(self, handoff_id: str) -> str:
        return f"{self._collection}/{handoff_id}"

    def is_fresh(self, record: HandoffRecord, *, now: float | None = None) -> bool:
        ts = self._clock() if now is None else now
        return (ts - record.recorded_at) < self._ttl_seconds

    def enqueue(
        self,
        *,
        handoff_id: str | None = None,
        source: HandoffSource = "live",
        origin: HandoffOrigin = "va",
        reason: str = "",
        summary: str = "",
        customer_id: str | None = None,
        customer_name: str | None = None,
        verified: bool = False,
        upstream_session_id: str | None = None,
        va_turns: Sequence[WarmHandoffTurn | Mapping[str, Any]] = (),
        context_references: Mapping[str, Any] | None = None,
        details: Mapping[str, Any] | None = None,
        max_words: int = 55,
    ) -> HandoffRecord:
        normalized_turns = normalize_warm_handoff_turns(va_turns)
        serialized_turns: list[dict[str, str]] = []
        for turn in normalized_turns:
            entry: dict[str, str] = {
                "role": turn.role,
                "text": turn.text,
                "language_code": turn.language_code,
            }
            if turn.timestamp:
                entry["timestamp"] = turn.timestamp
            serialized_turns.append(entry)
        safe_refs: dict[str, str] = {}
        if context_references:
            for k, v in context_references.items():
                key = str(k).strip()[:64]
                if key and not _SECRET_KEY.search(key) and v is not None:
                    safe_refs[key] = strip_tts_inline_tags(str(v))[:MAX_TEXT_CHARS]

        eff_cid, eff_cname, eff_verified, eff_reason, eff_summary = synthesize_handoff_whisper(
            customer_id=customer_id.strip() if customer_id else None,
            customer_name=customer_name.strip() if customer_name else None,
            verified=bool(verified),
            reason=reason,
            summary=summary,
            max_words=max_words,
        )
        record = HandoffRecord(
            id=handoff_id or f"hoff_{uuid.uuid4().hex[:12]}",
            source=source,
            origin=origin,
            status="pending",
            reason=eff_reason,
            summary=eff_summary,
            customer_id=eff_cid,
            customer_name=eff_cname,
            verified=eff_verified,
            recorded_at=self._clock(),
            upstream_session_id=upstream_session_id,
            va_turns=serialized_turns,
            context_references=safe_refs,
            details=clean_details(details or {}),
        )
        self._backend.set(self._doc_path(record.id), record.model_dump(mode="json"))
        return record

    def get(self, handoff_id: str) -> HandoffRecord | None:
        raw = self._backend.get(self._doc_path(handoff_id))
        if raw is None:
            return None
        record = HandoffRecord.model_validate(raw)
        if record.status == "pending" and not self.is_fresh(record):
            return record.model_copy(update={"status": "expired"})
        return record

    def list_handoffs(
        self,
        *,
        include_completed: bool = False,
        conversation_id: str | None = None,
    ) -> list[HandoffRecord]:
        now = self._clock()
        docs = self._backend.list_collection(self._collection, limit=100)
        records: list[HandoffRecord] = []
        for raw in docs:
            record = HandoffRecord.model_validate(raw)
            if record.status == "pending" and not self.is_fresh(record, now=now):
                continue
            if not include_completed and record.status in {"completed", "expired"}:
                continue
            if conversation_id is not None and record.conversation_id not in {None, conversation_id}:
                continue
            records.append(record)
        records.sort(key=lambda r: r.recorded_at, reverse=True)
        return records

    def claim(self, handoff_id: str, *, conversation_id: str) -> HandoffRecord | None:
        now = self._clock()
        path = self._doc_path(handoff_id)

        def _tx(tx: DocumentTransaction) -> HandoffRecord | None:
            raw = tx.get(path)
            if raw is None:
                return None
            record = HandoffRecord.model_validate(raw)
            if record.status in {"completed", "expired"}:
                return None
            if record.status == "pending" and not self.is_fresh(record, now=now):
                expired = record.model_copy(update={"status": "expired"})
                tx.set(path, expired.model_dump(mode="json"))
                return None
            if record.conversation_id not in {None, conversation_id}:
                return None
            claimed = record.model_copy(
                update={
                    "status": "claimed",
                    "conversation_id": conversation_id,
                    "claimed_at": record.claimed_at or now,
                }
            )
            tx.set(path, cast_document(claimed))
            return claimed

        return self._backend.run_transaction(_tx)

    def complete(self, handoff_id: str) -> HandoffRecord | None:
        now = self._clock()
        path = self._doc_path(handoff_id)

        def _tx(tx: DocumentTransaction) -> HandoffRecord | None:
            raw = tx.get(path)
            if raw is None:
                return None
            record = HandoffRecord.model_validate(raw)
            completed = record.model_copy(
                update={
                    "status": "completed",
                    "completed_at": record.completed_at or now,
                }
            )
            tx.set(path, cast_document(completed))
            return completed

        return self._backend.run_transaction(_tx)

    def complete_for_conversation(self, conversation_id: str) -> int:
        active = self.list_handoffs(include_completed=False, conversation_id=conversation_id)
        count = 0
        for item in active:
            if item.conversation_id == conversation_id and self.complete(item.id) is not None:
                count += 1
        return count


def cast_document(record: HandoffRecord) -> Document:
    return record.model_dump(mode="json")
