from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.calls.deadline import CallDeadlineMonitor
from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleError,
    CallLifecycleSettings,
    PairedBinding,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.lifecycle import RuntimeLifecycle

NOW = datetime(2026, 8, 29, 15, 0, tzinfo=UTC)


@dataclass
class _Clock:
    value: datetime = NOW

    def __call__(self) -> datetime:
        return self.value

    def advance(self, *, seconds: int) -> None:
        self.value += timedelta(seconds=seconds)


class _Authority:
    def __init__(self) -> None:
        self.actors = {
            "caller": AuthorizedActor(
                session_id="caller-session-0001",
                role="caller",
                room_slug="main-room",
                room_generation=1,
                controller_id="caller-controller",
                controller_epoch=1,
            ),
            "agent": AuthorizedActor(
                session_id="agent-session-00001",
                role="agent",
                room_slug="main-room",
                room_generation=1,
                controller_id="agent-controller",
                controller_epoch=1,
            ),
        }
        self.authority_checks = 0

    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        del now
        self.authority_checks += 1
        expected_cookie = f"{expected_role}-cookie-secret"
        actor = self.actors.get(expected_role)
        if (
            actor is None
            or session_cookie != expected_cookie
            or actor.controller_id != controller_id
            or actor.controller_epoch != controller_epoch
        ):
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor.model_copy(deep=True)

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del now
        if actor != self.actors["caller"]:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return RoomPair(
            room_slug="main-room",
            room_generation=1,
            caller_session_id=self.actors["caller"].session_id,
            agent_session_id=self.actors["agent"].session_id,
            agent_controller_id=self.actors["agent"].controller_id,
            agent_controller_epoch=self.actors["agent"].controller_epoch,
        )


class _PairBinding:
    def __init__(self, authority: _Authority) -> None:
        self.authority = authority
        self.bind_calls: list[str] = []
        self.unbind_calls: list[str] = []
        self.unbind_failures = 0
        self.lose_unbind_response = False

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> PairedBinding:
        del session_cookie, controller_id, controller_epoch
        self.bind_calls.append(conversation_id)
        for role in ("caller", "agent"):
            self.authority.actors[role].active_call_id = conversation_id
        return PairedBinding(
            conversation_id=conversation_id,
            caller_session_id=self.authority.actors["caller"].session_id,
            agent_session_id=self.authority.actors["agent"].session_id,
        )

    def unbind_paired_call(self, conversation_id: str) -> bool:
        self.unbind_calls.append(conversation_id)
        if self.unbind_failures:
            self.unbind_failures -= 1
            raise RuntimeError("synthetic access cleanup failure")
        current = tuple(self.authority.actors[role].active_call_id for role in ("caller", "agent"))
        if current == (None, None):
            return False
        assert current == (conversation_id, conversation_id)
        for role in ("caller", "agent"):
            self.authority.actors[role].active_call_id = None
        if self.lose_unbind_response:
            self.lose_unbind_response = False
            raise RuntimeError("synthetic lost unbind response")
        return True


