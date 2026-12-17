"""Transactional persistence for one room's call and Agent presence."""

from __future__ import annotations

import hmac
import re
from datetime import datetime, timedelta
from typing import Literal

from pydantic import ValidationError

from companion_gateway.calls.models import (
    AcceptPreparation,
    AgentPresenceRecord,
    AuthorizedActor,
    CallAudioTransport,
    CallLifecycleError,
    CallLifecycleSettings,
    CallModality,
    CallRecord,
    CleanupClaim,
    CleanupProgressRecord,
    CleanupTarget,
    LifecycleOperationRecord,
    PairedBinding,
    PresenceTarget,
    ProviderBindingRecord,
    ProviderSetupPreparation,
    Role,
    RoomLifecycleRecord,
    RoomPair,
    StartCallResult,
    TerminalIntentRecord,
    TerminalReason,
)
from companion_gateway.presenter.models import PresenterActor, PresenterError
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.runtime.documents import DocumentBackend, DocumentTransaction

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")


class CallLifecycleRepository:
    """Keep lifecycle writes in one document-backend transaction domain."""

    def __init__(self, backend: DocumentBackend, *, namespace: str) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid call lifecycle namespace")
        self.backend = backend
        self._root = f"namespaces/{namespace}/components/callLifecycle"

    @property
    def room_path(self) -> str:
        return f"{self._root}/state/room"

    @property
    def presence_path(self) -> str:
        return f"{self._root}/state/agentPresence"

    def call_path(self, call_id: str) -> str:
        return f"{self._root}/calls/{call_id}"

    def operation_path(self, action: str, actor_digest: str, key_digest: str) -> str:
        return f"{self._root}/operations/{action}-{actor_digest}-{key_digest}"

    def current_presence(self) -> AgentPresenceRecord | None:
        value = self.backend.get(self.presence_path)
        return AgentPresenceRecord.model_validate(value) if value else None

    def current_call(self) -> CallRecord | None:
        room_value = self.backend.get(self.room_path)
        room = RoomLifecycleRecord.model_validate(room_value) if room_value else None
        if room is None or room.active_call_id is None:
            return None
        value = self.backend.get(self.call_path(room.active_call_id))
        return CallRecord.model_validate(value) if value else None

    def has_nonterminal_current_call(self) -> bool:
        """Keep pending provider retries only while this process owns a live call.

        A missing or malformed referenced call is treated as live/unknown. This
        makes storage corruption fail closed instead of acknowledging delivery.
        """

        def read(transaction: DocumentTransaction) -> bool:
            room_value = transaction.get(self.room_path)
            if room_value is None:
                return False
            try:
                room = RoomLifecycleRecord.model_validate(room_value)
            except ValidationError:
                return True
            if room.active_call_id is None:
                return False
            call_value = transaction.get(self.call_path(room.active_call_id))
            if call_value is None:
                return True
            try:
                call = CallRecord.model_validate(call_value)
            except ValidationError:
                return True
            if call.id != room.active_call_id:
                return True
            return call.terminal_intent is None and call.state not in {
                "declined",
                "expired",
                "failed",
                "complete",
            }

        return self.backend.run_transaction(read)

    def current_agent_offer(
        self,
        *,
        settings: CallLifecycleSettings,
        agent: AuthorizedActor,
        now: datetime,
    ) -> CallRecord | None:
        """Return the exact server-reserved offer through one atomic snapshot."""

        def read(transaction: DocumentTransaction) -> CallRecord | None:
            room_value = transaction.get(self.room_path)
            presence_value = transaction.get(self.presence_path)
            self._require_actor_room(agent, settings)
            try:
                room = RoomLifecycleRecord.model_validate(room_value) if room_value else None
                presence = AgentPresenceRecord.model_validate(presence_value) if presence_value else None
            except ValidationError:
                raise self._state_conflict() from None

            if room is None:
                if presence is None:
                    return None
                raise self._state_conflict()
            if room.room_slug != settings.room_slug or room.room_generation != settings.room_generation:
                raise self._state_conflict()
            if presence is None:
                if room.active_call_id is None:
                    return None
                raise self._state_conflict()
            self._require_presence_owner(presence, agent)
            if presence.room_slug != room.room_slug or presence.room_generation != room.room_generation:
                raise self._state_conflict()
            if presence.state in {"offline", "available"}:
                if room.active_call_id is not None or presence.reserved_call_id is not None:
                    raise self._state_conflict()
                return None
            if (
                room.active_call_id is None
                or presence.reserved_call_id is None
                or room.active_call_id != presence.reserved_call_id
            ):
                raise self._state_conflict()

            call_value = transaction.get(self.call_path(room.active_call_id))
            _room, call, _presence = self._require_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=room.active_call_id,
            )
            if call.agent_session_id != agent.session_id:
                raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
            if call.state not in {"offering", "connecting"}:
                return None
            if call.state == "offering" and presence.state != "reserved":
                raise self._state_conflict()
            if call.state == "connecting" and (
                presence.state not in {"reserved", "active"}
                or (presence.state == "active" and call.pair_binding_state != "ready")
            ):
                raise self._state_conflict()
            if (
                call.state == "offering"
                and call.offer_expires_at is not None
                and call.offer_expires_at <= now
            ):
                return None
            return call

        return self.backend.run_transaction(read)

    def get_call(self, call_id: str) -> CallRecord | None:
        value = self.backend.get(self.call_path(call_id))
        return CallRecord.model_validate(value) if value else None

    def set_presence(
        self,
        *,
        settings: CallLifecycleSettings,
        actor: AuthorizedActor,
        target_state: PresenceTarget,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
    ) -> AgentPresenceRecord:
        if target_state not in {"offline", "available"}:
            raise CallLifecycleError(422, "INVALID_PRESENCE", "Presence must be offline or available.")

        def change(transaction: DocumentTransaction) -> AgentPresenceRecord:
            operation_path = self.operation_path("presence", actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            presence_value = transaction.get(self.presence_path)
            room_value = transaction.get(self.room_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            presence = (
                AgentPresenceRecord.model_validate(presence_value) if presence_value is not None else None
            )
            room = self._room(room_value, settings=settings, now=now)

            if operation is not None:
                self._require_request(operation, request_digest)
                if operation.result_presence is None:
                    raise self._state_conflict()
                return operation.result_presence
            self._require_actor_room(actor, settings)
            if room.active_call_id is not None or (
                presence is not None and presence.state in {"reserved", "active"}
            ):
                raise CallLifecycleError(
                    409,
                    "AGENT_OWNS_CALL",
                    "End the assigned call before changing availability.",
                )
            version = 1 if presence is None else presence.version + 1
            changed = AgentPresenceRecord(
                agent_session_id=actor.session_id,
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                state=target_state,
                controller_id=actor.controller_id,
                controller_epoch=actor.controller_epoch,
                lease_expires_at=now + timedelta(seconds=settings.presence_lease_seconds),
                available_since=now if target_state == "available" else None,
                reserved_call_id=None,
                version=version,
                updated_at=now,
            )
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.presence_path, changed.model_dump(mode="python"))
            transaction.set(
                operation_path,
                LifecycleOperationRecord(
                    action="presence",
                    request_digest=request_digest,
                    result_presence=changed,
                    created_at=now,
                ).model_dump(mode="python"),
            )
            return changed

        return self.backend.run_transaction(change)

    def heartbeat_presence(
        self,
        *,
        settings: CallLifecycleSettings,
        actor: AuthorizedActor,
        now: datetime,
    ) -> AgentPresenceRecord:
        def heartbeat(transaction: DocumentTransaction) -> AgentPresenceRecord:
            presence_value = transaction.get(self.presence_path)
            room_value = transaction.get(self.room_path)
            self._require_actor_room(actor, settings)
            room = self._room(room_value, settings=settings, now=now)
            if presence_value is None:
                raise CallLifecycleError(409, "AGENT_UNAVAILABLE", "Set Agent availability first.")
            presence = AgentPresenceRecord.model_validate(presence_value)
            self._require_presence_owner(presence, actor)
            if presence.state == "available" and presence.lease_expires_at <= now:
                presence = self._offline(presence, now=now)
                transaction.set(self.room_path, room.model_dump(mode="python"))
                transaction.set(self.presence_path, presence.model_dump(mode="python"))
                return presence
            if presence.state not in {"available", "reserved", "active"}:
                raise CallLifecycleError(409, "AGENT_UNAVAILABLE", "Set Agent availability first.")
            # A reserved or active Agent is still present: the seat is held by a
            # live offer or call, so the heartbeat renews the lease and reports
            # the current state instead of conflicting. The browser keeps
            # heartbeating on its own timer, so a start that lands between two
            # beats must not read as the Agent going away.
            presence.controller_id = actor.controller_id
            presence.controller_epoch = actor.controller_epoch
            presence.lease_expires_at = now + timedelta(seconds=settings.presence_lease_seconds)
            presence.version += 1
            presence.updated_at = now
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            return presence

        return self.backend.run_transaction(heartbeat)

    def start_call(
        self,
        *,
        settings: CallLifecycleSettings,
        caller: AuthorizedActor,
        pair: RoomPair,
        modality: CallModality,
        call_id: str,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
    ) -> StartCallResult:
        def start(transaction: DocumentTransaction) -> StartCallResult:
            operation_path = self.operation_path("start", actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            room_value = transaction.get(self.room_path)
            presence_value = transaction.get(self.presence_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            result_call_value = (
                transaction.get(self.call_path(operation.result_call_id))
                if operation is not None and operation.result_call_id is not None
                else None
            )
            room = self._room(room_value, settings=settings, now=now)
            active_call_value = (
                transaction.get(self.call_path(room.active_call_id))
                if room.active_call_id is not None
                and (operation is None or room.active_call_id != operation.result_call_id)
                else None
            )
            presence = (
                AgentPresenceRecord.model_validate(presence_value) if presence_value is not None else None
            )

            if operation is not None:
                self._require_request(operation, request_digest)
                if result_call_value is None:
                    raise self._state_conflict()
                return StartCallResult(
                    call=CallRecord.model_validate(result_call_value),
                    created=False,
                )
            self._require_actor_room(caller, settings)
            self._require_pair(caller, pair, settings)
            if room.active_call_id is not None:
                if active_call_value is None:
                    raise self._state_conflict()
                raise CallLifecycleError(409, "ROOM_BUSY", "The room already has a call.")
            if presence is None:
                raise CallLifecycleError(409, "AGENT_UNAVAILABLE", "The Agent is not available.")
            if (
                presence.agent_session_id != pair.agent_session_id
                or presence.room_slug != settings.room_slug
                or presence.room_generation != settings.room_generation
                or presence.state != "available"
                or presence.lease_expires_at <= now
                or presence.controller_id != pair.agent_controller_id
                or presence.controller_epoch != pair.agent_controller_epoch
            ):
                raise CallLifecycleError(409, "AGENT_UNAVAILABLE", "The Agent is not available.")
            call = CallRecord(
                id=call_id,
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                caller_session_id=pair.caller_session_id,
                agent_session_id=pair.agent_session_id,
                modality=modality,
                audio_transport="paired_browser",
                state="offering",
                media_readiness_state="not_required" if modality == "chat" else "not_ready",
                offer_expires_at=now + timedelta(seconds=settings.offer_lifetime_seconds),
                created_at=now,
                updated_at=now,
            )
            room.active_call_id = call.id
            room.updated_at = now
            presence.state = "reserved"
            presence.available_since = None
            presence.reserved_call_id = call.id
            presence.version += 1
            presence.updated_at = now
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(
                operation_path,
                LifecycleOperationRecord(
                    action="start",
                    request_digest=request_digest,
                    result_call_id=call.id,
                    created_at=now,
                ).model_dump(mode="python"),
            )
            return StartCallResult(call=call, created=True)

        return self.backend.run_transaction(start)

    def start_presenter_call(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        modality: CallModality,
        audio_transport: CallAudioTransport = "browser_microphone",
        call_id: str,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
    ) -> StartCallResult:
        """Reserve the shared room directly for one transactionally fenced presenter."""

        def start(transaction: DocumentTransaction) -> StartCallResult:
            operation_path = self.operation_path("start", actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            room_value = transaction.get(self.room_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            result_call_value = (
                transaction.get(self.call_path(operation.result_call_id))
                if operation is not None and operation.result_call_id is not None
                else None
            )
            room = self._room(room_value, settings=settings, now=now)
            active_call_value = (
                transaction.get(self.call_path(room.active_call_id))
                if room.active_call_id is not None
                and (operation is None or room.active_call_id != operation.result_call_id)
                else None
            )
            try:
                presenter_repository.require_actor_in_transaction(
                    transaction,
                    actor=presenter,
                    now=now,
                )
            except PresenterError as error:
                raise self._presenter_error(error) from None
            self._require_presenter_room(presenter, settings)
            if operation is not None:
                self._require_request(operation, request_digest)
                if result_call_value is None:
                    raise self._state_conflict()
                call = self._call(result_call_value)
                self._require_presenter_owner(call, presenter)
                return StartCallResult(call=call, created=False)
            if room.active_call_id is not None:
                if active_call_value is None:
                    raise self._state_conflict()
                self._call(active_call_value)
                raise CallLifecycleError(409, "ROOM_BUSY", "The room already has a call.")
            call = CallRecord(
                id=call_id,
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                owner_kind="presenter",
                presenter_session_id=presenter.presenter_session_id,
                modality=modality,
                audio_transport=audio_transport,
                state="connecting",
                pair_binding_state="not_required",
                media_readiness_state="not_required" if modality == "chat" else "not_ready",
                offer_expires_at=None,
                created_at=now,
                updated_at=now,
                accepted_at=now,
            )
            room.active_call_id = call.id
            room.updated_at = now
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(
                operation_path,
                LifecycleOperationRecord(
                    action="start",
                    request_digest=request_digest,
                    result_call_id=call.id,
                    created_at=now,
                ).model_dump(mode="python"),
            )
            return StartCallResult(call=call, created=True)

        return self.backend.run_transaction(start)

    def get_presenter_call(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        call_id: str | None,
        now: datetime,
    ) -> CallRecord | None:
        """Read only a presenter-owned call while rechecking the durable controller."""

        def read(transaction: DocumentTransaction) -> CallRecord | None:
            room_value = transaction.get(self.room_path)
            room = self._room(room_value, settings=settings, now=now)
            selected_call_id = call_id or room.active_call_id
            call_value = (
                transaction.get(self.call_path(selected_call_id)) if selected_call_id is not None else None
            )
            try:
                presenter_repository.require_actor_in_transaction(
                    transaction,
                    actor=presenter,
                    now=now,
                )
            except PresenterError as error:
                raise self._presenter_error(error) from None
            self._require_presenter_room(presenter, settings)
            if selected_call_id is None:
                return None
            if call_value is None:
                raise self._state_conflict()
            call = self._call(call_value)
            self._require_presenter_owner(call, presenter)
            if call_id is None and room.active_call_id != call.id:
                raise self._state_conflict()
            return call

        return self.backend.run_transaction(read)

    def prepare_accept(
        self,
        *,
        settings: CallLifecycleSettings,
        agent: AuthorizedActor,
        call_id: str,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
    ) -> AcceptPreparation:
        def prepare(transaction: DocumentTransaction) -> AcceptPreparation:
            operation_path = self.operation_path("accept", actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            room_value = transaction.get(self.room_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            if operation is not None:
                self._require_request(operation, request_digest)
            if call_value is None or presence_value is None or room_value is None:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            call = CallRecord.model_validate(call_value)
            presence = AgentPresenceRecord.model_validate(presence_value)
            room = RoomLifecycleRecord.model_validate(room_value)
            self._require_actor_room(agent, settings)
            if call.agent_session_id != agent.session_id:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            if call.state == "expired":
                raise CallLifecycleError(409, "OFFER_EXPIRED", "This offer is no longer available.")
            if (
                room.active_call_id != call.id
                or presence.agent_session_id != agent.session_id
                or presence.reserved_call_id != call.id
            ):
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            if operation is not None:
                if operation.result_call_id != call.id:
                    raise self._state_conflict()
                if (
                    call.state == "active"
                    and call.pair_binding_state == "ready"
                    and call.provider_setup_state == "ready"
                ):
                    return AcceptPreparation(call=call, should_bind=False)
                if call.state != "connecting" or call.pair_binding_state not in {
                    "pending",
                    "uncertain",
                    "ready",
                }:
                    raise self._transition_conflict()
                if call.pair_binding_state == "ready":
                    return AcceptPreparation(call=call, should_bind=False)
                if call.pair_binding_state == "pending" and (
                    call.pair_binding_retry_at is None or call.pair_binding_retry_at > now
                ):
                    return AcceptPreparation(call=call, should_bind=False)
            elif call.state == "connecting":
                retryable_pending = (
                    call.pair_binding_state == "pending"
                    and call.pair_binding_retry_at is not None
                    and call.pair_binding_retry_at <= now
                )
                if call.pair_binding_state != "uncertain" and not retryable_pending:
                    raise self._transition_conflict()
            elif (
                call.state == "offering"
                and call.offer_expires_at is not None
                and call.offer_expires_at <= now
            ):
                raise CallLifecycleError(409, "OFFER_EXPIRED", "This offer is no longer available.")
            elif call.state not in {"offering", "connecting"}:
                raise self._transition_conflict()
            if presence.state != "reserved":
                raise self._transition_conflict()
            if call.state == "offering":
                call.state = "connecting"
                call.accepted_at = now
            call.pair_binding_state = "pending"
            call.pair_binding_retry_at = now + timedelta(seconds=settings.pair_binding_attempt_seconds)
            call.updated_at = now
            presence.controller_id = agent.controller_id
            presence.controller_epoch = agent.controller_epoch
            presence.lease_expires_at = now + timedelta(seconds=settings.presence_lease_seconds)
            presence.version += 1
            presence.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            if operation is None:
                transaction.set(
                    operation_path,
                    LifecycleOperationRecord(
                        action="accept",
                        request_digest=request_digest,
                        result_call_id=call.id,
                        created_at=now,
                    ).model_dump(mode="python"),
                )
            return AcceptPreparation(call=call, should_bind=True)

        return self.backend.run_transaction(prepare)

    def require_agent_offer_action(
        self,
        *,
        settings: CallLifecycleSettings,
        agent: AuthorizedActor,
        action: Literal["accept", "decline"],
        call_id: str,
        actor_digest: str,
        key_digest: str,
        now: datetime,
    ) -> None:
        """Read-only exact offer authority before a costly mutation is admitted."""

        def require(transaction: DocumentTransaction) -> None:
            operation_value = transaction.get(self.operation_path(action, actor_digest, key_digest))
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            room_value = transaction.get(self.room_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            if call_value is None or presence_value is None or room_value is None:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            call = CallRecord.model_validate(call_value)
            presence = AgentPresenceRecord.model_validate(presence_value)
            room = RoomLifecycleRecord.model_validate(room_value)
            self._require_actor_room(agent, settings)
            if call.agent_session_id != agent.session_id:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            if operation is not None:
                if operation.result_call_id != call.id:
                    raise self._state_conflict()
                return
            if call.state == "expired":
                raise CallLifecycleError(
                    409,
                    "OFFER_EXPIRED",
                    "This offer is no longer available.",
                )
            accepted_states = (
                {"offering"}
                if action == "decline"
                else {
                    "offering",
                    "connecting",
                    "active",
                }
            )
            if (
                call.state not in accepted_states
                or call.offer_expires_at is None
                or (call.state == "offering" and call.offer_expires_at <= now)
                or room.active_call_id != call.id
                or presence.agent_session_id != agent.session_id
                or presence.reserved_call_id != call.id
            ):
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")

        self.backend.run_transaction(require)

    def finish_pair_binding(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        binding: PairedBinding,
        now: datetime,
    ) -> CallRecord:
        def finish(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_connecting_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                binding.conversation_id != call.id
                or binding.caller_session_id != call.caller_session_id
                or binding.agent_session_id != call.agent_session_id
            ):
                raise self._state_conflict()
            if call.state != "connecting" or call.pair_binding_state not in {
                "pending",
                "uncertain",
                "ready",
            }:
                raise self._transition_conflict()
            if call.pair_binding_state == "ready":
                if presence.state != "active":
                    raise self._state_conflict()
                return call
            if presence.state != "reserved":
                raise self._state_conflict()
            call.pair_binding_state = "ready"
            call.pair_binding_retry_at = None
            call.updated_at = now
            presence.state = "active"
            presence.version += 1
            presence.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(finish)

    def mark_pair_binding_uncertain(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        now: datetime,
    ) -> CallRecord:
        def mark(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_connecting_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.state != "connecting" or call.pair_binding_state not in {"pending", "uncertain"}:
                raise self._transition_conflict()
            if presence.state != "reserved":
                raise self._state_conflict()
            call.pair_binding_state = "uncertain"
            call.pair_binding_retry_at = None
            call.updated_at = now
            presence.version += 1
            presence.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(mark)

    def prepare_provider_setup(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        now: datetime,
    ) -> ProviderSetupPreparation:
        def prepare(transaction: DocumentTransaction) -> ProviderSetupPreparation:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.state != "connecting" or not self._access_ready(call):
                return ProviderSetupPreparation(call=call, action="none")
            if call.owner_kind == "paired" and (presence is None or presence.state != "active"):
                raise self._state_conflict()
            if call.provider_setup_state == "ready":
                if call.provider_binding is None:
                    raise self._state_conflict()
                return ProviderSetupPreparation(call=call, action="none")
            if (
                call.provider_setup_state == "pending"
                and call.provider_setup_retry_at is not None
                and call.provider_setup_retry_at > now
            ):
                return ProviderSetupPreparation(call=call, action="none")
            action: Literal["setup", "reconcile"] = (
                "setup" if call.provider_setup_state == "not_started" else "reconcile"
            )
            call.provider_setup_state = "pending"
            call.provider_setup_retry_at = now + timedelta(seconds=settings.provider_setup_attempt_seconds)
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return ProviderSetupPreparation(call=call, action=action)

        return self.backend.run_transaction(prepare)

    def finish_provider_setup(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        binding: ProviderBindingRecord,
        now: datetime,
    ) -> CallRecord:
        def finish(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.state != "connecting" or not self._access_ready(call):
                raise self._transition_conflict()
            if call.owner_kind == "paired" and (presence is None or presence.state != "active"):
                raise self._state_conflict()
            if call.provider_setup_state == "ready":
                if call.provider_binding != binding:
                    raise self._state_conflict()
                return call
            if call.provider_setup_state not in {"pending", "uncertain"}:
                raise self._transition_conflict()
            call.provider_setup_state = "ready"
            call.provider_setup_retry_at = None
            call.provider_binding = binding
            call.updated_at = now
            self._activate_if_ready(call, now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(finish)

    def mark_provider_setup_uncertain(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        now: datetime,
    ) -> CallRecord:
        def mark(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                call.state != "connecting"
                or not self._access_ready(call)
                or call.provider_setup_state not in {"pending", "uncertain"}
                or (call.owner_kind == "paired" and (presence is None or presence.state != "active"))
            ):
                raise self._transition_conflict()
            call.provider_setup_state = "uncertain"
            call.provider_setup_retry_at = None
            call.provider_binding = None
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(mark)

    def open_media_generation(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        role: Role,
        now: datetime,
    ) -> int:
        """Open the next durable generation for exactly one signed role."""

        def open_generation(transaction: DocumentTransaction) -> int:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                call.state not in {"connecting", "active", "reconnecting"}
                or call.modality != "voice"
                or call.pair_binding_state != "ready"
                or call.provider_setup_state != "ready"
                or not call.media_setup_started
                or presence.state != "active"
            ):
                raise self._transition_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            participant.generation += 1
            participant.ready = False
            call.media_readiness_state = "not_ready"
            if call.state == "active":
                call.state = "reconnecting"
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return participant.generation

        return self.backend.run_transaction(open_generation)

    def mark_media_ready(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        role: Role,
        generation: int,
        now: datetime,
    ) -> CallRecord:
        """Mark one exact role generation ready and derive whole-call readiness."""

        if generation < 1:
            raise CallLifecycleError(422, "INVALID_MEDIA_GENERATION", "Invalid media generation.")

        def mark(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                call.state not in {"connecting", "reconnecting", "active"}
                or call.modality != "voice"
                or call.pair_binding_state != "ready"
                or call.provider_setup_state != "ready"
                or not call.media_setup_started
                or presence.state != "active"
            ):
                raise self._transition_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            if participant.generation != generation:
                raise CallLifecycleError(
                    409,
                    "MEDIA_GENERATION_STALE",
                    "This media generation is no longer current.",
                )
            if participant.ready:
                return call
            participant.ready = True
            call.media_readiness_state = (
                "ready"
                if call.media_readiness.caller.ready and call.media_readiness.agent.ready
                else "not_ready"
            )
            call.updated_at = now
            self._activate_if_ready(call, now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(mark)

    def disconnect_media_generation(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        role: Role,
        generation: int,
        now: datetime,
    ) -> CallRecord:
        """Clear readiness only when the disconnect still owns the current generation."""

        def disconnect(transaction: DocumentTransaction) -> CallRecord:
            call_value = transaction.get(self.call_path(call_id))
            if call_value is None:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            try:
                call = CallRecord.model_validate(call_value)
            except ValidationError:
                raise self._state_conflict() from None
            if call.id != call_id:
                raise self._state_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            if participant.generation != generation or not participant.ready:
                return call
            if call.terminal_intent is not None or call.state in {"complete", "failed"}:
                return call

            room_value = transaction.get(self.room_path)
            presence_value = transaction.get(self.presence_path)
            _room, call, _presence = self._require_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            participant.ready = False
            call.media_readiness_state = "not_ready"
            if call.state == "active":
                call.state = "reconnecting"
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(disconnect)

    def prepare_media(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        now: datetime,
    ) -> CallRecord:
        """Persist media ownership intent before invoking an external coordinator."""

        def prepare(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, presence = self._require_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                call.state != "connecting"
                or call.modality != "voice"
                or call.pair_binding_state != "ready"
                or call.provider_setup_state != "ready"
                or presence.state != "active"
            ):
                raise self._transition_conflict()
            if not call.media_setup_started:
                call.media_setup_started = True
                call.updated_at = now
                transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(prepare)

    def prepare_presenter_media(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        call_id: str,
        now: datetime,
    ) -> CallRecord:
        """Persist presenter media intent with authority in the same transaction."""

        def prepare(transaction: DocumentTransaction) -> CallRecord:
            call = self._presenter_media_call(
                transaction,
                settings=settings,
                presenter_repository=presenter_repository,
                presenter=presenter,
                call_id=call_id,
                now=now,
            )
            if (
                call.state != "connecting"
                or call.modality != "voice"
                or not self._access_ready(call)
                or call.provider_setup_state != "ready"
            ):
                raise self._transition_conflict()
            if not call.media_setup_started:
                call.media_setup_started = True
                call.updated_at = now
                transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(prepare)

    def open_presenter_media_generation(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        call_id: str,
        role: Role,
        now: datetime,
    ) -> int:
        """Open one presenter role generation with exact transactional authority."""

        def open_generation(transaction: DocumentTransaction) -> int:
            call = self._presenter_media_call(
                transaction,
                settings=settings,
                presenter_repository=presenter_repository,
                presenter=presenter,
                call_id=call_id,
                now=now,
            )
            if (
                call.state not in {"connecting", "active", "reconnecting"}
                or call.modality != "voice"
                or not self._access_ready(call)
                or call.provider_setup_state != "ready"
                or not call.media_setup_started
            ):
                raise self._transition_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            participant.generation += 1
            participant.ready = False
            call.media_readiness_state = "not_ready"
            if call.state == "active":
                call.state = "reconnecting"
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return participant.generation

        return self.backend.run_transaction(open_generation)

    def mark_presenter_media_ready(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        call_id: str,
        role: Role,
        generation: int,
        now: datetime,
    ) -> CallRecord:
        """Commit presenter readiness only while the same controller remains live."""

        if generation < 1:
            raise CallLifecycleError(422, "INVALID_MEDIA_GENERATION", "Invalid media generation.")

        def mark(transaction: DocumentTransaction) -> CallRecord:
            call = self._presenter_media_call(
                transaction,
                settings=settings,
                presenter_repository=presenter_repository,
                presenter=presenter,
                call_id=call_id,
                now=now,
            )
            if (
                call.state not in {"connecting", "active", "reconnecting"}
                or call.modality != "voice"
                or not self._access_ready(call)
                or call.provider_setup_state != "ready"
                or not call.media_setup_started
            ):
                raise self._transition_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            if participant.generation != generation:
                raise CallLifecycleError(
                    409,
                    "MEDIA_GENERATION_STALE",
                    "This media generation is no longer current.",
                )
            if participant.ready:
                return call
            participant.ready = True
            call.media_readiness_state = (
                "ready"
                if call.media_readiness.caller.ready and call.media_readiness.agent.ready
                else "not_ready"
            )
            call.updated_at = now
            self._activate_if_ready(call, now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(mark)

    def disconnect_presenter_media_generation(
        self,
        *,
        settings: CallLifecycleSettings,
        presenter_session_id: str,
        call_id: str,
        role: Role,
        generation: int,
        now: datetime,
    ) -> CallRecord:
        """Clear stale presenter readiness without requiring already-lost authority."""

        def disconnect(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, _presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if (
                call.owner_kind != "presenter"
                or call.presenter_session_id != presenter_session_id
            ):
                raise self._state_conflict()
            participant = call.media_readiness.caller if role == "caller" else call.media_readiness.agent
            if participant.generation != generation or not participant.ready:
                return call
            if call.terminal_intent is not None or call.state in {"complete", "failed"}:
                return call
            participant.ready = False
            call.media_readiness_state = "not_ready"
            if call.state == "active":
                call.state = "reconnecting"
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(disconnect)

    def request_terminal(
        self,
        *,
        settings: CallLifecycleSettings,
        actor: AuthorizedActor | None,
        call_id: str,
        reason: TerminalReason,
        failure_code: str | None,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
        presenter_actor: PresenterActor | None = None,
        presenter_repository: PresenterRepository | None = None,
    ) -> CallRecord:
        if (reason == "failure") != (failure_code is not None):
            raise CallLifecycleError(
                422,
                "INVALID_TERMINAL_INTENT",
                "The terminal intent is invalid.",
            )
        action = "failure" if reason == "failure" else reason
        if actor is not None and presenter_actor is not None:
            raise ValueError("terminal authority is ambiguous")
        if presenter_actor is not None and presenter_repository is None:
            raise ValueError("presenter terminal authority is incomplete")

        def request(transaction: DocumentTransaction) -> CallRecord:
            operation_path = self.operation_path(action, actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            call_value = transaction.get(self.call_path(call_id))
            room_value = transaction.get(self.room_path)
            presence_value = transaction.get(self.presence_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            if call_value is None:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            call = self._call(call_value)
            if actor is not None:
                self._require_actor_room(actor, settings)
                if call.owner_kind != "paired":
                    raise CallLifecycleError(
                        404,
                        "CALL_NOT_ASSIGNED",
                        "This call is not assigned.",
                    )
                assigned_session = call.caller_session_id if actor.role == "caller" else call.agent_session_id
                if assigned_session != actor.session_id:
                    raise CallLifecycleError(
                        404,
                        "CALL_NOT_ASSIGNED",
                        "This call is not assigned.",
                    )
            elif presenter_actor is not None and presenter_repository is not None:
                try:
                    presenter_repository.require_actor_in_transaction(
                        transaction,
                        actor=presenter_actor,
                        now=now,
                    )
                except PresenterError as error:
                    raise self._presenter_error(error) from None
                self._require_presenter_room(presenter_actor, settings)
                self._require_presenter_owner(call, presenter_actor)
            if operation is not None:
                self._require_request(operation, request_digest)
                if operation.result_call_id != call.id:
                    raise self._state_conflict()
                return call
            room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.terminal_intent is None:
                if call.state not in {"offering", "connecting", "active", "reconnecting"}:
                    raise self._transition_conflict()
                call.state = "failed" if reason == "failure" else "complete"
                call.failure_code = failure_code if reason == "failure" else None
                call.ended_at = now
                call.terminal_intent = TerminalIntentRecord(reason=reason, requested_at=now)
                provider_required = call.provider_setup_state != "not_started"
                media_required = call.media_setup_started
                access_required = call.owner_kind == "paired" and call.pair_binding_state == "ready"
                call.provider_cleanup = self._requested_cleanup(provider_required)
                call.media_cleanup = self._requested_cleanup(media_required)
                call.access_cleanup = self._requested_cleanup(access_required)
                call.updated_at = now
                if not any((provider_required, media_required, access_required)):
                    self._release_terminal(call, room, presence, now=now)
                transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
                transaction.set(self.room_path, room.model_dump(mode="python"))
                if presence is not None:
                    transaction.set(self.presence_path, presence.model_dump(mode="python"))
            transaction.set(
                operation_path,
                LifecycleOperationRecord(
                    action=action,
                    request_digest=request_digest,
                    result_call_id=call.id,
                    created_at=now,
                ).model_dump(mode="python"),
            )
            return call

        return self.backend.run_transaction(request)

    def claim_cleanup(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        target: CleanupTarget,
        attempt_id: str,
        now: datetime,
    ) -> CleanupClaim | None:
        def claim(transaction: DocumentTransaction) -> CleanupClaim | None:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            _room, call, _presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.terminal_intent is None or call.state not in {"complete", "failed"}:
                return None
            progress = self._cleanup_for(call, target)
            if progress.state in {"not_required", "complete", "exhausted"} or progress.exhausted:
                return None
            if progress.attempts >= settings.max_attempts:
                if progress.state != "exhausted" or not progress.exhausted:
                    progress.state = "exhausted"
                    progress.exhausted = True
                    progress.retry_at = None
                    progress.completed_at = None
                    progress.failure_code = f"{target.upper()}_CLEANUP_EXHAUSTED"
                    call.updated_at = now
                    transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
                return None
            if target == "access" and not (
                self._cleanup_terminal(call.provider_cleanup) and self._cleanup_terminal(call.media_cleanup)
            ):
                return None
            if progress.state == "in_progress" and progress.retry_at is not None and progress.retry_at > now:
                return None
            progress.state = "in_progress"
            progress.attempt_id = attempt_id
            progress.attempts += 1
            progress.retry_at = now + timedelta(seconds=settings.cleanup_attempt_seconds)
            progress.failure_code = None
            call.updated_at = now
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            return CleanupClaim(call=call, target=target, attempt_id=attempt_id)

        return self.backend.run_transaction(claim)

    def finish_cleanup(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        target: CleanupTarget,
        attempt_id: str,
        succeeded: bool,
        now: datetime,
    ) -> CallRecord:
        def finish(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            progress = self._cleanup_for(call, target)
            if progress.state == "complete":
                return call
            if progress.state != "in_progress" or progress.attempt_id != attempt_id:
                return call
            if succeeded:
                progress.state = "complete"
                progress.retry_at = None
                progress.completed_at = now
                progress.failure_code = None
            else:
                if progress.attempts >= settings.max_attempts:
                    progress.state = "exhausted"
                    progress.exhausted = True
                    progress.retry_at = None
                    progress.completed_at = None
                    progress.failure_code = f"{target.upper()}_CLEANUP_EXHAUSTED"
                else:
                    progress.state = "uncertain"
                    progress.retry_at = None
                    progress.completed_at = None
                    progress.failure_code = f"{target.upper()}_CLEANUP_UNCERTAIN"
            call.updated_at = now
            if succeeded and all(
                self._cleanup_terminal(item)
                for item in (call.provider_cleanup, call.media_cleanup, call.access_cleanup)
            ):
                self._release_terminal(call, room, presence, now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.room_path, room.model_dump(mode="python"))
            if presence is not None:
                transaction.set(self.presence_path, presence.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(finish)

    def record_late_provider_setup(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        binding: ProviderBindingRecord,
        now: datetime,
    ) -> CallRecord:
        def record(transaction: DocumentTransaction) -> CallRecord:
            room_value = transaction.get(self.room_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            room, call, presence = self._require_runtime_call_family(
                room_value=room_value,
                call_value=call_value,
                presence_value=presence_value,
                settings=settings,
                call_id=call_id,
            )
            if call.terminal_intent is None:
                raise self._transition_conflict()
            call.provider_binding = binding
            call.provider_setup_state = "ready"
            call.provider_setup_retry_at = None
            call.provider_cleanup.state = "complete"
            call.provider_cleanup.completed_at = now
            call.provider_cleanup.failure_code = None
            call.updated_at = now
            if all(
                self._cleanup_terminal(item)
                for item in (call.provider_cleanup, call.media_cleanup, call.access_cleanup)
            ):
                self._release_terminal(call, room, presence, now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.room_path, room.model_dump(mode="python"))
            if presence is not None:
                transaction.set(self.presence_path, presence.model_dump(mode="python"))
            return call

        return self.backend.run_transaction(record)


    def decline_call(
        self,
        *,
        settings: CallLifecycleSettings,
        agent: AuthorizedActor,
        call_id: str,
        actor_digest: str,
        key_digest: str,
        request_digest: str,
        now: datetime,
    ) -> CallRecord:
        def decline(transaction: DocumentTransaction) -> CallRecord:
            operation_path = self.operation_path("decline", actor_digest, key_digest)
            operation_value = transaction.get(operation_path)
            call_value = transaction.get(self.call_path(call_id))
            presence_value = transaction.get(self.presence_path)
            room_value = transaction.get(self.room_path)
            operation = (
                LifecycleOperationRecord.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            if operation is not None:
                self._require_request(operation, request_digest)
            if call_value is None or presence_value is None or room_value is None:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            call = CallRecord.model_validate(call_value)
            presence = AgentPresenceRecord.model_validate(presence_value)
            room = RoomLifecycleRecord.model_validate(room_value)
            self._require_actor_room(agent, settings)
            if call.agent_session_id != agent.session_id:
                raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
            if call.state == "expired":
                raise CallLifecycleError(409, "OFFER_EXPIRED", "This offer is no longer available.")
            if operation is not None:
                if operation.result_call_id != call.id or call.state != "declined":
                    raise self._state_conflict()
                return call
            if (
                call.state != "offering"
                or call.offer_expires_at is None
                or call.offer_expires_at <= now
                or room.active_call_id != call.id
                or presence.reserved_call_id != call.id
            ):
                raise self._transition_conflict()
            self._terminal_offer(call, room, presence, state="declined", now=now)
            transaction.set(self.call_path(call.id), call.model_dump(mode="python"))
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.presence_path, presence.model_dump(mode="python"))
            transaction.set(
                operation_path,
                LifecycleOperationRecord(
                    action="decline",
                    request_digest=request_digest,
                    result_call_id=call.id,
                    created_at=now,
                ).model_dump(mode="python"),
            )
            return call

        return self.backend.run_transaction(decline)

    def reconcile(self, *, settings: CallLifecycleSettings, now: datetime) -> None:
        def reconcile(transaction: DocumentTransaction) -> None:
            room_value = transaction.get(self.room_path)
            presence_value = transaction.get(self.presence_path)
            room = self._room(room_value, settings=settings, now=now)
            call_value = (
                transaction.get(self.call_path(room.active_call_id))
                if room.active_call_id is not None
                else None
            )
            try:
                presence = (
                    AgentPresenceRecord.model_validate(presence_value) if presence_value is not None else None
                )
                call = CallRecord.model_validate(call_value) if call_value is not None else None
            except ValidationError:
                raise self._state_conflict() from None
            room_changed = room_value is None
            presence_changed = False
            call_changed = False
            if room.active_call_id is not None and call is None:
                raise self._state_conflict()
            if self._deadline_reached(call, settings=settings, now=now):
                assert call is not None
                room, call, presence = self._require_runtime_call_family(
                    room_value=room.model_dump(mode="python"),
                    call_value=call.model_dump(mode="python"),
                    presence_value=presence.model_dump(mode="python") if presence is not None else None,
                    settings=settings,
                    call_id=call.id,
                )
                self._request_duration_terminal(call, room, presence, now=now)
                room_changed = call_changed = True
                presence_changed = presence is not None
            elif (
                call is not None
                and call.state == "offering"
                and call.offer_expires_at is not None
                and call.offer_expires_at <= now
            ):
                if presence is None or presence.reserved_call_id != call.id:
                    raise self._state_conflict()
                self._terminal_offer(call, room, presence, state="expired", now=now)
                room_changed = presence_changed = call_changed = True
            elif (
                call is not None
                and call.owner_kind == "paired"
                and call.state == "connecting"
                and call.pair_binding_state == "pending"
                and call.pair_binding_retry_at is not None
                and call.pair_binding_retry_at <= now
            ):
                if presence is None:
                    raise self._state_conflict()
                self._require_connecting_family(
                    room_value=room.model_dump(mode="python"),
                    call_value=call.model_dump(mode="python"),
                    presence_value=presence.model_dump(mode="python"),
                    settings=settings,
                    call_id=call.id,
                )
                if presence.state != "reserved":
                    raise self._state_conflict()
                call.pair_binding_state = "uncertain"
                call.pair_binding_retry_at = None
                call.updated_at = now
                call_changed = True
            elif (
                call is not None
                and call.state == "connecting"
                and self._access_ready(call)
                and call.provider_setup_state == "pending"
                and call.provider_setup_retry_at is not None
                and call.provider_setup_retry_at <= now
            ):
                _room, call, active_presence = self._require_runtime_call_family(
                    room_value=room.model_dump(mode="python"),
                    call_value=call.model_dump(mode="python"),
                    presence_value=presence.model_dump(mode="python") if presence is not None else None,
                    settings=settings,
                    call_id=call.id,
                )
                if call.owner_kind == "paired" and (
                    active_presence is None or active_presence.state != "active"
                ):
                    raise self._state_conflict()
                call.provider_setup_state = "uncertain"
                call.provider_setup_retry_at = None
                call.updated_at = now
                call_changed = True
            elif presence is not None and (
                presence.state == "available" and presence.lease_expires_at <= now
            ):
                presence = self._offline(presence, now=now)
                presence_changed = True
            if room_changed:
                transaction.set(self.room_path, room.model_dump(mode="python"))
            if presence_changed and presence is not None:
                transaction.set(self.presence_path, presence.model_dump(mode="python"))
            if call_changed and call is not None:
                transaction.set(self.call_path(call.id), call.model_dump(mode="python"))

        self.backend.run_transaction(reconcile)

    @staticmethod
    def _deadline_reached(
        call: CallRecord | None,
        *,
        settings: CallLifecycleSettings,
        now: datetime,
    ) -> bool:
        return bool(
            call is not None
            and call.terminal_intent is None
            and call.state in {"connecting", "active", "reconnecting"}
            and call.accepted_at is not None
            and now >= call.accepted_at + timedelta(seconds=settings.max_call_seconds)
        )

    @classmethod
    def _request_duration_terminal(
        cls,
        call: CallRecord,
        room: RoomLifecycleRecord,
        presence: AgentPresenceRecord | None,
        *,
        now: datetime,
    ) -> None:
        call.state = "failed"
        call.failure_code = "CALL_DURATION_EXCEEDED"
        call.ended_at = now
        call.terminal_intent = TerminalIntentRecord(reason="failure", requested_at=now)
        provider_required = call.provider_setup_state != "not_started"
        media_required = call.media_setup_started
        access_required = call.owner_kind == "paired" and call.pair_binding_state == "ready"
        call.provider_cleanup = cls._requested_cleanup(provider_required)
        call.media_cleanup = cls._requested_cleanup(media_required)
        call.access_cleanup = cls._requested_cleanup(access_required)
        call.updated_at = now
        if not any((provider_required, media_required, access_required)):
            cls._release_terminal(call, room, presence, now=now)

    @staticmethod
    def _room(
        value: dict[str, object] | None,
        *,
        settings: CallLifecycleSettings,
        now: datetime,
    ) -> RoomLifecycleRecord:
        if value is None:
            return RoomLifecycleRecord(
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                updated_at=now,
            )
        try:
            room = RoomLifecycleRecord.model_validate(value)
        except ValidationError:
            raise CallLifecycleRepository._state_conflict() from None
        if room.room_slug != settings.room_slug or room.room_generation != settings.room_generation:
            raise CallLifecycleRepository._state_conflict()
        return room

    @staticmethod
    def _require_actor_room(actor: AuthorizedActor, settings: CallLifecycleSettings) -> None:
        if actor.room_slug != settings.room_slug or actor.room_generation != settings.room_generation:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")

    @staticmethod
    def _require_pair(
        caller: AuthorizedActor,
        pair: RoomPair,
        settings: CallLifecycleSettings,
    ) -> None:
        if (
            caller.role != "caller"
            or pair.room_slug != settings.room_slug
            or pair.room_generation != settings.room_generation
            or pair.caller_session_id != caller.session_id
            or pair.caller_session_id == pair.agent_session_id
        ):
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")

    @staticmethod
    def _require_presence_owner(
        presence: AgentPresenceRecord,
        actor: AuthorizedActor,
    ) -> None:
        if presence.agent_session_id != actor.session_id:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")

    @staticmethod
    def _require_request(operation: LifecycleOperationRecord, request_digest: str) -> None:
        if not hmac.compare_digest(operation.request_digest, request_digest):
            raise CallLifecycleError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "That request key was already used for another action.",
            )

    @classmethod
    def _require_connecting_family(
        cls,
        *,
        room_value: dict[str, object] | None,
        call_value: dict[str, object] | None,
        presence_value: dict[str, object] | None,
        settings: CallLifecycleSettings,
        call_id: str,
    ) -> tuple[RoomLifecycleRecord, CallRecord, AgentPresenceRecord]:
        return cls._require_call_family(
            room_value=room_value,
            call_value=call_value,
            presence_value=presence_value,
            settings=settings,
            call_id=call_id,
        )

    @classmethod
    def _require_call_family(
        cls,
        *,
        room_value: dict[str, object] | None,
        call_value: dict[str, object] | None,
        presence_value: dict[str, object] | None,
        settings: CallLifecycleSettings,
        call_id: str,
    ) -> tuple[RoomLifecycleRecord, CallRecord, AgentPresenceRecord]:
        if room_value is None or call_value is None or presence_value is None:
            raise cls._state_conflict()
        try:
            room = RoomLifecycleRecord.model_validate(room_value)
            call = CallRecord.model_validate(call_value)
            presence = AgentPresenceRecord.model_validate(presence_value)
        except ValidationError:
            raise cls._state_conflict() from None
        if (
            call.owner_kind != "paired"
            or room.room_slug != settings.room_slug
            or room.room_generation != settings.room_generation
            or room.active_call_id != call_id
            or call.id != call_id
            or call.room_slug != room.room_slug
            or call.room_generation != room.room_generation
            or presence.room_slug != room.room_slug
            or presence.room_generation != room.room_generation
            or presence.agent_session_id != call.agent_session_id
            or presence.reserved_call_id != call.id
        ):
            raise cls._state_conflict()
        return room, call, presence

    @classmethod
    def _require_runtime_call_family(
        cls,
        *,
        room_value: dict[str, object] | None,
        call_value: dict[str, object] | None,
        presence_value: dict[str, object] | None,
        settings: CallLifecycleSettings,
        call_id: str,
    ) -> tuple[RoomLifecycleRecord, CallRecord, AgentPresenceRecord | None]:
        if room_value is None or call_value is None:
            raise cls._state_conflict()
        try:
            room = RoomLifecycleRecord.model_validate(room_value)
            call = CallRecord.model_validate(call_value)
            presence = (
                AgentPresenceRecord.model_validate(presence_value) if presence_value is not None else None
            )
        except ValidationError:
            raise cls._state_conflict() from None
        if (
            room.room_slug != settings.room_slug
            or room.room_generation != settings.room_generation
            or room.active_call_id != call_id
            or call.id != call_id
            or call.room_slug != room.room_slug
            or call.room_generation != room.room_generation
        ):
            raise cls._state_conflict()
        if call.owner_kind == "paired" and (
            presence is None
            or presence.room_slug != room.room_slug
            or presence.room_generation != room.room_generation
            or presence.agent_session_id != call.agent_session_id
            or presence.reserved_call_id != call.id
        ):
            raise cls._state_conflict()
        return room, call, presence

    @staticmethod
    def _activate_if_ready(call: CallRecord, *, now: datetime) -> None:
        media_ready = call.media_readiness_state in {"not_required", "ready"}
        if (
            call.state in {"connecting", "reconnecting"}
            and CallLifecycleRepository._access_ready(call)
            and call.provider_setup_state == "ready"
            and media_ready
        ):
            call.state = "active"
            call.active_at = call.active_at or now

    @staticmethod
    def _requested_cleanup(required: bool) -> CleanupProgressRecord:
        return CleanupProgressRecord(state="requested" if required else "not_required")

    @staticmethod
    def _cleanup_terminal(progress: CleanupProgressRecord) -> bool:
        return progress.state in {"not_required", "complete"}

    @staticmethod
    def _cleanup_for(call: CallRecord, target: CleanupTarget) -> CleanupProgressRecord:
        if target == "provider":
            return call.provider_cleanup
        if target == "media":
            return call.media_cleanup
        return call.access_cleanup

    @classmethod
    def _release_terminal(
        cls,
        call: CallRecord,
        room: RoomLifecycleRecord,
        presence: AgentPresenceRecord | None,
        *,
        now: datetime,
    ) -> None:
        if call.terminal_intent is None or call.state not in {"complete", "failed"}:
            raise cls._state_conflict()
        if not all(
            cls._cleanup_terminal(progress)
            for progress in (call.provider_cleanup, call.media_cleanup, call.access_cleanup)
        ):
            raise cls._state_conflict()
        room.active_call_id = None
        room.updated_at = now
        if call.owner_kind == "paired":
            if presence is None:
                raise cls._state_conflict()
            cls._offline(presence, now=now)

    @staticmethod
    def _access_ready(call: CallRecord) -> bool:
        return call.pair_binding_state == ("ready" if call.owner_kind == "paired" else "not_required")

    @staticmethod
    def _call(value: dict[str, object]) -> CallRecord:
        try:
            return CallRecord.model_validate(value)
        except ValidationError:
            raise CallLifecycleRepository._state_conflict() from None

    @staticmethod
    def _require_presenter_room(
        presenter: PresenterActor,
        settings: CallLifecycleSettings,
    ) -> None:
        if presenter.room_slug != settings.room_slug or presenter.room_generation != settings.room_generation:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")

    @staticmethod
    def _require_presenter_owner(call: CallRecord, presenter: PresenterActor) -> None:
        if (
            call.owner_kind != "presenter"
            or call.presenter_session_id != presenter.presenter_session_id
            or call.room_slug != presenter.room_slug
            or call.room_generation != presenter.room_generation
        ):
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")

    def _presenter_media_call(
        self,
        transaction: DocumentTransaction,
        *,
        settings: CallLifecycleSettings,
        presenter_repository: PresenterRepository,
        presenter: PresenterActor,
        call_id: str,
        now: datetime,
    ) -> CallRecord:
        room_value = transaction.get(self.room_path)
        call_value = transaction.get(self.call_path(call_id))
        presence_value = transaction.get(self.presence_path)
        try:
            presenter_repository.require_actor_in_transaction(
                transaction,
                actor=presenter,
                now=now,
            )
        except PresenterError as error:
            raise self._presenter_error(error) from None
        _room, call, _presence = self._require_runtime_call_family(
            room_value=room_value,
            call_value=call_value,
            presence_value=presence_value,
            settings=settings,
            call_id=call_id,
        )
        self._require_presenter_room(presenter, settings)
        self._require_presenter_owner(call, presenter)
        if call.terminal_intent is not None:
            raise self._transition_conflict()
        return call

    @staticmethod
    def _presenter_error(error: PresenterError) -> CallLifecycleError:
        return CallLifecycleError(error.status_code, error.code, error.message)

    @staticmethod
    def _offline(presence: AgentPresenceRecord, *, now: datetime) -> AgentPresenceRecord:
        presence.state = "offline"
        presence.available_since = None
        presence.reserved_call_id = None
        presence.version += 1
        presence.updated_at = now
        return presence

    @staticmethod
    def _restore_available(presence: AgentPresenceRecord, *, now: datetime) -> AgentPresenceRecord:
        presence.state = "available"
        presence.available_since = now
        presence.reserved_call_id = None
        presence.version += 1
        presence.updated_at = now
        return presence

    @classmethod
    def _terminal_offer(
        cls,
        call: CallRecord,
        room: RoomLifecycleRecord,
        presence: AgentPresenceRecord,
        *,
        state: str,
        now: datetime,
    ) -> None:
        if state not in {"declined", "expired"}:
            raise ValueError("unsupported terminal offer state")
        call.state = state  # type: ignore[assignment]
        call.updated_at = now
        call.ended_at = now
        call.failure_code = "OFFER_EXPIRED" if state == "expired" else None
        room.active_call_id = None
        room.updated_at = now
        # The Agent was available a moment ago and did not leave (REQ-G7): a
        # still-live lease means the seat only lost its offer, not the Agent,
        # so restore availability instead of dropping the Agent offline. Only
        # a lapsed lease — the Agent has already gone stale on its own —
        # actually goes offline.
        if presence.lease_expires_at > now:
            cls._restore_available(presence, now=now)
        else:
            cls._offline(presence, now=now)

    @staticmethod
    def _state_conflict() -> CallLifecycleError:
        return CallLifecycleError(409, "LIFECYCLE_STATE_CONFLICT", "Call state could not be reconciled.")

    @staticmethod
    def _transition_conflict() -> CallLifecycleError:
        return CallLifecycleError(
            409,
            "CALL_TRANSITION_CONFLICT",
            "That call transition is no longer available.",
        )
