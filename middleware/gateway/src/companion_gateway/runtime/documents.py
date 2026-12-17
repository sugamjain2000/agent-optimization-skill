"""Neutral transactional document persistence adapters.

The in-memory implementation deliberately mirrors Firestore's read-before-
write rule. That keeps transaction composition bugs hermetic and makes the
same operation safe to run against either adapter.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from copy import deepcopy
from random import uniform
from time import sleep
from typing import Any, Protocol, TypeVar, cast

from google.api_core.exceptions import Aborted
from google.cloud import firestore

Document = dict[str, object]
T = TypeVar("T")
Sleeper = Callable[[float], None]
RetryDelay = Callable[[int], float]

DOCUMENT_COLLECTION_LIMIT = 200
FIRESTORE_TRANSACTION_MAX_ATTEMPTS = 5


class DocumentTransaction(Protocol):
    def get(self, path: str) -> Document | None: ...

    def set(self, path: str, value: Document, *, merge: bool = False) -> None: ...

    def delete(self, path: str) -> None: ...


class DocumentBackend(Protocol):
    def get(self, path: str) -> Document | None: ...

    def list_collection(self, path: str, *, limit: int) -> list[Document]: ...

    def set(self, path: str, value: Document, *, merge: bool = False) -> None: ...

    def delete(self, path: str) -> None: ...

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T: ...


class ReadAfterWriteError(RuntimeError):
    """A transaction attempted a read after its first mutation."""


class RetryableDocumentTransactionError(RuntimeError):
    """The transaction exhausted its bounded contention retry budget."""

    code = "DOCUMENT_TRANSACTION_BUSY"
    retryable = True


def _default_retry_delay(attempt: int) -> float:
    maximum = min(0.01 * 2 ** (attempt - 1), 0.08)
    return uniform(0.005, maximum)


def _validate_collection_limit(limit: int) -> None:
    if not 1 <= limit <= DOCUMENT_COLLECTION_LIMIT:
        raise ValueError(f"limit must be between 1 and {DOCUMENT_COLLECTION_LIMIT}")


def validate_document_path(path: str) -> None:
    """Require the exact nonempty even-segment shape accepted by Firestore."""

    segments = path.split("/")
    if not path or any(not segment for segment in segments) or len(segments) % 2 != 0:
        raise ValueError("document path must contain nonempty collection/document pairs")


def validate_collection_path(path: str) -> None:
    """Require the exact nonempty odd-segment shape accepted by Firestore."""

    segments = path.split("/")
    if not path or any(not segment for segment in segments) or len(segments) % 2 != 1:
        raise ValueError("collection path must end at a nonempty collection")


class _MemoryTransaction:
    def __init__(self, documents: dict[str, Document]) -> None:
        self._documents = documents
        self._wrote = False

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        if self._wrote:
            raise ReadAfterWriteError("read after write is not allowed in a transaction")
        value = self._documents.get(path)
        return deepcopy(value) if value is not None else None

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)
        self._wrote = True
        if merge and path in self._documents:
            self._documents[path].update(deepcopy(value))
            return
        self._documents[path] = deepcopy(value)

    def delete(self, path: str) -> None:
        validate_document_path(path)
        self._wrote = True
        self._documents.pop(path, None)


class InMemoryDocumentBackend:
    """Deterministic adapter preserving Firestore transaction semantics."""

    def __init__(self) -> None:
        self._documents: dict[str, Document] = {}
        self._lock = threading.RLock()

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        with self._lock:
            value = self._documents.get(path)
            return deepcopy(value) if value is not None else None

    def list_collection(self, path: str, *, limit: int) -> list[Document]:
        _validate_collection_limit(limit)
        validate_collection_path(path)
        prefix = path.rstrip("/") + "/"
        with self._lock:
            children = [
                deepcopy(value)
                for document_path, value in sorted(self._documents.items())
                if document_path.startswith(prefix) and "/" not in document_path[len(prefix) :]
            ]
        return children[:limit]

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)
        with self._lock:
            _MemoryTransaction(self._documents).set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        validate_document_path(path)
        with self._lock:
            self._documents.pop(path, None)

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        with self._lock:
            working = deepcopy(self._documents)
            result = operation(_MemoryTransaction(working))
            self._documents = working
            return result

    def dump(self) -> dict[str, Document]:
        """Return an isolated snapshot for hermetic tests and diagnostics."""

        with self._lock:
            return deepcopy(self._documents)


class _GoogleTransaction:
    def __init__(self, client: Any, transaction: Any) -> None:
        self._client = client
        self._transaction = transaction

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        snapshot = self._client.document(path).get(transaction=self._transaction)
        value = snapshot.to_dict() if snapshot.exists else None
        return deepcopy(value) if value is not None else None

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)
        self._transaction.set(
            self._client.document(path),
            deepcopy(value),
            merge=merge,
        )

    def delete(self, path: str) -> None:
        validate_document_path(path)
        self._transaction.delete(self._client.document(path))


class GoogleFirestoreDocumentBackend:
    """Firestore adapter with one five-attempt budget for aborted commits.

    A client is required so construction never performs implicit ADC or a
    network call. Each outer attempt gives the SDK one commit attempt; a fresh
    transaction then rereads state after contention.
    """

    def __init__(
        self,
        *,
        client: Any,
        transactional: Any | None = None,
        sleeper: Sleeper = sleep,
        retry_delay: RetryDelay = _default_retry_delay,
    ) -> None:
        self._client = client
        self._transactional = transactional or firestore.transactional
        self._sleeper = sleeper
        self._retry_delay = retry_delay

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        snapshot = self._client.document(path).get()
        value = snapshot.to_dict() if snapshot.exists else None
        return deepcopy(value) if value is not None else None

    def list_collection(self, path: str, *, limit: int) -> list[Document]:
        _validate_collection_limit(limit)
        validate_collection_path(path)
        documents: list[Document] = []
        for snapshot in self._client.collection(path).limit(limit).stream():
            value = snapshot.to_dict()
            if value is not None:
                documents.append(deepcopy(value))
        return documents

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)
        self._client.document(path).set(deepcopy(value), merge=merge)

    def delete(self, path: str) -> None:
        validate_document_path(path)
        self._client.document(path).delete()

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        last_abort: Aborted | None = None
        for attempt in range(1, FIRESTORE_TRANSACTION_MAX_ATTEMPTS + 1):
            transaction = self._client.transaction(max_attempts=1)

            def execute(raw_transaction: Any) -> T:
                return operation(_GoogleTransaction(self._client, raw_transaction))

            try:
                return cast(T, self._transactional(execute)(transaction))
            except Aborted as error:
                last_abort = error
            except ValueError as error:
                if not isinstance(error.__cause__, Aborted):
                    raise
                last_abort = error.__cause__

            if attempt < FIRESTORE_TRANSACTION_MAX_ATTEMPTS:
                delay = self._retry_delay(attempt)
                if delay <= 0:
                    raise ValueError("transaction retry delay must be positive")
                self._sleeper(delay)

        raise RetryableDocumentTransactionError(
            "document transaction is temporarily contended"
        ) from last_abort
