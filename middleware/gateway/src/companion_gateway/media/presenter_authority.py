"""Purpose-separated presenter authority for one-browser media legs."""

from __future__ import annotations

from dataclasses import dataclass, field

from companion_gateway.calls.models import CallLifecycleError, CallRecord
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.presenter.models import PresenterActor, PresenterError
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterService


@dataclass(frozen=True, slots=True)
class PresenterMediaGrant:
    actor: PresenterActor
    call: CallRecord
    presenter_repository: PresenterRepository


@dataclass(frozen=True, slots=True)
class PresenterMediaAuthority:
    """Re-derive presenter, controller, owner, and live call truth every use."""

    presenter_service: PresenterService
    call_service: CallLifecycleService
    session_cookie: str = field(repr=False)
    controller_id: str
    controller_epoch: int
    call_id: str

    def require_call(self) -> PresenterMediaGrant:
        actor = self.presenter_service.require_controller(
            self.session_cookie,
            controller_id=self.controller_id,
            controller_epoch=self.controller_epoch,
        )
        try:
            call = self.call_service.get_presenter_call(actor, call_id=self.call_id)
        except CallLifecycleError as error:
            raise PresenterError(error.status_code, error.code, error.message) from error
        if (
            call.id != self.call_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
            or call.modality != "voice"
            or call.state not in {"connecting", "active", "reconnecting"}
            or call.terminal_intent is not None
            or call.provider_binding is None
            or call.accepted_at is None
        ):
            raise PresenterError(
                409,
                "PRESENTER_MEDIA_NOT_AVAILABLE",
                "Voice media is not ready for this presenter call.",
            )
        return PresenterMediaGrant(
            actor=actor,
            call=call,
            presenter_repository=self.presenter_service.repository,
        )


__all__ = ["PresenterMediaAuthority", "PresenterMediaGrant"]