class _Provider:
    def __init__(self) -> None:
        self.setup_calls: list[str] = []
        self.reconcile_calls: list[str] = []
        self.complete_calls: list[str] = []
        self.orphan_cleanup_calls: list[str] = []
        self.setup_failures = 0
        self.reconcile_failures = 0
        self.complete_failures = 0
        self.binding = ProviderBinding(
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

    def setup(self, *, call_id: str, modality: str) -> ProviderBinding:
        del modality
        self.setup_calls.append(call_id)
        if self.setup_failures:
            self.setup_failures -= 1
            raise RuntimeError("synthetic provider setup failure")
        return self.binding

    def reconcile_setup(self, *, call_id: str, modality: str) -> ProviderBinding | None:
        del modality
        self.reconcile_calls.append(call_id)
        if self.reconcile_failures:
            self.reconcile_failures -= 1
            raise RuntimeError("synthetic provider reconciliation failure")
        return self.binding

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == self.binding.conversation_id
        self.complete_calls.append(call_id)
        if self.complete_failures:
            self.complete_failures -= 1
            raise RuntimeError("synthetic provider completion failure")

    def cleanup_orphan(self, *, call_id: str) -> None:
        self.orphan_cleanup_calls.append(call_id)


class _Media:
    def __init__(self) -> None:
        self.cleanup_calls: list[str] = []
        self.cleanup_states: list[str] = []
        self.cleanup_failures = 0

    def cleanup(self, *, call_id: str, terminal_state: str) -> None:
        assert terminal_state in {"complete", "failed"}
        self.cleanup_calls.append(call_id)
        self.cleanup_states.append(terminal_state)
        if self.cleanup_failures:
            self.cleanup_failures -= 1
            raise RuntimeError("synthetic media cleanup failure")


@dataclass
class _Harness:
    service: CallLifecycleService
    backend: InMemoryDocumentBackend
    authority: _Authority
    pair: _PairBinding
    provider: _Provider
    media: _Media
    clock: _Clock


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    authority = _Authority()
    pair = _PairBinding(authority)
    provider = _Provider()
    media = _Media()
    clock = _Clock()
    service = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
            max_call_seconds=60,
            provider_setup_attempt_seconds=5,
            cleanup_attempt_seconds=5,
        ),
        repository=CallLifecycleRepository(backend, namespace="demo"),
        access_authority=authority,
        pair_binding=pair,
        pair_cleanup=pair,
        provider_lifecycle=provider,
        media_lifecycle=media,
        identity_factory=lambda: "call-00000001",
        clock=clock,
    )
    return _Harness(service, backend, authority, pair, provider, media, clock)


def _offer_and_accept(harness: _Harness, *, modality: str = "chat") -> str:
    harness.service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    result = harness.service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality=modality,
        idempotency_key="start-key-000001",
    )
    call = harness.service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=result.call.id,
        idempotency_key="accept-key-00001",
    )
    assert call.pair_binding_state == "ready"
    return call.id


def test_chat_activates_only_after_durable_provider_binding() -> None:
    harness = _harness()

    call_id = _offer_and_accept(harness)

    call = harness.service.get_call(call_id)
    assert call.state == "active"
    assert call.provider_setup_state == "ready"
    assert call.media_readiness_state == "not_required"
    assert call.active_at == NOW
    assert call.provider_binding is not None
    assert "projects/" not in repr(call)


def test_accepted_call_expires_at_exact_configured_boundary_and_releases_capacity() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)

    harness.clock.advance(seconds=59)
    assert harness.service.reconcile() == "complete"
    assert harness.service.get_call(call_id).state == "active"

    harness.clock.advance(seconds=1)
    assert harness.service.reconcile() == "complete"

    expired = harness.service.get_call(call_id)
    assert expired.state == "failed"
    assert expired.failure_code == "CALL_DURATION_EXCEEDED"
    assert expired.terminal_intent is not None
    assert expired.terminal_intent.reason == "failure"
    assert expired.ended_at == NOW + timedelta(seconds=60)
    assert harness.provider.complete_calls == [call_id]
    assert harness.pair.unbind_calls == [call_id]
    assert harness.service.repository.current_call() is None
    assert harness.service.current_presence().state == "offline"


def test_deadline_cleanup_uncertainty_keeps_call_reserved_and_retries_same_terminal_work() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    harness.provider.complete_failures = 1
    harness.clock.advance(seconds=60)

    assert harness.service.reconcile() == "incomplete"
    uncertain = harness.service.get_call(call_id)
    assert uncertain.failure_code == "CALL_DURATION_EXCEEDED"
    assert uncertain.provider_cleanup.state == "uncertain"
    assert uncertain.media_cleanup.state == "complete"
    assert uncertain.access_cleanup.state == "requested"
    assert harness.service.repository.current_call() is not None

    assert harness.service.reconcile() == "complete"
    assert harness.provider.complete_calls == [call_id, call_id]
    assert harness.media.cleanup_calls == [call_id]
    assert harness.pair.unbind_calls == [call_id]
    assert harness.service.repository.current_call() is None


