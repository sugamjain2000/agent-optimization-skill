"""Canonical authenticated, redacted, no-store ``/api/v1/kit`` routes."""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from companion_gateway.access.authority import SessionStreamAuthority
from companion_gateway.access.service import AccessService
from companion_gateway.events.models import CompanionEvent
from companion_gateway.events.stream import StreamAccessRevoked, open_event_stream
from companion_gateway.kit.models import (
    ErrorDetail,
    ErrorResponse,
    KitError,
    KitFeedbackRequest,
    KitGateRequest,
    KitInquiryRequest,
    KitOperationResponse,
    KitSummaryRequest,
    KitWorkflowRequest,
)
from companion_gateway.kit.service import KitOperationService
from companion_gateway.runtime.store import EventLog, EventReplayGap

_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_CONTROLLER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_MAX_KIT_REQUEST_BYTES = 64 * 1024
EventLogFactory = Callable[[str], EventLog]
_RATE_LIMIT_RESPONSE = {
    "model": ErrorResponse,
    "headers": {
        "Retry-After": {
            "description": "Present on RATE_LIMITED responses; whole seconds until retry.",
            "schema": {"type": "integer", "minimum": 1},
        }
    },
}


def _correlation_id(request: Request) -> str:
    existing = getattr(request.state, "correlation_id", None)
    if isinstance(existing, str) and _SAFE_CORRELATION_ID.fullmatch(existing):
        return existing
    supplied = request.headers.get("X-Correlation-ID")
    if supplied is not None and _SAFE_CORRELATION_ID.fullmatch(supplied):
        return supplied
    return secrets.token_hex(12)


def _error_response(request: Request, error: KitError) -> JSONResponse:
    correlation_id = _correlation_id(request)
    body = ErrorResponse(
        error=ErrorDetail(
            code=error.code,
            correlation_id=correlation_id,
            message=error.message,
        )
    )
    headers = {"Cache-Control": "no-store", "X-Correlation-ID": correlation_id}
    if error.status_code == 429 and error.retry_after_seconds is not None:
        headers["Retry-After"] = str(error.retry_after_seconds)
    return JSONResponse(
        status_code=error.status_code,
        content=body.model_dump(mode="json", by_alias=True),
        headers=headers,
    )


