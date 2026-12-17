"""Transactional persistence for one room and two browser-owned seats."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import ValidationError

from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import (
    AccessSettings,
    BrowserClaimRecord,
    ControllerLease,
    PublicRoleStatus,
    Role,
    RoomRecord,
    SessionCreateOperation,
    SessionRecord,
)
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction


@dataclass(frozen=True, slots=True)
class SessionState:
    session: SessionRecord
    controller: ControllerLease
    room: RoomRecord


@dataclass(frozen=True, slots=True)
class RoomSnapshot:
    room: RoomRecord
    caller_status: PublicRoleStatus
    agent_status: PublicRoleStatus


@dataclass(frozen=True, slots=True)
class PairedCallBinding:
    conversation_id: str
    caller_session_id: str
    agent_session_id: str


@dataclass(frozen=True, slots=True)
class AccessRoomPair:
    """Server-derived current room pair and its live Agent controller."""

    room_slug: str
    room_generation: int
    caller_session_id: str
    agent_session_id: str
    agent_controller_id: str
    agent_controller_epoch: int


class AccessRepository:
    """Keep browser claims, seats, and controller epochs in one transaction domain."""

    def __init__(self, backend: DocumentBackend, *, namespace: str) -> None:
        self.backend = backend
        self._root = f"namespaces/{namespace}"

    @property
    def room_path(self) -> str:
        return f"{self._root}/accessState/room"

    def session_path(self, session_id: str) -> str:
        return f"{self._root}/participantSessions/{session_id}"

    def controller_path(self, session_id: str) -> str:
        return f"{self._root}/tabControllers/{session_id}"

    def browser_claim_path(self, digest: str) -> str:
        return f"{self._root}/browserClaims/{digest}"

    def operation_path(self, browser_digest: str, operation_digest: str) -> str:
        return f"{self._root}/sessionCreateOperations/{browser_digest}-{operation_digest}"

    def call_participants_path(self, conversation_id: str) -> str:
        return f"{self._root}/callParticipants/{conversation_id}"

    def claim_role(
        self,
        *,
        settings: AccessSettings,
        role: Role,
        session_id: str,
        token_digest: str,
        browser_claim_digest: str,
        controller_id: str,
        operation_digest: str,
        request_digest: str,
        now: datetime,
        user_email: str | None = None,
        tenant_role: str | None = None,
    ) -> SessionState:
        def claim(transaction: DocumentTransaction) -> SessionState:
            room_value = transaction.get(self.room_path)
            room = self._room(room_value, settings=settings, now=now)
            operation_value = transaction.get(self.operation_path(browser_claim_digest, operation_digest))
            browser_claim_value = transaction.get(self.browser_claim_path(browser_claim_digest))

            operation = (
                SessionCreateOperation.model_validate(operation_value)
                if operation_value is not None
                else None
            )
            browser_claim = (
                BrowserClaimRecord.model_validate(browser_claim_value)
                if browser_claim_value is not None
                else None
            )
            role_session_id = room.caller_session_id if role == "caller" else room.agent_session_id
            session_ids = {
                value
                for value in (
                    operation.session_id if operation is not None else None,
                    browser_claim.session_id if browser_claim is not None else None,
                    role_session_id,
                )
                if value is not None
            }
            session_values = {value: transaction.get(self.session_path(value)) for value in session_ids}
            controller_values = {value: transaction.get(self.controller_path(value)) for value in session_ids}

            if operation is not None:
                if not hmac.compare_digest(operation.request_digest, request_digest):
                    raise AccessError(
                        409,
                        "IDEMPOTENCY_CONFLICT",
                        "That request key was already used for another session intent.",
                    )
                replay_value = session_values.get(operation.session_id)
                replay = SessionRecord.model_validate(replay_value) if replay_value else None
                replay_controller_value = controller_values.get(operation.session_id)
                replay_controller = (
                    ControllerLease.model_validate(replay_controller_value)
                    if replay_controller_value
                    else None
                )
                if (
                    replay is None
                    or replay.revoked_at is not None
                    or replay_controller is None
                    or not self._points_to(room, replay)
                    or self._releasable(
                        replay,
                        replay_controller,
                        now=now,
                        grace=timedelta(seconds=settings.disconnected_release_seconds),
                    )
                ):
                    raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.")
                return SessionState(session=replay, controller=replay_controller, room=room)

            stale_sessions: dict[str, SessionRecord] = {}
            if browser_claim is not None:
                claimed_value = session_values.get(browser_claim.session_id)
                claimed = SessionRecord.model_validate(claimed_value) if claimed_value else None
                claimed_controller_value = controller_values.get(browser_claim.session_id)
                claimed_controller = (
                    ControllerLease.model_validate(claimed_controller_value)
                    if claimed_controller_value
                    else None
                )
                if claimed is not None and not self._releasable(
                    claimed,
                    claimed_controller,
                    now=now,
                    grace=timedelta(seconds=settings.disconnected_release_seconds),
                ):
                    raise AccessError(
                        409,
                        "SESSION_ALREADY_ACTIVE",
                        "This browser already has an active participant session.",
                    )
                if claimed is not None:
                    stale_sessions[claimed.id] = claimed

            role_session: SessionRecord | None = None
            role_controller: ControllerLease | None = None
            if role_session_id is not None:
                role_value = session_values.get(role_session_id)
                role_session = SessionRecord.model_validate(role_value) if role_value else None
                role_controller_value = controller_values.get(role_session_id)
                role_controller = (
                    ControllerLease.model_validate(role_controller_value) if role_controller_value else None
                )
            if role_session is not None and not self._releasable(
                role_session,
                role_controller,
                now=now,
                grace=timedelta(seconds=settings.disconnected_release_seconds),
            ):
                raise AccessError(
                    409,
                    "CALLER_ROLE_TAKEN" if role == "caller" else "AGENT_ROLE_TAKEN",
                    f"That {role} role was just taken.",
                )
            if role_session is not None:
                stale_sessions[role_session.id] = role_session

            for stale in stale_sessions.values():
                self._revoke(transaction, room, stale, now=now)
            if browser_claim is not None and browser_claim.session_id not in stale_sessions:
                transaction.delete(self.browser_claim_path(browser_claim_digest))

            expires_at = now + timedelta(seconds=settings.session_lifetime_seconds)
            session = SessionRecord(
                id=session_id,
                role=role,
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                token_digest=token_digest,
                browser_claim_digest=browser_claim_digest,
                runtime_revision=settings.runtime_revision,
                expires_at=expires_at,
                user_email=user_email,
                tenant_role=tenant_role,  # type: ignore[arg-type]
            )
            controller = ControllerLease(
                session_id=session.id,
                controller_id=controller_id,
                epoch=1,
                lease_expires_at=now + timedelta(seconds=settings.controller_lease_seconds),
            )
            if role == "caller":
                room.caller_session_id = session.id
            else:
                room.agent_session_id = session.id
            room.updated_at = now
            transaction.set(self.room_path, room.model_dump(mode="python"))
            transaction.set(self.session_path(session.id), session.model_dump(mode="python"))
            transaction.set(
                self.browser_claim_path(browser_claim_digest),
                BrowserClaimRecord(session_id=session.id).model_dump(mode="python"),
            )
            transaction.set(
                self.controller_path(session.id),
                controller.model_dump(mode="python"),
            )
            transaction.set(
                self.operation_path(browser_claim_digest, operation_digest),
                SessionCreateOperation(
                    session_id=session.id,
                    request_digest=request_digest,
                    completed_at=now,
                ).model_dump(mode="python"),
            )
            return SessionState(session=session, controller=controller, room=room)

        return self.backend.run_transaction(claim)

    def recover(
        self,
        *,
        settings: AccessSettings,
        browser_claim_digest: str,
        now: datetime,
    ) -> SessionState | None:
        def recover(transaction: DocumentTransaction) -> SessionState | None:
            room_value = transaction.get(self.room_path)
            if room_value is None:
                return None
            room = RoomRecord.model_validate(room_value)
            claim_value = transaction.get(self.browser_claim_path(browser_claim_digest))
            if claim_value is None:
                return None
            claim = BrowserClaimRecord.model_validate(claim_value)
            session_value = transaction.get(self.session_path(claim.session_id))
            controller_value = transaction.get(self.controller_path(claim.session_id))
            session = SessionRecord.model_validate(session_value) if session_value else None
            controller = ControllerLease.model_validate(controller_value) if controller_value else None
            if session is None or self._releasable(
                session,
                controller,
                now=now,
                grace=timedelta(seconds=settings.disconnected_release_seconds),
            ):
                if session is not None:
                    self._revoke(transaction, room, session, now=now)
                else:
                    transaction.delete(self.browser_claim_path(browser_claim_digest))
                return None
            if not self._points_to(room, session):
                return None
            if session.expires_at <= now:
                return None
            if controller is None:
                return None
            return SessionState(session=session, controller=controller, room=room)

        return self.backend.run_transaction(recover)

    def resolve(
        self,
        *,
        settings: AccessSettings,
        session_id: str,
        token_digest: str,
        now: datetime,
    ) -> SessionState | None:
        def resolve(transaction: DocumentTransaction) -> SessionState | None:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            controller_value = transaction.get(self.controller_path(session_id))
            if room_value is None or session_value is None:
                return None
            room = RoomRecord.model_validate(room_value)
            session = SessionRecord.model_validate(session_value)
            controller = ControllerLease.model_validate(controller_value) if controller_value else None
            if session.revoked_at is not None or not hmac.compare_digest(
                session.token_digest,
                token_digest,
            ):
                return None
            if not self._points_to(room, session):
                return None
            if self._releasable(
                session,
                controller,
                now=now,
                grace=timedelta(seconds=settings.disconnected_release_seconds),
            ):
                self._revoke(transaction, room, session, now=now)
                return None
            if session.expires_at <= now:
                raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.")
            if controller is None:
                return None
            return SessionState(session=session, controller=controller, room=room)

        return self.backend.run_transaction(resolve)

    def claim_controller(
        self,
        *,
        settings: AccessSettings,
        session_id: str,
        token_digest: str,
        controller_id: str,
        take_over: bool,
        now: datetime,
    ) -> ControllerLease:
        def claim(transaction: DocumentTransaction) -> ControllerLease:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            lease_value = transaction.get(self.controller_path(session_id))
            session = SessionRecord.model_validate(session_value) if session_value else None
            room = RoomRecord.model_validate(room_value) if room_value else None
            current = ControllerLease.model_validate(lease_value) if lease_value else None
            self._require_live_session(room, session, token_digest=token_digest, now=now)
            assert session is not None
            if self._releasable(
                session,
                current,
                now=now,
                grace=timedelta(seconds=settings.disconnected_release_seconds),
            ):
                raise AccessError(404, "SESSION_REQUIRED", "Join the room to start a session.")
            if (
                current is not None
                and current.controller_id is not None
                and current.controller_id != controller_id
                and not take_over
            ):
                raise AccessError(
                    409,
                    "SESSION_CONTROLLED_ELSEWHERE",
                    "This session is already controlled by another tab.",
                )
            if current is None:
                epoch = 1
            elif current.controller_id == controller_id:
                epoch = current.epoch
            else:
                epoch = current.epoch + 1
            lease = ControllerLease(
                session_id=session_id,
                controller_id=controller_id,
                epoch=epoch,
                lease_expires_at=now + timedelta(seconds=settings.controller_lease_seconds),
            )
            transaction.set(self.controller_path(session_id), lease.model_dump(mode="python"))
            return lease

        return self.backend.run_transaction(claim)

    def require_controller(
        self,
        *,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
        conversation_id: str | None = None,
    ) -> SessionState:
        def require(transaction: DocumentTransaction) -> SessionState:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            lease_value = transaction.get(self.controller_path(session_id))
            room = RoomRecord.model_validate(room_value) if room_value else None
            session = SessionRecord.model_validate(session_value) if session_value else None
            lease = ControllerLease.model_validate(lease_value) if lease_value else None
            self._require_live_session(room, session, token_digest=token_digest, now=now)
            if (
                lease is None
                or lease.controller_id != controller_id
                or lease.epoch != controller_epoch
                or lease.lease_expires_at <= now
            ):
                raise AccessError(409, "STALE_CONTROLLER", "This tab no longer controls the session.")
            assert room is not None and session is not None
            if conversation_id is not None and session.active_call_id != conversation_id:
                raise AccessError(403, "CALL_ACCESS_DENIED", "This session cannot access that call.")
            return SessionState(session=session, controller=lease, room=room)

        return self.backend.run_transaction(require)

    def require_room_pair(
        self,
        *,
        settings: AccessSettings,
        caller_session_id: str,
        caller_room_slug: str,
        caller_room_generation: int,
        caller_controller_id: str,
        caller_controller_epoch: int,
        now: datetime,
    ) -> AccessRoomPair:
        """Atomically prove the configured pair from authenticated Caller authority."""

        def require(transaction: DocumentTransaction) -> AccessRoomPair:
            room_value = transaction.get(self.room_path)
            try:
                room = self._room(room_value, settings=settings, now=now)
            except ValidationError:
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.") from None
            current_caller_id = room.caller_session_id
            current_agent_id = room.agent_session_id
            session_ids = {
                value
                for value in (current_caller_id, current_agent_id, caller_session_id)
                if value is not None
            }
            session_values = {
                session_id: transaction.get(self.session_path(session_id)) for session_id in session_ids
            }
            controller_values = {
                session_id: transaction.get(self.controller_path(session_id)) for session_id in session_ids
            }
            if (
                caller_room_slug != settings.room_slug
                or caller_room_generation != settings.room_generation
                or current_caller_id != caller_session_id
                or current_agent_id is None
            ):
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")
            try:
                caller_value = session_values.get(caller_session_id)
                agent_value = session_values.get(current_agent_id)
                caller = SessionRecord.model_validate(caller_value) if caller_value else None
                agent = SessionRecord.model_validate(agent_value) if agent_value else None
                caller_controller_value = controller_values.get(caller_session_id)
                agent_controller_value = controller_values.get(current_agent_id)
                caller_controller = (
                    ControllerLease.model_validate(caller_controller_value)
                    if caller_controller_value
                    else None
                )
                agent_controller = (
                    ControllerLease.model_validate(agent_controller_value) if agent_controller_value else None
                )
            except ValidationError:
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.") from None
            self._require_paired_session(room, caller, role="caller", now=now)
            self._require_paired_session(room, agent, role="agent", now=now)
            assert caller is not None and agent is not None
            if caller.active_call_id is not None or agent.active_call_id is not None:
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")
            if (
                caller_controller is None
                or caller_controller.session_id != caller_session_id
                or caller_controller.controller_id != caller_controller_id
                or caller_controller.epoch != caller_controller_epoch
                or caller_controller.lease_expires_at <= now
            ):
                raise AccessError(409, "STALE_CONTROLLER", "This tab no longer controls the session.")
            if (
                agent_controller is None
                or agent_controller.session_id != current_agent_id
                or agent_controller.controller_id is None
                or agent_controller.lease_expires_at <= now
            ):
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")
            return AccessRoomPair(
                room_slug=room.slug,
                room_generation=room.generation,
                caller_session_id=caller_session_id,
                agent_session_id=current_agent_id,
                agent_controller_id=agent_controller.controller_id,
                agent_controller_epoch=agent_controller.epoch,
            )

        return self.backend.run_transaction(require)

    def release_controller(
        self,
        *,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
    ) -> ControllerLease:
        def release(transaction: DocumentTransaction) -> ControllerLease:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            lease_value = transaction.get(self.controller_path(session_id))
            room = RoomRecord.model_validate(room_value) if room_value else None
            session = SessionRecord.model_validate(session_value) if session_value else None
            lease = ControllerLease.model_validate(lease_value) if lease_value else None
            self._require_live_session(room, session, token_digest=token_digest, now=now)
            if (
                lease is None
                or lease.controller_id != controller_id
                or lease.epoch != controller_epoch
                or lease.lease_expires_at <= now
            ):
                raise AccessError(409, "STALE_CONTROLLER", "This tab no longer controls the session.")
            released = ControllerLease(
                session_id=session_id,
                controller_id=None,
                epoch=lease.epoch + 1,
                lease_expires_at=now,
            )
            transaction.set(self.controller_path(session_id), released.model_dump(mode="python"))
            return released

        return self.backend.run_transaction(release)

    def bind_active_call(
        self,
        *,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
        now: datetime,
    ) -> SessionRecord:
        def bind(transaction: DocumentTransaction) -> SessionRecord:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            lease_value = transaction.get(self.controller_path(session_id))
            room = RoomRecord.model_validate(room_value) if room_value else None
            session = SessionRecord.model_validate(session_value) if session_value else None
            lease = ControllerLease.model_validate(lease_value) if lease_value else None
            self._require_live_session(room, session, token_digest=token_digest, now=now)
            if (
                lease is None
                or lease.controller_id != controller_id
                or lease.epoch != controller_epoch
                or lease.lease_expires_at <= now
            ):
                raise AccessError(409, "STALE_CONTROLLER", "This tab no longer controls the session.")
            assert session is not None
            if session.active_call_id not in (None, conversation_id):
                raise AccessError(409, "ACTIVE_CALL", "This session already has an active call.")
            session.active_call_id = conversation_id
            transaction.set(self.session_path(session_id), session.model_dump(mode="python"))
            return session

        return self.backend.run_transaction(bind)

    def bind_paired_call(
        self,
        *,
        settings: AccessSettings,
        actor_session_id: str,
        actor_token_digest: str,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
        now: datetime,
    ) -> PairedCallBinding:
        """Atomically bind the configured room's current Caller and Agent.

        The browser supplies only its signed Agent credential and controller
        authority. Participant identities always come from the durable room
        pointers read in this transaction.
        """

        def bind(transaction: DocumentTransaction) -> PairedCallBinding:
            room_value = transaction.get(self.room_path)
            room = self._room(room_value, settings=settings, now=now)
            caller_session_id = room.caller_session_id
            agent_session_id = room.agent_session_id
            session_ids = {
                value
                for value in (caller_session_id, agent_session_id, actor_session_id)
                if value is not None
            }
            session_values = {
                session_id: transaction.get(self.session_path(session_id)) for session_id in session_ids
            }
            controller_values = {
                session_id: transaction.get(self.controller_path(session_id)) for session_id in session_ids
            }

            actor_value = session_values.get(actor_session_id)
            actor = SessionRecord.model_validate(actor_value) if actor_value else None
            actor_controller_value = controller_values.get(actor_session_id)
            actor_controller = (
                ControllerLease.model_validate(actor_controller_value) if actor_controller_value else None
            )
            self._require_live_session(
                room,
                actor,
                token_digest=actor_token_digest,
                now=now,
            )
            assert actor is not None
            if actor.role != "agent":
                raise AccessError(
                    403,
                    "AGENT_ROLE_REQUIRED",
                    "Only the Agent may connect the paired call.",
                )
            if (
                actor_controller is None
                or actor_controller.session_id != actor.id
                or actor_controller.controller_id != controller_id
                or actor_controller.epoch != controller_epoch
                or actor_controller.lease_expires_at <= now
            ):
                raise AccessError(
                    409,
                    "STALE_CONTROLLER",
                    "This tab no longer controls the session.",
                )
            if caller_session_id is None or agent_session_id is None:
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")

            caller_value = session_values.get(caller_session_id)
            agent_value = session_values.get(agent_session_id)
            caller = SessionRecord.model_validate(caller_value) if caller_value else None
            agent = SessionRecord.model_validate(agent_value) if agent_value else None
            self._require_pair_reference(room, caller, role="caller")
            self._require_pair_reference(room, agent, role="agent")
            assert caller is not None and agent is not None
            if agent.id != actor.id:
                raise AccessError(
                    403,
                    "AGENT_ROLE_REQUIRED",
                    "Only the room's Agent may connect the paired call.",
                )

            binding = PairedCallBinding(
                conversation_id=conversation_id,
                caller_session_id=caller.id,
                agent_session_id=agent.id,
            )
            current = (caller.active_call_id, agent.active_call_id)
            if current == (conversation_id, conversation_id):
                return binding
            if current != (None, None):
                raise AccessError(
                    409,
                    "CALL_BINDING_CONFLICT",
                    "The room is already bound to another call.",
                )

            self._require_paired_session(room, caller, role="caller", now=now)
            self._require_paired_session(room, agent, role="agent", now=now)
            caller_controller_value = controller_values.get(caller.id)
            caller_controller = (
                ControllerLease.model_validate(caller_controller_value) if caller_controller_value else None
            )
            if (
                caller_controller is None
                or caller_controller.session_id != caller.id
                or caller_controller.controller_id is None
                or caller_controller.lease_expires_at <= now
            ):
                raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")

            caller.active_call_id = conversation_id
            agent.active_call_id = conversation_id
            transaction.set(self.session_path(caller.id), caller.model_dump(mode="python"))
            transaction.set(self.session_path(agent.id), agent.model_dump(mode="python"))
            transaction.set(
                self.call_participants_path(conversation_id),
                {
                    "call_id": conversation_id,
                    "caller_session_id": caller.id,
                    "agent_session_id": agent.id,
                    "caller_email": caller.user_email,
                    "agent_email": agent.user_email,
                },
            )
            return binding

        return self.backend.run_transaction(bind)

    def unbind_paired_call(
        self,
        *,
        settings: AccessSettings,
        conversation_id: str,
        now: datetime,
    ) -> bool:
        """Clear an exact two-session binding without touching another call."""

        def unbind(transaction: DocumentTransaction) -> bool:
            room_value = transaction.get(self.room_path)
            room = self._room(room_value, settings=settings, now=now)
            caller_session_id = room.caller_session_id
            agent_session_id = room.agent_session_id
            session_ids = {value for value in (caller_session_id, agent_session_id) if value is not None}
            session_values = {
                session_id: transaction.get(self.session_path(session_id)) for session_id in session_ids
            }
            if caller_session_id is None or agent_session_id is None:
                raise self._binding_conflict()
            caller_value = session_values.get(caller_session_id)
            agent_value = session_values.get(agent_session_id)
            caller = SessionRecord.model_validate(caller_value) if caller_value else None
            agent = SessionRecord.model_validate(agent_value) if agent_value else None
            self._require_bound_session(room, caller, role="caller")
            self._require_bound_session(room, agent, role="agent")
            assert caller is not None and agent is not None

            current = (caller.active_call_id, agent.active_call_id)
            if current == (None, None):
                return False
            if current != (conversation_id, conversation_id):
                raise self._binding_conflict()

            caller.active_call_id = None
            agent.active_call_id = None
            transaction.set(self.session_path(caller.id), caller.model_dump(mode="python"))
            transaction.set(self.session_path(agent.id), agent.model_dump(mode="python"))
            return True

        return self.backend.run_transaction(unbind)

    def end_session(
        self,
        *,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
    ) -> None:
        def end(transaction: DocumentTransaction) -> None:
            room_value = transaction.get(self.room_path)
            session_value = transaction.get(self.session_path(session_id))
            lease_value = transaction.get(self.controller_path(session_id))
            room = RoomRecord.model_validate(room_value) if room_value else None
            session = SessionRecord.model_validate(session_value) if session_value else None
            lease = ControllerLease.model_validate(lease_value) if lease_value else None
            self._require_live_session(room, session, token_digest=token_digest, now=now)
            if (
                lease is None
                or lease.controller_id != controller_id
                or lease.epoch != controller_epoch
                or lease.lease_expires_at <= now
            ):
                raise AccessError(409, "STALE_CONTROLLER", "This tab no longer controls the session.")
            assert room is not None and session is not None
            if session.active_call_id is not None:
                raise AccessError(409, "ACTIVE_CALL", "End the active call before leaving the room.")
            self._revoke(transaction, room, session, now=now)

        self.backend.run_transaction(end)

    def room_snapshot(self, *, settings: AccessSettings, now: datetime) -> RoomSnapshot:
        def snapshot(transaction: DocumentTransaction) -> RoomSnapshot:
            room_value = transaction.get(self.room_path)
            room = self._room(room_value, settings=settings, now=now)
            session_ids = {
                value for value in (room.caller_session_id, room.agent_session_id) if value is not None
            }
            sessions = {value: transaction.get(self.session_path(value)) for value in session_ids}
            controllers = {value: transaction.get(self.controller_path(value)) for value in session_ids}
            parsed_sessions = {
                value: SessionRecord.model_validate(record)
                for value, record in sessions.items()
                if record is not None
            }
            parsed_controllers = {
                value: ControllerLease.model_validate(record)
                for value, record in controllers.items()
                if record is not None
            }
            for session in tuple(parsed_sessions.values()):
                controller = parsed_controllers.get(session.id)
                if self._releasable(
                    session,
                    controller,
                    now=now,
                    grace=timedelta(seconds=settings.disconnected_release_seconds),
                ):
                    self._revoke(transaction, room, session, now=now)
                    parsed_sessions.pop(session.id, None)
                    parsed_controllers.pop(session.id, None)
            if room_value is None:
                transaction.set(self.room_path, room.model_dump(mode="python"))
            caller = parsed_sessions.get(room.caller_session_id or "")
            agent = parsed_sessions.get(room.agent_session_id or "")
            return RoomSnapshot(
                room=room,
                caller_status=self._role_status(
                    caller,
                    parsed_controllers.get(caller.id) if caller else None,
                    now=now,
                    grace=timedelta(seconds=settings.disconnected_release_seconds),
                ),
                agent_status=self._role_status(
                    agent,
                    parsed_controllers.get(agent.id) if agent else None,
                    now=now,
                    grace=timedelta(seconds=settings.disconnected_release_seconds),
                ),
            )

        return self.backend.run_transaction(snapshot)

    @staticmethod
    def _room(value: Document | None, *, settings: AccessSettings, now: datetime) -> RoomRecord:
        if value is None:
            return RoomRecord(
                slug=settings.room_slug,
                generation=settings.room_generation,
                updated_at=now,
            )
        room = RoomRecord.model_validate(value)
        if room.slug != settings.room_slug or room.generation != settings.room_generation:
            raise AccessError(503, "ROOM_CONFIGURATION_MISMATCH", "The room is unavailable.")
        return room

    @staticmethod
    def _points_to(room: RoomRecord, session: SessionRecord) -> bool:
        pointer = room.caller_session_id if session.role == "caller" else room.agent_session_id
        return (
            room.slug == session.room_slug
            and room.generation == session.room_generation
            and pointer == session.id
        )

    @classmethod
    def _require_live_session(
        cls,
        room: RoomRecord | None,
        session: SessionRecord | None,
        *,
        token_digest: str,
        now: datetime,
    ) -> None:
        if (
            room is None
            or session is None
            or session.revoked_at is not None
            or not hmac.compare_digest(session.token_digest, token_digest)
            or not cls._points_to(room, session)
        ):
            raise AccessError(404, "SESSION_REQUIRED", "Join the room to start a session.")
        if session.expires_at <= now:
            raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.")

    @classmethod
    def _require_paired_session(
        cls,
        room: RoomRecord,
        session: SessionRecord | None,
        *,
        role: Role,
        now: datetime,
    ) -> None:
        if (
            session is None
            or session.role != role
            or session.revoked_at is not None
            or session.expires_at <= now
            or not cls._points_to(room, session)
        ):
            raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")

    @classmethod
    def _require_pair_reference(
        cls,
        room: RoomRecord,
        session: SessionRecord | None,
        *,
        role: Role,
    ) -> None:
        if session is None or session.role != role or not cls._points_to(room, session):
            raise AccessError(409, "PAIR_UNAVAILABLE", "Both participants must be connected.")

    @classmethod
    def _require_bound_session(
        cls,
        room: RoomRecord,
        session: SessionRecord | None,
        *,
        role: Role,
    ) -> None:
        if session is None or session.role != role or not cls._points_to(room, session):
            raise cls._binding_conflict()

    @staticmethod
    def _binding_conflict() -> AccessError:
        return AccessError(
            409,
            "CALL_BINDING_CONFLICT",
            "The room call binding no longer matches this operation.",
        )

    @staticmethod
    def _releasable(
        session: SessionRecord,
        controller: ControllerLease | None,
        *,
        now: datetime,
        grace: timedelta,
    ) -> bool:
        if session.active_call_id is not None:
            return False
        if session.revoked_at is not None or session.expires_at <= now:
            return True
        release_at = controller.lease_expires_at + grace if controller is not None else now
        return release_at <= now

    def _revoke(
        self,
        transaction: DocumentTransaction,
        room: RoomRecord,
        session: SessionRecord,
        *,
        now: datetime,
    ) -> None:
        if session.active_call_id is not None:
            raise AccessError(409, "ACTIVE_CALL", "End the active call before releasing the seat.")
        session.revoked_at = now
        if session.role == "caller" and room.caller_session_id == session.id:
            room.caller_session_id = None
        if session.role == "agent" and room.agent_session_id == session.id:
            room.agent_session_id = None
        room.updated_at = now
        transaction.set(self.room_path, room.model_dump(mode="python"))
        transaction.set(self.session_path(session.id), session.model_dump(mode="python"))
        transaction.delete(self.controller_path(session.id))
        transaction.delete(self.browser_claim_path(session.browser_claim_digest))

    @staticmethod
    def _role_status(
        session: SessionRecord | None,
        controller: ControllerLease | None,
        *,
        now: datetime,
        grace: timedelta,
    ) -> PublicRoleStatus:
        if session is None:
            return PublicRoleStatus(occupancy="open", tab_state="none")
        active = (
            controller is not None
            and controller.controller_id is not None
            and controller.lease_expires_at > now
        )
        release_at = None
        if not active and session.active_call_id is None:
            release_at = controller.lease_expires_at + grace if controller else now
        return PublicRoleStatus(
            occupancy="claimed",
            tab_state="active" if active else "disconnected",
            release_at=release_at,
        )
