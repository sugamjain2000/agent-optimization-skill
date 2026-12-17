"""Tests for Wave 1 Slice 5: SqliteDocumentBackend, AgentSeatStore, and HandoffBoard."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from companion_gateway.calls.agent_seat import AgentSeatOccupiedError, AgentSeatStore
from companion_gateway.config import ConsoleConfig, StorageConfig
from companion_gateway.handoff import HandoffBoard
from companion_gateway.main import create_app
from companion_gateway.runtime.documents import (
    DocumentTransaction,
    InMemoryDocumentBackend,
    ReadAfterWriteError,
)
from companion_gateway.runtime.sqlite_documents import (
    DocumentSizeLimitError,
    SqliteDocumentBackend,
    SqliteProcessLockError,
)


def test_sqlite_document_backend_crud_transactions_locks_and_recovery(tmp_path: Path) -> None:
    db_path = tmp_path / "gateway.sqlite3"
    backend = SqliteDocumentBackend(db_path)
    try:
        assert backend.persisted_to == "sqlite"
        backend.set("namespaces/demo-console/items/doc-b", {"id": "doc-b", "count": 2})
        backend.set("namespaces/demo-console/items/doc-a", {"id": "doc-a", "count": 1})
        backend.set("namespaces/demo-console/items/doc-a", {"extra": True}, merge=True)

        fetched = backend.get("namespaces/demo-console/items/doc-a")
        assert fetched == {"id": "doc-a", "count": 1, "extra": True}

        listed = backend.list_collection("namespaces/demo-console/items", limit=10)
        assert [d["id"] for d in listed] == ["doc-a", "doc-b"]

        # Read-before-write transaction rule matches Firestore
        def _bad_tx(tx: DocumentTransaction) -> None:
            tx.set("namespaces/demo-console/items/doc-a", {"id": "doc-a", "count": 9})
            tx.get("namespaces/demo-console/items/doc-b")

        with pytest.raises(ReadAfterWriteError):
            backend.run_transaction(_bad_tx)

        # 950 KB document size cap enforced
        with pytest.raises(DocumentSizeLimitError):
            backend.set(
                "namespaces/demo-console/items/huge",
                {"blob": "x" * 960_000},
            )

        # Exclusive single-process lock prevents a second backend from opening the same file
        with pytest.raises(SqliteProcessLockError):
            SqliteDocumentBackend(db_path)

        # Seed interrupted transient session documents and verify startup recovery
        backend.set(
            "namespaces/demo-console/sessions/sess-1",
            {
                "status": "starting",
                "_operation": "setup",
                "summary_inflight": True,
                "messages": [{"id": "m1", "status": "pending"}],
            },
        )
        backend.set(
            "namespaces/demo-console/sessions/sess-2",
            {"status": "ending", "summary_status": "pending"},
        )
        backend.set(
            "namespaces/demo-console/handoffs/hoff-1",
            {"status": "claiming"},
        )
        recovered = backend.recover_interrupted_documents("demo-console")
        assert recovered == 3

        s1 = backend.get("namespaces/demo-console/sessions/sess-1")
        assert s1 is not None
        assert s1["status"] == "failed"
        assert s1["_operation"] is None
        assert s1["summary_inflight"] is False
        assert s1["messages"][0]["status"] == "failed"

        s2 = backend.get("namespaces/demo-console/sessions/sess-2")
        assert s2 is not None
        assert s2["status"] == "ended"
        assert s2["summary_status"] == "failed"

        h1 = backend.get("namespaces/demo-console/handoffs/hoff-1")
        assert h1 is not None
        assert h1["status"] == "pending"
    finally:
        backend.close()


def test_create_app_with_sqlite_storage_reports_durable_sqlite_and_persists_across_restarts(
    tmp_path: Path,
) -> None:
    db_file = tmp_path / "durable.sqlite3"
    cfg = ConsoleConfig(
        storage=StorageConfig(
            mode="sqlite",
            namespace="demo-console",
            sqlite_path=str(db_file),
        )
    )
    origin_headers = {"Origin": "http://127.0.0.1:5173"}

    app1 = create_app(cfg)
    with TestClient(app1) as client1:
        ready = client1.get("/api/readyz")
        assert ready.status_code == 200
        assert ready.json()["persistence"]["profile"] == "durable_sqlite"

        claim = client1.post(
            "/api/v1/agent-seat",
            json={"tab_id": "tab-alpha", "operator_id": "op-1"},
            headers=origin_headers,
        )
        assert claim.status_code == 200
        assert claim.json()["occupied"] is True
        assert claim.json()["epoch"] == 1

        enq = client1.post(
            "/api/v1/handoff/session_start",
            json={
                "id": "hoff-sqlite-1",
                "reason": "[pause] Billing escalation",
                "customer_id": "CUST-42",
                "customer_name": "Alex Rivera",
                "verified": True,
                "details": {"tier": "platinum", "api_key": "must-not-persist"},
            },
            headers=origin_headers,
        )
        assert enq.status_code == 200
        assert "api_key" not in enq.json()["handoff"]["details"]

    # Second app instance opens the same SQLite database cleanly after first lifespan closed lock
    app2 = create_app(cfg)
    with TestClient(app2) as client2:
        seat = client2.get("/api/v1/agent-seat").json()
        assert seat["occupied"] is True
        assert seat["tabId"] == "tab-alpha"

        conflict = client2.post(
            "/api/v1/agent-seat",
            json={"tab_id": "tab-beta", "operator_id": "op-1", "force": False},
            headers=origin_headers,
        )
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "AGENT_SEAT_OCCUPIED"
        assert conflict.json()["error"]["holderTabId"] == "tab-alpha"

        takeover = client2.post(
            "/api/v1/agent-seat",
            json={"tab_id": "tab-beta", "operator_id": "op-1", "force": True},
            headers=origin_headers,
        )
        assert takeover.status_code == 200
        assert takeover.json()["tabId"] == "tab-beta"
        assert takeover.json()["epoch"] == 2

        handoffs = client2.get("/api/v1/backplane/handoff").json()
        assert handoffs["current"]["id"] == "hoff-sqlite-1"
        assert handoffs["current"]["customerName"] == "Alex Rivera"


def test_agent_seat_store_and_handoff_board_privacy_and_double_claim_guards() -> None:
    mem = InMemoryDocumentBackend()
    now = 1_000.0
    seat = AgentSeatStore(mem, lease_seconds=60, clock=lambda: now)
    first = seat.claim(tab_id="tab-1", operator_id="agent-a")
    assert first["epoch"] == 1
    with pytest.raises(AgentSeatOccupiedError):
        seat.claim(tab_id="tab-2", operator_id="agent-a", force=False)
    released = seat.release(tab_id="tab-1", operator_id="agent-a")
    assert released["occupied"] is False

    board = HandoffBoard(mem, clock=lambda: now)
    # Unverified caller: customerId & customerName hidden in whisper payload, secrets scrubbed
    unverified = board.enqueue(
        handoff_id="hoff-unv",
        reason="[sigh] Lost card",
        customer_id="CUST-999",
        customer_name="Unverified Person",
        verified=False,
        va_turns=[{"role": "USER", "text": "[pause] Someone took my wallet"}],
        details={"card_last4": "4242", "password": "secret", "ssn": "000-00-0000"},
    )
    whisper = unverified.to_whisper_payload()
    assert whisper["customerId"] is None
    assert whisper["customerName"] is None
    assert whisper["verified"] is False
    assert whisper["reason"] == "Lost card"
    assert whisper["details"] == {"card_last4": "4242"}

    claimed = board.claim("hoff-unv", conversation_id="call-100")
    assert claimed is not None
    assert claimed.status == "claimed"
    # Competing call cannot steal an already-claimed handoff
    assert board.claim("hoff-unv", conversation_id="call-200") is None
    # Same call re-claiming is idempotent
    assert board.claim("hoff-unv", conversation_id="call-100") is not None

    completed_count = board.complete_for_conversation("call-100")
    assert completed_count == 1
    assert board.list_handoffs(include_completed=False) == []
