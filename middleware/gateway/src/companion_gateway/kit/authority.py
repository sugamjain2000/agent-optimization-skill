"""Bridge signed call lifecycle authority into the Kit application port."""

from __future__ import annotations

from companion_gateway.calls.models import CallLifecycleError
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.kit.models import AuthorizedKitCall, KitError
from companion_gateway.presenter.models import PresenterError
from companion_gateway.presenter.service import PresenterService


class LifecycleKitAuthority:
    """Require the exact signed Agent tab and its assigned durable call."""

    def __init__(self, service: CallLifecycleService) -> None:
        self._service = service

    def require_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        try:
            actor, call = self._service.require_assigned_participant(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                call_id=conversation_id,
            )
        except CallLifecycleError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        if actor.role != "agent" or actor.session_id != call.agent_session_id:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        return AuthorizedKitCall(
            conversation_id=call.id,
            role="agent",
            state=call.state,
            feedback_principal_id=actor.session_id,
        )

    def require_live_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        try:
            actor, call = self._service.require_live_assigned_participant(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                call_id=conversation_id,
            )
        except CallLifecycleError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        if actor.role != "agent" or actor.session_id != call.agent_session_id:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        return AuthorizedKitCall(
            conversation_id=call.id,
            role="agent",
            state=call.state,
            feedback_principal_id=actor.session_id,
        )


class PresenterKitAuthority:
    """Derive the Agent-facing Kit principal from exact presenter ownership."""

    def __init__(
        self,
        presenter_service: PresenterService,
        call_service: CallLifecycleService,
    ) -> None:
        if (
            call_service.presenter_repository is not presenter_service.repository
            or call_service.repository.backend is not presenter_service.repository.backend
            or call_service.settings.namespace != presenter_service.settings.namespace
            or call_service.settings.room_slug != presenter_service.settings.room_slug
            or call_service.settings.room_generation != presenter_service.settings.room_generation
        ):
            raise ValueError("presenter Kit authority requires the exact presenter Kit graph")
        self._presenter_service = presenter_service
        self._call_service = call_service

    def require_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        try:
            actor = self._presenter_service.require_controller(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
            call = self._call_service.reconcile_presenter_call(
                actor,
                call_id=conversation_id,
            )
        except PresenterError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        except CallLifecycleError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        if (
            call.id != conversation_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
            or call.agent_session_id is not None
            or call.caller_session_id is not None
        ):
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        return AuthorizedKitCall(
            conversation_id=call.id,
            role="agent",
            state=call.state,
            feedback_principal_id=f"presenter:{actor.presenter_session_id}",
        )

    def require_live_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall:
        try:
            actor = self._presenter_service.require_controller(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
            call = self._call_service.require_live_presenter_call(
                actor,
                call_id=conversation_id,
            )
        except PresenterError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        except CallLifecycleError as error:
            raise KitError(error.status_code, error.code, error.message) from None
        if call.owner_kind != "presenter" or call.presenter_session_id != actor.presenter_session_id:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        return AuthorizedKitCall(
            conversation_id=call.id,
            role="agent",
            state=call.state,
            feedback_principal_id=f"presenter:{actor.presenter_session_id}",
        )


__all__ = ["LifecycleKitAuthority", "PresenterKitAuthority"]
