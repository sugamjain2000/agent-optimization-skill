"""Lossless, bounded, continuously authorized event delivery."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Literal, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.api import build_router
from companion_gateway.config import ConsoleConfig
from companion_gateway.events.models import CompanionEventPayload, HumanMessageEventPayload
from companion_gateway.events.stream import (
    CallEventBroadcaster,
    LaggingSubscriber,
    StreamAccessRevoked,
    StreamGrant,
    _Subscription,
    open_event_stream,
)
from companion_gateway.runtime.controller import ConversationController
from companion_gateway.runtime.store import (
    EventAudience,
    EventLog,
    InMemoryEventRepository,
    ReplayPage,
    StoredEventRecord,
)

CALL_ID = "conv_event_spine"


def _payload(index: int) -> HumanMessageEventPayload:
    return HumanMessageEventPayload(
        message_id=f"message_{index}",
        author_role="end_user",
        text=f"message {index}",
    )


def _sequence(frame: bytes) -> int:
    assert frame.startswith(b"data: ")
    return cast(int, json.loads(frame.removeprefix(b"data: "))["sequence"])


class _Authority:
    def __init__(self, audience: Literal["caller", "agent", "unrestricted"] = "unrestricted") -> None:
        self.audience = audience
        self.revoked = False
        self.checks = 0

    async def authorize(self, conversation_id: str) -> StreamGrant:
        assert conversation_id == CALL_ID
        self.checks += 1
        if self.revoked:
            raise StreamAccessRevoked
        return StreamGrant(audience=self.audience)


class _SignalingBroadcaster(CallEventBroadcaster):
    def __init__(self) -> None:
        super().__init__()
        self.subscribed = asyncio.Event()

    @asynccontextmanager
    async def subscribe(self, conversation_id: str) -> AsyncIterator[_Subscription]:
        async with super().subscribe(conversation_id) as subscription:
            self.subscribed.set()
            yield subscription


def test_committed_record_is_not_the_browser_envelope() -> None:
    log = EventLog(CALL_ID)
    record = log.append(
        "message.upsert",
        _payload(1),
        visible_to=frozenset({"agent"}),
    )

    assert isinstance(record, StoredEventRecord)
    assert record.visible_to == frozenset({"agent"})
    wire = record.envelope.model_dump(mode="json")
    assert "visibleTo" not in wire
    assert "visible_to" not in wire
    # Compatibility: old standalone callers still receive envelopes, and
    # no audience supplied means unrestricted rather than accidentally hidden.
    assert log.replay() == [record.envelope]
    assert log.append("message.upsert", _payload(2)).visible_to is None


def test_in_memory_repository_allocates_monotonic_sequences_atomically() -> None:
    repository = InMemoryEventRepository(CALL_ID)

    with ThreadPoolExecutor(max_workers=8) as executor:
        records = list(
            executor.map(
                lambda index: repository.append("message.upsert", _payload(index)),
                range(1, 65),
            )
        )

    assert sorted(record.sequence for record in records) == list(range(1, 65))
    assert repository.latest_sequence == 64
    first_page = repository.replay_page(after_sequence=0, limit=17)
    assert [record.sequence for record in first_page.records] == list(range(1, 18))
    assert first_page.next_sequence == 17
    assert first_page.replay_complete is False


def test_broadcast_happens_only_after_repository_commit() -> None:
    committed = False

    class Repository(InMemoryEventRepository):
        def append(
            self,
            kind: str,
            payload: CompanionEventPayload,
            *,
            visible_to: frozenset[EventAudience] | None = None,
        ) -> StoredEventRecord:
            nonlocal committed
            record = super().append(kind, payload, visible_to=visible_to)
            committed = True
            return record

    class Broadcaster(CallEventBroadcaster):
        def publish(self, record: StoredEventRecord) -> None:
            assert committed
            super().publish(record)

    EventLog(CALL_ID, repository=Repository(CALL_ID), broadcaster=Broadcaster()).append(
        "message.upsert", _payload(1)
    )


async def test_subscribe_before_replay_closes_race_and_suppresses_duplicate() -> None:
    class RacingRepository(InMemoryEventRepository):
        race_hook: Callable[[], object] | None = None

        def replay_page(self, *, after_sequence: int, limit: int) -> ReplayPage:
            hook = self.race_hook
            if callable(hook):
                self.race_hook = None
                hook()
            return super().replay_page(after_sequence=after_sequence, limit=limit)

    broadcaster = CallEventBroadcaster()
    repository = RacingRepository(CALL_ID)
    log = EventLog(CALL_ID, repository=repository, broadcaster=broadcaster)
    log.append("message.upsert", _payload(1))
    repository.race_hook = lambda: log.append("message.upsert", _payload(2))
    frames = await open_event_stream(log, after_sequence=0)

    assert _sequence(await anext(frames)) == 1
    assert _sequence(await anext(frames)) == 2
    log.append("message.upsert", _payload(3))
    assert _sequence(await anext(frames)) == 3
    await frames.aclose()


async def test_role_filtering_advances_across_hidden_sequence_gap() -> None:
    log = EventLog(CALL_ID)
    log.append("message.upsert", _payload(1), visible_to=frozenset({"caller"}))
    log.append("message.upsert", _payload(2), visible_to=frozenset({"agent"}))
    log.append("message.upsert", _payload(3), visible_to=frozenset({"caller"}))
    authority = _Authority("caller")
    frames = await open_event_stream(log, after_sequence=0, authority=authority)

    first = await anext(frames)
    third = await anext(frames)
    assert [_sequence(first), _sequence(third)] == [1, 3]
    assert b"visible_to" not in first + third
    assert b"visibleTo" not in first + third
    await frames.aclose()


async def test_queue_overflow_marks_lagging_and_reconnect_replays() -> None:
    broadcaster = CallEventBroadcaster()
    log = EventLog(CALL_ID, broadcaster=broadcaster)

    async with broadcaster.subscribe(CALL_ID) as subscription:
        for index in range(1, 258):
            log.append("message.upsert", _payload(index))
        with pytest.raises(LaggingSubscriber):
            await broadcaster.next_event(subscription, timeout=0)

    replay = await open_event_stream(log, after_sequence=0)
    assert _sequence(await anext(replay)) == 1
    await replay.aclose()


async def test_authority_revocation_before_live_event_closes_without_data() -> None:
    broadcaster = _SignalingBroadcaster()
    log = EventLog(CALL_ID, broadcaster=broadcaster)
    authority = _Authority("agent")
    frames = await open_event_stream(log, after_sequence=0, authority=authority)
    pending: asyncio.Future[bytes] = asyncio.ensure_future(anext(frames))
    await broadcaster.subscribed.wait()

    authority.revoked = True
    log.append("message.upsert", _payload(1), visible_to=frozenset({"agent"}))

    with pytest.raises(StopAsyncIteration):
        await pending
    assert authority.checks == 2  # admission, then the live record


async def test_authority_revocation_is_checked_on_idle_heartbeat() -> None:
    log = EventLog(CALL_ID)
    authority = _Authority("agent")
    frames = await open_event_stream(
        log,
        after_sequence=0,
        authority=authority,
        heartbeat_seconds=0,
    )
    assert authority.checks == 1  # admitted before the stream opens
    authority.revoked = True

    with pytest.raises(StopAsyncIteration):
        await anext(frames)
    assert authority.checks == 2


def test_api_checks_stream_authority_before_sse_response() -> None:
    controller = ConversationController(ConsoleConfig())
    controller.conversation_id = CALL_ID
    controller.log = EventLog(CALL_ID)
    authority = _Authority("agent")
    authority.revoked = True
    app = FastAPI()
    app.include_router(
        build_router(
            controller,
            stream_authority_factory=lambda _request: authority,
        )
    )

    response = TestClient(app).get(
        "/api/demo/kit/stream",
        params={"conversationId": CALL_ID},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "STREAM_ACCESS_REVOKED"
    assert authority.checks == 1


def test_demo_replay_api_is_bounded_and_never_serializes_audience() -> None:
    controller = ConversationController(ConsoleConfig())
    controller.conversation_id = CALL_ID
    controller.log = EventLog(CALL_ID)
    for index in range(1, 4):
        controller.log.append(
            "message.upsert",
            _payload(index),
            visible_to=frozenset({"agent"}),
        )
    app = FastAPI()
    app.include_router(build_router(controller))
    client = TestClient(app)

    first = client.get(
        f"/api/demo/conversations/{CALL_ID}/events",
        params={"after_sequence": 0, "limit": 2},
    )
    assert first.status_code == 200
    assert [event["sequence"] for event in first.json()["events"]] == [1, 2]
    assert first.json()["latestSequence"] == 3
    assert first.json()["nextSequence"] == 2
    assert first.json()["replayComplete"] is False
    assert "visibleTo" not in first.text
    assert "visible_to" not in first.text

    second = client.get(
        f"/api/demo/conversations/{CALL_ID}/events",
        params={"after_sequence": 2, "limit": 2},
    )
    assert [event["sequence"] for event in second.json()["events"]] == [3]
    assert second.json()["replayComplete"] is True

    gap = client.get(
        f"/api/demo/conversations/{CALL_ID}/events",
        params={"after_sequence": 4},
    )
    assert gap.status_code == 409
    assert gap.json()["detail"]["code"] == "EVENT_REPLAY_GAP"


def test_kit_stream_query_bounds_are_validated_before_streaming() -> None:
    controller = ConversationController(ConsoleConfig())
    controller.conversation_id = CALL_ID
    controller.log = EventLog(CALL_ID)
    app = FastAPI()
    app.include_router(build_router(controller))
    client = TestClient(app, raise_server_exceptions=False)

    negative_cursor = client.get(
        "/api/demo/kit/stream",
        params={"conversationId": CALL_ID, "afterSequence": -1},
    )
    assert negative_cursor.status_code == 422

    oversized_id = client.get(
        "/api/demo/kit/stream",
        params={"conversationId": "c" * 129},
    )
    assert oversized_id.status_code == 422
