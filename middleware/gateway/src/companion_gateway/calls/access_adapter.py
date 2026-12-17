"""Production bridge from signed browser access to call lifecycle authority."""

from __future__ import annotations

from datetime import datetime

from companion_gateway.access.errors import AccessError
from companion_gateway.access.service import AccessService
from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleError,
    PairedBinding,
    RoomPair,
)


class AccessCallAdapter:
    """Implement call authority without reading access repository internals."""

    def __init__(self, service: AccessService) -> None:
        self.service = service

    @property
    def session_cookie_name(self) -> str:
        return self.service.cookie_policy.session_name

    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        if expected_role not in {"caller", "agent"}:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        actor = self.require_participant(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            now=now,
        )
        if actor.role != expected_role:
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        return actor

    def require_participant(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
    ) -> AuthorizedActor:
        del now
        try:
            state = self.service.require_controller(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
        except AccessError as error:
            raise self._call_error(error) from error
        return AuthorizedActor(
            session_id=state.session.id,
            role=state.session.role,
            room_slug=state.room.slug,
            room_generation=state.room.generation,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            active_call_id=state.session.active_call_id,
        )

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del now
        if actor.role != "caller":
            raise CallLifecycleError(403, "AUTHORITY_DENIED", "Call authority was denied.")
        try:
            pair = self.service.require_room_pair(
                caller_session_id=actor.session_id,
                caller_room_slug=actor.room_slug,
                caller_room_generation=actor.room_generation,
                caller_controller_id=actor.controller_id,
                caller_controller_epoch=actor.controller_epoch,
            )
        except AccessError as error:
            raise self._call_error(error) from error
        return RoomPair(
            room_slug=pair.room_slug,
            room_generation=pair.room_generation,
            caller_session_id=pair.caller_session_id,
            agent_session_id=pair.agent_session_id,
            agent_controller_id=pair.agent_controller_id,
            agent_controller_epoch=pair.agent_controller_epoch,
        )

    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> PairedBinding:
        try:
            binding = self.service.bind_paired_call(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=conversation_id,
            )
        except AccessError as error:
            raise self._call_error(error) from error
        return PairedBinding(
            conversation_id=binding.conversation_id,
            caller_session_id=binding.caller_session_id,
            agent_session_id=binding.agent_session_id,
        )

    def unbind_paired_call(self, conversation_id: str) -> bool:
        """Clear only the exact paired binding after terminal cleanup fencing."""

        try:
            return self.service.unbind_paired_call(conversation_id)
        except AccessError as error:
            raise self._call_error(error) from error

    @staticmethod
    def _call_error(error: AccessError) -> CallLifecycleError:
        return CallLifecycleError(error.status_code, error.code, error.message)


__all__ = ["AccessCallAdapter"]