class _KitRoute(APIRoute):
    """Remove validation details and apply privacy headers to every response."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                if request.method in {"POST", "PUT", "PATCH"}:
                    await _buffer_bounded_body(request)
                response = await route_handler(request)
            except KitError as error:
                response = _error_response(request, error)
            except RequestValidationError:
                response = _error_response(
                    request,
                    KitError(422, "INVALID_REQUEST", "The request is invalid."),
                )
            response.headers["Cache-Control"] = "no-store"
            response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
            return response

        return handler


async def _buffer_bounded_body(request: Request) -> None:
    """Bound Kit JSON before FastAPI allocates or validates its models."""

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError:
            raise KitError(422, "INVALID_REQUEST", "The request is invalid.") from None
        if content_length < 0:
            raise KitError(422, "INVALID_REQUEST", "The request is invalid.")
        if content_length > _MAX_KIT_REQUEST_BYTES:
            raise KitError(413, "KIT_REQUEST_TOO_LARGE", "The Kit request is too large.")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_KIT_REQUEST_BYTES:
            raise KitError(413, "KIT_REQUEST_TOO_LARGE", "The Kit request is too large.")
        body.extend(chunk)
    request._body = bytes(body)


def build_kit_router(
    service: KitOperationService,
    *,
    session_cookie_name: str,
    event_log_factory: EventLogFactory | None = None,
    stream_access_service: AccessService | None = None,
) -> APIRouter:
    """Build the Kit mutation routes without runtime registration."""

    if not session_cookie_name or len(session_cookie_name) > 128:
        raise ValueError("invalid Kit session cookie name")
    if (event_log_factory is None) != (stream_access_service is None):
        raise ValueError("Kit stream requires one complete runtime graph")
    if (
        stream_access_service is not None
        and session_cookie_name != stream_access_service.cookie_policy.session_name
    ):
        raise ValueError("Kit stream session authority mismatch")
    router = APIRouter(prefix="/api/v1/kit", tags=["companion-kit"], route_class=_KitRoute)

    def cookie(request: Request) -> str:
        return request.cookies.get(session_cookie_name, "")

    def safe_failure(request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, KitError):
            return _error_response(request, error)
        return _error_response(
            request,
            KitError(500, "KIT_INTERNAL_ERROR", "The Kit request could not be completed."),
        )

    if event_log_factory is not None and stream_access_service is not None:

        @router.get(
            "/stream",
            response_class=StreamingResponse,
            response_model=None,
            responses={
                403: {"model": ErrorResponse},
                409: {"model": ErrorResponse},
                422: {"model": ErrorResponse},
            },
        )
        async def stream(
            request: Request,
            conversation_id: Annotated[
                str,
                Query(alias="conversationId", min_length=1, max_length=128),
            ],
            controller_id: Annotated[
                str,
                Query(
                    alias="controllerId",
                    min_length=8,
                    max_length=128,
                    pattern=_CONTROLLER_PATTERN,
                ),
            ],
            controller_epoch: Annotated[int, Query(alias="controllerEpoch", ge=1)],
            after_sequence: Annotated[int, Query(alias="afterSequence", ge=0)] = 0,
        ) -> Response:
            authority = SessionStreamAuthority(
                service=stream_access_service,
                session_cookie=cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=conversation_id,
            )
            try:
                log = event_log_factory(conversation_id)
                frames = await open_event_stream(
                    log,
                    after_sequence=after_sequence,
                    authority=authority,
                )
            except StreamAccessRevoked:
                return _error_response(
                    request,
                    KitError(403, "STREAM_ACCESS_REVOKED", "Stream access was revoked."),
                )
            except EventReplayGap:
                return _error_response(
                    request,
                    KitError(409, "EVENT_REPLAY_GAP", "Replay the latest conversation events."),
                )
            except ValueError:
                return _error_response(
                    request,
                    KitError(422, "INVALID_REQUEST", "The request is invalid."),
                )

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

    @router.post(
        "/inquiry",
        status_code=202,
        response_model=KitOperationResponse,
        responses={
            **{code: {"model": ErrorResponse} for code in (401, 403, 409, 413, 422, 502, 503)},
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def inquiry(
        body: KitInquiryRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> KitOperationResponse | JSONResponse:
        try:
            return await service.inquiry(
                cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                request=body,
            )
        except Exception as error:
            return safe_failure(request, error)

    @router.post(
        "/summary",
        status_code=202,
        response_model=KitOperationResponse,
        responses={
            **{code: {"model": ErrorResponse} for code in (401, 403, 409, 413, 422, 502, 503)},
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def summary(
        body: KitSummaryRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> KitOperationResponse | JSONResponse:
        try:
            return await service.summary(
                cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                request=body,
            )
        except Exception as error:
            return safe_failure(request, error)

    @router.post(
        "/feedback",
        status_code=201,
        response_model=CompanionEvent,
        responses={
            **{code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 503)},
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def feedback(
        body: KitFeedbackRequest,
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CompanionEvent | JSONResponse:
        try:
            result = await service.feedback(
                cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                request=body,
            )
        except Exception as error:
            return safe_failure(request, error)
        response.status_code = 201 if result.changed else 200
        return result.event

    @router.post(
        "/gate",
        status_code=200,
        response_model=KitOperationResponse,
        responses={
            **{code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 502, 503)},
            501: {"model": ErrorResponse},
        },
    )
    async def gate(
        body: KitGateRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> KitOperationResponse | JSONResponse:
        try:
            return await service.gate(
                cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                request=body,
            )
        except Exception as error:
            return safe_failure(request, error)

    @router.post(
        "/workflow",
        status_code=200,
        response_model=KitOperationResponse,
        responses={
            **{code: {"model": ErrorResponse} for code in (401, 403, 404, 409, 413, 422, 502, 503)},
            501: {"model": ErrorResponse},
        },
    )
    async def workflow(
        body: KitWorkflowRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> KitOperationResponse | JSONResponse:
        try:
            return await service.workflow(
                cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                request=body,
            )
        except Exception as error:
            return safe_failure(request, error)

    return router


__all__ = ["build_kit_router"]
