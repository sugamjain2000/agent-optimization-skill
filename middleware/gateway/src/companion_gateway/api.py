"""The demo console API boundary.

Two route families over one controller and one event log:

- the console routes from the text-conversation-runtime specification
  (`/api/demo/...` — start/turns/replay/end/reset), and
- the kit-client endpoints (`/api/demo/kit/...` — the surface
  `@gecx/companion-kit`'s `HeadlessCompanionClient` speaks natively:
  `/stream` SSE with `afterSequence` replay, `/inquiry`, `/summary`).

Browser-facing identifiers are application-opaque; provider resource
names never leave the server (normalizer + controller invariants).
"""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from companion_gateway.events.models import (
    CurrentConversationResponse,
    EventReplayResponse,
    HumanTurnRequest,
    OperationAcceptedResponse,
    ReactiveQueryRequest,
    StartConversationRequest,
    SummaryRequest,
)
from companion_gateway.events.stream import (
    StreamAccessRevoked,
    StreamAuthority,
    open_event_stream,
)
from companion_gateway.provider.dialogflow import ProviderError
from companion_gateway.runtime.controller import ConversationController, ConversationNotFound
from companion_gateway.runtime.store import EventReplayGap

_INQUIRY_PREFIX = "HUMAN_AGENT_INQUIRY:"
StreamAuthorityFactory = Callable[[Request], StreamAuthority]


def _http_error(error: ProviderError) -> HTTPException:
    status = {409: 409, 503: 503}.get(error.status, 502)
    return HTTPException(status_code=status, detail={"code": error.code, "message": "Provider call failed."})


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={"code": "CONVERSATION_NOT_FOUND", "message": "No such conversation."},
    )


def _replay_gap() -> HTTPException:
    return HTTPException(
        status_code=409,
        detail={
            "code": "EVENT_REPLAY_GAP",
            "message": "Replay cursor is ahead of the conversation event log.",
        },
    )


class KitInquiryRequest(BaseModel):
    """The kit client's `/inquiry` body (camelCase wire)."""

    model_config = ConfigDict(extra="ignore")

    conversation: str = Field(min_length=1, max_length=128)
    query: str = Field(min_length=1, max_length=4_200)
    inquiry_id: str | None = Field(default=None, alias="inquiryId", max_length=128)


class KitSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conversation: str = Field(min_length=1, max_length=128)


