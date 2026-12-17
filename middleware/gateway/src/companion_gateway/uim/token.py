"""Session-bound socket token route for the UI module connector.

The panel connects before a call binds a conversation, so the token only
carries the authorized session identity; room authorization happens against
the live binding inside the notifier. ``conversationProfile`` and
``standbyConversation`` keep the connector's documented response shape.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from fastapi import APIRouter, Request

from companion_gateway.access.models import ApiModel
from companion_gateway.uim.authority import UimRoute, UimSessionAuthority
from companion_gateway.uim.notifier import UimNotifier, standby_conversation


class NotifierTokenResponse(ApiModel):
    token: str
    conversation_profile: str
    standby_conversation: str | None = None
    # The bound provider conversation when the room's call carries one, so the
    # host can point the module's connector at its room. Absent before a call
    # binds; the module keeps the standby conversation until then.
    conversation: str | None = None


def build_uim_token_router(
    authority: UimSessionAuthority,
    *,
    notifier: UimNotifier,
    conversation_profile: str,
    conversation_lookup: Callable[[], str | None],
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/uim", tags=["uim-connector"], route_class=UimRoute)

    @router.post("/notifier-token", response_model=NotifierTokenResponse)
    async def notifier_token(request: Request) -> NotifierTokenResponse:
        session_id = await asyncio.to_thread(authority.require_session, request)
        conversation = await asyncio.to_thread(conversation_lookup)
        return NotifierTokenResponse(
            token=notifier.mint_token(session_id=session_id, conversation=conversation),
            conversation=conversation,
            conversation_profile=conversation_profile,
            standby_conversation=(
                standby_conversation(conversation_profile) if conversation_profile else None
            ),
        )

    return router


__all__ = ["NotifierTokenResponse", "build_uim_token_router"]
