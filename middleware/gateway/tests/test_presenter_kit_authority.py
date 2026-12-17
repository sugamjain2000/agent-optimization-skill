"""Presenter-owned Companion Kit authority without fabricated paired sessions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleSettings,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.kit.authority import LifecycleKitAuthority, PresenterKitAuthority
from companion_gateway.kit.models import (
    AuthorizedKitCall,
    KitError,
    KitFeedbackRequest,
    KitGateRequest,
    KitInquiryRequest,
    KitSummaryRequest,
)
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.kit.service import KitOperationService
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import CommittedEventPublisher, StoredEventRecord

NOW = datetime(2026, 8, 29, 18, tzinfo=UTC)
NAMESPACE = "demo"
ROOM = "main-room"
CALL_ID = "presenter-call-0001"
CONTROLLER = "presenter-tab-one"


class _Admission(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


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
        raise AssertionError("presenter Kit authority must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter Kit authority must not manufacture a pair")


class _UnusedPairBinding:
    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> object:
        del session_cookie, controller_id, controller_epoch, conversation_id
        raise AssertionError("presenter Kit authority must not bind paired access")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        del conversation_id
        raise AssertionError("presenter Kit authority must not unbind paired access")


class _ProviderLifecycle:
    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        assert modality == "chat"
        conversation = f"projects/neutral/locations/us/conversations/{call_id}"
        return ProviderBindingRecord(
            conversation_id=call_id,
            conversation_name=conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{conversation}/participants/end-user",
        )

    def reconcile_setup(self, *, call_id: str, modality: str) -> object | None:
        del call_id, modality
        return None

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == call_id

    def cleanup_orphan(self, *, call_id: str) -> None:
        del call_id


class _ReachedRepository:
    """Prove operation authorization without exercising unrelated persistence."""

    calls: list[str]

    def __init__(self) -> None:
        self.calls = []

    def _reached(self, operation: str) -> None:
        self.calls.append(operation)
        raise KitError(418, f"{operation.upper()}_REACHED", "Authorized operation reached.")

    def begin_inquiry(self, **_kwargs: object) -> object:
        self._reached("inquiry")

    def begin_summary(self, **_kwargs: object) -> object:
        self._reached("summary")

    def rate_feedback(self, **_kwargs: object) -> object:
        self._reached("feedback")


class _UnusedProvider:
    async def submit_reactive_query(self, **_kwargs: object) -> object:
        raise AssertionError("focused authority proof must stop before provider I/O")

    async def submit_summary(self, **_kwargs: object) -> object:
        raise AssertionError("focused authority proof must stop before provider I/O")


class _Publisher:
    def publish(self, record: StoredEventRecord) -> None:
        del record


@dataclass
class _Harness:
    backend: InMemoryDocumentBackend
    clock: _Clock
    presenter: PresenterService
    calls: CallLifecycleService
    session_cookie: str
    controller_epoch: int
    authority: PresenterKitAuthority


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    clock = _Clock()
    presenter_repository = PresenterRepository(backend, namespace=NAMESPACE)
    presenter = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug=ROOM,
            runtime_revision=3,
        ),
        repository=presenter_repository,
        cookie_codec=PresenterCookieCodec(b"presenter-kit-signing-key-00000001"),
        cookie_policy=PresenterCookiePolicy(),
        admission=_Admission(),
        clock=clock,
    )
    calls = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug=ROOM,
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=_UnusedPairedAuthority(),
        pair_binding=_UnusedPairBinding(),
        provider_lifecycle=_ProviderLifecycle(),
        presenter_repository=presenter_repository,
        identity_factory=lambda: CALL_ID,
        clock=clock,
    )
    browser = presenter.prime_browser_cookie(None).cookie
    assert browser is not None
    created = presenter.create_session(browser.value, controller_id=CONTROLLER)
    actor = presenter.require_controller(
        created.cookie.value,
        controller_id=CONTROLLER,
        controller_epoch=created.controller.epoch,
    )
    started = calls.start_presenter_call(
        actor,
        modality="chat",
        idempotency_key="presenter-kit-start-0001",
    )
    assert started.call.state == "active"
    assert started.call.agent_session_id is None
    return _Harness(
        backend=backend,
        clock=clock,
        presenter=presenter,
        calls=calls,
        session_cookie=created.cookie.value,
        controller_epoch=created.controller.epoch,
        authority=PresenterKitAuthority(presenter, calls),
    )


def _require(harness: _Harness, *, epoch: int | None = None) -> AuthorizedKitCall:
    return harness.authority.require_agent(
        harness.session_cookie,
        controller_id=CONTROLLER,
        controller_epoch=epoch or harness.controller_epoch,
        conversation_id=CALL_ID,
    )


def _kit_service(harness: _Harness, repository: _ReachedRepository) -> KitOperationService:
    correlations = ProviderEventRepository(
        harness.backend,
        namespace=NAMESPACE,
        project_id="neutral",
        location_id="us",
        kit_events=KitOperationRepository(harness.backend, namespace=NAMESPACE, clock=harness.clock),
    )
    return KitOperationService(
        authority=harness.authority,
        repository=cast(KitOperationRepository, repository),
        correlations=correlations,
        provider=cast(object, _UnusedProvider()),
        publisher=cast(CommittedEventPublisher, _Publisher()),
    )


def test_presenter_authority_returns_agent_surface_with_generic_server_principal() -> None:
    harness = _harness()

    authorized = _require(harness)

    assert authorized == AuthorizedKitCall(
        conversation_id=CALL_ID,
        role="agent",
        state="active",
        feedback_principal_id=f"presenter:{harness.presenter.require_controller(harness.session_cookie, controller_id=CONTROLLER, controller_epoch=1).presenter_session_id}",
    )
    call = harness.calls.get_call(CALL_ID)
    assert call.owner_kind == "presenter"
    assert call.agent_session_id is None
    assert call.caller_session_id is None


@pytest.mark.asyncio
async def test_presenter_overdue_truth_gate_and_provider_operations_are_split() -> None:
    harness = _harness()
    call = harness.calls.repository.get_call(CALL_ID)
    assert call is not None
    accepted_at = NOW - timedelta(seconds=harness.calls.settings.max_call_seconds)
    call.accepted_at = accepted_at
    call.created_at = accepted_at
    harness.backend.set(
        harness.calls.repository.call_path(CALL_ID),
        call.model_dump(mode="python"),
    )

    authorized = _require(harness)
    assert authorized.state == "failed"
    expired = harness.calls.repository.get_call(CALL_ID)
    assert expired is not None
    assert expired.failure_code == "CALL_DURATION_EXCEEDED"
    assert harness.calls.repository.current_call() is None

    reached = _ReachedRepository()
    service = _kit_service(harness, reached)
    with pytest.raises(KitError) as gate:
        await service.gate(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitGateRequest(
                conversation=CALL_ID,
                tool_call_id="tool-call-overdue",
                action="CONFIRM",
            ),
        )
    # Confirm can execute a tool and requires live authority before lookup.
    assert gate.value.status_code == 429
    assert gate.value.code == "CALL_DURATION_EXCEEDED"

    operations = (
        service.inquiry(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitInquiryRequest(
                conversation=CALL_ID,
                query="Do not dispatch",
                idempotency_key="presenter-overdue-inquiry",
            ),
        ),
        service.summary(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitSummaryRequest(
                conversation=CALL_ID,
                idempotency_key="presenter-overdue-summary",
            ),
        ),
    )
    for operation in operations:
        with pytest.raises(KitError) as rejected:
            await operation
        assert rejected.value.status_code == 429
        assert rejected.value.code == "CALL_DURATION_EXCEEDED"

    with pytest.raises(KitError) as feedback:
        await service.feedback(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitFeedbackRequest(
                conversation=CALL_ID,
                suggestion_id="suggestion-overdue",
                rating="HELPFUL",
                sequence=0,
            ),
        )
    assert feedback.value.status_code == 409
    assert feedback.value.code == "COMPANION_NOT_AVAILABLE"
    assert reached.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["inquiry", "summary"])
async def test_presenter_kit_rechecks_deadline_after_waiting_for_dispatch_lock(
    operation: str,
) -> None:
    harness = _harness()
    call = harness.calls.repository.get_call(CALL_ID)
    assert call is not None
    call.accepted_at = NOW - timedelta(seconds=harness.calls.settings.max_call_seconds - 1)
    call.created_at = call.accepted_at
    harness.backend.set(
        harness.calls.repository.call_path(CALL_ID),
        call.model_dump(mode="python"),
    )
    reached = _ReachedRepository()
    service = _kit_service(harness, reached)
    first_authorization = asyncio.Event()
    blocking_calls = 0

    async def run_blocking(callback: Callable[[], object]) -> object:
        nonlocal blocking_calls
        result = callback()
        blocking_calls += 1
        if blocking_calls == 1:
            first_authorization.set()
        return result

    service._run_blocking = run_blocking
    request = (
        KitInquiryRequest(
            conversation=CALL_ID,
            query="Do not dispatch after the deadline.",
            idempotency_key="presenter-race-inquiry",
        )
        if operation == "inquiry"
        else KitSummaryRequest(
            conversation=CALL_ID,
            idempotency_key="presenter-race-summary",
        )
    )

    await service._dispatch_lock.acquire()
    task = asyncio.create_task(
        service.inquiry(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=request,
        )
        if operation == "inquiry"
        else service.summary(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=request,
        )
    )
    try:
        await asyncio.wait_for(first_authorization.wait(), timeout=1)
        call = harness.calls.repository.get_call(CALL_ID)
        assert call is not None and call.state == "active"
        call.accepted_at = NOW - timedelta(seconds=harness.calls.settings.max_call_seconds)
        call.created_at = call.accepted_at
        harness.backend.set(
            harness.calls.repository.call_path(CALL_ID),
            call.model_dump(mode="python"),
        )
    finally:
        service._dispatch_lock.release()

    with pytest.raises(KitError) as rejected:
        await task

    assert rejected.value.status_code == 429
    assert rejected.value.code == "CALL_DURATION_EXCEEDED"
    assert reached.calls == []


def test_presenter_authority_is_revoked_by_takeover_lease_expiry_and_wrong_call() -> None:
    takeover = _harness()
    lease = takeover.presenter.claim_controller(
        takeover.session_cookie,
        controller_id="presenter-tab-two",
        take_over=True,
    )
    assert lease.epoch == 2
    with pytest.raises(KitError, match="STALE_PRESENTER_CONTROLLER"):
        _require(takeover)

    expired = _harness()
    expired.clock.now += timedelta(seconds=31)
    with pytest.raises(KitError, match="STALE_PRESENTER_CONTROLLER"):
        _require(expired)

    session_expired = _harness()
    session_expired.clock.now += timedelta(days=1, seconds=1)
    with pytest.raises(KitError, match="PRESENTER_SESSION_EXPIRED"):
        _require(session_expired)

    wrong_call = _harness()
    with pytest.raises(KitError, match="LIFECYCLE_STATE_CONFLICT"):
        wrong_call.authority.require_agent(
            wrong_call.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            conversation_id="presenter-call-other",
        )


@pytest.mark.asyncio
async def test_presenter_authority_drives_all_kit_operation_gates_and_post_call_policy() -> None:
    harness = _harness()
    reached = _ReachedRepository()
    service = _kit_service(harness, reached)

    active_operations = (
        service.inquiry(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitInquiryRequest(
                conversation=CALL_ID,
                query="What should I do?",
                idempotency_key="presenter-inquiry-0001",
            ),
        ),
        service.summary(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitSummaryRequest(
                conversation=CALL_ID,
                idempotency_key="presenter-summary-0001",
            ),
        ),
        service.feedback(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitFeedbackRequest(
                conversation=CALL_ID,
                suggestion_id="suggestion-0001",
                rating="HELPFUL",
                sequence=0,
            ),
        ),
    )
    for operation, code in zip(
        active_operations,
        ("INQUIRY_REACHED", "SUMMARY_REACHED", "FEEDBACK_REACHED"),
        strict=True,
    ):
        with pytest.raises(KitError, match=code) as caught:
            await operation
        assert caught.value.status_code == 418
    with pytest.raises(KitError, match="GATE_UNKNOWN_TOOL_CALL"):
        await service.gate(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitGateRequest(
                conversation=CALL_ID,
                tool_call_id="tool-call-0001",
                action="CONFIRM",
            ),
        )

    actor = harness.presenter.require_controller(
        harness.session_cookie,
        controller_id=CONTROLLER,
        controller_epoch=1,
    )
    ended = harness.calls.end_presenter_call(
        actor,
        call_id=CALL_ID,
        idempotency_key="presenter-kit-end-0001",
    )
    assert ended.state == "complete"
    assert _require(harness).state == "complete"

    with pytest.raises(KitError, match="COMPANION_NOT_AVAILABLE"):
        await service.inquiry(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitInquiryRequest(
                conversation=CALL_ID,
                query="Should not dispatch",
                idempotency_key="presenter-inquiry-0002",
            ),
        )
    with pytest.raises(KitError, match="COMPANION_NOT_AVAILABLE"):
        await service.gate(
            harness.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            request=KitGateRequest(
                conversation=CALL_ID,
                tool_call_id="tool-call-0002",
                action="REJECT",
            ),
        )
    for operation, code in (
        (
            service.summary(
                harness.session_cookie,
                controller_id=CONTROLLER,
                controller_epoch=1,
                request=KitSummaryRequest(
                    conversation=CALL_ID,
                    idempotency_key="presenter-summary-0002",
                ),
            ),
            "SUMMARY_REACHED",
        ),
        (
            service.feedback(
                harness.session_cookie,
                controller_id=CONTROLLER,
                controller_epoch=1,
                request=KitFeedbackRequest(
                    conversation=CALL_ID,
                    suggestion_id="suggestion-0002",
                    rating="DISMISSED",
                    sequence=0,
                ),
            ),
            "FEEDBACK_REACHED",
        ),
    ):
        with pytest.raises(KitError, match=code):
            await operation

    assert reached.calls == ["inquiry", "summary", "feedback", "summary", "feedback"]


def test_presenter_kit_authority_requires_the_exact_shared_transaction_graph() -> None:
    harness = _harness()
    other_presenter = PresenterService(
        settings=harness.presenter.settings,
        repository=PresenterRepository(harness.backend, namespace=NAMESPACE),
        cookie_codec=harness.presenter.cookie_codec,
        cookie_policy=harness.presenter.cookie_policy,
        admission=_Admission(),
        clock=harness.clock,
    )

    with pytest.raises(ValueError, match="exact presenter Kit graph"):
        PresenterKitAuthority(other_presenter, harness.calls)


def test_paired_lifecycle_authority_retains_the_exact_agent_feedback_principal() -> None:
    class _PairedAccess:
        def require_actor(self, *_args: object, **_kwargs: object) -> AuthorizedActor:
            return AuthorizedActor(
                session_id="agent-session-exact",
                role="agent",
                room_slug=ROOM,
                room_generation=1,
                controller_id="agent-controller",
                controller_epoch=4,
            )

    class _PairedCalls:
        access_authority = _PairedAccess()
        clock = staticmethod(lambda: NOW)

        def require_assigned_participant(
            self,
            *_args: object,
            **_kwargs: object,
        ) -> tuple[AuthorizedActor, object]:
            actor = self.access_authority.require_actor()
            call = type(
                "Call",
                (),
                {
                    "id": "paired-call-0001",
                    "state": "active",
                    "agent_session_id": "agent-session-exact",
                },
            )()
            return actor, call

    authority = LifecycleKitAuthority(cast(CallLifecycleService, _PairedCalls()))
    authorized = authority.require_agent(
        "signed-paired-cookie",
        controller_id="agent-controller",
        controller_epoch=4,
        conversation_id="paired-call-0001",
    )

    assert authorized.feedback_principal_id == "agent-session-exact"
