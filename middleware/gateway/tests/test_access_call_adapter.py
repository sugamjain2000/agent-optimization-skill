"""Production adapter from signed access authority to call lifecycle ports."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.models import CallLifecycleError
from companion_gateway.runtime.documents import InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def _join(
    service: AccessService,
    *,
    role: str,
    controller_id: str,
    suffix: str,
) -> str:
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    return service.create_session(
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
    ).cookie.value


def _joined() -> tuple[
    AccessService,
    AccessCallAdapter,
    InMemoryDocumentBackend,
    _Clock,
    str,
    str,
]:
    backend = InMemoryDocumentBackend()
    clock = _Clock()
    service = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(backend, namespace="demo"),
        cookie_codec=SessionCookieCodec(b"a" * 32),
        cookie_policy=CookiePolicy(),
        clock=clock,
    )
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
    return service, AccessCallAdapter(service), backend, clock, caller_cookie, agent_cookie


def _room_ids(service: AccessService, backend: InMemoryDocumentBackend) -> tuple[str, str]:
    room = backend.get(service.repository.room_path)
    assert room is not None
    caller_id = room["caller_session_id"]
    agent_id = room["agent_session_id"]
    assert isinstance(caller_id, str)
    assert isinstance(agent_id, str)
    return caller_id, agent_id


def test_adapter_authenticates_real_cookie_and_derives_atomic_room_pair() -> None:
    service, adapter, backend, _, caller_cookie, _ = _joined()
    before = backend.dump()

    caller = adapter.require_actor(
        caller_cookie,
        controller_id="caller-controller",
        controller_epoch=1,
        expected_role="caller",
        now=NOW,
    )
    pair = adapter.require_room_pair(caller, now=NOW)

    caller_id, agent_id = _room_ids(service, backend)
    assert caller.session_id == caller_id
    assert caller.active_call_id is None
    assert pair.caller_session_id == caller_id
    assert pair.agent_session_id == agent_id
    assert pair.agent_controller_id == "agent-controller"
    assert pair.agent_controller_epoch == 1
    assert backend.dump() == before


@pytest.mark.parametrize("failure", ["tampered-cookie", "wrong-role", "stale-controller"])
def test_adapter_fails_closed_without_mutating_access_state(failure: str) -> None:
    service, adapter, backend, _, caller_cookie, _ = _joined()
    cookie = caller_cookie
    controller_id = "caller-controller"
    controller_epoch = 1
    expected_role = "caller"
    if failure == "tampered-cookie":
        cookie = caller_cookie + "tampered"
    elif failure == "wrong-role":
        expected_role = "agent"
    else:
        service.claim_controller(
            caller_cookie,
            controller_id="replacement-controller",
            take_over=True,
        )
    before = backend.dump()

    with pytest.raises(CallLifecycleError):
        adapter.require_actor(
            cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            expected_role=expected_role,
            now=NOW,
        )

    assert backend.dump() == before


@pytest.mark.parametrize(
    ("target", "replacement", "expected_code"),
    [
        ("caller-session", {"room_generation": 2}, "PAIR_UNAVAILABLE"),
        ("caller-session", {"expires_at": NOW}, "PAIR_UNAVAILABLE"),
        ("agent-session", {"role": "caller"}, "PAIR_UNAVAILABLE"),
        ("room", {"agent_session_id": "different-agent-session"}, "PAIR_UNAVAILABLE"),
        (
            "agent-controller",
            {"lease_expires_at": NOW},
            "PAIR_UNAVAILABLE",
        ),
    ],
)
def test_room_pair_lookup_rejects_pointer_role_generation_and_agent_controller_drift(
    target: str,
    replacement: dict[str, object],
    expected_code: str,
) -> None:
    service, adapter, backend, _, caller_cookie, _ = _joined()
    caller = adapter.require_actor(
        caller_cookie,
        controller_id="caller-controller",
        controller_epoch=1,
        expected_role="caller",
        now=NOW,
    )
    caller_id, agent_id = _room_ids(service, backend)
    if target == "room":
        path = service.repository.room_path
    elif target == "caller-session":
        path = service.repository.session_path(caller_id)
    elif target == "agent-session":
        path = service.repository.session_path(agent_id)
    else:
        path = service.repository.controller_path(agent_id)
    current = backend.get(path)
    assert current is not None
    backend.set(path, {**current, **replacement})
    before = backend.dump()

    with pytest.raises(CallLifecycleError) as caught:
        adapter.require_room_pair(caller, now=NOW)

    assert caught.value.code == expected_code
    assert backend.dump() == before


def test_room_pair_lookup_rechecks_exact_caller_controller_in_one_transaction() -> None:
    service, adapter, backend, _, caller_cookie, _ = _joined()
    caller = adapter.require_actor(
        caller_cookie,
        controller_id="caller-controller",
        controller_epoch=1,
        expected_role="caller",
        now=NOW,
    )
    service.claim_controller(
        caller_cookie,
        controller_id="replacement-controller",
        take_over=True,
    )
    before = backend.dump()

    with pytest.raises(CallLifecycleError) as caught:
        adapter.require_room_pair(caller, now=NOW)

    assert caught.value.code == "STALE_CONTROLLER"
    assert backend.dump() == before


def test_adapter_delegates_exact_pair_binding_and_maps_safe_failure() -> None:
    _, adapter, _, _, caller_cookie, agent_cookie = _joined()
    binding = adapter.bind_paired_call(
        agent_cookie,
        controller_id="agent-controller",
        controller_epoch=1,
        conversation_id="call-12345678",
    )
    assert binding.conversation_id == "call-12345678"

    with pytest.raises(CallLifecycleError) as wrong_role:
        adapter.bind_paired_call(
            caller_cookie,
            controller_id="caller-controller",
            controller_epoch=1,
            conversation_id="call-87654321",
        )
    assert wrong_role.value.code == "AGENT_ROLE_REQUIRED"


def test_room_pair_lookup_rejects_disconnected_caller_controller() -> None:
    service, adapter, _, clock, caller_cookie, agent_cookie = _joined()
    caller = adapter.require_actor(
        caller_cookie,
        controller_id="caller-controller",
        controller_epoch=1,
        expected_role="caller",
        now=NOW,
    )
    clock.now += timedelta(seconds=31)
    service.claim_controller(
        agent_cookie,
        controller_id="agent-controller",
        take_over=False,
    )

    with pytest.raises(CallLifecycleError) as caught:
        adapter.require_room_pair(caller, now=clock.now)

    assert caught.value.code == "STALE_CONTROLLER"


@pytest.mark.parametrize("bound_roles", [("caller",), ("agent",), ("caller", "agent")])
def test_room_pair_lookup_rejects_any_existing_access_call_binding(
    bound_roles: tuple[str, ...],
) -> None:
    service, adapter, backend, _, caller_cookie, _ = _joined()
    caller = adapter.require_actor(
        caller_cookie,
        controller_id="caller-controller",
        controller_epoch=1,
        expected_role="caller",
        now=NOW,
    )
    caller_id, agent_id = _room_ids(service, backend)
    ids = {"caller": caller_id, "agent": agent_id}
    for role in bound_roles:
        path = service.repository.session_path(ids[role])
        session = backend.get(path)
        assert session is not None
        backend.set(path, {**session, "active_call_id": "call-old-000001"})
    before = backend.dump()

    with pytest.raises(CallLifecycleError) as caught:
        adapter.require_room_pair(caller, now=NOW)

    assert caught.value.code == "PAIR_UNAVAILABLE"
    assert backend.dump() == before
