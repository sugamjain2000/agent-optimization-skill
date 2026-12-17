"""Narrow adapter from presenter credentials to a trusted actor."""

from __future__ import annotations

from dataclasses import dataclass

from companion_gateway.calls.models import CallLifecycleError, CallRecord
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.stream import StreamAccessRevoked, StreamGrant
from companion_gateway.presenter.models import PresenterActor, PresenterError
from companion_gateway.presenter.service import PresenterService


@dataclass(frozen=True, slots=True)
class PresenterControllerAuthority:
    """Recheck admission, durable session, revocation, and lease every use."""

    service: PresenterService
    session_cookie: str
    controller_id: str
    controller_epoch: int

    def require_actor(self) -> PresenterActor:
        return self.service.require_controller(
            self.session_cookie,
            controller_id=self.controller_id,
            controller_epoch=self.controller_epoch,
        )


@dataclass(frozen=True, slots=True)
class PresenterCallStreamAuthority:
    """Continuously derive Agent-facing event access from presenter truth."""

    presenter_service: PresenterService
    call_service: CallLifecycleService
    session_cookie: str
    controller_id: str
    controller_epoch: int
    call_id: str

    def require_call(self, *, allow_post_call: bool = False) -> CallRecord:
        """Re-read admission, session, controller, owner, and call state."""

        actor = self.presenter_service.require_controller(
            self.session_cookie,
            controller_id=self.controller_id,
            controller_epoch=self.controller_epoch,
        )
        call = self.call_service.get_presenter_call(actor, call_id=self.call_id)
        if (
            call.id != self.call_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
        ):
            raise PresenterError(
                409,
                "PRESENTER_CALL_INACTIVE",
                "This presenter conversation is no longer active.",
            )
        if not allow_post_call and (
            call.terminal_intent is not None
            or call.state not in {"connecting", "active", "reconnecting"}
        ):
            raise PresenterError(
                409,
                "PRESENTER_CALL_INACTIVE",
                "This presenter conversation is no longer active.",
            )
        if allow_post_call and call.state not in {"connecting", "active", "reconnecting", "complete"}:
            raise PresenterError(
                409,
                "PRESENTER_CALL_INACTIVE",
                "This presenter conversation is no longer active.",
            )
        return call

    async def authorize(self, conversation_id: str) -> StreamGrant:
        if conversation_id != self.call_id:
            raise StreamAccessRevoked("presenter stream route binding changed")
        try:
            self.require_call()
        except (PresenterError, CallLifecycleError) as error:
            raise StreamAccessRevoked("presenter stream authority was revoked") from error
        # The standalone cockpit is the human Agent surface. This audience is
        # server-owned and intentionally includes public transcript records plus
        # Agent-only Companion guidance while excluding Caller-only records.
        return StreamGrant(audience="agent")
