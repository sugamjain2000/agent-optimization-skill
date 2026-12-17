"""Application orchestration for one-room call offers and Agent presence."""

from __future__ import annotations

import hashlib
import json
import re
import threading
import uuid
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from typing import Literal, Protocol, cast

from pydantic import ValidationError

from companion_gateway.calls.models import (
    AgentPresenceRecord,
    AuthorizedActor,
    CallAudioTransport,
    CallLifecycleError,
    CallLifecycleSettings,
    CallModality,
    CallRecord,
    CleanupTarget,
    PairedBinding,
    PresenceTarget,
    ProviderBindingRecord,
    ProviderDeliveryPolicy,
    Role,
    RoomPair,
    StartCallResult,
    TerminalReason,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.presenter.models import PresenterActor, PresenterError
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    RateLimitExceeded,
    RateLimitUnavailable,
)
from companion_gateway.runtime.submission_lock import ConversationSubmissionLocks

Clock = Callable[[], datetime]
IdentityFactory = Callable[[], str]
ReconciliationOutcome = Literal["complete", "incomplete"]
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")


class CallAccessAuthority(Protocol):
    """Adapter boundary onto accepted signed-session/controller authority."""

    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor: ...

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair: ...


class PairBindingPort(Protocol):
    """Narrow shape implemented by ``AccessService.bind_paired_call``."""

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> object: ...


class PairCleanupPort(Protocol):
    """Internal exact-call unbinding; never exposed as a browser reset primitive."""

    def unbind_paired_call(self, conversation_id: str) -> bool: ...


class ProviderLifecycleCoordinatorPort(Protocol):
    """Synchronous coordinator seam, not the app-scoped async provider client.

    A production composition must implement this outside the request thread
    without ``asyncio.run`` or crossing an async client's owning event loop.
    """

    def setup(self, *, call_id: str, modality: str) -> object: ...

    def reconcile_setup(self, *, call_id: str, modality: str) -> object | None: ...

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None: ...

    def cleanup_orphan(self, *, call_id: str) -> None: ...


class MediaLifecycleCoordinatorPort(Protocol):
    """Call-owned terminal cleanup coordinator seam."""

    def cleanup(
        self,
        *,
        call_id: str,
        terminal_state: Literal["complete", "failed"],
    ) -> None: ...


class NewCallAdmissionPort(Protocol):
    """Shared process gate for work that can create provider side effects."""

    def new_call_lease(self) -> AbstractContextManager[None]: ...


