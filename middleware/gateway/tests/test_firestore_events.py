"""Durable event repository tests over the hermetic document adapter."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest

from companion_gateway.events.models import HumanMessageEventPayload
from companion_gateway.runtime.documents import DocumentTransaction, InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository
from companion_gateway.runtime.store import EventReplayGap

CALL_ID = "conversation_0001"
NAMESPACE = "demo"
NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


def _payload(index: int) -> HumanMessageEventPayload:
    return HumanMessageEventPayload(
        message_id=f"message_{index:04d}",
        author_role="end_user",
        text=f"message {index}",
    )


def _repository(
    backend: InMemoryDocumentBackend,
    *,
    conversation_id: str = CALL_ID,
) -> FirestoreEventRepository:
    return FirestoreEventRepository(
        backend,
        namespace=NAMESPACE,
        conversation_id=conversation_id,
        clock=lambda: NOW,
        event_id_factory=lambda conversation, sequence: f"{conversation}-{sequence:08d}",
    )


def _event_path(backend: InMemoryDocumentBackend, sequence: int) -> str:
    suffix = f"/events/{sequence:020d}"
    return next(path for path in backend.dump() if path.endswith(suffix))


def test_append_is_monotonic_and_restart_continues_from_same_backend() -> None:
    backend = InMemoryDocumentBackend()
    first_repository = _repository(backend)
    first = first_repository.append("message.upsert", _payload(1))
    second = first_repository.append("message.upsert", _payload(2))

    restarted = _repository(backend)
    third = restarted.append("message.upsert", _payload(3))

    assert [first.sequence, second.sequence, third.sequence] == [1, 2, 3]
    assert restarted.latest_sequence == 3
    page = restarted.replay_page(after_sequence=0, limit=200)
    assert [record.sequence for record in page.records] == [1, 2, 3]
    assert first.envelope.event_id == f"{CALL_ID}-00000001"
    assert first.envelope.occurred_at == NOW
    stored = backend.get(_event_path(backend, 1))
    assert stored is not None
    envelope = stored["envelope"]
    assert isinstance(envelope, dict)
    assert "schema_version" in envelope
    assert "conversation_id" in envelope
    assert "schemaVersion" not in envelope
    assert "conversationId" not in envelope


def test_concurrent_appends_allocate_each_sequence_once() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)

    with ThreadPoolExecutor(max_workers=8) as executor:
        records = list(
            executor.map(
                lambda index: repository.append("message.upsert", _payload(index)),
                range(1, 65),
            )
        )

    assert sorted(record.sequence for record in records) == list(range(1, 65))
    assert repository.latest_sequence == 64


def test_event_and_sequence_state_roll_back_atomically() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)

    def fail(transaction: DocumentTransaction) -> None:
        repository.append_in_transaction(
            transaction,
            "message.upsert",
            _payload(1),
        )
        raise RuntimeError("deliberate rollback")

    with pytest.raises(RuntimeError, match="deliberate rollback"):
        backend.run_transaction(fail)

    assert repository.latest_sequence == 0
    assert backend.dump() == {}


def test_external_transaction_commits_receipt_and_event_together() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    receipt_path = "namespaces/demo/receipts/provider-message-1"

    def persist(transaction: DocumentTransaction) -> int:
        assert transaction.get(receipt_path) is None
        record = repository.append_in_transaction(
            transaction,
            "message.upsert",
            _payload(1),
            visible_to=frozenset({"agent"}),
        )
        transaction.set(receipt_path, {"event_sequence": record.sequence})
        return record.sequence

    assert backend.run_transaction(persist) == 1
    assert backend.get(receipt_path) == {"event_sequence": 1}
    assert repository.latest_sequence == 1


def test_external_transaction_commits_receipt_and_multiple_events_atomically() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    receipt_path = "namespaces/demo/receipts/provider-message-batch"

    def persist(transaction: DocumentTransaction) -> tuple[int, ...]:
        assert transaction.get(receipt_path) is None
        records = repository.append_many_in_transaction(
            transaction,
            (
                EventAppend("message.upsert", _payload(1)),
                EventAppend(
                    "message.upsert",
                    _payload(2),
                    visible_to=frozenset({"agent"}),
                ),
            ),
        )
        transaction.set(
            receipt_path,
            {"event_sequences": [record.sequence for record in records]},
        )
        return tuple(record.sequence for record in records)

    assert backend.run_transaction(persist) == (1, 2)
    assert backend.get(receipt_path) == {"event_sequences": [1, 2]}
    assert repository.latest_sequence == 2
    assert [record.visible_to for record in repository.replay_page(after_sequence=0, limit=2).records] == [
        None,
        frozenset({"agent"}),
    ]


def test_external_receipt_and_multiple_events_roll_back_together() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    receipt_path = "namespaces/demo/receipts/provider-message-rollback"

    def fail(transaction: DocumentTransaction) -> None:
        assert transaction.get(receipt_path) is None
        repository.append_many_in_transaction(
            transaction,
            (
                EventAppend("message.upsert", _payload(1)),
                EventAppend("message.upsert", _payload(2)),
            ),
        )
        transaction.set(receipt_path, {"event_sequences": [1, 2]})
        raise RuntimeError("deliberate batch rollback")

    with pytest.raises(RuntimeError, match="deliberate batch rollback"):
        backend.run_transaction(fail)

    assert backend.get(receipt_path) is None
    assert repository.latest_sequence == 0
    assert backend.dump() == {}


def test_audience_round_trips_as_metadata_without_envelope_leakage() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    repository.append(
        "message.upsert",
        _payload(1),
        visible_to=frozenset({"agent"}),
    )

    record = repository.replay_page(after_sequence=0, limit=1).records[0]
    assert record.visible_to == frozenset({"agent"})
    wire = json.dumps(record.envelope.model_dump(mode="json", by_alias=True))
    assert "visibleTo" not in wire
    assert "visible_to" not in wire


@pytest.mark.parametrize("damage", ["missing", "corrupt"])
def test_missing_or_corrupt_event_is_a_replay_gap(damage: str) -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    repository.append("message.upsert", _payload(1))
    path = _event_path(backend, 1)
    if damage == "missing":
        backend.delete(path)
    else:
        backend.set(path, {"schema_version": "unknown"})

    with pytest.raises(EventReplayGap):
        repository.replay_page(after_sequence=0, limit=1)


def test_future_cursor_and_incompatible_sequence_are_replay_gaps() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    repository.append("message.upsert", _payload(1))

    with pytest.raises(EventReplayGap):
        repository.replay_page(after_sequence=2, limit=1)

    path = _event_path(backend, 1)
    stored = backend.get(path)
    assert stored is not None
    envelope = stored["envelope"]
    assert isinstance(envelope, dict)
    envelope["sequence"] = 2
    backend.set(path, stored)
    with pytest.raises(EventReplayGap):
        repository.replay_page(after_sequence=0, limit=1)


def test_malformed_audience_is_an_incompatible_replay_gap() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    repository.append("message.upsert", _payload(1))
    path = _event_path(backend, 1)
    stored = backend.get(path)
    assert stored is not None
    stored["visible_to"] = [{"not": "an audience"}]
    backend.set(path, stored)

    with pytest.raises(EventReplayGap):
        repository.replay_page(after_sequence=0, limit=1)


def test_replay_page_is_bounded_to_two_hundred_records() -> None:
    backend = InMemoryDocumentBackend()
    repository = _repository(backend)
    with pytest.raises(ValueError, match="limit"):
        repository.replay_page(after_sequence=0, limit=201)


@pytest.mark.parametrize(
    ("namespace", "conversation_id"),
    [
        ("../escape", CALL_ID),
        ("demo/other", CALL_ID),
        ("demo\\other", CALL_ID),
        ("demo", ".."),
        ("demo", "conversation/other"),
        ("demo", "space not safe"),
        ("n" * 129, CALL_ID),
        (NAMESPACE, "c" * 129),
    ],
)
def test_namespace_and_conversation_are_safe_bounded_path_segments(
    namespace: str,
    conversation_id: str,
) -> None:
    with pytest.raises(ValueError, match="safe path segment"):
        FirestoreEventRepository(
            InMemoryDocumentBackend(),
            namespace=namespace,
            conversation_id=conversation_id,
        )
