"""Committed conversation events and the current in-memory adapter.

The repository owns sequence allocation and storage. ``EventLog`` is the
compatibility facade used by the current single-operator controller; it only
broadcasts after the repository returns the committed record.

``InMemoryEventRepository`` is intentionally process-local and non-durable.
It keeps tests and the existing standalone host hermetic while a durable
adapter is introduced behind ``EventRepository``.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal, Protocol

from companion_gateway.events.models import CompanionEvent, CompanionEventPayload

REPLAY_PAGE_LIMIT = 200
EventAudience = Literal["caller", "agent"]


class EventReplayGap(ValueError):
    """The requested cursor is ahead of the committed event log."""


@dataclass(frozen=True, slots=True)
class StoredEventRecord:
    """A committed envelope plus server-only audience metadata.

    ``visible_to=None`` means unrestricted. That is the compatibility default
    for the standalone presenter and prevents old append callers from silently
    producing invisible events.
    """

    envelope: CompanionEvent
    visible_to: frozenset[EventAudience] | None = None

    @property
    def conversation_id(self) -> str:
        return self.envelope.conversation_id

    @property
    def sequence(self) -> int:
        return self.envelope.sequence


@dataclass(frozen=True, slots=True)
class ReplayPage:
    records: tuple[StoredEventRecord, ...]
    latest_sequence: int
    next_sequence: int
    replay_complete: bool


class EventRepository(Protocol):
    """Small persistence seam required by replay and live delivery.

    ``append`` must allocate the next per-conversation sequence and commit the
    record atomically. ``replay_page`` returns at most ``limit`` consecutive
    stored records, without applying audience policy.
    """

    @property
    def conversation_id(self) -> str: ...

    @property
    def latest_sequence(self) -> int: ...

    def append(
        self,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord: ...

    def replay_page(self, *, after_sequence: int, limit: int) -> ReplayPage: ...


class CommittedEventPublisher(Protocol):
    def publish(self, record: StoredEventRecord) -> None: ...


class InMemoryEventRepository:
    """Thread-safe, process-local event repository for tests and demo mode."""

    def __init__(self, conversation_id: str) -> None:
        self._conversation_id = conversation_id
        self._records: list[StoredEventRecord] = []
        self._lock = threading.RLock()

    @property
    def conversation_id(self) -> str:
        return self._conversation_id

    @property
    def latest_sequence(self) -> int:
        with self._lock:
            return self._records[-1].sequence if self._records else 0

    def append(
        self,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord:
        with self._lock:
            sequence = self._records[-1].sequence + 1 if self._records else 1
            envelope = CompanionEvent(
                event_id=f"evt_{sequence:06d}",
                conversation_id=self.conversation_id,
                sequence=sequence,
                occurred_at=datetime.now(tz=UTC),
                kind=kind,
                payload=payload,
            )
            record = StoredEventRecord(envelope=envelope, visible_to=visible_to)
            self._records.append(record)
            return record

    def replay_page(self, *, after_sequence: int, limit: int) -> ReplayPage:
        if after_sequence < 0:
            raise ValueError("after_sequence must be nonnegative")
        if not 1 <= limit <= REPLAY_PAGE_LIMIT:
            raise ValueError(f"limit must be between 1 and {REPLAY_PAGE_LIMIT}")
        with self._lock:
            latest = self._records[-1].sequence if self._records else 0
            if after_sequence > latest:
                raise EventReplayGap("replay cursor is ahead of the event log")
            read_through = min(latest, after_sequence + limit)
            records = tuple(
                record for record in self._records if after_sequence < record.sequence <= read_through
            )
            return ReplayPage(
                records=records,
                latest_sequence=latest,
                next_sequence=read_through,
                replay_complete=read_through >= latest,
            )


class EventLog:
    """Compatibility facade over one repository and committed broadcaster."""

    def __init__(
        self,
        conversation_id: str,
        *,
        repository: EventRepository | None = None,
        broadcaster: CommittedEventPublisher | None = None,
    ) -> None:
        self.conversation_id = conversation_id
        self.repository = repository or InMemoryEventRepository(conversation_id)
        if self.repository.conversation_id != conversation_id:
            raise ValueError("repository conversation does not match event log")
        if broadcaster is None:
            # Local import avoids a store -> stream -> store import cycle while
            # preserving ``EventLog(conversation_id)`` for existing callers.
            from companion_gateway.events.stream import CallEventBroadcaster

            broadcaster = CallEventBroadcaster()
        self.broadcaster = broadcaster

    @property
    def latest_sequence(self) -> int:
        return self.repository.latest_sequence

    def append(
        self,
        kind: str,
        payload: CompanionEventPayload,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord:
        record = self.repository.append(kind, payload, visible_to=visible_to)
        self.broadcaster.publish(record)
        return record

    def replay(self, after_sequence: int = 0) -> list[CompanionEvent]:
        """Return all envelopes after a cursor for existing standalone callers."""

        envelopes: list[CompanionEvent] = []
        cursor = after_sequence
        while True:
            page = self.replay_page(after_sequence=cursor)
            envelopes.extend(record.envelope for record in page.records)
            cursor = max(cursor, page.next_sequence)
            if page.replay_complete:
                return envelopes

    def replay_page(
        self,
        *,
        after_sequence: int,
        limit: int = REPLAY_PAGE_LIMIT,
    ) -> ReplayPage:
        return self.repository.replay_page(after_sequence=after_sequence, limit=limit)
