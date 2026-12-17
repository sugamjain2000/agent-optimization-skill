"""Continuous session/controller fencing for event streams."""

from __future__ import annotations

from dataclasses import dataclass

from companion_gateway.access.errors import AccessError
from companion_gateway.access.service import AccessService
from companion_gateway.events.stream import StreamAccessRevoked, StreamGrant


@dataclass(frozen=True, slots=True)
class SessionStreamAuthority:
    """Re-read stored call, role, and tab authority on every stream check."""

    service: AccessService
    session_cookie: str
    controller_id: str
    controller_epoch: int
    conversation_id: str

    async def authorize(self, conversation_id: str) -> StreamGrant:
        if conversation_id != self.conversation_id:
            raise StreamAccessRevoked("stream conversation does not match its route binding")
        try:
            state = self.service.require_controller(
                self.session_cookie,
                controller_id=self.controller_id,
                controller_epoch=self.controller_epoch,
                conversation_id=conversation_id,
            )
        except AccessError as error:
            raise StreamAccessRevoked("session or controller authority was revoked") from error
        return StreamGrant(audience=state.session.role)
