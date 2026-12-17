"""Durable local SQLite transactional DocumentBackend adapter.

Preserves Firestore's exact path validation, collection listing, and
read-before-write transaction rules while storing documents locally in WAL mode
under an exclusive single-process file lock.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import IO, TypeVar, cast

from companion_gateway.runtime.documents import (
    DOCUMENT_COLLECTION_LIMIT,
    Document,
    DocumentTransaction,
    ReadAfterWriteError,
    validate_collection_path,
    validate_document_path,
)

T = TypeVar("T")

MAX_DOCUMENT_BYTES = 950_000


class DocumentSizeLimitError(ValueError):
    """Encoded JSON document exceeded the 950 KB single-document cap."""

    status_code = 413


class SqliteProcessLockError(ValueError):
    """Another process already holds the exclusive SQLite lock file."""


def _collection_of(document_path: str) -> str:
    return document_path.rsplit("/", 1)[0]


def _encode_document(value: Document) -> str:
    encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if len(encoded.encode("utf-8")) > MAX_DOCUMENT_BYTES:
        raise DocumentSizeLimitError(
            f"Document exceeds maximum storage limit ({MAX_DOCUMENT_BYTES} bytes)"
        )
    return encoded


def _decode_document(payload: str) -> Document:
    loaded = json.loads(payload)
    if not isinstance(loaded, dict):
        raise ValueError("stored SQLite document payload must decode to an object")
    return cast(Document, loaded)


def _validate_limit(limit: int) -> None:
    if not 1 <= limit <= DOCUMENT_COLLECTION_LIMIT:
        raise ValueError(f"limit must be between 1 and {DOCUMENT_COLLECTION_LIMIT}")


def _recover_session_like_document(document: Document) -> bool:
    """Fence interrupted transient session/handoff fields on exclusive SQLite boot."""

    changed = False
    if "_operation" in document and document.get("_operation") is not None:
        document["_operation"] = None
        changed = True
    controller = document.get("controller")
    if isinstance(controller, dict) and controller.get("expires_at", 0):
        controller["expires_at"] = 0
        changed = True
    for field in ("messages", "inquiries"):
        items = document.get(field)
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict) and entry.get("status") == "pending":
                    entry["status"] = "failed"
                    entry["error"] = (
                        "Provider delivery outcome is unknown; retry the same message ID to reconcile"
                    )
                    changed = True
    status = document.get("status")
    if status == "starting":
        document["status"] = "failed"
        document["error"] = "Provider setup was interrupted; End test reconciles cleanup"
        changed = True
    elif status == "ending":
        document["status"] = "ended"
        document["cleanup_status"] = "failed"
        document["error"] = "Provider cleanup was interrupted; retry End test"
        changed = True
    elif status == "claiming":
        document["status"] = "pending"
        changed = True
    if document.get("status") == "ended" and document.get("summary_status") == "pending":
        document["summary_status"] = "failed"
        changed = True
    if document.get("summary_inflight") is True:
        document["summary_inflight"] = False
        changed = True
    return changed


class _SqliteTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        self._staged: dict[str, Document | None] = {}
        self._wrote = False

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        if self._wrote:
            raise ReadAfterWriteError("read after write is not allowed in a transaction")
        row = self._connection.execute(
            "SELECT payload FROM documents WHERE path = ?",
            (path,),
        ).fetchone()
        if row is None:
            return None
        return _decode_document(str(row[0]))

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)
        self._wrote = True
        incoming = deepcopy(value)
        if merge:
            if path in self._staged:
                existing = deepcopy(self._staged[path]) if self._staged[path] is not None else None
            else:
                row = self._connection.execute(
                    "SELECT payload FROM documents WHERE path = ?",
                    (path,),
                ).fetchone()
                existing = _decode_document(str(row[0])) if row is not None else None
            if existing is not None:
                existing.update(incoming)
                incoming = existing
        _encode_document(incoming)
        self._staged[path] = incoming

    def delete(self, path: str) -> None:
        validate_document_path(path)
        self._wrote = True
        self._staged[path] = None

    def flush(self) -> None:
        for path, value in self._staged.items():
            if value is None:
                self._connection.execute("DELETE FROM documents WHERE path = ?", (path,))
            else:
                self._connection.execute(
                    "INSERT INTO documents (path, collection, payload) VALUES (?, ?, ?) "
                    "ON CONFLICT(path) DO UPDATE SET collection = excluded.collection, payload = excluded.payload",
                    (path, _collection_of(path), _encode_document(value)),
                )


class SqliteDocumentBackend:
    """Single-process WAL SQLite adapter implementing DocumentBackend."""

    persisted_to = "sqlite"

    def __init__(self, path: str | Path) -> None:
        raw_path = str(path)
        self._path = raw_path
        self._lock = threading.RLock()
        self._process_lock: IO[str] | None = None
        self._closed = False

        if raw_path != ":memory:":
            import fcntl

            resolved = Path(raw_path)
            resolved.parent.mkdir(parents=True, exist_ok=True)
            lock_handle = open(f"{resolved}.lock", "a+", encoding="utf-8")
            try:
                fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                lock_handle.close()
                raise SqliteProcessLockError(
                    "The local SQLite document store permits one server process; another owns this database"
                ) from None
            self._process_lock = lock_handle
            descriptor = os.open(str(resolved), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                os.fchmod(descriptor, 0o600)
            finally:
                os.close(descriptor)
            connect_target = str(resolved)
        else:
            connect_target = ":memory:"

        self._db = sqlite3.connect(
            connect_target,
            check_same_thread=False,
            isolation_level=None,
        )
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS documents (
                path TEXT PRIMARY KEY,
                collection TEXT NOT NULL,
                payload TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_documents_collection
                ON documents (collection, path);
            """
        )

    @property
    def path(self) -> str:
        return self._path

    def get(self, path: str) -> Document | None:
        validate_document_path(path)
        with self._lock:
            row = self._db.execute(
                "SELECT payload FROM documents WHERE path = ?",
                (path,),
            ).fetchone()
        if row is None:
            return None
        return _decode_document(str(row[0]))

    def list_collection(self, path: str, *, limit: int) -> list[Document]:
        _validate_limit(limit)
        validate_collection_path(path)
        normalized = path.rstrip("/")
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM documents WHERE collection = ? ORDER BY path ASC LIMIT ?",
                (normalized, limit),
            ).fetchall()
        return [_decode_document(str(row[0])) for row in rows]

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        validate_document_path(path)

        def write(tx: DocumentTransaction) -> None:
            tx.set(path, value, merge=merge)

        self.run_transaction(write)

    def delete(self, path: str) -> None:
        validate_document_path(path)
        with self._lock:
            self._db.execute("DELETE FROM documents WHERE path = ?", (path,))

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            tx = _SqliteTransaction(self._db)
            try:
                result = operation(tx)
                tx.flush()
                self._db.execute("COMMIT")
                return result
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def recover_interrupted_documents(self, namespace: str | None = None) -> int:
        """Recover interrupted non-strict session/handoff documents after restart."""

        prefix = f"namespaces/{namespace}/" if namespace else ""
        skip_prefix = f"namespaces/{namespace}/components/callLifecycle/" if namespace else None
        recovered = 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if prefix:
                    rows = self._db.execute(
                        "SELECT path, payload FROM documents WHERE path >= ? AND path < ?",
                        (prefix, prefix[:-1] + "0"),
                    ).fetchall()
                else:
                    rows = self._db.execute("SELECT path, payload FROM documents").fetchall()
                for raw_path, raw_payload in rows:
                    doc_path = str(raw_path)
                    if skip_prefix and doc_path.startswith(skip_prefix):
                        continue
                    if "/components/callLifecycle/" in doc_path:
                        continue
                    document = _decode_document(str(raw_payload))
                    if _recover_session_like_document(document):
                        self._db.execute(
                            "UPDATE documents SET payload = ? WHERE path = ?",
                            (_encode_document(document), doc_path),
                        )
                        recovered += 1
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return recovered

    def dump(self) -> dict[str, Document]:
        with self._lock:
            rows = self._db.execute(
                "SELECT path, payload FROM documents ORDER BY path ASC"
            ).fetchall()
        return {str(path): _decode_document(str(payload)) for path, payload in rows}

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._db.close()
            finally:
                if self._process_lock is not None:
                    try:
                        import fcntl

                        fcntl.flock(self._process_lock.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
                    self._process_lock.close()
                    self._process_lock = None

    def __del__(self) -> None:  # pragma: no cover - defensive cleanup
        try:
            self.close()
        except Exception:
            pass
