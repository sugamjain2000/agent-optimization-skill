"""Runtime composition tests for memory and durable event logs."""

from __future__ import annotations

from typing import Any

import pytest

from companion_gateway.config import ConsoleConfig, StorageConfig
from companion_gateway.events.models import HumanMessageEventPayload
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.controller import ConversationController
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.store import (
    EventAudience,
    EventLog,
    InMemoryEventRepository,
    StoredEventRecord,
)


def _payload() -> HumanMessageEventPayload:
    return HumanMessageEventPayload(
        message_id="message_0001",
        author_role="end_user",
        text="Hello",
    )


def test_memory_factory_selects_process_local_repository_and_shared_broadcaster() -> None:
    factory = EventLogFactory(StorageConfig(mode="memory"))

    first = factory("conversation_0001")
    second = factory("conversation_0002")

    assert isinstance(first.repository, InMemoryEventRepository)
    assert isinstance(second.repository, InMemoryEventRepository)
    assert first.broadcaster is second.broadcaster


def test_firestore_factory_reuses_injected_backend_across_factory_recreation() -> None:
    backend = InMemoryDocumentBackend()
    storage = StorageConfig(
        mode="firestore",
        namespace="neutral-demo",
        firestore_project="neutral-project",
    )
    first_factory = EventLogFactory(storage, document_backend=backend)
    first_log = first_factory("conversation_0001")
    first_log.append("message.upsert", _payload())

    restarted_factory = EventLogFactory(storage, document_backend=backend)
    restarted_log = restarted_factory("conversation_0001")

    assert isinstance(first_log.repository, FirestoreEventRepository)
    assert isinstance(restarted_log.repository, FirestoreEventRepository)
    assert restarted_log.latest_sequence == 1
    assert restarted_log.replay()[0].payload == _payload()


def test_firestore_client_construction_is_lazy() -> None:
    calls: list[tuple[str | None, str]] = []

    def fail_client_factory(project: str | None, database: str) -> Any:
        calls.append((project, database))
        raise RuntimeError("deliberate client boundary")

    factory = EventLogFactory(
        StorageConfig(
            mode="firestore",
            firestore_project="neutral-project",
            firestore_database="neutral-db",
        ),
        firestore_client_factory=fail_client_factory,
    )
    assert calls == []

    with pytest.raises(RuntimeError, match="deliberate client boundary"):
        factory("conversation_0001")

    assert calls == [("neutral-project", "neutral-db")]


class _SetupProvider:
    def __init__(self) -> None:
        self.create_calls = 0
        self.completed = False

    async def create_conversation(self) -> dict[str, str]:
        self.create_calls += 1
        return {"name": "provider/conversation"}

    async def create_participant(self, conversation_name: str, role: str) -> dict[str, str]:
        return {"name": f"{conversation_name}/{role}"}

    async def complete_conversation(self, conversation_name: str) -> dict[str, str]:
        self.completed = True
        return {"name": conversation_name}


async def test_controller_uses_injected_event_log_factory_once() -> None:
    calls: list[str] = []

    def event_log_factory(conversation_id: str) -> EventLog:
        calls.append(conversation_id)
        return EventLog(conversation_id)

    controller = ConversationController(ConsoleConfig(), event_log_factory=event_log_factory)
    provider = _SetupProvider()
    controller._provider_client = lambda: provider  # type: ignore[assignment,return-value]

    await controller.start("text")

    assert calls == [controller.conversation_id]
    assert controller.log is not None
    assert controller.log.conversation_id == controller.conversation_id


async def test_failing_event_log_factory_never_starts_provider_setup() -> None:
    def fail_factory(_conversation_id: str) -> EventLog:
        raise RuntimeError("event log unavailable")

    controller = ConversationController(ConsoleConfig(), event_log_factory=fail_factory)
    provider = _SetupProvider()
    controller._provider_client = lambda: provider  # type: ignore[assignment,return-value]

    with pytest.raises(RuntimeError, match="event log unavailable"):
        await controller.start("text")

    assert provider.create_calls == 0
    assert controller.conversation_id is None
    assert controller.log is None
    assert controller.stage is None


class _FailingAppendRepository(InMemoryEventRepository):
    def append(
        self,
        kind: str,
        payload: Any,
        *,
        visible_to: frozenset[EventAudience] | None = None,
    ) -> StoredEventRecord:
        del kind, payload, visible_to
        raise RuntimeError("event append unavailable")


async def test_failing_initial_event_append_cleans_provider_and_stays_inactive() -> None:
    def event_log_factory(conversation_id: str) -> EventLog:
        return EventLog(
            conversation_id,
            repository=_FailingAppendRepository(conversation_id),
        )

    controller = ConversationController(ConsoleConfig(), event_log_factory=event_log_factory)
    provider = _SetupProvider()
    controller._provider_client = lambda: provider  # type: ignore[assignment,return-value]

    with pytest.raises(RuntimeError, match="event append unavailable"):
        await controller.start("text")

    assert provider.create_calls == 1
    assert provider.completed is True
    assert controller.conversation_id is None
    assert controller.log is None
    assert controller.stage is None
