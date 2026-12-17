"""Purpose-separated Companion Kit routes for presenter-owned calls."""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from companion_gateway.calls.models import CallLifecycleError
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import CompanionEvent
from companion_gateway.events.stream import StreamAccessRevoked, open_event_stream
from companion_gateway.kit.authority import PresenterKitAuthority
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
from companion_gateway.kit.provider import DialogflowKitInquiryProvider
from companion_gateway.kit.repository import KitOperationRepository
from companion_gateway.kit.service import KitOperationService
from companion_gateway.presenter.authority import PresenterCallStreamAuthority
from companion_gateway.presenter.models import PresenterError
from companion_gateway.presenter.routes import (
    _validate_allowed_origin,
    _validate_presenter_event_graph,
)
from companion_gateway.presenter.service import PresenterService
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.store import EventReplayGap

_SAFE_CORRELATION_ID = re.compile(r"^[0-9a-f]{32,64}$")
_CONTROLLER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_MAX_KIT_REQUEST_BYTES = 64 * 1024
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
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
    return secrets.token_hex(16)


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


async def _buffer_bounded_body(request: Request) -> None:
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


def _presenter_kit_route_class(allowed_origin: str) -> type[APIRoute]:
    class _PresenterKitRoute(APIRoute):
        """Apply presenter origin, input, redaction, and cache policy locally."""

        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            route_handler = super().get_route_handler()

            async def handler(request: Request) -> Response:
                try:
                    origin = request.headers.get("Origin")
                    fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
                    if fetch_site == "cross-site" or (
                        origin is not None and origin != allowed_origin
                    ):
                        raise KitError(
                            403,
                            "CROSS_SITE_PRESENTER_REQUEST_DENIED",
                            "The request origin is not allowed.",
                        )
                    if request.method in _UNSAFE_METHODS:
                        await _buffer_bounded_body(request)
                    response = await route_handler(request)
                except KitError as error:
                    response = _error_response(request, error)
                except RequestValidationError:
                    response = _error_response(
                        request,
                        KitError(422, "INVALID_REQUEST", "The request is invalid."),
                    )
                except Exception:
                    response = _error_response(
                        request,
                        KitError(
                            500,
                            "KIT_INTERNAL_ERROR",
                            "The Kit request could not be completed.",
                        ),
                    )
                response.headers["Cache-Control"] = "no-store"
                response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
                return response

            return handler

    return _PresenterKitRoute


def _validate_presenter_kit_graph(
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
    service: KitOperationService,
    event_log_factory: EventLogFactory,
) -> None:
    """Reject Kit routes assembled from sibling or partial runtime objects."""

    try:
        _validate_presenter_event_graph(presenter_service, call_service, event_log_factory)
    except ValueError:
        raise ValueError("presenter Kit routes require the exact presenter Kit graph") from None
    authority = service._authority
    repository = service._repository
    correlations = service._correlations
    provider = service._provider
    lifecycle = call_service.provider_lifecycle
    if (
        type(service) is not KitOperationService
        or type(authority) is not PresenterKitAuthority
        or authority._presenter_service is not presenter_service
        or authority._call_service is not call_service
        or type(repository) is not KitOperationRepository
        or repository._backend is not presenter_service.repository.backend
        or repository._namespace != presenter_service.settings.namespace
        or type(correlations) is not ProviderEventRepository
        or correlations._backend is not presenter_service.repository.backend
        or correlations._namespace != presenter_service.settings.namespace
        or correlations._kit_events is not repository
        or type(provider) is not DialogflowKitInquiryProvider
        or provider._bindings is not correlations
        or type(lifecycle) is not DialogflowProviderLifecycleAdapter
        or provider._client is not lifecycle._client
        or lifecycle._bindings is not correlations
        or service._publisher is not event_log_factory.broadcaster
    ):
        raise ValueError("presenter Kit routes require the exact presenter Kit graph")


def build_presenter_kit_router(
    presenter_service: PresenterService,
    *,
    call_service: CallLifecycleService,
    service: KitOperationService,
    event_log_factory: EventLogFactory,
    allowed_origin: str,
) -> APIRouter:
    """Build the browser-native Kit family for an exact presenter graph."""

    _validate_presenter_kit_graph(
        presenter_service,
        call_service,
        service,
        event_log_factory,
    )
    _validate_allowed_origin(allowed_origin, policy=presenter_service.cookie_policy)
    policy = presenter_service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter/kit",
        tags=["presenter-companion-kit"],
        route_class=_presenter_kit_route_class(allowed_origin),
    )

    def cookie(request: Request) -> str:
        return request.cookies.get(policy.session_name, "")

    def safe_failure(request: Request, error: Exception) -> JSONResponse:
        if isinstance(error, KitError):
            return _error_response(request, error)
        return _error_response(
            request,
            KitError(500, "KIT_INTERNAL_ERROR", "The Kit request could not be completed."),
        )

    @router.get(
        "/stream",
        response_class=StreamingResponse,
        response_model=None,
        responses={
            code: {"model": ErrorResponse}
            for code in (401, 403, 404, 409, 422, 500, 503)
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
        authority = PresenterCallStreamAuthority(
            presenter_service=presenter_service,
            call_service=call_service,
            session_cookie=cookie(request),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=conversation_id,
        )
        try:
            authority.require_call()
            frames = await open_event_stream(
                event_log_factory(conversation_id),
                after_sequence=after_sequence,
                authority=authority,
            )
        except PresenterError as error:
            return _error_response(
                request,
                KitError(error.status_code, error.code, error.message),
            )
        except CallLifecycleError as error:
            return _error_response(
                request,
                KitError(error.status_code, error.code, error.message),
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
            **{
                code: {"model": ErrorResponse}
                for code in (401, 403, 409, 413, 422, 500, 502, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def inquiry(
        body: KitInquiryRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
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
            **{
                code: {"model": ErrorResponse}
                for code in (401, 403, 409, 413, 422, 500, 502, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def summary(
        body: KitSummaryRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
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
            **{
                code: {"model": ErrorResponse}
                for code in (401, 403, 404, 409, 413, 422, 500, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    async def feedback(
        body: KitFeedbackRequest,
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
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
            code: {"model": ErrorResponse}
            for code in (401, 403, 404, 409, 413, 422, 500, 501, 502, 503)
        },
    )
    async def gate(
        body: KitGateRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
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
            code: {"model": ErrorResponse}
            for code in (401, 403, 404, 409, 413, 422, 500, 501, 502, 503)
        },
    )
    async def workflow(
        body: KitWorkflowRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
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


__all__ = ["build_presenter_kit_router"]