@pytest.mark.asyncio
async def test_idle_call_expires_without_browser_traffic_and_monitor_task_stops_cleanly() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)
    lifecycle = RuntimeLifecycle()
    lifecycle.mark_reconciled()
    expired = asyncio.Event()
    block = asyncio.Event()
    sleeps = 0

    async def sleep(_delay: float) -> None:
        nonlocal sleeps
        sleeps += 1
        if sleeps == 1:
            harness.clock.advance(seconds=60)
            return
        expired.set()
        await block.wait()

    monitor = CallDeadlineMonitor(
        service=harness.service,
        lifecycle=lifecycle,
        sleep=sleep,
    )
    await monitor.start()
    await asyncio.wait_for(expired.wait(), timeout=1)

    terminal = harness.service.get_call(call_id)
    assert terminal.failure_code == "CALL_DURATION_EXCEEDED"
    assert harness.service.repository.current_call() is None
    assert lifecycle.snapshot().state == "ready"
    await monitor.aclose()
    assert monitor.running is False


def test_uncertain_provider_setup_never_claims_active_and_reconciles_on_exact_retry() -> None:
    harness = _harness()
    harness.provider.setup_failures = 1
    harness.provider.reconcile_failures = 1
    harness.service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    offer = harness.service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )

    with pytest.raises(CallLifecycleError, match="reconciled") as raised:
        harness.service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.call.id,
            idempotency_key="accept-key-00001",
        )
    assert raised.value.code == "PROVIDER_SETUP_UNCERTAIN"
    uncertain = harness.service.get_call(offer.call.id)
    assert uncertain.state == "connecting"
    assert uncertain.provider_setup_state == "uncertain"
    assert uncertain.active_at is None

    recovered = harness.service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.call.id,
        idempotency_key="accept-key-00001",
    )
    assert recovered.state == "active"
    assert harness.provider.setup_calls == [offer.call.id]
    assert harness.provider.reconcile_calls == [offer.call.id, offer.call.id]


def test_malformed_provider_binding_fails_closed_without_echoing_resource_content() -> None:
    harness = _harness()
    sentinel = "PRIVATE_PROVIDER_RESOURCE_SENTINEL"
    harness.provider.binding = ProviderBinding(
        conversation_id="provider-conversation-0001",
        conversation_name=sentinel,
        agent_participant_id="agent-participant-0001",
        agent_participant_name=sentinel,
        caller_participant_id="caller-participant-0001",
        caller_participant_name=sentinel,
    )
    harness.service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    offer = harness.service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )

    with pytest.raises(CallLifecycleError) as raised:
        harness.service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.call.id,
            idempotency_key="accept-key-00001",
        )

    assert raised.value.code == "PROVIDER_SETUP_UNCERTAIN"
    assert sentinel not in str(raised.value)
    call = harness.service.get_call(offer.call.id)
    assert call.provider_binding is None
    assert sentinel not in repr(call)


def test_voice_remains_connecting_until_real_media_is_ready() -> None:
    harness = _harness()

    call_id = _offer_and_accept(harness, modality="voice")

    call = harness.service.get_call(call_id)
    assert call.provider_setup_state == "ready"
    assert call.media_readiness_state == "not_ready"
    assert call.state == "connecting"
    assert call.active_at is None


def test_voice_requires_both_exact_role_media_generations_before_activation() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    repository = harness.service.repository

    caller_generation = repository.open_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        now=harness.clock(),
    )
    caller_ready = repository.mark_media_ready(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=caller_generation,
        now=harness.clock(),
    )

    assert caller_ready.state == "connecting"
    assert caller_ready.media_readiness_state == "not_ready"
    assert caller_ready.media_readiness.caller.ready is True
    assert caller_ready.media_readiness.agent.ready is False

    # An exact duplicate is idempotent and cannot count as the other role.
    duplicate = repository.mark_media_ready(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=caller_generation,
        now=harness.clock(),
    )
    assert duplicate == caller_ready
    assert duplicate.state == "connecting"

    agent_generation = repository.open_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="agent",
        now=harness.clock(),
    )
    active = repository.mark_media_ready(
        settings=harness.service.settings,
        call_id=call_id,
        role="agent",
        generation=agent_generation,
        now=harness.clock(),
    )

    assert active.state == "active"
    assert active.media_readiness_state == "ready"
    assert active.active_at == NOW

    reconnecting = repository.disconnect_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=caller_generation,
        now=harness.clock(),
    )
    assert reconnecting.state == "reconnecting"
    assert reconnecting.media_readiness_state == "not_ready"

    replacement_generation = repository.open_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        now=harness.clock(),
    )
    recovered = repository.mark_media_ready(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=replacement_generation,
        now=harness.clock(),
    )
    assert recovered.state == "active"
    assert recovered.active_at == NOW


