"""Contract tests for the neutral transactional document seam."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from google.api_core.exceptions import Aborted

from companion_gateway.runtime.documents import (
    DocumentTransaction,
    GoogleFirestoreDocumentBackend,
    InMemoryDocumentBackend,
    ReadAfterWriteError,
    RetryableDocumentTransactionError,
    validate_collection_path,
    validate_document_path,
)


def test_memory_backend_isolates_values_and_lists_only_direct_children() -> None:
    backend = InMemoryDocumentBackend()
    source: dict[str, object] = {"nested": {"value": 1}}
    backend.set("roots/a/items/one", source)
    backend.set("roots/a/items/two/children/nested", {"ignored": True})

    source["nested"] = {"value": 99}
    loaded = backend.get("roots/a/items/one")
    assert loaded == {"nested": {"value": 1}}
    assert loaded is not None
    loaded["nested"] = {"value": 77}

    assert backend.get("roots/a/items/one") == {"nested": {"value": 1}}
    assert backend.list_collection("roots/a/items", limit=10) == [{"nested": {"value": 1}}]


def test_memory_transaction_rolls_back_all_writes_when_operation_fails() -> None:
    backend = InMemoryDocumentBackend()
    backend.set("records/stable", {"state": "before"})

    def fail(transaction: DocumentTransaction) -> None:
        assert transaction.get("records/stable") == {"state": "before"}
        transaction.set("records/stable", {"state": "after"})
        transaction.set("records/new", {"created": True})
        raise RuntimeError("deliberate rollback")

    with pytest.raises(RuntimeError, match="deliberate rollback"):
        backend.run_transaction(fail)

    assert backend.dump() == {"records/stable": {"state": "before"}}


def test_memory_transaction_rejects_reads_after_first_write() -> None:
    backend = InMemoryDocumentBackend()

    def read_after_write(transaction: DocumentTransaction) -> None:
        transaction.set("records/new", {"created": True})
        transaction.get("records/new")

    with pytest.raises(ReadAfterWriteError, match="read after write"):
        backend.run_transaction(read_after_write)
    assert backend.get("records/new") is None


class _FakeDocumentReference:
    def __init__(self, client: _FakeClient, path: str) -> None:
        self._client = client
        self.path = path

    def get(self, *, transaction: _FakeRawTransaction | None = None) -> _FakeSnapshot:
        del transaction
        return _FakeSnapshot(self._client.documents.get(self.path))

    def set(self, value: dict[str, object], *, merge: bool = False) -> None:
        if merge and self.path in self._client.documents:
            self._client.documents[self.path].update(value)
        else:
            self._client.documents[self.path] = value

    def delete(self) -> None:
        self._client.documents.pop(self.path, None)


class _FakeSnapshot:
    def __init__(self, value: dict[str, object] | None) -> None:
        self._value = value
        self.exists = value is not None

    def to_dict(self) -> dict[str, object] | None:
        return self._value


class _FakeRawTransaction:
    def __init__(self, client: _FakeClient) -> None:
        self._client = client

    def set(
        self,
        reference: _FakeDocumentReference,
        value: dict[str, object],
        *,
        merge: bool = False,
    ) -> None:
        reference.set(value, merge=merge)

    def delete(self, reference: _FakeDocumentReference) -> None:
        reference.delete()


class _FakeClient:
    def __init__(self) -> None:
        self.transaction_attempts: list[int] = []
        self.documents: dict[str, dict[str, object]] = {}

    def transaction(self, *, max_attempts: int) -> _FakeRawTransaction:
        self.transaction_attempts.append(max_attempts)
        return _FakeRawTransaction(self)

    def document(self, path: str) -> _FakeDocumentReference:
        return _FakeDocumentReference(self, path)


def _aborting_decorator(
    failures: int,
) -> tuple[Callable[[Callable[[Any], object]], Callable[[Any], object]], list[int]]:
    calls: list[int] = []

    def transactional(operation: Callable[[Any], object]) -> Callable[[Any], object]:
        def run(transaction: Any) -> object:
            calls.append(1)
            if len(calls) <= failures:
                raise Aborted("contended")  # type: ignore[no-untyped-call]
            return operation(transaction)

        return run

    return transactional, calls


def test_google_adapter_retries_aborted_transaction_with_one_bounded_budget() -> None:
    client = _FakeClient()
    transactional, calls = _aborting_decorator(failures=2)
    delays: list[float] = []
    backend = GoogleFirestoreDocumentBackend(
        client=client,
        transactional=transactional,
        sleeper=delays.append,
        retry_delay=lambda attempt: attempt / 100,
    )

    result = backend.run_transaction(lambda _transaction: "committed")

    assert result == "committed"
    assert len(calls) == 3
    assert client.transaction_attempts == [1, 1, 1]
    assert delays == [0.01, 0.02]


def test_google_adapter_composes_document_operations_without_default_client() -> None:
    client = _FakeClient()
    client.documents["records/source"] = {"nested": {"value": 1}}
    transactional, _calls = _aborting_decorator(failures=0)
    backend = GoogleFirestoreDocumentBackend(
        client=client,
        transactional=transactional,
    )

    def move(transaction: DocumentTransaction) -> None:
        source = transaction.get("records/source")
        assert source == {"nested": {"value": 1}}
        assert source is not None
        source["nested"] = {"value": 2}
        transaction.set("records/destination", source)
        transaction.delete("records/source")

    backend.run_transaction(move)

    assert backend.get("records/source") is None
    assert backend.get("records/destination") == {"nested": {"value": 2}}


def test_google_adapter_maps_exhausted_aborts_to_typed_retryable_error() -> None:
    client = _FakeClient()
    transactional, calls = _aborting_decorator(failures=5)
    delays: list[float] = []
    backend = GoogleFirestoreDocumentBackend(
        client=client,
        transactional=transactional,
        sleeper=delays.append,
        retry_delay=lambda attempt: attempt / 100,
    )

    with pytest.raises(RetryableDocumentTransactionError) as caught:
        backend.run_transaction(lambda _transaction: "unreachable")

    assert caught.value.retryable is True
    assert caught.value.code == "DOCUMENT_TRANSACTION_BUSY"
    assert len(calls) == 5
    assert client.transaction_attempts == [1, 1, 1, 1, 1]
    assert delays == [0.01, 0.02, 0.03, 0.04]


def test_document_collection_limits_are_bounded() -> None:
    backend = InMemoryDocumentBackend()
    with pytest.raises(ValueError, match="limit"):
        backend.list_collection("records", limit=0)
    with pytest.raises(ValueError, match="limit"):
        backend.list_collection("records", limit=201)


@pytest.mark.parametrize("operation", ["get", "set", "delete"])
def test_document_operations_reject_odd_or_empty_segment_paths(operation: str) -> None:
    backend = InMemoryDocumentBackend()
    method = getattr(backend, operation)
    args = (
        ("namespaces/demo/callLifecycle", {"value": 1})
        if operation == "set"
        else ("namespaces/demo/callLifecycle",)
    )
    with pytest.raises(ValueError, match="document path"):
        method(*args)
    with pytest.raises(ValueError, match="document path"):
        method(*(("namespaces//record", {"value": 1}) if operation == "set" else ("namespaces//record",)))


def test_collection_scans_reject_even_or_empty_segment_paths() -> None:
    backend = InMemoryDocumentBackend()
    with pytest.raises(ValueError, match="collection path"):
        backend.list_collection("namespaces/demo", limit=10)
    with pytest.raises(ValueError, match="collection path"):
        backend.list_collection("namespaces//items", limit=10)


def test_transaction_document_operations_enforce_firestore_path_shape() -> None:
    backend = InMemoryDocumentBackend()

    def invalid(transaction: DocumentTransaction) -> None:
        transaction.get("namespaces/demo/callLifecycle")

    with pytest.raises(ValueError, match="document path"):
        backend.run_transaction(invalid)


def test_valid_firestore_paths_remain_accepted() -> None:
    backend = InMemoryDocumentBackend()
    backend.set("namespaces/demo", {"root": True})
    backend.set("namespaces/demo/items/one", {"value": 1})

    assert backend.get("namespaces/demo") == {"root": True}
    assert backend.list_collection("namespaces/demo/items", limit=10) == [{"value": 1}]


@pytest.mark.parametrize(
    "path",
    [
        "namespaces/demo/accessState/room",
        "namespaces/demo/participantSessions/session-0001",
        "namespaces/demo/tabControllers/session-0001",
        "namespaces/demo/browserClaims/digest",
        "namespaces/demo/sessionCreateOperations/digest",
        "namespaces/demo/presenterSessions/session-0001",
        "namespaces/demo/presenterControllers/session-0001",
        "namespaces/demo/presenterBrowserClaims/digest",
        "namespaces/demo/providerConversationBindings/digest",
        "namespaces/demo/providerMessageCorrelations/digest",
        "namespaces/demo/providerEventReceipts/digest",
        "namespaces/demo/providerBidiTranscriptIndexes/digest",
        "namespaces/demo/rateLimitCounters/digest",
        "namespaces/demo/conversations/call:id/providerBinding/current",
        "namespaces/demo/conversations/call:id/runtime/event_sequence",
        "namespaces/demo/conversations/call:id/events/00000000000000000001",
        "namespaces/demo/components/callLifecycle/state/room",
        "namespaces/demo/components/callLifecycle/state/agentPresence",
        "namespaces/demo/components/callLifecycle/calls/call:id",
        "namespaces/demo/components/callLifecycle/operations/digest",
        "namespaces/demo/components/pairedMessages/conversations/digest/mutations/digest",
        "namespaces/demo/components/presenterMessages/conversations/digest/mutations/digest",
        "namespaces/demo/components/kit/conversations/digest/mutations/digest",
        "namespaces/demo/components/kit/conversations/digest/operations/digest",
        "namespaces/demo/components/kit/conversations/digest/actions/summary",
        "namespaces/demo/components/kit/conversations/digest/suggestions/digest",
        "namespaces/demo/components/kit/conversations/digest/feedback/digest",
        "namespaces/demo/components/kit/conversations/digest/feedbackMutations/digest",
    ],
)
def test_repository_document_path_inventory_is_firestore_compatible(path: str) -> None:
    validate_document_path(path)


@pytest.mark.parametrize(
    "path",
    [
        "namespaces",
        "namespaces/demo/participantSessions",
        "namespaces/demo/conversations/call:id/events",
        "namespaces/demo/components/callLifecycle/calls",
        "namespaces/demo/components/pairedMessages/conversations/digest/mutations",
        "namespaces/demo/components/presenterMessages/conversations/digest/mutations",
        "namespaces/demo/components/kit/conversations/digest/operations",
    ],
)
def test_repository_collection_path_inventory_is_firestore_compatible(path: str) -> None:
    validate_collection_path(path)


def test_google_adapter_rejects_invalid_paths_before_calling_client() -> None:
    client = _FakeClient()
    backend = GoogleFirestoreDocumentBackend(client=client)

    with pytest.raises(ValueError, match="document path"):
        backend.get("namespaces/demo/callLifecycle")
    with pytest.raises(ValueError, match="collection path"):
        backend.list_collection("namespaces/demo", limit=10)

    assert client.documents == {}
    assert client.transaction_attempts == []
