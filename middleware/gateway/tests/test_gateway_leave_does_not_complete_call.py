"""REQ-I12b: leaving never completes the provider conversation mid-call.

Pins the structural claim in ``docs/requirements/register-history.md`` (REQ-I12b) with actual
tests: an agent leaving the session, releasing tab-controller authority, or
letting its call-presence lease lapse must never reach the provider's
``complete`` call while the call is ``active``. Only an explicit End (or
Reset) action may complete the provider conversation. Uses a real
``AccessService`` and ``CallLifecycleService`` wired together exactly as
``companion_gateway.main`` wires them (via ``AccessCallAdapter``), with a fake provider
that records its own ``complete`` calls -- no mocking of internals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.models import CallLifecycleSettings, ProviderBindingRecord
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.runtime.documents import InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 15, 0, tzinfo=UTC)
CALLER_CONTROLLER = "caller-controller"
AGENT_CONTROLLER = "agent-controller"


@dataclass
class _Clock:
    value: datetime = NOW

    def __call__(self) -> datetime:
        return self.value

    def advance(self, *, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


@dataclass
class _FakeProvider:
    """Records every provider lifecycle call it receives; nothing else."""

    complete_calls: list[str] = field(default_factory=list)
    setup_calls: list[str] = field(default_factory=list)
    binding: ProviderBinding = field(
        default_factory=lambda: ProviderBinding(
            conversation_id="provider-conversation-0001",
            conversation_name=(
                "projects/demo-project/locations/us-central1/conversations/provider-conversation-0001"
            ),
            agent_participant_id="agent-participant-0001",
            agent_participant_name=(
                "projects/demo-project/locations/us-central1/conversations/"
                "provider-conversation-0001/participants/agent-participant-0001"
            ),
            caller_participant_id="caller-participant-0001",
            caller_participant_name=(
                "projects/demo-project/locations/us-central1/conversations/"
                "provider-conversation-0001/participants/caller-participant-0001"
            ),
        )
    )

    def setup(self, *, call_id: str, modality: str) -> ProviderBinding:
        del modality
        self.setup_calls.append(call_id)
        return self.binding

    def reconcile_setup(self, *, call_id: str, modality: str) -> ProviderBinding | None:
        del modality
        return self.binding

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == self.binding.conversation_id
        self.complete_calls.append(call_id)

    def cleanup_orphan(self, *, call_id: str) -> None:
        del call_id


@dataclass
class _Harness:
    access: AccessService
    lifecycle: CallLifecycleService
    provider: _FakeProvider
    clock: _Clock
    caller_cookie: str
    agent_cookie: str


def _join(service: AccessService, *, role: str, controller_id: str, suffix: str) -> str:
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


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    clock = _Clock()
    access = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(backend, namespace="demo"),
        cookie_codec=SessionCookieCodec(b"r" * 32),
        cookie_policy=CookiePolicy(),
        clock=clock,
    )
    caller_cookie = _join(access, role="caller", controller_id=CALLER_CONTROLLER, suffix="0001")
    agent_cookie = _join(access, role="agent", controller_id=AGENT_CONTROLLER, suffix="00001")
    provider = _FakeProvider()
    adapter = AccessCallAdapter(access)
    lifecycle = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
            max_call_seconds=1800,
            presence_lease_seconds=45,
        ),
        repository=CallLifecycleRepository(backend, namespace="demo"),
        access_authority=adapter,
        pair_binding=adapter,
        provider_lifecycle=provider,
        identity_factory=lambda: "call-00000001",
        clock=clock,
    )
    return _Harness(
        access=access,
        lifecycle=lifecycle,
        provider=provider,
        clock=clock,
        caller_cookie=caller_cookie,
        agent_cookie=agent_cookie,
    )


def _start_active_chat_call(harness: _Harness) -> str:
    """Reach an ``active`` chat call: no media step, so accept lands it directly."""

    harness.lifecycle.set_presence(
        harness.agent_cookie,
        controller_id=AGENT_CONTROLLER,
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    offer = harness.lifecycle.start_call(
        harness.caller_cookie,
        controller_id=CALLER_CONTROLLER,
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )
    call = harness.lifecycle.accept_call(
        harness.agent_cookie,
        controller_id=AGENT_CONTROLLER,
        controller_epoch=1,
        call_id=offer.call.id,
        idempotency_key="accept-key-00001",
    )
    assert call.state == "active"
    assert call.terminal_intent is None
    return call.id


def test_agent_leaving_the_session_mid_call_is_refused_and_never_completes_provider() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)

    with pytest.raises(AccessError) as caught:
        harness.access.end_session(
            harness.agent_cookie,
            controller_id=AGENT_CONTROLLER,
            controller_epoch=1,
        )
    assert caught.value.code == "ACTIVE_CALL"

    assert harness.provider.complete_calls == []
    call = harness.lifecycle.get_call(call_id)
    assert call.state == "active"
    assert call.terminal_intent is None
    # The seat stays bound to the call; the gateway never tore it down.
    room = harness.access.room_status()
    assert room.agent_status.occupancy == "claimed"


def test_caller_leaving_the_session_mid_call_is_refused_and_never_completes_provider() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)

    with pytest.raises(AccessError) as caught:
        harness.access.end_session(
            harness.caller_cookie,
            controller_id=CALLER_CONTROLLER,
            controller_epoch=1,
        )
    assert caught.value.code == "ACTIVE_CALL"

    assert harness.provider.complete_calls == []
    assert harness.lifecycle.get_call(call_id).state == "active"


def test_controller_release_mid_call_never_completes_provider() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)

    released = harness.access.release_controller(
        harness.agent_cookie,
        controller_id=AGENT_CONTROLLER,
        controller_epoch=1,
    )

    assert released.controller_id is None
    assert harness.provider.complete_calls == []
    call = harness.lifecycle.get_call(call_id)
    assert call.state == "active"
    assert call.terminal_intent is None
    # The call binding itself is untouched by releasing tab-controller authority.
    current_session = harness.access.current_session(
        harness.agent_cookie,
        controller_id=AGENT_CONTROLLER,
    )
    assert current_session.active_call_id == call_id


def test_caller_controller_release_mid_call_never_completes_provider() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)

    harness.access.release_controller(
        harness.caller_cookie,
        controller_id=CALLER_CONTROLLER,
        controller_epoch=1,
    )

    assert harness.provider.complete_calls == []
    assert harness.lifecycle.get_call(call_id).state == "active"


def test_presence_lease_lapsing_mid_call_never_completes_provider() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)
    assert harness.lifecycle.current_presence().state == "active"

    # Advance well past the configured presence lease with no heartbeat at all.
    harness.clock.advance(seconds=45 + 1)
    outcome = harness.lifecycle.reconcile()

    assert outcome == "complete"
    assert harness.provider.complete_calls == []
    call = harness.lifecycle.get_call(call_id)
    assert call.state == "active"
    assert call.terminal_intent is None
    # An "active" presence is never auto-offlined by a lapsed lease; only an
    # "available" (not yet on a call) presence is reaped this way.
    assert harness.lifecycle.current_presence().state == "active"


def test_disconnected_controller_grace_lapsing_mid_call_never_completes_provider() -> None:
    """The seat's own disconnected-release grace, not just an explicit release."""

    harness = _harness()
    call_id = _start_active_chat_call(harness)

    # Past both the controller lease and the disconnected-release grace with
    # no explicit release and no heartbeat at all.
    harness.clock.advance(seconds=30 + 7 * 60 + 1)

    current_session = harness.access.current_session(
        harness.agent_cookie,
        controller_id=AGENT_CONTROLLER,
    )
    assert current_session.active_call_id == call_id
    assert harness.access.room_status().agent_status.occupancy == "claimed"
    assert harness.provider.complete_calls == []
    assert harness.lifecycle.get_call(call_id).state == "active"


def test_explicit_end_completes_the_provider_exactly_once() -> None:
    harness = _harness()
    call_id = _start_active_chat_call(harness)

    ended = harness.lifecycle.end_call(
        harness.caller_cookie,
        controller_id=CALLER_CONTROLLER,
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )

    assert ended.state == "complete"
    assert ended.terminal_intent is not None
    assert ended.terminal_intent.reason == "end"
    assert harness.provider.complete_calls == [call_id]

    # A replay of the same idempotent End does not complete it again.
    replay = harness.lifecycle.end_call(
        harness.caller_cookie,
        controller_id=CALLER_CONTROLLER,
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )
    assert replay == ended
    assert harness.provider.complete_calls == [call_id]
