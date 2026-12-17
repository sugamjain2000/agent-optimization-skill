"""Firestore-backed implementation of the accepted event repository seam."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from pydantic import ValidationError

from companion_gateway.events.models import CompanionEvent, CompanionEventPayload
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction
from companion_gateway.runtime.store import (
    REPLAY_PAGE_LIMIT,
    EventAudience,
    EventReplayGap,
    ReplayPage,
    StoredEventRecord,
)

_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_EVENT_STATE_SCHEMA = "runtime_event_state_v1"
_EVENT_RECORD_SCHEMA = "runtime_event_record_v1"
_EVENT_APPEND_BATCH_LIMIT = 200

Clock = Callable[[], datetime]
EventIdFactory = Callable[[str, int], str]


@dataclass(frozen=True, slots=True)
class EventAppend:
    """One validated event request in a composed atomic append."""

    kind: str
    payload: CompanionEventPayload
    visible_to: frozenset[EventAudience] | None = None


def _default_clock() -> datetime:
    return datetime.now(tz=UTC)


def _default_event_id(conversation_id: str, sequence: int) -> str:
    del conversation_id
    return f"evt_{sequence:08d}"


def _safe_segment(value: str) -> str:
    if value in {".", ".."} or _SAFE_SEGMENT.fullmatch(value) is None:
        raise ValueError("identifier must be a safe path segment of at most 128 characters")
    return value


class FirestoreEventRepository:
    """Durable records for one namespace and one opaque conversation."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        conversation_id: str,
        clock: Clock = _default_clock,
        event_id_factory: EventIdFactory = _default_event_id,
    ) -> None:
        self._backend = backend
        self._namespace = _safe_segment(namespace)
        self._conversation_id = _safe_segment(conversation_id)
        self._clock = clock
        self._event_id_factory = event_id_factory
        self._root = f"namespaces/{self._namespace}/conversations/{self._conversation_id}"

    @property
    def conversation_id(self) -> str:
        return self._conversation_id

    @property
    def latest_sequence(self) -> int:
        return self._read_latest(self._backend.get(self._state_path))

    def latest_sequence_in_transaction(self, transaction: DocumentTransaction) -> int:
        """Read the cursor inside a composing caller's atomic read phase."""

        return self._read_latest(transaction.get(self._state_path))

    def record_in_transaction(
        self,
        transaction: DocumentTransaction,
        sequence: int,
    ) -> StoredEventRecord:
        """Read one exact record while a composing transaction is still read-only."""

        if sequence < 1:
            raise ValueError("event sequence must be positive")
        return self._read_record(transaction.get(self._event_path(sequence)), sequence)

    @property
    def _state_path(self) -> str:
        return f"{self._root}/runtime/event_sequence"

    def _event_path(self, sequence: int) -> str:
        return f"{self._root}/events/{sequence:020d}"

    def append(
        self,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord:
        return self._backend.run_transaction(
            lambda transaction: self.append_in_transaction(
                transaction,
                kind,
                payload,
                visible_to=visible_to,
            )
        )

    def append_in_transaction(
        self,
        transaction: DocumentTransaction,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord:
        """Append within a caller-owned transaction without nesting one.

        Callers must complete their own read phase before invoking this method,
        then may add related writes after it returns.
        """

        return self.append_many_in_transaction(
            transaction,
            (EventAppend(kind, payload, visible_to),),
        )[0]

    def append_many_in_transaction(
        self,
        transaction: DocumentTransaction,
        events: Sequence[EventAppend],
    ) -> tuple[StoredEventRecord, ...]:
        """Append a bounded contiguous event batch in one existing transaction."""

        pending = tuple(events)
        if not 1 <= len(pending) <= _EVENT_APPEND_BATCH_LIMIT:
            raise ValueError(f"event batch must contain between 1 and {_EVENT_APPEND_BATCH_LIMIT} entries")
        latest = self._read_latest(transaction.get(self._state_path))
        built = tuple(
            self._build_record(
                latest + offset,
                event.kind,
                event.payload,
                visible_to=event.visible_to,
            )
            for offset, event in enumerate(pending, start=1)
        )
        for record, stored in built:
            transaction.set(self._event_path(record.sequence), stored)
        final_sequence = latest + len(built)
        transaction.set(
            self._state_path,
            {
                "schema_version": _EVENT_STATE_SCHEMA,
                "conversation_id": self.conversation_id,
                "latest_sequence": final_sequence,
            },
        )
        return tuple(record for record, _stored in built)

    def replay_page(self, *, after_sequence: int, limit: int) -> ReplayPage:
        if after_sequence < 0:
            raise ValueError("after_sequence must be nonnegative")
        if not 1 <= limit <= REPLAY_PAGE_LIMIT:
            raise ValueError(f"limit must be between 1 and {REPLAY_PAGE_LIMIT}")

        def replay(transaction: DocumentTransaction) -> ReplayPage:
            latest = self._read_latest(transaction.get(self._state_path))
            if after_sequence > latest:
                raise EventReplayGap("replay cursor is ahead of the event log")
            read_through = min(latest, after_sequence + limit)
            records = tuple(
                self._read_record(transaction.get(self._event_path(sequence)), sequence)
                for sequence in range(after_sequence + 1, read_through + 1)
            )
            return ReplayPage(
                records=records,
                latest_sequence=latest,
                next_sequence=read_through,
                replay_complete=read_through >= latest,
            )

        return self._backend.run_transaction(replay)

    def _build_record(
        self,
        sequence: int,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None,
    ) -> tuple[StoredEventRecord, Document]:
        if visible_to is not None and not visible_to.issubset({"caller", "agent"}):
            raise ValueError("event audience is invalid")
        occurred_at = self._clock()
        if occurred_at.tzinfo is None or occurred_at.utcoffset() is None:
            raise ValueError("event timestamp must include a timezone")
        envelope = CompanionEvent(
            event_id=self._event_id_factory(self.conversation_id, sequence),
            conversation_id=self.conversation_id,
            sequence=sequence,
            occurred_at=occurred_at,
            kind=kind,
            payload=payload,
        )
        record = StoredEventRecord(envelope=envelope, visible_to=visible_to)
        stored: Document = {
            "schema_version": _EVENT_RECORD_SCHEMA,
            "envelope": envelope.model_dump(mode="json", by_alias=False),
            "visible_to": sorted(visible_to) if visible_to is not None else None,
        }
        return record, stored

    def _read_latest(self, value: Document | None) -> int:
        if value is None:
            return 0
        latest = value.get("latest_sequence")
        if (
            value.get("schema_version") != _EVENT_STATE_SCHEMA
            or value.get("conversation_id") != self.conversation_id
            or isinstance(latest, bool)
            or not isinstance(latest, int)
            or latest < 0
        ):
            raise EventReplayGap("event sequence state is incompatible")
        return latest

    def _read_record(
        self,
        value: Document | None,
        expected_sequence: int,
    ) -> StoredEventRecord:
        if value is None or value.get("schema_version") != _EVENT_RECORD_SCHEMA:
            raise EventReplayGap("conversation history is incomplete")
        envelope_value = value.get("envelope")
        audience_value = value.get("visible_to")
        try:
            envelope = CompanionEvent.model_validate(envelope_value)
        except (ValidationError, TypeError) as error:
            raise EventReplayGap("conversation history is incompatible") from error
        if envelope.conversation_id != self.conversation_id or envelope.sequence != expected_sequence:
            raise EventReplayGap("conversation history is incompatible")
        if audience_value is None:
            audience = None
        elif (
            isinstance(audience_value, list)
            and all(isinstance(item, str) and item in {"caller", "agent"} for item in audience_value)
            and len(audience_value) == len(set(cast(list[str], audience_value)))
        ):
            audience = frozenset(cast(list[EventAudience], audience_value))
        else:
            raise EventReplayGap("conversation history is incompatible")
        return StoredEventRecord(envelope=envelope, visible_to=audience)