class CallLifecycleService:
    def __init__(
        self,
        *,
        settings: CallLifecycleSettings,
        repository: CallLifecycleRepository,
        access_authority: CallAccessAuthority,
        pair_binding: PairBindingPort,
        pair_cleanup: PairCleanupPort | None = None,
        provider_lifecycle: ProviderLifecycleCoordinatorPort | None = None,
        media_lifecycle: MediaLifecycleCoordinatorPort | None = None,
        presenter_repository: PresenterRepository | None = None,
        new_call_admission: NewCallAdmissionPort | None = None,
        rate_fence: OrdinaryMutationRateFence | None = None,
        identity_factory: IdentityFactory | None = None,
        clock: Clock | None = None,
        submission_locks: ConversationSubmissionLocks | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.access_authority = access_authority
        self.pair_binding = pair_binding
        self.pair_cleanup = pair_cleanup or cast(PairCleanupPort, pair_binding)
        self.provider_lifecycle = provider_lifecycle
        self.media_lifecycle = media_lifecycle
        self.presenter_repository = presenter_repository
        self.new_call_admission = new_call_admission
        self.rate_fence = rate_fence
        self.submission_locks = submission_locks or ConversationSubmissionLocks()
        if presenter_repository is not None and (
            presenter_repository.backend is not repository.backend
            or presenter_repository.root_path != f"namespaces/{settings.namespace}"
        ):
            raise ValueError("presenter call authority must share the lifecycle transaction domain")
        self.identity_factory = identity_factory or (lambda: f"call-{uuid.uuid4().hex}")
        self.clock: Clock = clock or (lambda: datetime.now(UTC))
        self._reconcile_lock = threading.Lock()

    def set_presence(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        target_state: str,
        idempotency_key: str,
    ) -> AgentPresenceRecord:
        presence_target = self._presence_target(target_state)
        actor = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="agent",
        )
        if presence_target == "available":
            self._consume_lifecycle_rate(actor=f"paired:{actor.session_id}")
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            "presence-v1",
            {
                "actor": actor.session_id,
                "room": actor.room_slug,
                "generation": actor.room_generation,
                "target": presence_target,
                "controller": actor.controller_id,
                "epoch": actor.controller_epoch,
            },
        )
        return self.repository.set_presence(
            settings=self.settings,
            actor=actor,
            target_state=presence_target,
            actor_digest=self._identity_digest(actor.session_id),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )

    def heartbeat_presence(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> AgentPresenceRecord:
        actor = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="agent",
        )
        return self.repository.heartbeat_presence(
            settings=self.settings,
            actor=actor,
            now=self.clock(),
        )

    def start_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        modality: str,
        idempotency_key: str,
    ) -> StartCallResult:
        call_modality = self._modality(modality)
        caller = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="caller",
        )
        with self._new_call_lease():
            pair = self.access_authority.require_room_pair(caller, now=self.clock())
            self._consume_lifecycle_rate(
                actor=f"paired:{caller.session_id}",
                include_room=True,
            )
            key_digest = self._idempotency_digest(idempotency_key)
            request_digest = self._request_digest(
                "start-v1",
                {
                    "actor": caller.session_id,
                    "room": caller.room_slug,
                    "generation": caller.room_generation,
                    "modality": call_modality,
                    "controller": caller.controller_id,
                    "epoch": caller.controller_epoch,
                },
            )
            call_id = self.identity_factory()
            self._validate_id(call_id, label="call ID")
            # Reservation owns no provider side effect until the shared-capacity
            # transaction has accepted this caller.
            self.repository.reconcile(settings=self.settings, now=self.clock())
            return self.repository.start_call(
                settings=self.settings,
                caller=caller,
                pair=pair,
                modality=call_modality,
                call_id=call_id,
                actor_digest=self._identity_digest(caller.session_id),
                key_digest=key_digest,
                request_digest=request_digest,
                now=self.clock(),
            )

    def start_presenter_call(
        self,
        presenter: PresenterActor,
        *,
        modality: str,
        idempotency_key: str,
        audio_transport: CallAudioTransport = "browser_microphone",
    ) -> StartCallResult:
        """Reserve one direct presenter call without creating paired identities."""

        repository = self._presenter_repository()
        call_modality = self._modality(modality)
        if audio_transport == "paired_browser":
            raise CallLifecycleError(
                422,
                "INVALID_AUDIO_TRANSPORT",
                "Presenter calls cannot use the paired browser transport.",
            )
        with self._new_call_lease():
            try:
                repository.require_actor(actor=presenter, now=self.clock())
            except PresenterError as error:
                raise CallLifecycleError(
                    error.status_code,
                    error.code,
                    error.message,
                ) from None
            self._consume_lifecycle_rate(
                actor=f"presenter:{presenter.presenter_session_id}",
                include_room=True,
            )
            key_digest = self._idempotency_digest(idempotency_key)
            request_digest = self._request_digest(
                "presenter-start-v1",
                {
                    "presenter": presenter.presenter_session_id,
                    "room": presenter.room_slug,
                    "generation": presenter.room_generation,
                    "modality": call_modality,
                    "audioTransport": audio_transport,
                    "controller": presenter.controller_id,
                    "epoch": presenter.controller_epoch,
                },
            )
            call_id = self.identity_factory()
            self._validate_id(call_id, label="call ID")
            # Reconcile storage-only expirations before reservation. Provider work must
            # happen only after the authority and shared-capacity transaction succeeds.
            self.repository.reconcile(settings=self.settings, now=self.clock())
            result = self.repository.start_presenter_call(
                settings=self.settings,
                presenter_repository=repository,
                presenter=presenter,
                modality=call_modality,
                audio_transport=audio_transport,
                call_id=call_id,
                actor_digest=self._identity_digest(f"presenter:{presenter.presenter_session_id}"),
                key_digest=key_digest,
                request_digest=request_digest,
                now=self.clock(),
            )
            return StartCallResult(
                call=self._ensure_runtime_ready(result.call),
                created=result.created,
            )

    def accept_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        with self._new_call_lease():
            agent = self._actor(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                role="agent",
            )
            key_digest = self._idempotency_digest(idempotency_key)
            request_digest = self._request_digest(
                "accept-v1",
                {
                    "actor": agent.session_id,
                    "room": agent.room_slug,
                    "generation": agent.room_generation,
                    "call": call_id,
                    "controller": agent.controller_id,
                    "epoch": agent.controller_epoch,
                },
            )
            self.repository.require_agent_offer_action(
                settings=self.settings,
                agent=agent,
                action="accept",
                call_id=call_id,
                actor_digest=self._identity_digest(agent.session_id),
                key_digest=key_digest,
                now=self.clock(),
            )
            self._consume_lifecycle_rate(
                actor=f"paired:{agent.session_id}",
                include_room=True,
            )
            self.repository.reconcile(settings=self.settings, now=self.clock())
            preparation = self.repository.prepare_accept(
                settings=self.settings,
                agent=agent,
                call_id=call_id,
                actor_digest=self._identity_digest(agent.session_id),
                key_digest=key_digest,
                request_digest=request_digest,
                now=self.clock(),
            )
            call = preparation.call
            if preparation.should_bind:
                # This is an explicit cross-repository recovery boundary. The durable
                # lifecycle is connecting/reserved before the access binding begins.
                try:
                    raw_binding = self.pair_binding.bind_paired_call(
                        session_cookie,
                        controller_id=controller_id,
                        controller_epoch=controller_epoch,
                        conversation_id=preparation.call.id,
                    )
                except Exception as error:
                    self.repository.mark_pair_binding_uncertain(
                        settings=self.settings,
                        call_id=preparation.call.id,
                        now=self.clock(),
                    )
                    raise CallLifecycleError(
                        503,
                        "PAIR_BINDING_UNCERTAIN",
                        "The participant connection is still being reconciled. Retry the same action.",
                    ) from error
                try:
                    binding = PairedBinding.model_validate(raw_binding, from_attributes=True)
                except ValidationError:
                    self.repository.mark_pair_binding_uncertain(
                        settings=self.settings,
                        call_id=preparation.call.id,
                        now=self.clock(),
                    )
                    raise CallLifecycleError(
                        503,
                        "PAIR_BINDING_UNCERTAIN",
                        "The participant connection is still being reconciled. Retry the same action.",
                    ) from None
                caller_session_id = preparation.call.caller_session_id
                agent_session_id = preparation.call.agent_session_id
                if caller_session_id is None or agent_session_id is None:
                    raise CallLifecycleError(
                        503,
                        "CALL_STATE_CONFLICT",
                        "The call state is inconsistent. Retry the action.",
                    )
                if binding != PairedBinding(
                    conversation_id=preparation.call.id,
                    caller_session_id=caller_session_id,
                    agent_session_id=agent_session_id,
                ):
                    self.repository.mark_pair_binding_uncertain(
                        settings=self.settings,
                        call_id=preparation.call.id,
                        now=self.clock(),
                    )
                    raise CallLifecycleError(
                        503,
                        "PAIR_BINDING_UNCERTAIN",
                        "The participant connection is still being reconciled. Retry the same action.",
                    )
                call = self.repository.finish_pair_binding(
                    settings=self.settings,
                    call_id=preparation.call.id,
                    binding=binding,
                    now=self.clock(),
                )
            return self._ensure_runtime_ready(call)

    def end_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        return self._terminal_for_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
            idempotency_key=idempotency_key,
            reason="end",
        )

    def end_presenter_call(
        self,
        presenter: PresenterActor,
        *,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        return self._terminal_for_presenter(
            presenter,
            call_id=call_id,
            idempotency_key=idempotency_key,
            reason="end",
        )

    def reset_presenter_call(
        self,
        presenter: PresenterActor,
        *,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        return self._terminal_for_presenter(
            presenter,
            call_id=call_id,
            idempotency_key=idempotency_key,
            reason="reset",
        )

    def reset_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        return self._terminal_for_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
            idempotency_key=idempotency_key,
            reason="reset",
        )

    def end_call_internal(
        self,
        *,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        """Server-internal clean end; signed machine ingress, not browser authority."""

        self._validate_id(call_id, label="call ID")
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            "internal-end-v1",
            {"call": call_id},
        )
        call = self.repository.request_terminal(
            settings=self.settings,
            actor=None,
            call_id=call_id,
            reason="end",
            failure_code=None,
            actor_digest=self._identity_digest(f"runtime:{call_id}"),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )
        self._drain_cleanup(call.id)
        return self.get_call(call.id)

    def fail_call(
        self,
        *,
        call_id: str,
        failure_code: str,
        idempotency_key: str,
    ) -> CallRecord:
        """Server-internal runtime failure seam; it is not a browser authority path."""

        self._validate_id(call_id, label="call ID")
        if re.fullmatch(r"[A-Z0-9_]{1,80}", failure_code) is None:
            raise CallLifecycleError(422, "INVALID_FAILURE_CODE", "Invalid failure code.")
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            "failure-v1",
            {"call": call_id, "failureCode": failure_code},
        )
        call = self.repository.request_terminal(
            settings=self.settings,
            actor=None,
            call_id=call_id,
            reason="failure",
            failure_code=failure_code,
            actor_digest=self._identity_digest(f"runtime:{call_id}"),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )
        self._drain_cleanup(call.id)
        return self.get_call(call.id)

    def decline_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        idempotency_key: str,
    ) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        agent = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="agent",
        )
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            "decline-v1",
            {
                "actor": agent.session_id,
                "room": agent.room_slug,
                "generation": agent.room_generation,
                "call": call_id,
                "controller": agent.controller_id,
                "epoch": agent.controller_epoch,
            },
        )
        self.repository.require_agent_offer_action(
            settings=self.settings,
            agent=agent,
            action="decline",
            call_id=call_id,
            actor_digest=self._identity_digest(agent.session_id),
            key_digest=key_digest,
            now=self.clock(),
        )
        self._consume_lifecycle_rate(
            actor=f"paired:{agent.session_id}",
            include_room=True,
        )
        self.repository.reconcile(settings=self.settings, now=self.clock())
        return self.repository.decline_call(
            settings=self.settings,
            agent=agent,
            call_id=call_id,
            actor_digest=self._identity_digest(agent.session_id),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )

    def reconcile(self) -> ReconciliationOutcome:
        """Reconcile restart state and report whether every required effect settled."""

        with self._reconcile_lock:
            return self._reconcile_locked()

    def _reconcile_locked(self) -> ReconciliationOutcome:
        self.repository.reconcile(settings=self.settings, now=self.clock())
        call = self.repository.current_call()
        if call is None:
            return "complete"
        if call.terminal_intent is not None:
            return "complete" if self._drain_cleanup(call.id) else "incomplete"
        if call.state == "connecting" and call.pair_binding_state in {"ready", "not_required"}:
            try:
                recovered = self._ensure_runtime_ready(call)
            except CallLifecycleError as error:
                if error.code == "PROVIDER_SETUP_UNCERTAIN":
                    return "incomplete"
                raise
            if recovered.terminal_intent is not None:
                return "complete" if self._drain_cleanup(recovered.id) else "incomplete"
            if self.provider_lifecycle is not None and recovered.provider_setup_state != "ready":
                return "incomplete"
        return "complete"

    def next_deadline_delay(self, *, maximum_seconds: float) -> float:
        """Return a bounded sleep until the current durable accepted deadline."""

        if not 0 < maximum_seconds <= 60:
            raise ValueError("deadline monitor maximum interval is invalid")
        call = self.repository.current_call()
        if (
            call is None
            or call.terminal_intent is not None
            or call.accepted_at is None
            or call.state not in {"connecting", "active", "reconnecting"}
        ):
            return maximum_seconds
        remaining = (
            call.accepted_at + timedelta(seconds=self.settings.max_call_seconds) - self.clock()
        ).total_seconds()
        return min(maximum_seconds, max(0.0, remaining))

    def current_presence(self) -> AgentPresenceRecord:
        presence = self.repository.current_presence()
        if presence is None:
            raise CallLifecycleError(409, "AGENT_UNAVAILABLE", "Set Agent availability first.")
        return presence

    def get_current_agent_offer(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> CallRecord | None:
        """Discover only the offer reserved for the current signed Agent tab."""

        agent = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="agent",
        )
        # Discovery is a lifecycle read, not a provider reconciliation. Expire
        # stale offers transactionally before returning the current family.
        now = self.clock()
        self.repository.reconcile(settings=self.settings, now=now)
        return self.repository.current_agent_offer(
            settings=self.settings,
            agent=agent,
            now=now,
        )

    def get_call(self, call_id: str) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        call = self.repository.get_call(call_id)
        if call is None:
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return call

    def get_current_presenter_call(self, presenter: PresenterActor) -> CallRecord | None:
        return self.repository.get_presenter_call(
            settings=self.settings,
            presenter_repository=self._presenter_repository(),
            presenter=presenter,
            call_id=None,
            now=self.clock(),
        )

    def get_presenter_call(self, presenter: PresenterActor, *, call_id: str) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        call = self.repository.get_presenter_call(
            settings=self.settings,
            presenter_repository=self._presenter_repository(),
            presenter=presenter,
            call_id=call_id,
            now=self.clock(),
        )
        if call is None:
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return call

    def require_live_presenter_call(
        self,
        presenter: PresenterActor,
        *,
        call_id: str,
    ) -> CallRecord:
        """Recheck presenter authority, then enforce the accepted deadline."""

        reconciled, outcome = self._reconcile_presenter_call(presenter, call_id=call_id)
        if reconciled.failure_code == "CALL_DURATION_EXCEEDED":
            self._observe_deadline_cleanup(outcome)
            raise CallLifecycleError(
                429,
                "CALL_DURATION_EXCEEDED",
                "This call reached its duration limit.",
            )
        return reconciled

    def reconcile_presenter_call(self, presenter: PresenterActor, *, call_id: str) -> CallRecord:
        """Return exact presenter call truth after lifecycle reconciliation."""

        reconciled, _outcome = self._reconcile_presenter_call(presenter, call_id=call_id)
        return reconciled

    def _reconcile_presenter_call(
        self,
        presenter: PresenterActor,
        *,
        call_id: str,
    ) -> tuple[CallRecord, ReconciliationOutcome]:
        self.get_presenter_call(presenter, call_id=call_id)
        outcome = self.reconcile()
        reconciled = self.repository.get_presenter_call(
            settings=self.settings,
            presenter_repository=self._presenter_repository(),
            presenter=presenter,
            call_id=call_id,
            now=self.clock(),
        )
        if reconciled is None:
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return reconciled, outcome

    def provider_delivery_policy(self, call_id: str) -> ProviderDeliveryPolicy:
        """Classify delivery only; ingress must enforce this in its atomic commit."""

        call = self.get_call(call_id)
        if call.terminal_intent is not None or call.state in {
            "declined",
            "expired",
            "failed",
            "complete",
        }:
            return "drop_terminal"
        if call.provider_setup_state == "ready" and call.state in {
            "connecting",
            "active",
            "reconnecting",
        }:
            return "accept"
        return "retry_later"

    def get_assigned_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
    ) -> CallRecord:
        """Return one assigned call only after current participant authority."""

        _actor, call = self.require_assigned_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
        )
        return call

    def require_assigned_participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
    ) -> tuple[AuthorizedActor, CallRecord]:
        """Resolve the signed current tab, server role, and exact assigned call."""

        return self._require_assigned_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
            enforce_deadline=False,
        )

    def require_assigned_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
    ) -> tuple[AuthorizedActor, CallRecord]:
        """Resolve agent-only authority over the exact assigned call (export).

        Unlike ``require_assigned_participant``, which accepts either seat,
        this rejects a caller session with ``AUTHORITY_DENIED`` before the
        call is even looked up — the export surfaces agent-visible telemetry
        and is agent controller authority only, live or complete.
        """

        self._validate_id(call_id, label="call ID")
        actor = self._actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            role="agent",
        )
        call = self._assigned_call(actor, call_id)
        return actor, call

    def require_live_assigned_participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
    ) -> tuple[AuthorizedActor, CallRecord]:
        """Resolve exact participant authority and reject an overdue live call."""

        return self._require_assigned_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
            enforce_deadline=True,
        )

    def _require_assigned_participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        enforce_deadline: bool,
    ) -> tuple[AuthorizedActor, CallRecord]:
        self._validate_id(call_id, label="call ID")
        actor = self._participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        call = self._assigned_call(actor, call_id)
        outcome = self.reconcile()
        reconciled = self._assigned_call(actor, call.id)
        if enforce_deadline and reconciled.failure_code == "CALL_DURATION_EXCEEDED":
            self._observe_deadline_cleanup(outcome)
            raise CallLifecycleError(
                429,
                "CALL_DURATION_EXCEEDED",
                "This call reached its duration limit.",
            )
        return actor, reconciled

    def _observe_deadline_cleanup(self, outcome: ReconciliationOutcome) -> None:
        if outcome == "complete" or self.new_call_admission is None:
            return
        observer = getattr(self.new_call_admission, "observe_reconciliation", None)
        if callable(observer):
            observer(complete=False)

    def _terminal_for_participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        idempotency_key: str,
        reason: TerminalReason,
    ) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        actor = self._participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        self._assigned_call(actor, call_id)
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            f"{reason}-v1",
            {
                "actor": actor.session_id,
                "room": actor.room_slug,
                "generation": actor.room_generation,
                "call": call_id,
                "controller": actor.controller_id,
                "epoch": actor.controller_epoch,
            },
        )
        call = self.repository.request_terminal(
            settings=self.settings,
            actor=actor,
            call_id=call_id,
            reason=reason,
            failure_code=None,
            actor_digest=self._identity_digest(actor.session_id),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )
        self._drain_cleanup(call.id)
        return self.get_call(call.id)

    def _terminal_for_presenter(
        self,
        presenter: PresenterActor,
        *,
        call_id: str,
        idempotency_key: str,
        reason: TerminalReason,
    ) -> CallRecord:
        self._validate_id(call_id, label="call ID")
        repository = self._presenter_repository()
        key_digest = self._idempotency_digest(idempotency_key)
        request_digest = self._request_digest(
            f"presenter-{reason}-v1",
            {
                "presenter": presenter.presenter_session_id,
                "room": presenter.room_slug,
                "generation": presenter.room_generation,
                "call": call_id,
                "controller": presenter.controller_id,
                "epoch": presenter.controller_epoch,
            },
        )
        call = self.repository.request_terminal(
            settings=self.settings,
            actor=None,
            presenter_actor=presenter,
            presenter_repository=repository,
            call_id=call_id,
            reason=reason,
            failure_code=None,
            actor_digest=self._identity_digest(f"presenter:{presenter.presenter_session_id}"),
            key_digest=key_digest,
            request_digest=request_digest,
            now=self.clock(),
        )
        self._drain_cleanup(call.id)
        return self.get_presenter_call(presenter, call_id=call.id)

    def _ensure_runtime_ready(self, call: CallRecord) -> CallRecord:
        if call.terminal_intent is not None or call.state != "connecting":
            return call
        if call.pair_binding_state not in {"ready", "not_required"} or self.provider_lifecycle is None:
            return call
        preparation = self.repository.prepare_provider_setup(
            settings=self.settings,
            call_id=call.id,
            now=self.clock(),
        )
        call = preparation.call
        if preparation.action != "none":
            raw_binding: object | None = None
            try:
                with self.submission_locks.hold(call.id):
                    latest = self.repository.get_call(call.id)
                    if latest is not None and latest.terminal_intent is not None:
                        return latest
                    if preparation.action == "setup":
                        raw_binding = self.provider_lifecycle.setup(
                            call_id=call.id,
                            modality=call.modality,
                        )
                    else:
                        raw_binding = self.provider_lifecycle.reconcile_setup(
                            call_id=call.id,
                            modality=call.modality,
                        )
            except Exception:
                if preparation.action == "setup":
                    try:
                        with self.submission_locks.hold(call.id):
                            latest = self.repository.get_call(call.id)
                            if latest is not None and latest.terminal_intent is not None:
                                return latest
                            raw_binding = self.provider_lifecycle.reconcile_setup(
                                call_id=call.id,
                                modality=call.modality,
                            )
                    except Exception:
                        raw_binding = None
            try:
                binding = (
                    ProviderBindingRecord.model_validate(raw_binding, from_attributes=True)
                    if raw_binding is not None
                    else None
                )
            except ValidationError:
                binding = None
            if binding is None:
                self.repository.mark_provider_setup_uncertain(
                    settings=self.settings,
                    call_id=call.id,
                    now=self.clock(),
                )
                raise CallLifecycleError(
                    503,
                    "PROVIDER_SETUP_UNCERTAIN",
                    "Provider setup is still being reconciled. Retry the same action.",
                )
            latest = self.repository.get_call(call.id)
            if latest is not None and latest.terminal_intent is not None:
                try:
                    self.provider_lifecycle.complete(call_id=call.id, binding=binding)
                except Exception:
                    pass
                return self.repository.record_late_provider_setup(
                    settings=self.settings,
                    call_id=call.id,
                    binding=binding,
                    now=self.clock(),
                )
            try:
                call = self.repository.finish_provider_setup(
                    settings=self.settings,
                    call_id=call.id,
                    binding=binding,
                    now=self.clock(),
                )
            except Exception as error:
                latest = self.repository.get_call(call.id)
                if latest is not None and latest.terminal_intent is not None:
                    try:
                        self.provider_lifecycle.complete(call_id=call.id, binding=binding)
                    except Exception:
                        pass
                    return self.repository.record_late_provider_setup(
                        settings=self.settings,
                        call_id=call.id,
                        binding=binding,
                        now=self.clock(),
                    )
                try:
                    self.repository.mark_provider_setup_uncertain(
                        settings=self.settings,
                        call_id=call.id,
                        now=self.clock(),
                    )
                except Exception:
                    pass
                raise CallLifecycleError(
                    503,
                    "PROVIDER_SETUP_UNCERTAIN",
                    "Provider setup is still being reconciled. Retry the same action.",
                ) from error
        if (
            call.state == "connecting"
            and call.modality == "voice"
            and call.owner_kind == "paired"
            and call.provider_setup_state == "ready"
            and self.media_lifecycle is not None
        ):
            call = self.repository.prepare_media(
                settings=self.settings,
                call_id=call.id,
                now=self.clock(),
            )
        return call

    def _drain_cleanup(self, call_id: str) -> bool:
        current = self.repository.current_call()
        if current is None or current.id != call_id:
            return True
        targets: tuple[CleanupTarget, ...] = ("provider", "media", "access")
        for target in targets:
            attempt_id = f"cleanup-{uuid.uuid4().hex}"
            claim = self.repository.claim_cleanup(
                settings=self.settings,
                call_id=call_id,
                target=target,
                attempt_id=attempt_id,
                now=self.clock(),
            )
            if claim is None:
                continue
            succeeded = False
            try:
                if target == "provider":
                    if self.provider_lifecycle is None:
                        raise RuntimeError("provider lifecycle coordinator is unavailable")
                    timeout = float(self.settings.cleanup_attempt_seconds)
                    with self.submission_locks.hold(call_id, timeout=timeout):
                        latest = self.repository.get_call(call_id)
                        call_rec = latest or claim.call
                        binding = call_rec.provider_binding
                        if call_rec.provider_setup_state == "ready" and binding is not None:
                            self.provider_lifecycle.complete(call_id=call_id, binding=binding)
                        else:
                            self.provider_lifecycle.cleanup_orphan(call_id=call_id)
                elif target == "media":
                    if self.media_lifecycle is None:
                        raise RuntimeError("media lifecycle coordinator is unavailable")
                    terminal_state: Literal["complete", "failed"] = (
                        "failed" if claim.call.state == "failed" else "complete"
                    )
                    self.media_lifecycle.cleanup(
                        call_id=call_id,
                        terminal_state=terminal_state,
                    )
                else:
                    self.pair_cleanup.unbind_paired_call(call_id)
                succeeded = True
            except Exception:
                succeeded = False
            self.repository.finish_cleanup(
                settings=self.settings,
                call_id=call_id,
                target=target,
                attempt_id=attempt_id,
                succeeded=succeeded,
                now=self.clock(),
            )
            active = self.repository.current_call()
            if active is None or active.id != call_id:
                return True
        active = self.repository.current_call()
        return active is None or active.id != call_id

    def _actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        role: Role,
    ) -> AuthorizedActor:
        if not session_cookie:
            raise CallLifecycleError(401, "SESSION_REQUIRED", "Join the room first.")
        self._validate_id(controller_id, label="controller ID")
        if controller_epoch < 1:
            raise CallLifecycleError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        actor = self.access_authority.require_actor(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            expected_role=role,
            now=self.clock(),
        )
        if (
            actor.role != role
            or actor.controller_id != controller_id
            or actor.controller_epoch != controller_epoch
        ):
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor

    def _presenter_repository(self) -> PresenterRepository:
        repository = self.presenter_repository
        if repository is None:
            raise CallLifecycleError(
                503,
                "PRESENTER_RUNTIME_UNAVAILABLE",
                "Presenter calls are unavailable.",
            )
        return repository

    def _consume_lifecycle_rate(self, *, actor: str, include_room: bool = False) -> None:
        if self.rate_fence is None:
            return
        room = (
            f"{self.settings.namespace}:{self.settings.room_slug}:{self.settings.room_generation}"
            if include_room
            else None
        )
        try:
            self.rate_fence.lifecycle(actor=actor, room=room, now=self.clock())
        except RateLimitExceeded as error:
            raise CallLifecycleError(
                error.status_code,
                error.code,
                error.message,
                retry_after_seconds=error.retry_after_seconds,
            ) from None
        except RateLimitUnavailable as error:
            raise CallLifecycleError(error.status_code, error.code, error.message) from None

    def _new_call_lease(self) -> AbstractContextManager[None]:
        admission = self.new_call_admission
        if admission is None:
            return nullcontext()
        return admission.new_call_lease()

    def _participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> AuthorizedActor:
        if not session_cookie:
            raise CallLifecycleError(401, "SESSION_REQUIRED", "Join the room first.")
        self._validate_id(controller_id, label="controller ID")
        if controller_epoch < 1:
            raise CallLifecycleError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        try:
            actor = self.access_authority.require_actor(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                expected_role="caller",
                now=self.clock(),
            )
        except CallLifecycleError as error:
            if error.code != "AUTHORITY_DENIED":
                raise
            actor = self.access_authority.require_actor(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                expected_role="agent",
                now=self.clock(),
            )
        if actor.controller_id != controller_id or actor.controller_epoch != controller_epoch:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor

    def _assigned_call(self, actor: AuthorizedActor, call_id: str) -> CallRecord:
        call = self.repository.get_call(call_id)
        assigned_session = (
            call.caller_session_id
            if call is not None and actor.role == "caller"
            else call.agent_session_id
            if call is not None and actor.role == "agent"
            else None
        )
        if (
            call is None
            or assigned_session != actor.session_id
            or call.room_slug != actor.room_slug
            or call.room_generation != actor.room_generation
            or actor.active_call_id not in {None, call.id}
        ):
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        binding_required = call.state in {"active", "reconnecting"} or (
            call.state == "connecting" and call.pair_binding_state == "ready"
        )
        if binding_required and actor.active_call_id != call.id:
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return call

    @staticmethod
    def _modality(value: str) -> CallModality:
        if value not in {"chat", "voice"}:
            raise CallLifecycleError(422, "INVALID_MODALITY", "Call modality must be chat or voice.")
        return cast(CallModality, value)

    @staticmethod
    def _presence_target(value: str) -> PresenceTarget:
        if value not in {"offline", "available"}:
            raise CallLifecycleError(422, "INVALID_PRESENCE", "Presence must be offline or available.")
        return cast(PresenceTarget, value)

    @staticmethod
    def _idempotency_digest(value: str) -> str:
        if not 8 <= len(value) <= 128:
            raise CallLifecycleError(
                422,
                "INVALID_IDEMPOTENCY_KEY",
                "Idempotency key must be between 8 and 128 characters.",
            )
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _identity_digest(value: str) -> str:
        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    @staticmethod
    def _request_digest(context: str, value: dict[str, object]) -> str:
        canonical = json.dumps(value, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(f"{context}:{canonical}".encode()).hexdigest()

    @staticmethod
    def _validate_id(value: str, *, label: str) -> None:
        if _SAFE_ID.fullmatch(value) is None:
            raise CallLifecycleError(422, "INVALID_IDENTIFIER", f"Invalid {label}.")


__all__ = ["CallLifecycleError", "CallLifecycleService", "ReconciliationOutcome"]