def test_stale_media_generation_is_fenced_and_stale_disconnect_is_idempotent() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    repository = harness.service.repository

    caller_generation = repository.open_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        now=harness.clock(),
    )
    repository.mark_media_ready(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=caller_generation,
        now=harness.clock(),
    )
    replacement_generation = repository.open_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        now=harness.clock(),
    )

    with pytest.raises(CallLifecycleError) as stale:
        repository.mark_media_ready(
            settings=harness.service.settings,
            call_id=call_id,
            role="caller",
            generation=caller_generation,
            now=harness.clock(),
        )
    assert stale.value.code == "MEDIA_GENERATION_STALE"

    before_disconnect = harness.service.get_call(call_id)
    stale_disconnect = repository.disconnect_media_generation(
        settings=harness.service.settings,
        call_id=call_id,
        role="caller",
        generation=caller_generation,
        now=harness.clock(),
    )
    assert stale_disconnect == before_disconnect
    assert stale_disconnect.media_readiness.caller.generation == replacement_generation


def test_terminal_intent_fences_capacity_until_all_cleanup_is_terminal_across_restart() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    harness.provider.complete_failures = 1

    ended = harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )

    assert ended.state == "complete"
    assert ended.terminal_intent is not None
    assert ended.terminal_intent.reason == "end"
    assert ended.provider_cleanup.state == "uncertain"
    assert ended.media_cleanup.state == "complete"
    assert ended.access_cleanup.state == "requested"
    assert harness.pair.unbind_calls == []
    assert tuple(harness.authority.actors[role].active_call_id for role in ("caller", "agent")) == (
        call_id,
        call_id,
    )
    assert harness.service.repository.current_call() is not None

    restarted = CallLifecycleService(
        settings=harness.service.settings,
        repository=CallLifecycleRepository(harness.backend, namespace="demo"),
        access_authority=harness.authority,
        pair_binding=harness.pair,
        pair_cleanup=harness.pair,
        provider_lifecycle=harness.provider,
        media_lifecycle=harness.media,
        clock=harness.clock,
    )
    restarted.reconcile()

    completed = restarted.get_call(call_id)
    assert completed.provider_cleanup.state == "complete"
    assert completed.media_cleanup.state == "complete"
    assert completed.access_cleanup.state == "complete"
    assert restarted.repository.current_call() is None
    assert tuple(harness.authority.actors[role].active_call_id for role in ("caller", "agent")) == (
        None,
        None,
    )
    assert restarted.current_presence().state == "offline"


@pytest.mark.parametrize("reason", ["end", "reset", "failure"])
def test_every_terminal_path_completes_media_cleanup_with_exact_state(reason: str) -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")

    if reason == "end":
        terminal = harness.service.end_call(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="end-key-0000001",
        )
    elif reason == "reset":
        terminal = harness.service.reset_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="reset-key-00001",
        )
    else:
        terminal = harness.service.fail_call(
            call_id=call_id,
            failure_code="VOICE_MEDIA_FAILED",
            idempotency_key="failure-key-0001",
        )

    assert terminal.media_cleanup.state == "complete"
    assert harness.media.cleanup_calls == [call_id]
    assert harness.media.cleanup_states == ["failed" if reason == "failure" else "complete"]


def test_cleanup_claim_lease_survives_process_loss_and_retries_after_deadline() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)
    harness.provider.complete_failures = 1
    harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )
    abandoned = harness.service.repository.claim_cleanup(
        settings=harness.service.settings,
        call_id=call_id,
        target="provider",
        attempt_id="abandoned-attempt-0001",
        now=harness.clock(),
    )
    assert abandoned is not None

    restarted = CallLifecycleService(
        settings=harness.service.settings,
        repository=CallLifecycleRepository(harness.backend, namespace="demo"),
        access_authority=harness.authority,
        pair_binding=harness.pair,
        pair_cleanup=harness.pair,
        provider_lifecycle=harness.provider,
        media_lifecycle=harness.media,
        clock=harness.clock,
    )
    restarted.reconcile()
    assert harness.provider.complete_calls == [call_id]
    assert restarted.repository.current_call() is not None

    harness.clock.advance(seconds=6)
    restarted.reconcile()
    assert harness.provider.complete_calls == [call_id, call_id]
    assert restarted.repository.current_call() is None


