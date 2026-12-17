"""Presenter-owned calls share capacity and runtime truth without paired seats."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from pydantic import ValidationError

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    AuthorizedActor,
    CallLifecycleSettings,
    CallRecord,
    CleanupProgressRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
    RoomPair,
    TerminalIntentRecord,
)
from companion_gateway.calls.provider_ingress import ProviderCallStateConflict, ProviderIngressCallPolicy
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleError, CallLifecycleService
from companion_gateway.events.models import ProactiveGuidanceEventPayload
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterActor, PresenterError, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.firestore_events import EventAppend

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
SIGNING_KEY = b"presenter-call-signing-key-00001"
NAMESPACE = "demo"


class _Admission(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _RecordingRateFence:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def lifecycle(self, *, actor: str, now: datetime, room: str | None = None) -> None:
        del now
        self.calls.append((actor, room))


class _UnusedPairedAuthority:
    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        del session_cookie, controller_id, controller_epoch, expected_role, now
        raise AssertionError("presenter calls must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter calls must not manufacture a paired room")


class _PairedAuthority:
    def __init__(self) -> None:
        self.caller = AuthorizedActor(
            session_id="caller-session-0001",
            role="caller",
            room_slug="main-room",
            room_generation=1,
            controller_id="caller-controller",
            controller_epoch=1,
        )
        self.pair = RoomPair(
            room_slug="main-room",
            room_generation=1,
            caller_session_id=self.caller.session_id,
            agent_session_id="agent-session-00001",
            agent_controller_id="agent-controller",
            agent_controller_epoch=1,
        )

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
        assert session_cookie == "caller-cookie-secret"
        assert controller_id == self.caller.controller_id
        assert controller_epoch == self.caller.controller_epoch
        assert expected_role == "caller"
        return self.caller

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del now
        assert actor == self.caller
        return self.pair


class _PairBinding:
    def __init__(self) -> None:
        self.unbind_calls: list[str] = []

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> object:
        del session_cookie, controller_id, controller_epoch, conversation_id
        raise AssertionError("presenter calls must not create paired bindings")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        self.unbind_calls.append(conversation_id)
        return True


class _Provider:
    def __init__(self, backend: InMemoryDocumentBackend) -> None:
        self.backend = backend
        self.setup_calls: list[str] = []
        self.complete_calls: list[str] = []
        self.complete_failures = 0
        self.setup_failures = 0
        self.reconcile_binding = False
        self.reconcile_calls: list[str] = []
        self.room_pointer_during_complete: list[str | None] = []

    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        del modality
        self.setup_calls.append(call_id)
        if self.setup_failures:
            self.setup_failures -= 1
            raise RuntimeError("deliberate provider setup failure")
        return self._binding(call_id)

    def _binding(self, call_id: str) -> ProviderBindingRecord:
        conversation = f"projects/neutral-project/locations/us/conversations/{call_id}"
        return ProviderBindingRecord(
            conversation_id=call_id,
            conversation_name=conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{conversation}/participants/end-user",
        )

    def reconcile_setup(self, *, call_id: str, modality: str) -> object | None:
        del modality
        self.reconcile_calls.append(call_id)
        return self._binding(call_id) if self.reconcile_binding else None

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == call_id
        room = self.backend.get(f"namespaces/{NAMESPACE}/components/callLifecycle/state/room")
        self.room_pointer_during_complete.append(
            room.get("active_call_id") if room is not None else None  # type: ignore[arg-type]
        )
        self.complete_calls.append(call_id)
        if self.complete_failures:
            self.complete_failures -= 1
            raise RuntimeError("deliberate provider cleanup failure")

    def cleanup_orphan(self, *, call_id: str) -> None:
        self.complete_calls.append(call_id)


def _presenter_service(
    backend: InMemoryDocumentBackend,
) -> tuple[PresenterService, str, PresenterActor]:
    service = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(backend, namespace=NAMESPACE),
        cookie_codec=PresenterCookieCodec(SIGNING_KEY),
        cookie_policy=PresenterCookiePolicy(),
        admission=_Admission(),
        clock=lambda: NOW,
    )
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    created = service.create_session(browser.value, controller_id="presenter-tab-one")
    actor = service.require_controller(
        created.cookie.value,
        controller_id="presenter-tab-one",
        controller_epoch=created.controller.epoch,
    )
    return service, created.cookie.value, actor


def _call_service(
    backend: InMemoryDocumentBackend,
    presenter: PresenterService,
) -> tuple[CallLifecycleService, _Provider, _PairBinding]:
    provider = _Provider(backend)
    pair_binding = _PairBinding()
    identities = iter(f"presenter-call-{number:04d}" for number in range(1, 20))
    service = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=_UnusedPairedAuthority(),
        pair_binding=pair_binding,
        provider_lifecycle=provider,
        presenter_repository=presenter.repository,
        identity_factory=lambda: next(identities),
        clock=lambda: NOW,
    )
    return service, provider, pair_binding


def _legacy_call() -> dict[str, object]:
    return {
        "id": "legacy-call-0001",
        "room_slug": "main-room",
        "room_generation": 1,
        "caller_session_id": "caller-session-0001",
        "agent_session_id": "agent-session-00001",
        "modality": "chat",
        "state": "offering",
        "offer_expires_at": NOW + timedelta(seconds=30),
        "created_at": NOW,
        "updated_at": NOW,
    }


def test_legacy_call_defaults_to_paired_but_mixed_or_unknown_ownership_fails_closed() -> None:
    legacy = CallRecord.model_validate(_legacy_call())
    assert legacy.owner_kind == "paired"
    assert legacy.presenter_session_id is None
    assert legacy.model_dump(mode="python")["owner_kind"] == "paired"

    with pytest.raises(ValidationError):
        CallRecord.model_validate(
            {
                **_legacy_call(),
                "owner_kind": "presenter",
                "presenter_session_id": "presenter-session-0001",
                "pair_binding_state": "not_required",
                "offer_expires_at": None,
            }
        )
    with pytest.raises(ValidationError):
        CallRecord.model_validate({**_legacy_call(), "owner_kind": "unknown"})

    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    backend.set(
        calls.repository.room_path,
        RoomLifecycleRecord(
            room_slug="main-room",
            room_generation=1,
            active_call_id="legacy-call-0001",
            updated_at=NOW,
        ).model_dump(mode="python"),
    )
    backend.set(
        calls.repository.call_path("legacy-call-0001"),
        {**_legacy_call(), "owner_kind": "unknown"},
    )
    with pytest.raises(CallLifecycleError) as corrupt:
        calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
    assert corrupt.value.code == "LIFECYCLE_STATE_CONFLICT"
    assert provider.setup_calls == []


def test_presenter_start_uses_no_paired_identity_and_exact_retry_does_not_repeat_setup() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, pair_binding = _call_service(backend, presenter)

    first = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
    replay = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")

    assert first.created is True
    assert replay.created is False
    assert replay.call.id == first.call.id
    assert first.call.state == "active"
    assert first.call.owner_kind == "presenter"
    assert first.call.presenter_session_id == actor.presenter_session_id
    assert first.call.caller_session_id is None
    assert first.call.agent_session_id is None
    assert first.call.pair_binding_state == "not_required"
    assert first.call.offer_expires_at is None
    assert provider.setup_calls == [first.call.id]
    assert pair_binding.unbind_calls == []

    with pytest.raises(CallLifecycleError) as conflict:
        calls.start_presenter_call(actor, modality="voice", idempotency_key="start-key-0001")
    assert conflict.value.code == "IDEMPOTENCY_CONFLICT"
    assert provider.setup_calls == [first.call.id]


def test_revoked_presenter_cannot_spend_lifecycle_quota_or_start_provider() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    fence = _RecordingRateFence()
    calls.rate_fence = fence  # type: ignore[assignment]
    presenter.revoke_session(
        cookie,
        controller_id=actor.controller_id,
        controller_epoch=actor.controller_epoch,
    )

    with pytest.raises(CallLifecycleError) as rejected:
        calls.start_presenter_call(
            actor,
            modality="chat",
            idempotency_key="start-key-revoked",
        )

    assert rejected.value.code == "PRESENTER_SESSION_REQUIRED"
    assert fence.calls == []
    assert provider.setup_calls == []


def test_presenter_voice_reservation_anchors_shared_duration_at_acceptance() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, _provider, _pair_binding = _call_service(backend, presenter)

    call = calls.start_presenter_call(
        actor,
        modality="voice",
        idempotency_key="start-key-0001",
    ).call

    assert call.state == "connecting"
    assert call.created_at == NOW
    assert call.accepted_at == call.created_at
    assert call.media_readiness_state == "not_ready"
    invalid = call.model_dump(mode="python")
    invalid["accepted_at"] = None
    with pytest.raises(ValidationError):
        CallRecord.model_validate(invalid)


def test_presenter_voice_uses_durable_two_role_media_generations_without_agent_presence() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, _provider, _pair_binding = _call_service(backend, presenter)
    call = calls.start_presenter_call(
        actor,
        modality="voice",
        idempotency_key="start-key-0001",
    ).call

    prepared = calls.repository.prepare_presenter_media(
        settings=calls.settings,
        presenter_repository=presenter.repository,
        presenter=actor,
        call_id=call.id,
        now=NOW,
    )
    caller_generation = calls.repository.open_presenter_media_generation(
        settings=calls.settings,
        presenter_repository=presenter.repository,
        presenter=actor,
        call_id=call.id,
        role="caller",
        now=NOW,
    )
    agent_generation = calls.repository.open_presenter_media_generation(
        settings=calls.settings,
        presenter_repository=presenter.repository,
        presenter=actor,
        call_id=call.id,
        role="agent",
        now=NOW,
    )
    caller_ready = calls.repository.mark_presenter_media_ready(
        settings=calls.settings,
        presenter_repository=presenter.repository,
        presenter=actor,
        call_id=call.id,
        role="caller",
        generation=caller_generation,
        now=NOW,
    )
    active = calls.repository.mark_presenter_media_ready(
        settings=calls.settings,
        presenter_repository=presenter.repository,
        presenter=actor,
        call_id=call.id,
        role="agent",
        generation=agent_generation,
        now=NOW,
    )

    assert prepared.owner_kind == "presenter"
    assert caller_generation == agent_generation == 1
    assert caller_ready.state == "connecting"
    assert active.state == "active"
    assert active.media_readiness_state == "ready"

    reconnecting = calls.repository.disconnect_presenter_media_generation(
        settings=calls.settings,
        presenter_session_id=actor.presenter_session_id,
        call_id=call.id,
        role="caller",
        generation=caller_generation,
        now=NOW,
    )
    both_disconnected = calls.repository.disconnect_presenter_media_generation(
        settings=calls.settings,
        presenter_session_id=actor.presenter_session_id,
        call_id=call.id,
        role="agent",
        generation=agent_generation,
        now=NOW,
    )
    assert reconnecting.state == "reconnecting"
    assert both_disconnected.state == "reconnecting"
    assert both_disconnected.media_readiness_state == "not_ready"


def test_stale_presenter_cannot_persist_media_intent_or_generation_after_takeover() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    call = calls.start_presenter_call(
        actor,
        modality="voice",
        idempotency_key="start-key-0001",
    ).call
    setup_calls = list(provider.setup_calls)
    presenter.claim_controller(cookie, controller_id="presenter-tab-two", take_over=True)

    with pytest.raises(CallLifecycleError) as stale:
        calls.repository.prepare_presenter_media(
            settings=calls.settings,
            presenter_repository=presenter.repository,
            presenter=actor,
            call_id=call.id,
            now=NOW,
        )

    stored = calls.repository.get_call(call.id)
    assert stale.value.code == "STALE_PRESENTER_CONTROLLER"
    assert stored is not None
    assert stored.media_setup_started is False
    assert stored.media_readiness.caller.generation == 0
    assert stored.media_readiness.agent.generation == 0
    assert provider.setup_calls == setup_calls


def test_stale_presenter_is_denied_before_provider_io() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    presenter.claim_controller(cookie, controller_id="presenter-tab-two", take_over=True)

    with pytest.raises(CallLifecycleError) as denied:
        calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")

    assert denied.value.code == "STALE_PRESENTER_CONTROLLER"
    assert provider.setup_calls == []
    assert calls.repository.current_call() is None


def test_same_controller_renewal_extends_authority_without_invalidating_actor() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    presenter.clock = lambda: NOW + timedelta(seconds=1)
    renewed = presenter.claim_controller(
        cookie,
        controller_id=actor.controller_id,
        take_over=False,
    )
    assert renewed.epoch == actor.controller_epoch
    assert renewed.lease_expires_at > actor.controller_lease_expires_at
    calls.clock = lambda: NOW + timedelta(seconds=1)

    started = calls.start_presenter_call(
        actor,
        modality="chat",
        idempotency_key="start-key-0001",
    )
    presenter.clock = lambda: NOW + timedelta(seconds=2)
    renewed_again = presenter.claim_controller(
        cookie,
        controller_id=actor.controller_id,
        take_over=False,
    )
    assert renewed_again.epoch == actor.controller_epoch
    assert renewed_again.lease_expires_at > renewed.lease_expires_at
    calls.clock = lambda: NOW + timedelta(seconds=2)
    ended = calls.end_presenter_call(
        actor,
        call_id=started.call.id,
        idempotency_key="end-key-000001",
    )

    assert ended.state == "complete"
    assert provider.setup_calls == [started.call.id]


def test_provider_setup_failure_keeps_exact_reservation_recoverable() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    provider.setup_failures = 1

    with pytest.raises(CallLifecycleError) as uncertain:
        calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")

    assert uncertain.value.code == "PROVIDER_SETUP_UNCERTAIN"
    reserved = calls.repository.current_call()
    assert reserved is not None
    assert reserved.owner_kind == "presenter"
    assert reserved.provider_setup_state == "uncertain"
    assert provider.setup_calls == [reserved.id]

    provider.reconcile_binding = True
    replay = calls.start_presenter_call(
        actor,
        modality="chat",
        idempotency_key="start-key-0001",
    )
    assert replay.created is False
    assert replay.call.id == reserved.id
    assert replay.call.state == "active"
    assert provider.setup_calls == [reserved.id]


def test_busy_paired_call_blocks_presenter_before_provider_io() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    paired = CallRecord.model_validate(_legacy_call())
    backend.set(calls.repository.call_path(paired.id), paired.model_dump(mode="python"))
    backend.set(
        calls.repository.room_path,
        RoomLifecycleRecord(
            room_slug="main-room",
            room_generation=1,
            active_call_id=paired.id,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )

    with pytest.raises(CallLifecycleError) as busy:
        calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")

    assert busy.value.code == "ROOM_BUSY"
    assert provider.setup_calls == []
    assert calls.repository.current_call() == paired


def test_busy_presenter_call_blocks_paired_start_before_provider_reconciliation() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, pair_binding = _call_service(backend, presenter)
    provider.setup_failures = 1
    with pytest.raises(CallLifecycleError):
        calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
    current = calls.repository.current_call()
    assert current is not None
    authority = _PairedAuthority()
    paired_calls = CallLifecycleService(
        settings=calls.settings,
        repository=calls.repository,
        access_authority=authority,
        pair_binding=pair_binding,
        provider_lifecycle=provider,
        identity_factory=lambda: "paired-call-0002",
        clock=lambda: NOW,
    )
    reconciliations_before = list(provider.reconcile_calls)

    with pytest.raises(CallLifecycleError) as busy:
        paired_calls.start_call(
            "caller-cookie-secret",
            controller_id=authority.caller.controller_id,
            controller_epoch=authority.caller.controller_epoch,
            modality="chat",
            idempotency_key="paired-start-key",
        )

    assert busy.value.code == "ROOM_BUSY"
    assert provider.reconcile_calls == reconciliations_before
    assert calls.repository.current_call() == current


def test_presenter_end_retries_cleanup_before_releasing_capacity_and_never_unbinds_pair() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, provider, pair_binding = _call_service(backend, presenter)
    started = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
    provider.complete_failures = 1

    first = calls.end_presenter_call(
        actor,
        call_id=started.call.id,
        idempotency_key="end-key-000001",
    )
    assert first.state == "complete"
    assert calls.repository.current_call() is not None
    assert first.provider_cleanup.state == "uncertain"

    replay = calls.end_presenter_call(
        actor,
        call_id=started.call.id,
        idempotency_key="end-key-000001",
    )
    assert replay.provider_cleanup.state == "complete"
    assert calls.repository.current_call() is None
    assert provider.complete_calls == [started.call.id, started.call.id]
    assert provider.room_pointer_during_complete == [started.call.id, started.call.id]
    assert pair_binding.unbind_calls == []


def test_capacity_release_requires_every_owner_required_cleanup_target() -> None:
    room = RoomLifecycleRecord(
        room_slug="main-room",
        room_generation=1,
        active_call_id="paired-call-0001",
        updated_at=NOW,
    )
    paired = CallRecord.model_validate(
        {
            **_legacy_call(),
            "id": "paired-call-0001",
            "state": "complete",
            "terminal_intent": TerminalIntentRecord(reason="end", requested_at=NOW),
            "ended_at": NOW,
            "provider_cleanup": CleanupProgressRecord(state="complete", completed_at=NOW),
            "access_cleanup": CleanupProgressRecord(state="requested"),
        }
    )
    presence = AgentPresenceRecord(
        agent_session_id="agent-session-00001",
        room_slug="main-room",
        room_generation=1,
        state="reserved",
        controller_id="agent-controller",
        controller_epoch=1,
        lease_expires_at=NOW + timedelta(seconds=30),
        reserved_call_id=paired.id,
        version=1,
        updated_at=NOW,
    )
    with pytest.raises(CallLifecycleError):
        CallLifecycleRepository._release_terminal(paired, room, presence, now=NOW)
    assert room.active_call_id == paired.id
    paired.access_cleanup = CleanupProgressRecord(state="complete", completed_at=NOW)
    CallLifecycleRepository._release_terminal(paired, room, presence, now=NOW)
    assert room.active_call_id is None

    presenter_room = room.model_copy(update={"active_call_id": "presenter-call-0001"})
    presenter_call = CallRecord(
        id="presenter-call-0001",
        room_slug="main-room",
        room_generation=1,
        owner_kind="presenter",
        presenter_session_id="presenter-session-0001",
        modality="chat",
        state="complete",
        pair_binding_state="not_required",
        terminal_intent=TerminalIntentRecord(reason="end", requested_at=NOW),
        provider_cleanup=CleanupProgressRecord(state="requested"),
        offer_expires_at=None,
        created_at=NOW,
        updated_at=NOW,
        accepted_at=NOW,
        ended_at=NOW,
    )
    with pytest.raises(CallLifecycleError):
        CallLifecycleRepository._release_terminal(
            presenter_call,
            presenter_room,
            None,
            now=NOW,
        )
    assert presenter_room.active_call_id == presenter_call.id
    presenter_call.provider_cleanup = CleanupProgressRecord(state="complete", completed_at=NOW)
    CallLifecycleRepository._release_terminal(presenter_call, presenter_room, None, now=NOW)
    assert presenter_room.active_call_id is None


def test_revoke_and_start_serialize_without_reviving_or_stranding_capacity() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)

    barrier = Barrier(2)

    def start() -> str:
        barrier.wait()
        try:
            calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
            return "started"
        except CallLifecycleError as error:
            return error.code

    def revoke() -> str:
        barrier.wait()
        try:
            presenter.revoke_session(
                cookie,
                controller_id=actor.controller_id,
                controller_epoch=actor.controller_epoch,
            )
            return "revoked"
        except PresenterError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = (pool.submit(start), pool.submit(revoke))
        outcomes = {future.result() for future in futures}

    assert outcomes in (
        {"started", "PRESENTER_CALL_ACTIVE"},
        {"PRESENTER_SESSION_REQUIRED", "revoked"},
    )
    current = calls.repository.current_call()
    if current is None:
        assert provider.setup_calls == []
    else:
        assert current.presenter_session_id == actor.presenter_session_id
        assert provider.setup_calls == [current.id]


def test_revoke_and_end_serialize_around_terminal_capacity_release() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, _provider, _pair_binding = _call_service(backend, presenter)
    started = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")
    barrier = Barrier(2)

    def end() -> str:
        barrier.wait()
        calls.end_presenter_call(
            actor,
            call_id=started.call.id,
            idempotency_key="end-key-000001",
        )
        return "ended"

    def revoke() -> str:
        barrier.wait()
        try:
            presenter.revoke_session(
                cookie,
                controller_id=actor.controller_id,
                controller_epoch=actor.controller_epoch,
            )
            return "revoked"
        except PresenterError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = (pool.submit(end), pool.submit(revoke))
        outcomes = {future.result() for future in futures}

    assert outcomes in ({"ended", "revoked"}, {"ended", "PRESENTER_CALL_ACTIVE"})
    assert calls.repository.current_call() is None


def test_revoke_is_denied_until_terminal_cleanup_releases_the_room() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    calls, provider, _pair_binding = _call_service(backend, presenter)
    started = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001")

    with pytest.raises(PresenterError) as active:
        presenter.revoke_session(
            cookie,
            controller_id=actor.controller_id,
            controller_epoch=actor.controller_epoch,
        )
    assert active.value.code == "PRESENTER_CALL_ACTIVE"

    provider.complete_failures = 1
    calls.end_presenter_call(actor, call_id=started.call.id, idempotency_key="end-key-000001")
    with pytest.raises(PresenterError) as cleaning:
        presenter.revoke_session(
            cookie,
            controller_id=actor.controller_id,
            controller_epoch=actor.controller_epoch,
        )
    assert cleaning.value.code == "PRESENTER_CALL_ACTIVE"

    calls.end_presenter_call(actor, call_id=started.call.id, idempotency_key="end-key-000001")
    presenter.revoke_session(
        cookie,
        controller_id=actor.controller_id,
        controller_epoch=actor.controller_epoch,
    )


def test_revoke_fails_closed_when_shared_room_scope_is_corrupt() -> None:
    backend = InMemoryDocumentBackend()
    presenter, cookie, actor = _presenter_service(backend)
    backend.set(
        f"namespaces/{NAMESPACE}/components/callLifecycle/state/room",
        RoomLifecycleRecord(
            room_slug="other-room",
            room_generation=1,
            updated_at=NOW,
        ).model_dump(mode="python"),
    )

    with pytest.raises(PresenterError) as corrupt:
        presenter.revoke_session(
            cookie,
            controller_id=actor.controller_id,
            controller_epoch=actor.controller_epoch,
        )

    assert corrupt.value.code == "PRESENTER_STATE_UNAVAILABLE"


def test_provider_ingress_accepts_presenter_owner_without_agent_presence_and_corruption_fails() -> None:
    backend = InMemoryDocumentBackend()
    presenter, _cookie, actor = _presenter_service(backend)
    calls, _provider, _pair_binding = _call_service(backend, presenter)
    call = calls.start_presenter_call(actor, modality="chat", idempotency_key="start-key-0001").call
    assert call.provider_binding is not None
    policy = ProviderIngressCallPolicy(namespace=NAMESPACE)
    event = EventAppend(
        "companion.surface.upsert",
        ProactiveGuidanceEventPayload(
            guidance_id="guidance-one",
            title="Verify",
        ),
        frozenset({"agent"}),
    )

    disposition = backend.run_transaction(
        lambda transaction: policy.classify(
            transaction,
            application_conversation_id=call.id,
            expected_provider_binding=call.provider_binding,  # type: ignore[arg-type]
            events=(event,),
        )
    )
    assert disposition == "accept"

    stored = backend.get(calls.repository.call_path(call.id))
    assert stored is not None
    stored["caller_session_id"] = "fabricated-caller"
    backend.set(calls.repository.call_path(call.id), stored)
    with pytest.raises(ProviderCallStateConflict):
        backend.run_transaction(
            lambda transaction: policy.classify(
                transaction,
                application_conversation_id=call.id,
                expected_provider_binding=call.provider_binding,  # type: ignore[arg-type]
                events=(event,),
            )
        )
