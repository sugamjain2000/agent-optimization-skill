"""Bounded replay-to-live delivery for committed conversation events."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Literal, Protocol

from companion_gateway.runtime.store import REPLAY_PAGE_LIMIT, EventLog, ReplayPage, StoredEventRecord

SUBSCRIBER_QUEUE_LIMIT = 256
HEARTBEAT_SECONDS = 15.0
StreamAudience = Literal["caller", "agent", "unrestricted"]


class LaggingSubscriber(RuntimeError):
    """The subscriber must reconnect and replay from its applied cursor."""


class StreamAccessRevoked(RuntimeError):
    """Active stream authority no longer permits access."""


@dataclass(frozen=True, slots=True)
class StreamGrant:
    """Current server-derived audience for an authorized stream."""

    audience: StreamAudience = "unrestricted"


class StreamAuthority(Protocol):
    async def authorize(self, conversation_id: str) -> StreamGrant: ...


class _Subscription:
    __slots__ = ("conversation_id", "loop", "queue", "lagging")

    def __init__(self, conversation_id: str, loop: asyncio.AbstractEventLoop) -> None:
        self.conversation_id = conversation_id
        self.loop = loop
        self.queue: asyncio.Queue[StoredEventRecord | None] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_LIMIT)
        self.lagging = False

    def offer(self, record: StoredEventRecord) -> None:
        if self.lagging:
            return
        try:
            self.queue.put_nowait(record)
        except asyncio.QueueFull:
            self.lagging = True
            # Replace one queued record with a sentinel so the blocked reader
            # wakes and reconnects instead of retaining an unbounded backlog.
            try:
                self.queue.get_nowait()
            except asyncio.QueueEmpty:  # pragma: no cover - defensive
                pass
            self.queue.put_nowait(None)


class CallEventBroadcaster:
    """In-process delivery of records that have already committed."""

    def __init__(self) -> None:
        self._subscriptions: dict[str, set[_Subscription]] = {}
        self._listeners: list[Callable[[StoredEventRecord], None]] = []

    def add_listener(self, listener: Callable[[StoredEventRecord], None]) -> None:
        self._listeners.append(listener)

    def publish(self, record: StoredEventRecord) -> None:
        for subscription in tuple(self._subscriptions.get(record.conversation_id, ())):
            self._deliver(subscription, record)
        for listener in tuple(self._listeners):
            try:
                listener(record)
            except Exception:
                pass

    @staticmethod
    def _deliver(subscription: _Subscription, record: StoredEventRecord) -> None:
        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None
        if running_loop is subscription.loop:
            subscription.offer(record)
            return
        try:
            subscription.loop.call_soon_threadsafe(subscription.offer, record)
        except RuntimeError:  # pragma: no cover - subscriber loop closed
            pass

    @asynccontextmanager
    async def subscribe(self, conversation_id: str) -> AsyncIterator[_Subscription]:
        subscription = _Subscription(conversation_id, asyncio.get_running_loop())
        self._subscriptions.setdefault(conversation_id, set()).add(subscription)
        try:
            yield subscription
        finally:
            holders = self._subscriptions.get(conversation_id)
            if holders is not None:
                holders.discard(subscription)
                if not holders:
                    self._subscriptions.pop(conversation_id, None)

    @staticmethod
    async def next_event(
        subscription: _Subscription,
        *,
        timeout: float,
    ) -> StoredEventRecord | None:
        if subscription.lagging:
            raise LaggingSubscriber("stream subscriber fell behind")
        try:
            record = await asyncio.wait_for(subscription.queue.get(), timeout)
        except TimeoutError:
            return None
        if record is None:
            raise LaggingSubscriber("stream subscriber fell behind")
        return record

    def subscriber_count(self, conversation_id: str) -> int:
        return len(self._subscriptions.get(conversation_id, ()))


async def authorize_stream(
    authority: StreamAuthority | None,
    conversation_id: str,
) -> StreamGrant:
    """Perform one authority check."""

    if authority is None:
        return StreamGrant()
    return await authority.authorize(conversation_id)


async def open_event_stream(
    log: EventLog,
    *,
    after_sequence: int,
    authority: StreamAuthority | None = None,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> AsyncGenerator[bytes]:
    """Authorize before the HTTP layer commits an SSE 200 response."""

    await authorize_stream(authority, log.conversation_id)
    # Validate the cursor before returning an iterator. This read is not the
    # replay: the real stream still subscribes before its first replay page.
    log.replay_page(after_sequence=after_sequence, limit=1)
    return stream_event_frames(
        log,
        after_sequence=after_sequence,
        authority=authority,
        heartbeat_seconds=heartbeat_seconds,
    )


def is_event_visible(record: StoredEventRecord, grant: StreamGrant) -> bool:
    """Apply the one browser audience predicate shared by replay and SSE."""

    return (
        record.visible_to is None or grant.audience == "unrestricted" or grant.audience in record.visible_to
    )


def replay_visible_page(
    log: EventLog,
    *,
    after_sequence: int,
    limit: int,
    grant: StreamGrant,
) -> ReplayPage:
    """Filter envelopes while preserving the unfiltered server scan cursor."""

    page = log.replay_page(after_sequence=after_sequence, limit=limit)
    return ReplayPage(
        records=tuple(record for record in page.records if is_event_visible(record, grant)),
        latest_sequence=page.latest_sequence,
        next_sequence=page.next_sequence,
        replay_complete=page.replay_complete,
    )


def _event_frame(record: StoredEventRecord) -> bytes:
    return f"data: {record.envelope.model_dump_json()}\n\n".encode()


async def stream_event_frames(
    log: EventLog,
    *,
    after_sequence: int,
    authority: StreamAuthority | None = None,
    heartbeat_seconds: float = HEARTBEAT_SECONDS,
) -> AsyncGenerator[bytes]:
    """Yield a role-filtered replay followed by committed live records.

    Subscription precedes replay, which closes the commit-between-replay-and-
    subscribe race. Queued records at or below the replay cursor are discarded.
    Every record and idle heartbeat rechecks authority; revocation closes the
    stream without another data frame.
    """

    broadcaster = log.broadcaster
    if not isinstance(broadcaster, CallEventBroadcaster):
        raise TypeError("event log broadcaster does not support subscriptions")

    async with broadcaster.subscribe(log.conversation_id) as subscription:
        cursor = after_sequence
        while True:
            page = log.replay_page(after_sequence=cursor, limit=REPLAY_PAGE_LIMIT)
            for record in page.records:
                cursor = max(cursor, record.sequence)
                try:
                    grant = await authorize_stream(authority, log.conversation_id)
                except StreamAccessRevoked:
                    return
                if is_event_visible(record, grant):
                    yield _event_frame(record)
            cursor = max(cursor, page.next_sequence)
            if page.replay_complete:
                break

        while True:
            try:
                live_record = await broadcaster.next_event(
                    subscription,
                    timeout=heartbeat_seconds,
                )
            except LaggingSubscriber:
                return

            if live_record is None:
                try:
                    await authorize_stream(authority, log.conversation_id)
                except StreamAccessRevoked:
                    return
                yield b": keep-alive\n\n"
                continue

            if live_record.sequence <= cursor:
                continue
            cursor = live_record.sequence
            try:
                grant = await authorize_stream(authority, log.conversation_id)
            except StreamAccessRevoked:
                return
            if is_event_visible(live_record, grant):
                yield _event_frame(live_record)