def test_lost_access_cleanup_response_is_reconciled_without_early_release() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)
    harness.pair.lose_unbind_response = True

    ended = harness.service.reset_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="reset-key-00001",
    )

    assert ended.terminal_intent is not None
    assert ended.terminal_intent.reason == "reset"
    assert ended.access_cleanup.state == "uncertain"
    assert harness.service.repository.current_call() is not None
    assert tuple(harness.authority.actors[role].active_call_id for role in ("caller", "agent")) == (
        None,
        None,
    )

    harness.service.reconcile()

    assert harness.service.get_call(call_id).access_cleanup.state == "complete"
    assert harness.service.repository.current_call() is None
    assert harness.pair.unbind_calls == [call_id, call_id]


def test_provider_setup_uncertainty_uses_orphan_cleanup_before_unbinding() -> None:
    harness = _harness()
    harness.provider.setup_failures = 1
    harness.provider.reconcile_failures = 1
    harness.service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    offer = harness.service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )
    with pytest.raises(CallLifecycleError):
        harness.service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.call.id,
            idempotency_key="accept-key-00001",
        )

    failed = harness.service.fail_call(
        call_id=offer.call.id,
        failure_code="RUNTIME_SETUP_FAILED",
        idempotency_key="failure-key-0001",
    )

    assert failed.state == "failed"
    assert failed.terminal_intent is not None
    assert failed.terminal_intent.reason == "failure"
    assert harness.provider.orphan_cleanup_calls == [offer.call.id]
    assert harness.pair.unbind_calls == [offer.call.id]


def test_terminal_idempotency_is_exact_and_unauthorized_requests_have_no_side_effects() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)
    calls_before = len(harness.provider.complete_calls)

    with pytest.raises(CallLifecycleError) as raised:
        harness.service.end_call(
            "wrong-cookie",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="end-key-0000001",
        )
    assert raised.value.code == "AUTHORITY_DENIED"
    assert len(harness.provider.complete_calls) == calls_before
    assert harness.pair.unbind_calls == []

    first = harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )
    replay = harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )
    assert replay == first
    assert harness.provider.complete_calls == [call_id]
    assert harness.pair.unbind_calls == [call_id]

    harness.authority.actors["caller"].controller_id = "caller-controller-new"
    harness.authority.actors["caller"].controller_epoch = 2
    with pytest.raises(CallLifecycleError) as conflict:
        harness.service.end_call(
            "caller-cookie-secret",
            controller_id="caller-controller-new",
            controller_epoch=2,
            call_id=call_id,
            idempotency_key="end-key-0000001",
        )
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"
    assert harness.provider.complete_calls == [call_id]


def test_corrupted_call_family_fails_before_any_external_cleanup() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    call_path = harness.service.repository.call_path(call_id)
    stored = harness.backend.get(call_path)
    assert stored is not None
    stored["agent_session_id"] = "different-agent-session"
    harness.backend.set(call_path, stored)

    with pytest.raises(CallLifecycleError) as raised:
        harness.service.end_call(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="end-key-0000001",
        )

    assert raised.value.code == "LIFECYCLE_STATE_CONFLICT"
    assert harness.provider.complete_calls == []
    assert harness.media.cleanup_calls == []
    assert harness.pair.unbind_calls == []


def test_late_provider_policy_is_explicit_and_never_reopens_terminal_call() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness)
    assert harness.service.provider_delivery_policy(call_id) == "accept"

    harness.provider.complete_failures = 1
    harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )

    assert harness.service.provider_delivery_policy(call_id) == "drop_terminal"
    assert harness.service.get_call(call_id).state == "complete"