def build_router(
    controller: ConversationController,
    *,
    stream_authority_factory: StreamAuthorityFactory | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/demo")

    # ── Console routes (text-conversation-runtime spec) ────────────────

    @router.post("/conversations", response_model=CurrentConversationResponse, status_code=201)
    async def start_conversation(request: StartConversationRequest) -> CurrentConversationResponse:
        if not controller.seen_idempotency_key(request.idempotency_key):
            try:
                await controller.start(request.modality)
            except ProviderError as error:
                raise _http_error(error) from None
        return await current_conversation()

    @router.get("/conversations/current", response_model=CurrentConversationResponse)
    async def current_conversation() -> CurrentConversationResponse:
        return CurrentConversationResponse(
            conversation_id=controller.conversation_id,
            stage=controller.stage,
            modality=controller.modality,
            latest_sequence=controller.log.latest_sequence if controller.log else 0,
        )

    @router.get("/conversations/{conversation_id}/events", response_model=EventReplayResponse)
    async def replay_events(
        conversation_id: str,
        after_sequence: Annotated[int, Query(ge=0)] = 0,
        limit: Annotated[int, Query(ge=1, le=200)] = 200,
    ) -> EventReplayResponse:
        try:
            log = controller.require_log(conversation_id)
        except ConversationNotFound:
            raise _not_found() from None
        try:
            page = log.replay_page(after_sequence=after_sequence, limit=limit)
        except EventReplayGap:
            raise _replay_gap() from None
        return EventReplayResponse(
            conversation_id=conversation_id,
            events=[record.envelope for record in page.records],
            latest_sequence=page.latest_sequence,
            next_sequence=page.next_sequence,
            replay_complete=page.replay_complete,
        )

    @router.post("/conversations/{conversation_id}/turns", status_code=204)
    async def send_turn(conversation_id: str, request: HumanTurnRequest) -> None:
        if controller.seen_idempotency_key(request.idempotency_key):
            return
        try:
            await controller.send_turn(conversation_id, request.message_id, request.author_role, request.text)
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None

    @router.post(
        "/conversations/{conversation_id}/reactive-query",
        response_model=OperationAcceptedResponse,
        status_code=202,
    )
    async def reactive_query(
        conversation_id: str, request: ReactiveQueryRequest
    ) -> OperationAcceptedResponse:
        if controller.seen_idempotency_key(request.idempotency_key):
            return OperationAcceptedResponse(operation_id=request.operation_id, state="submitted")
        try:
            state = await controller.reactive_query(
                conversation_id, request.operation_id, request.question, request.inquiry_id
            )
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None
        return OperationAcceptedResponse(operation_id=request.operation_id, state=state)

    @router.post(
        "/conversations/{conversation_id}/summary",
        response_model=OperationAcceptedResponse,
        status_code=202,
    )
    async def generate_summary(conversation_id: str, request: SummaryRequest) -> OperationAcceptedResponse:
        operation_id = f"op_{secrets.token_urlsafe(9)}"
        try:
            state = await controller.summary(conversation_id, operation_id)
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None
        return OperationAcceptedResponse(operation_id=operation_id, state=state)

    @router.post("/conversations/{conversation_id}/end", status_code=204)
    async def end_conversation(conversation_id: str) -> None:
        try:
            await controller.end(conversation_id)
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None

    @router.post("/reset", status_code=204)
    async def reset() -> None:
        await controller.reset()

    # ── Kit-client endpoints (the reference server surface) ────────────

    @router.get("/kit/stream")
    async def kit_stream(
        request: Request,
        conversationId: Annotated[str, Query(min_length=1, max_length=128)],
        afterSequence: Annotated[int, Query(ge=0)] = 0,
    ) -> StreamingResponse:
        try:
            log = controller.require_log(conversationId)
        except ConversationNotFound:
            raise _not_found() from None

        authority = stream_authority_factory(request) if stream_authority_factory else None
        try:
            frames = await open_event_stream(
                log,
                after_sequence=afterSequence,
                authority=authority,
            )
        except StreamAccessRevoked:
            raise HTTPException(
                status_code=403,
                detail={"code": "STREAM_ACCESS_REVOKED", "message": "Stream access was revoked."},
            ) from None
        except EventReplayGap:
            raise _replay_gap() from None

        async def events() -> AsyncIterator[bytes]:
            async for frame in frames:
                if await request.is_disconnected():
                    return
                yield frame

        return StreamingResponse(
            events(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @router.post("/kit/inquiry", status_code=202)
    async def kit_inquiry(request: KitInquiryRequest) -> dict[str, str]:
        question = request.query.strip()
        if question.startswith(_INQUIRY_PREFIX):
            question = question[len(_INQUIRY_PREFIX) :].strip()
        operation_id = f"op_{secrets.token_urlsafe(9)}"
        try:
            state = await controller.reactive_query(
                request.conversation, operation_id, question, request.inquiry_id
            )
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None
        return {"operationId": operation_id, "state": state}

    @router.post("/kit/summary", status_code=202)
    async def kit_summary(request: KitSummaryRequest) -> dict[str, str]:
        operation_id = f"op_{secrets.token_urlsafe(9)}"
        try:
            state = await controller.summary(request.conversation, operation_id)
        except ConversationNotFound:
            raise _not_found() from None
        except ProviderError as error:
            raise _http_error(error) from None
        return {"operationId": operation_id, "state": state}

    @router.post("/kit/feedback", status_code=204)
    async def kit_feedback() -> None:
        # Accepted and dropped: answer-record feedback wiring is a later
        # slice; the kit treats any 2xx as delivered.
        return

    return router
