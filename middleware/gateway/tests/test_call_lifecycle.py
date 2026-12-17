"""One-room call offer, presence, and paired-binding lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TypeVar

import pytest
from pydantic import ValidationError

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleSettings,
    CallRecord,
    PairedBinding,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleError, CallLifecycleService
from companion_gateway.runtime.documents import Document, DocumentTransaction, InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
T = TypeVar("T")


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


class _Authority:
    def __init__(self) -> None:
        self.caller = AuthorizedActor(
            session_id="caller-session-0001",
            role="caller",
            room_slug="main-room",
            room_generation=1,
            controller_id="caller-controller",
            controller_epoch=1,
        )
        self.agent = AuthorizedActor(
            session_id="agent-session-00001",
            role="agent",
            room_slug="main-room",
            room_generation=1,
            controller_id="agent-controller",
            controller_epoch=1,
        )
        self.agent_controller_active = True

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
        actors = {"caller-cookie-secret": self.caller, "agent-cookie-secret": self.agent}
        actor = actors.get(session_cookie)
        if (
            actor is None
            or actor.role != expected_role
            or actor.controller_id != controller_id
            or actor.controller_epoch != controller_epoch
        ):
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del now
        if not self.agent_controller_active:
            raise CallLifecycleError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")
        if actor.room_slug != self.caller.room_slug or actor.room_generation != 1:
            raise CallLifecycleError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")
        return RoomPair(
            room_slug="main-room",
            room_generation=1,
            caller_session_id=self.caller.session_id,
            agent_session_id=self.agent.session_id,
            agent_controller_id=self.agent.controller_id,
            agent_controller_epoch=self.agent.controller_epoch,
        )


class _PairBinder:
    def __init__(self) -> None:
        self.failures = 0
        self.calls: list[tuple[str, str, int, str]] = []
        self.on_bind: Callable[[], None] | None = None

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> object:
        self.calls.append((session_cookie, controller_id, controller_epoch, conversation_id))
        if self.failures:
            self.failures -= 1
            raise RuntimeError("deliberate lost pair-binding response")
        if self.on_bind is not None:
            self.on_bind()
        return PairedBinding(
            conversation_id=conversation_id,
            caller_session_id="caller-session-0001",
            agent_session_id="agent-session-00001",
        )


class _RecordingRateFence:
    def __init__(self) -> None:
        self.lifecycle_calls: list[tuple[str, str | None]] = []

    def lifecycle(self, *, actor: str, now: datetime, room: str | None = None) -> None:
        del now
        self.lifecycle_calls.append((actor, room))


class _ExplodingTransaction:
    def __init__(self, transaction: DocumentTransaction, *, fail_on_write: int) -> None:
        self._transaction = transaction
        self._fail_on_write = fail_on_write
        self._writes = 0
        self.failed = False

    def get(self, path: str) -> Document | None:
        return self._transaction.get(path)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        self._writes += 1
        if self._writes == self._fail_on_write:
            self.failed = True
            raise RuntimeError("deliberate transaction write failure")
        self._transaction.set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        self._writes += 1
        if self._writes == self._fail_on_write:
            self.failed = True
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
        wrapper: _ExplodingTransaction | None = None

        def execute(transaction: DocumentTransaction) -> T:
            nonlocal wrapper
            wrapper = _ExplodingTransaction(transaction, fail_on_write=fail_on_write)
            return operation(wrapper)

        try:
            return super().run_transaction(execute)
        finally:
            if wrapper is not None and wrapper.failed:
                self.fail_on_write = None


def _service(
    *,
    backend: InMemoryDocumentBackend | None = None,
    settings: CallLifecycleSettings | None = None,
) -> tuple[
    CallLifecycleService,
    InMemoryDocumentBackend,
    _Authority,
    _PairBinder,
    _Clock,
]:
    documents = backend or InMemoryDocumentBackend()
    authority = _Authority()
    binder = _PairBinder()
    clock = _Clock()
    identities = iter(f"call-{number:08d}" for number in range(1, 100))
    service = CallLifecycleService(
        settings=settings
        or CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(documents, namespace="demo"),
        access_authority=authority,
        pair_binding=binder,
        identity_factory=lambda: next(identities),
        clock=clock,
    )
    return service, documents, authority, binder, clock


def _available(service: CallLifecycleService, *, key: str = "presence-key-0001") -> None:
    result = service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key=key,
    )
    assert result.state == "available"


def _offer(
    service: CallLifecycleService,
    *,
    modality: str = "voice",
    key: str = "start-key-000001",
) -> CallRecord:
    result = service.start_call(
        "caller-cookie-secret",
        controller_id="caller-controller",
        controller_epoch=1,
        modality=modality,
        idempotency_key=key,
    )
    return result.call


def test_models_reject_unsafe_ids_and_unrecognized_modality() -> None:
    with pytest.raises(ValidationError):
        CallLifecycleSettings(namespace="../escape", room_slug="main-room", room_generation=1)
    with pytest.raises(CallLifecycleError) as caught:
        service, *_ = _service()
        _offer(service, modality="video")
    assert caught.value.code == "INVALID_MODALITY"


def test_available_presence_heartbeat_is_fenced_and_stale_presence_goes_offline() -> None:
    service, _, authority, _, clock = _service()
    _available(service)

    heartbeat = service.heartbeat_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
    )
    assert heartbeat.state == "available"
    assert heartbeat.version == 2

    authority.agent = authority.agent.model_copy(update={"controller_epoch": 2})
    with pytest.raises(CallLifecycleError) as stale:
        service.heartbeat_presence(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
        )
    assert stale.value.code == "AUTHORITY_DENIED"

    clock.now += timedelta(seconds=46)
    service.reconcile()
    assert service.current_presence().state == "offline"


def test_heartbeat_during_a_live_offer_renews_the_reservation_instead_of_conflicting() -> None:
    # The Agent browser heartbeats on its own timer, so a Caller start that lands
    # between two beats used to surface as AGENT_UNAVAILABLE and drop the seat
    # (and with it the offer) before the Agent could accept.
    service, _, _, _, clock = _service()
    _available(service)
    offer = _offer(service, modality="chat")
    reserved = service.current_presence()
    assert reserved.state == "reserved"

    clock.now += timedelta(seconds=15)
    heartbeat = service.heartbeat_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
    )
    assert heartbeat.state == "reserved"
    assert heartbeat.reserved_call_id == offer.id
    assert heartbeat.version == reserved.version + 1
    assert heartbeat.lease_expires_at > reserved.lease_expires_at
    assert service.get_current_agent_offer(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
    ) is not None


def test_presence_idempotency_replays_exact_request_and_rejects_changed_payload() -> None:
    service, backend, *_ = _service()
    first = service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    replay = service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="available",
        idempotency_key="presence-key-0001",
    )
    assert replay == first

    with pytest.raises(CallLifecycleError) as changed:
        service.set_presence(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            target_state="offline",
            idempotency_key="presence-key-0001",
        )
    assert changed.value.code == "IDEMPOTENCY_CONFLICT"
    persisted = repr(backend.dump())
    assert "presence-key-0001" not in persisted
    assert "agent-cookie-secret" not in persisted


def test_presence_key_cannot_cross_a_controller_epoch() -> None:
    service, _, authority, _, _ = _service()
    _available(service)
    authority.agent = authority.agent.model_copy(update={"controller_epoch": 2})

    with pytest.raises(CallLifecycleError) as changed:
        service.set_presence(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=2,
            target_state="available",
            idempotency_key="presence-key-0001",
        )
    assert changed.value.code == "IDEMPOTENCY_CONFLICT"


def test_only_current_agent_controller_can_publish_presence() -> None:
    service, *_ = _service()
    with pytest.raises(CallLifecycleError) as role_confused:
        service.set_presence(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            target_state="available",
            idempotency_key="presence-key-0001",
        )
    assert role_confused.value.code == "AUTHORITY_DENIED"


def test_call_actions_cannot_confuse_caller_and_agent_roles() -> None:
    service, *_ = _service()
    _available(service)
    with pytest.raises(CallLifecycleError) as agent_start:
        service.start_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            modality="chat",
            idempotency_key="start-key-000001",
        )
    assert agent_start.value.code == "AUTHORITY_DENIED"

    offer = _offer(service)
    with pytest.raises(CallLifecycleError) as caller_accept:
        service.accept_call(
            "caller-cookie-secret",
            controller_id="caller-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert caller_accept.value.code == "AUTHORITY_DENIED"


@pytest.mark.parametrize("action", ["accept", "decline"])
def test_invalid_browser_cannot_expire_an_offer_before_authority_fails(action: str) -> None:
    service, backend, _, _, clock = _service()
    _available(service)
    offer = _offer(service)
    clock.now += timedelta(seconds=30)
    before = backend.dump()

    with pytest.raises(CallLifecycleError) as denied:
        if action == "accept":
            service.accept_call(
                "invalid-cookie-secret",
                controller_id="agent-controller",
                controller_epoch=1,
                call_id=offer.id,
                idempotency_key="accept-key-00001",
            )
        else:
            service.decline_call(
                "invalid-cookie-secret",
                controller_id="agent-controller",
                controller_epoch=1,
                call_id=offer.id,
                idempotency_key="decline-key-0001",
            )

    assert denied.value.code == "AUTHORITY_DENIED"
    assert backend.dump() == before
    assert service.get_call(offer.id).state == "offering"
    assert service.current_presence().state == "reserved"


@pytest.mark.parametrize("failure", ["anonymous", "wrong-role", "stale-controller"])
def test_invalid_browser_action_cannot_expire_available_presence(failure: str) -> None:
    service, backend, _, _, clock = _service()
    _available(service)
    clock.now += timedelta(seconds=46)
    before = backend.dump()
    cookie = "invalid-cookie-secret"
    controller_id = "caller-controller"
    controller_epoch = 1
    if failure == "wrong-role":
        cookie = "agent-cookie-secret"
        controller_id = "agent-controller"
    elif failure == "stale-controller":
        cookie = "caller-cookie-secret"
        controller_epoch = 2

    with pytest.raises(CallLifecycleError) as denied:
        service.start_call(
            cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            modality="chat",
            idempotency_key="start-key-000001",
        )

    assert denied.value.code == "AUTHORITY_DENIED"
    assert backend.dump() == before
    assert service.current_presence().state == "available"


def test_start_offer_derives_pair_and_requires_current_available_agent() -> None:
    service, _, authority, _, _ = _service()
    with pytest.raises(CallLifecycleError) as unavailable:
        _offer(service)
    assert unavailable.value.code == "AGENT_UNAVAILABLE"

    _available(service)
    authority.agent_controller_active = False
    with pytest.raises(CallLifecycleError) as disconnected:
        _offer(service)
    assert disconnected.value.code == "PAIR_UNAVAILABLE"

    authority.agent_controller_active = True
    offer = _offer(service)
    assert offer.caller_session_id == authority.caller.session_id
    assert offer.agent_session_id == authority.agent.session_id
    assert offer.state == "offering"
    assert offer.offer_expires_at == NOW + timedelta(seconds=60)
    assert service.current_presence().state == "reserved"


def test_same_start_key_replays_and_changed_modality_fails_closed() -> None:
    service, *_ = _service()
    _available(service)
    first = _offer(service, modality="chat")
    replay = _offer(service, modality="chat")
    assert replay == first

    with pytest.raises(CallLifecycleError) as conflict:
        _offer(service, modality="voice")
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"


def test_concurrent_starts_have_exactly_one_winner() -> None:
    service, *_ = _service()
    _available(service)

    def start(key: str) -> str:
        try:
            return _offer(service, key=key).id
        except CallLifecycleError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(start, ["start-key-000001", "start-key-000002"]))

    assert results.count("ROOM_BUSY") == 1
    assert len([result for result in results if result.startswith("call-")]) == 1


def test_offer_expires_deterministically_and_clears_reservation() -> None:
    # REQ-G7: the Agent's presence lease (90s here) is still live when the
    # 60s offer window closes, so the Agent was available a moment ago and
    # did not leave — the server puts them straight back to available
    # instead of dropping them offline.
    service, _, _, _, clock = _service(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
            presence_lease_seconds=90,
        )
    )
    _available(service)
    offer = _offer(service)
    clock.now += timedelta(seconds=60)

    service.reconcile()

    assert service.get_call(offer.id).state == "expired"
    presence = service.current_presence()
    assert presence.state == "available"
    assert presence.reserved_call_id is None
    assert presence.available_since == clock.now

    with pytest.raises(CallLifecycleError) as expired:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert expired.value.code == "OFFER_EXPIRED"


def test_offer_expiry_with_a_lapsed_lease_takes_presence_offline() -> None:
    # With the default presence lease (45s) shorter than the default offer
    # window (60s) and no heartbeat while reserved, the Agent has gone stale
    # on their own by the time the offer expires — REQ-G7 only restores
    # availability for a still-live lease, so this one goes offline.
    service, _, _, _, clock = _service()
    _available(service)
    offer = _offer(service)
    clock.now += timedelta(seconds=60)

    service.reconcile()

    assert service.get_call(offer.id).state == "expired"
    presence = service.current_presence()
    assert presence.state == "offline"
    assert presence.reserved_call_id is None


def test_pending_provider_authority_tracks_live_room_and_fails_closed_on_corruption() -> None:
    service, backend, _, _, clock = _service()
    assert service.repository.has_nonterminal_current_call() is False

    _available(service)
    offer = _offer(service)
    assert service.repository.has_nonterminal_current_call() is True

    backend.delete(service.repository.call_path(offer.id))
    assert service.repository.has_nonterminal_current_call() is True

    backend.set(
        service.repository.call_path(offer.id),
        offer.model_dump(mode="python"),
    )
    clock.now += timedelta(seconds=60)
    service.reconcile()
    assert service.repository.has_nonterminal_current_call() is False


def test_accept_binds_pair_but_stays_connecting_until_provider_media_readiness() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    accepted = service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )

    assert accepted.state == "connecting"
    assert accepted.pair_binding_state == "ready"
    assert accepted.active_at is None
    assert service.current_presence().state == "active"
    assert binder.calls == [("agent-cookie-secret", "agent-controller", 1, offer.id)]


def test_accept_normalizes_the_accepted_access_service_dataclass_shape() -> None:
    @dataclass(frozen=True, slots=True)
    class AccessBinding:
        conversation_id: str
        caller_session_id: str
        agent_session_id: str

    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    def access_binding(*args: object, **kwargs: object) -> AccessBinding:
        del args, kwargs
        return AccessBinding(
            conversation_id=offer.id,
            caller_session_id="caller-session-0001",
            agent_session_id="agent-session-00001",
        )

    binder.bind_paired_call = access_binding  # type: ignore[method-assign]
    accepted = service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    assert accepted.pair_binding_state == "ready"


def test_pair_binding_failure_is_reserved_and_exact_retry_reconciles() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)
    binder.failures = 1

    with pytest.raises(CallLifecycleError) as uncertain:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert uncertain.value.code == "PAIR_BINDING_UNCERTAIN"
    compensated = service.get_call(offer.id)
    assert compensated.state == "connecting"
    assert compensated.pair_binding_state == "uncertain"
    assert service.current_presence().state == "reserved"

    recovered = service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    assert recovered.pair_binding_state == "ready"
    assert recovered.state == "connecting"
    assert service.current_presence().state == "active"
    assert len(binder.calls) == 2


def test_cross_call_duplicate_fails_authority_before_rebinding() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)
    service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )

    with pytest.raises(CallLifecycleError) as conflict:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id="call-99999999",
            idempotency_key="accept-key-00001",
        )
    assert conflict.value.code == "CALL_NOT_ASSIGNED"
    assert len(binder.calls) == 1


def test_concurrent_accepts_have_one_pair_binding_winner() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    def accept(key: str) -> str:
        try:
            return service.accept_call(
                "agent-cookie-secret",
                controller_id="agent-controller",
                controller_epoch=1,
                call_id=offer.id,
                idempotency_key=key,
            ).pair_binding_state
        except CallLifecycleError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(accept, ["accept-key-00001", "accept-key-00002"]))

    assert results.count("ready") == 1
    assert results.count("CALL_TRANSITION_CONFLICT") == 1
    assert len(binder.calls) == 1


def test_uncertain_binding_can_recover_after_controller_takeover_with_new_key() -> None:
    service, _, authority, binder, _ = _service()
    _available(service)
    offer = _offer(service)
    binder.failures = 1
    with pytest.raises(CallLifecycleError) as uncertain:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert uncertain.value.code == "PAIR_BINDING_UNCERTAIN"

    authority.agent = authority.agent.model_copy(update={"controller_epoch": 2})
    recovered = service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=2,
        call_id=offer.id,
        idempotency_key="accept-key-00002",
    )
    assert recovered.pair_binding_state == "ready"
    assert service.current_presence().controller_epoch == 2


def test_offer_rate_fence_runs_after_exact_authority_and_before_idempotency() -> None:
    service, _, authority, binder, _ = _service()
    _available(service)
    offer = _offer(service)
    fence = _RecordingRateFence()
    service.rate_fence = fence  # type: ignore[assignment]

    with pytest.raises(CallLifecycleError) as wrong:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id="call-not-assigned-0001",
            idempotency_key="accept-key-wrong-01",
        )
    assert wrong.value.code == "CALL_NOT_ASSIGNED"
    assert fence.lifecycle_calls == []

    service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    authority.agent = authority.agent.model_copy(update={"controller_epoch": 2})
    with pytest.raises(CallLifecycleError) as changed:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=2,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert changed.value.code == "IDEMPOTENCY_CONFLICT"
    assert len(fence.lifecycle_calls) == 3
    assert len(binder.calls) == 1


def test_terminal_end_and_offline_release_do_not_consume_lifecycle_quota() -> None:
    service, _, authority, _, _ = _service()
    _available(service)
    offer = _offer(service)
    service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    authority.agent = authority.agent.model_copy(update={"active_call_id": offer.id})
    fence = _RecordingRateFence()
    service.rate_fence = fence  # type: ignore[assignment]

    ended = service.end_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="end-key-00000001",
    )
    release_service, _, _, _, _ = _service()
    _available(release_service)
    release_service.rate_fence = fence  # type: ignore[assignment]
    offline = release_service.set_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        target_state="offline",
        idempotency_key="offline-key-0001",
    )

    assert ended.terminal_intent is not None
    assert ended.terminal_intent.reason == "end"
    assert offline.state == "offline"
    assert fence.lifecycle_calls == []


def test_decline_is_exact_idempotent_and_clears_reservation_atomically() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    declined = service.decline_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="decline-key-0001",
    )
    replay = service.decline_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="decline-key-0001",
    )

    assert replay == declined
    assert declined.state == "declined"
    # No time has passed, so the presence lease granted by `_available` is
    # still live: REQ-G7 puts the Agent straight back to available.
    assert service.current_presence().state == "available"
    assert service.current_presence().reserved_call_id is None
    assert binder.calls == []


def test_start_transaction_failure_rolls_back_call_and_reservation() -> None:
    backend = _ExplodingBackend()
    service, _, _, _, _ = _service(backend=backend)
    _available(service)
    backend.fail_on_write = 2

    with pytest.raises(RuntimeError, match="deliberate transaction write failure"):
        _offer(service)

    assert service.current_presence().state == "available"
    assert service.repository.current_call() is None


def test_expiration_transaction_failure_rolls_back_call_and_reservation_together() -> None:
    backend = _ExplodingBackend()
    service, _, _, _, clock = _service(backend=backend)
    _available(service)
    offer = _offer(service)
    clock.now += timedelta(seconds=60)
    backend.fail_on_write = 2

    with pytest.raises(RuntimeError, match="deliberate transaction write failure"):
        service.reconcile()

    assert service.get_call(offer.id).state == "offering"
    assert service.current_presence().state == "reserved"


def test_lifecycle_sequence_obeys_strict_read_before_write_transactions() -> None:
    service, *_ = _service()
    _available(service)
    service.heartbeat_presence(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
    )
    offer = _offer(service)
    service.decline_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="decline-key-0001",
    )


def test_accept_finalize_failure_remains_recoverable_without_false_active_state() -> None:
    backend = _ExplodingBackend()
    service, _, _, binder, clock = _service(backend=backend)
    _available(service)
    offer = _offer(service)

    # Prepare succeeds; fail the first finalize write after the external bind.
    def fail_finalize_once() -> None:
        backend.fail_on_write = 1
        binder.on_bind = None

    binder.on_bind = fail_finalize_once

    with pytest.raises(RuntimeError, match="deliberate transaction write failure"):
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )

    pending = service.get_call(offer.id)
    assert pending.state == "connecting"
    assert pending.pair_binding_state == "pending"
    assert service.current_presence().state == "reserved"

    clock.now += timedelta(seconds=10)
    recovered = service.accept_call(
        "agent-cookie-secret",
        controller_id="agent-controller",
        controller_epoch=1,
        call_id=offer.id,
        idempotency_key="accept-key-00001",
    )
    assert recovered.pair_binding_state == "ready"
    assert len(binder.calls) == 2


def test_wrong_binding_identity_is_never_accepted_as_ready() -> None:
    service, _, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    def wrong_binding(*args: object, **kwargs: object) -> PairedBinding:
        del args, kwargs
        return PairedBinding(
            conversation_id=offer.id,
            caller_session_id="other-caller-0001",
            agent_session_id="agent-session-00001",
        )

    binder.bind_paired_call = wrong_binding  # type: ignore[method-assign]
    with pytest.raises(CallLifecycleError) as mismatch:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )
    assert mismatch.value.code == "PAIR_BINDING_UNCERTAIN"
    assert service.get_call(offer.id).pair_binding_state == "uncertain"
    assert service.current_presence().state == "reserved"


@pytest.mark.parametrize(
    "corruption",
    ["cleared-active-call", "wrong-active-call", "swapped-agent", "room-generation"],
)
def test_pair_finalization_rejects_corrupted_lifecycle_family(corruption: str) -> None:
    service, backend, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    def corrupt_family() -> None:
        if corruption == "cleared-active-call":
            room = backend.get(service.repository.room_path)
            assert room is not None
            room["active_call_id"] = None
            backend.set(service.repository.room_path, room)
        elif corruption == "wrong-active-call":
            room = backend.get(service.repository.room_path)
            assert room is not None
            room["active_call_id"] = "call-99999999"
            backend.set(service.repository.room_path, room)
        elif corruption == "swapped-agent":
            presence = backend.get(service.repository.presence_path)
            assert presence is not None
            presence["agent_session_id"] = "other-agent-00001"
            backend.set(service.repository.presence_path, presence)
        else:
            room = backend.get(service.repository.room_path)
            assert room is not None
            room["room_generation"] = 2
            backend.set(service.repository.room_path, room)

    binder.on_bind = corrupt_family
    with pytest.raises(CallLifecycleError) as conflict:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )

    assert conflict.value.code == "LIFECYCLE_STATE_CONFLICT"
    assert service.get_call(offer.id).pair_binding_state == "pending"
    presence = service.current_presence()
    assert presence.state == "reserved"


def test_pair_uncertainty_rejects_corrupted_lifecycle_family() -> None:
    service, backend, _, binder, _ = _service()
    _available(service)
    offer = _offer(service)

    def corrupt_then_fail(*args: object, **kwargs: object) -> object:
        del args, kwargs
        room = backend.get(service.repository.room_path)
        assert room is not None
        room["active_call_id"] = "call-99999999"
        backend.set(service.repository.room_path, room)
        raise RuntimeError("deliberate lost response after corruption")

    binder.bind_paired_call = corrupt_then_fail  # type: ignore[method-assign]
    with pytest.raises(CallLifecycleError) as conflict:
        service.accept_call(
            "agent-cookie-secret",
            controller_id="agent-controller",
            controller_epoch=1,
            call_id=offer.id,
            idempotency_key="accept-key-00001",
        )

    assert conflict.value.code == "LIFECYCLE_STATE_CONFLICT"
    assert service.get_call(offer.id).pair_binding_state == "pending"
    assert service.current_presence().state == "reserved"