def test_cleanup_retries_capped_and_exhausted_fences_capacity() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    harness.provider.complete_failures = 10

    ended = harness.service.end_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="end-key-0000001",
    )
    assert ended.state == "complete"
    assert ended.provider_cleanup.state == "uncertain"
    assert ended.provider_cleanup.attempts == 1
    assert ended.provider_cleanup.exhausted is False

    # Attempts 2 through 5
    for attempt in range(2, 6):
        harness.clock.advance(seconds=6)
        outcome = harness.service.reconcile()
        assert outcome == "incomplete"
        call = harness.service.get_call(call_id)
        assert call.provider_cleanup.attempts == attempt
        if attempt < 5:
            assert call.provider_cleanup.state == "uncertain"
            assert call.provider_cleanup.exhausted is False
        else:
            assert call.provider_cleanup.state == "exhausted"
            assert call.provider_cleanup.exhausted is True
            assert call.provider_cleanup.failure_code == "PROVIDER_CLEANUP_EXHAUSTED"

    # Subsequent reconciliation must not claim or increment exhausted targets
    harness.clock.advance(seconds=6)
    outcome = harness.service.reconcile()
    assert outcome == "incomplete"
    call_after = harness.service.get_call(call_id)
    assert call_after.provider_cleanup.attempts == 5
    assert call_after.provider_cleanup.state == "exhausted"
    assert call_after.provider_cleanup.exhausted is True

    # Room capacity remains occupied, admission not reopened
    assert harness.service.repository.current_call() is not None
    assert harness.service.repository.current_call().id == call_id


def test_cleanup_concurrent_claims_are_fenced() -> None:
    harness = _harness()
    call_id = _offer_and_accept(harness, modality="voice")
    harness.service.repository.request_terminal(
        settings=harness.service.settings,
        actor=None,
        call_id=call_id,
        reason="end",
        failure_code=None,
        actor_digest="0" * 64,
        key_digest="1" * 64,
        request_digest="2" * 64,
        now=harness.clock(),
    )
    first_claim = harness.service.repository.claim_cleanup(
        settings=harness.service.settings,
        call_id=call_id,
        target="provider",
        attempt_id="first-attempt-001",
        now=harness.clock(),
    )
    assert first_claim is not None

    # Concurrent claim while first claim is in progress
    second_claim = harness.service.repository.claim_cleanup(
        settings=harness.service.settings,
        call_id=call_id,
        target="provider",
        attempt_id="concurrent-attempt-002",
        now=harness.clock(),
    )
    assert second_claim is None


def test_end_waits_for_in_flight_submission_and_settles() -> None:
    import threading
    import time

    harness = _harness()
    call_id = _offer_and_accept(harness)

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def in_flight_worker() -> None:
        with harness.service.submission_locks.hold(call_id):
            started.set()
            release.wait(timeout=5)
        finished.set()

    t = threading.Thread(target=in_flight_worker)
    t.start()
    started.wait(timeout=5)

    def end_worker() -> None:
        harness.service.end_call(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="end-key-with-lock",
        )

    end_thread = threading.Thread(target=end_worker)
    end_thread.start()

    time.sleep(0.1)

    call = harness.service.get_call(call_id)
    assert call.terminal_intent is not None
    assert call.terminal_intent.reason == "end"

    release.set()
    end_thread.join(timeout=5)
    t.join(timeout=5)

    call_completed = harness.service.get_call(call_id)
    assert call_completed.provider_cleanup.state == "complete"
    assert harness.provider.complete_calls == [call_id]


def test_delayed_provider_setup_completes_conversation_after_end_or_reset() -> None:
    harness = _harness()
    harness.service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    result = harness.service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality="chat",
        idempotency_key="start-key-000001",
    )
    call_id = result.call.id

    original_setup = harness.provider.setup

    def setup_with_concurrent_end(*, call_id: str, modality: str) -> ProviderBinding:
        binding = original_setup(call_id=call_id, modality=modality)
        harness.service.end_call(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=call_id,
            idempotency_key="end-key-during-setup",
        )
        return binding

    harness.provider.setup = setup_with_concurrent_end

    harness.service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=call_id,
        idempotency_key="accept-key-00001",
    )

    call = harness.service.get_call(call_id)
    assert call.terminal_intent is not None
    assert call.provider_setup_state == "ready"
    assert call.provider_binding is not None
    assert call.provider_cleanup.state == "complete"
    assert call_id in harness.provider.complete_calls
