"""Atomic paired-call binding and exact cleanup fences."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TypeVar

import pytest

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.runtime.documents import Document, DocumentTransaction, InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
T = TypeVar("T")


class _ExplodingTransaction:
    def __init__(self, transaction: DocumentTransaction, *, fail_on_write: int) -> None:
        self._transaction = transaction
        self._fail_on_write = fail_on_write
        self._writes = 0

    def get(self, path: str) -> Document | None:
        return self._transaction.get(path)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        self._writes += 1
        if self._writes == self._fail_on_write:
            raise RuntimeError("deliberate transaction write failure")
        self._transaction.set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        self._writes += 1
        if self._writes == self._fail_on_write:
            raise RuntimeError("deliberate transaction write failure")
        self._transaction.delete(path)


class _ExplodingBackend(InMemoryDocumentBackend):
    def __init__(self) -> None:
        super().__init__()
        self.fail_on_write: int | None = None

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        fail_on_write = self.fail_on_write
        if fail_on_write is None:
            return super().run_transaction(operation)
        self.fail_on_write = None
        return super().run_transaction(
            lambda transaction: operation(_ExplodingTransaction(transaction, fail_on_write=fail_on_write))
        )


def _service(
    backend: InMemoryDocumentBackend | None = None,
) -> tuple[AccessService, InMemoryDocumentBackend]:
    document_backend = backend or InMemoryDocumentBackend()
    service = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(document_backend, namespace="demo"),
        cookie_codec=SessionCookieCodec(b"a" * 32),
        cookie_policy=CookiePolicy(),
        clock=lambda: NOW,
    )
    return service, document_backend


def _join(
    service: AccessService,
    *,
    role: str,
    controller_id: str,
    suffix: str,
) -> str:
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    created = service.create_session(
        request=SessionCreateRequest.model_validate(
            {
                "tenantSlug": "gecx",
                "instanceSlug": "main-room",
                "role": role,
                "controllerId": controller_id,
            }
        ),
        browser_cookie=browser.value,
        idempotency_key=f"join-{role}-{suffix}",
    )
    return created.cookie.value


def _joined_pair(
    backend: InMemoryDocumentBackend | None = None,
) -> tuple[AccessService, InMemoryDocumentBackend, str, str]:
    service, document_backend = _service(backend)
    caller_cookie = _join(
        service,
        role="caller",
        controller_id="caller-controller",
        suffix="0001",
    )
    agent_cookie = _join(
        service,
        role="agent",
        controller_id="agent-controller",
        suffix="00001",
    )
    return service, document_backend, caller_cookie, agent_cookie


def _session_documents(
    service: AccessService,
    backend: InMemoryDocumentBackend,
) -> tuple[Document, Document]:
    room = backend.get(service.repository.room_path)
    assert room is not None
    caller_id = room["caller_session_id"]
    agent_id = room["agent_session_id"]
    assert isinstance(caller_id, str)
    assert isinstance(agent_id, str)
    caller = backend.get(service.repository.session_path(caller_id))
    agent = backend.get(service.repository.session_path(agent_id))
    assert caller is not None
    assert agent is not None
    return caller, agent


def test_agent_binds_both_room_sessions_and_same_call_retry_is_idempotent() -> None:
    service, backend, _, agent_cookie = _joined_pair()

    first = service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )
    replay = service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )

    caller, agent = _session_documents(service, backend)
    assert first.conversation_id == "call-12345678"
    assert first.caller_session_id == caller["id"]
    assert first.agent_session_id == agent["id"]
    assert replay == first
    assert caller["active_call_id"] == "call-12345678"
    assert agent["active_call_id"] == "call-12345678"


def test_same_call_retry_survives_caller_disconnect_but_a_new_call_does_not() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    committed = service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )
    service.clock = lambda: NOW + timedelta(seconds=31)
    renewed_agent = service.claim_controller(
        agent_cookie,
        controller_id="agent-controller",
        take_over=False,
    )

    replay = service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=renewed_agent.epoch,
        conversation_id="call-12345678",
    )
    assert replay == committed

    with pytest.raises(AccessError) as conflicting:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=renewed_agent.epoch,
            conversation_id="call-87654321",
        )
    assert conflicting.value.code == "CALL_BINDING_CONFLICT"
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] == "call-12345678"
    assert agent["active_call_id"] == "call-12345678"


def test_two_different_calls_race_with_exactly_one_winner() -> None:
    service, backend, _, agent_cookie = _joined_pair()

    def bind(conversation_id: str) -> str:
        try:
            service.bind_paired_call(
                agent_cookie,
                controller_id="agent-controller",
                controller_epoch=1,
                conversation_id=conversation_id,
            )
        except AccessError as error:
            return error.code
        return conversation_id

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(bind, ["call-11111111", "call-22222222"]))

    assert results.count("CALL_BINDING_CONFLICT") == 1
    winner = next(result for result in results if result != "CALL_BINDING_CONFLICT")
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] == winner
    assert agent["active_call_id"] == winner


def test_transaction_failure_cannot_partially_bind_the_pair() -> None:
    backend = _ExplodingBackend()
    service, _, _, agent_cookie = _joined_pair(backend)
    backend.fail_on_write = 2

    with pytest.raises(RuntimeError, match="deliberate transaction write failure"):
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )

    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] is None
    assert agent["active_call_id"] is None


def test_stale_or_taken_over_agent_controller_cannot_bind() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    service.claim_controller(
        agent_cookie,
        controller_id="agent-controller-new",
        take_over=True,
    )

    with pytest.raises(AccessError) as caught:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )

    assert caught.value.code == "STALE_CONTROLLER"
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] is None
    assert agent["active_call_id"] is None


def test_disconnected_caller_controller_cannot_be_silently_paired() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    service.clock = lambda: NOW + timedelta(seconds=31)
    renewed_agent = service.claim_controller(
        agent_cookie,
        controller_id="agent-controller",
        take_over=False,
    )

    with pytest.raises(AccessError) as caught:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=renewed_agent.epoch,
            conversation_id="call-12345678",
        )

    assert caught.value.code == "PAIR_UNAVAILABLE"
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] is None
    assert agent["active_call_id"] is None


def test_expired_caller_session_cannot_be_paired() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    caller, _ = _session_documents(service, backend)
    caller_id = caller["id"]
    assert isinstance(caller_id, str)
    backend.set(
        service.repository.session_path(caller_id),
        {**caller, "expires_at": NOW},
    )

    with pytest.raises(AccessError) as caught:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )

    assert caught.value.code == "PAIR_UNAVAILABLE"
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] is None
    assert agent["active_call_id"] is None


def test_pair_binding_revalidates_room_pointer_and_generation() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    caller, _ = _session_documents(service, backend)
    caller_id = caller["id"]
    assert isinstance(caller_id, str)
    backend.set(
        service.repository.session_path(caller_id),
        {**caller, "room_generation": 2},
    )

    with pytest.raises(AccessError) as stale_generation:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )
    assert stale_generation.value.code == "PAIR_UNAVAILABLE"

    backend.set(service.repository.session_path(caller_id), caller)
    room = backend.get(service.repository.room_path)
    assert room is not None
    backend.set(
        service.repository.room_path,
        {**room, "caller_session_id": "different-caller-session"},
    )
    with pytest.raises(AccessError) as stale_pointer:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )
    assert stale_pointer.value.code == "PAIR_UNAVAILABLE"


def test_wrong_role_browser_and_unbounded_identifiers_are_denied() -> None:
    service, backend, caller_cookie, _ = _joined_pair()

    with pytest.raises(AccessError) as wrong_role:
        service.bind_paired_call(
            caller_cookie,
            controller_id="caller-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )
    assert wrong_role.value.status_code == 403
    assert wrong_role.value.code == "AGENT_ROLE_REQUIRED"

    with pytest.raises(AccessError) as wrong_credential:
        service.bind_paired_call(
            service.prime_browser_cookie(None).cookie.value,  # type: ignore[union-attr]
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )
    assert wrong_credential.value.status_code == 401

    with pytest.raises(AccessError) as invalid_call:
        service.bind_paired_call(
            caller_cookie,
            controller_id="caller-controller",
            controller_epoch=1,
            conversation_id="x" * 129,
        )
    assert invalid_call.value.status_code == 422
    assert invalid_call.value.code == "INVALID_IDENTIFIER"

    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] is None
    assert agent["active_call_id"] is None


def test_cleanup_is_idempotent_and_requires_an_exact_two_session_match() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )

    assert service.unbind_paired_call("call-12345678") is True
    assert service.unbind_paired_call("call-12345678") is False

    service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-abcdefgh",
    )
    with pytest.raises(AccessError) as wrong_call:
        service.unbind_paired_call("call-87654321")
    assert wrong_call.value.code == "CALL_BINDING_CONFLICT"

    room = backend.get(service.repository.room_path)
    assert room is not None
    agent_id = room["agent_session_id"]
    assert isinstance(agent_id, str)
    agent = backend.get(service.repository.session_path(agent_id))
    assert agent is not None
    backend.set(
        service.repository.session_path(agent_id),
        {**agent, "active_call_id": None},
    )
    with pytest.raises(AccessError) as partial:
        service.unbind_paired_call("call-abcdefgh")
    assert partial.value.code == "CALL_BINDING_CONFLICT"

    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] == "call-abcdefgh"
    assert agent["active_call_id"] is None


def test_cleanup_transaction_failure_preserves_both_exact_bindings() -> None:
    backend = _ExplodingBackend()
    service, _, _, agent_cookie = _joined_pair(backend)
    service.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )
    backend.fail_on_write = 2

    with pytest.raises(RuntimeError, match="deliberate transaction write failure"):
        service.unbind_paired_call("call-12345678")

    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] == "call-12345678"
    assert agent["active_call_id"] == "call-12345678"


def test_bind_fails_closed_when_existing_pair_state_is_partial() -> None:
    service, backend, _, agent_cookie = _joined_pair()
    caller, _ = _session_documents(service, backend)
    caller_id = caller["id"]
    assert isinstance(caller_id, str)
    backend.set(
        service.repository.session_path(caller_id),
        {**caller, "active_call_id": "call-12345678"},
    )

    with pytest.raises(AccessError) as caught:
        service.bind_paired_call(
            agent_cookie,
            controller_id="agent-controller",
            controller_epoch=1,
            conversation_id="call-12345678",
        )

    assert caught.value.code == "CALL_BINDING_CONFLICT"
    caller, agent = _session_documents(service, backend)
    assert caller["active_call_id"] == "call-12345678"
    assert agent["active_call_id"] is None
