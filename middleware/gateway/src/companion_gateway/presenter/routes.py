"""Bounded, same-origin HTTP boundary for standalone presenter sessions."""

from __future__ import annotations

import re
import secrets
from collections.abc import AsyncIterator, Callable, Coroutine
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from companion_gateway.calls.models import (
    CallAudioTransport,
    CallLifecycleError,
    CallModality,
    CallRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import CompanionEvent, EventReplayResponse
from companion_gateway.events.stream import (
    CallEventBroadcaster,
    StreamAccessRevoked,
    StreamGrant,
    open_event_stream,
    replay_visible_page,
)
from companion_gateway.presenter.authority import PresenterCallStreamAuthority
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.messages import (
    PresenterMessageRepository,
    PresenterMessageRequest,
    PresenterMessageService,
)
from companion_gateway.presenter.models import (
    PresenterActor,
    PresenterCallActionRequest,
    PresenterCallResponse,
    PresenterControllerRequest,
    PresenterControllerResponse,
    PresenterError,
    PresenterErrorDetail,
    PresenterErrorResponse,
    PresenterSessionResponse,
    PresenterStartCallRequest,
)
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import CreatedPresenterSession, PresenterService
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.store import EventReplayGap

_SAFE_CORRELATION_ID = re.compile(r"^[0-9a-f]{32,64}$")
_CONTROLLER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_MAX_PRESENTER_REQUEST_BYTES = 4 * 1024
_MAX_PRESENTER_MESSAGE_REQUEST_BYTES = 64 * 1024
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_RATE_LIMIT_RESPONSE = {
    "model": PresenterErrorResponse,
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


def _error_response(request: Request, error: PresenterError) -> JSONResponse:
    correlation_id = _correlation_id(request)
    body = PresenterErrorResponse(
        error=PresenterErrorDetail(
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


async def _buffer_bounded_body(request: Request, *, max_request_bytes: int) -> None:
    """Bound JSON before FastAPI allocates or validates a request model."""

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_REQUEST",
                "The presenter request is invalid.",
            ) from None
        if content_length < 0:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_REQUEST",
                "The presenter request is invalid.",
            )
        if content_length > max_request_bytes:
            raise PresenterError(
                413,
                "PRESENTER_REQUEST_TOO_LARGE",
                "The presenter request is too large.",
            )

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_request_bytes:
            raise PresenterError(
                413,
                "PRESENTER_REQUEST_TOO_LARGE",
                "The presenter request is too large.",
            )
        body.extend(chunk)
    request._body = bytes(body)


def _presenter_route_class(
    allowed_origin: str,
    *,
    max_request_bytes: int = _MAX_PRESENTER_REQUEST_BYTES,
) -> type[APIRoute]:
    class _PresenterRoute(APIRoute):
        """Apply origin, body, validation, correlation, and cache policy locally."""

        def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
            route_handler = super().get_route_handler()
            accepts_body = self.body_field is not None

            async def handler(request: Request) -> Response:
                try:
                    origin = request.headers.get("Origin")
                    fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
                    if fetch_site == "cross-site" or (origin is not None and origin != allowed_origin):
                        raise PresenterError(
                            403,
                            "CROSS_SITE_PRESENTER_REQUEST_DENIED",
                            "The request origin is not allowed.",
                        )
                    if request.method in _UNSAFE_METHODS:
                        await _buffer_bounded_body(
                            request,
                            max_request_bytes=max_request_bytes,
                        )
                        if not accepts_body and await request.body():
                            raise PresenterError(
                                422,
                                "INVALID_PRESENTER_REQUEST",
                                "The presenter request is invalid.",
                            )
                    response = await route_handler(request)
                except PresenterError as error:
                    response = _error_response(request, error)
                except RequestValidationError:
                    response = _error_response(
                        request,
                        PresenterError(
                            422,
                            "INVALID_PRESENTER_REQUEST",
                            "The presenter request is invalid.",
                        ),
                    )
                response.headers["Cache-Control"] = "no-store"
                response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
                return response

            return handler

    return _PresenterRoute


def _validate_service_graph(service: PresenterService) -> None:
    if (
        type(service) is not PresenterService
        or type(service.repository) is not PresenterRepository
        or type(service.cookie_codec) is not PresenterCookieCodec
        or type(service.cookie_policy) is not PresenterCookiePolicy
        or service.repository.session_path("graph-probe")
        != f"namespaces/{service.settings.namespace}/presenterSessions/graph-probe"
    ):
        raise ValueError("presenter routes require the exact presenter service graph")


def _validate_allowed_origin(allowed_origin: str, *, policy: PresenterCookiePolicy) -> None:
    parsed = urlsplit(allowed_origin)
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("presenter routes require one exact HTTP(S) origin")
    try:
        _ = parsed.port
    except ValueError:
        raise ValueError("presenter routes require one exact HTTP(S) origin") from None
    if policy.secure and parsed.scheme != "https":
        raise ValueError("hosted presenter cookies require HTTPS")
    if not policy.secure and (
        parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
    ):
        raise ValueError("insecure presenter cookies require an explicit loopback origin")


def _set_cookie(
    response: Response,
    *,
    policy: PresenterCookiePolicy,
    name: str,
    value: str,
    max_age: int,
) -> None:
    response.set_cookie(
        key=name,
        value=value,
        secure=policy.secure,
        httponly=policy.http_only,
        samesite=policy.same_site,
        path=policy.path,
        domain=policy.domain,
        max_age=max_age,
    )


def _delete_cookie(response: Response, *, policy: PresenterCookiePolicy, name: str) -> None:
    response.delete_cookie(
        key=name,
        secure=policy.secure,
        httponly=policy.http_only,
        samesite=policy.same_site,
        path=policy.path,
        domain=policy.domain,
    )


def _created_response(created: CreatedPresenterSession) -> PresenterSessionResponse:
    return PresenterSessionResponse(
        tenant_slug=created.session.tenant_slug,
        room_slug=created.session.room_slug,
        room_generation=created.session.room_generation,
        runtime_revision=created.session.runtime_revision,
        session_expires_at=created.session.expires_at,
        controller_epoch=created.controller.epoch,
        controller_lease_expires_at=created.controller.lease_expires_at,
    )


def _actor_response(actor: PresenterActor) -> PresenterSessionResponse:
    return PresenterSessionResponse(
        tenant_slug=actor.tenant_slug,
        room_slug=actor.room_slug,
        room_generation=actor.room_generation,
        runtime_revision=actor.runtime_revision,
        session_expires_at=actor.session_expires_at,
        controller_epoch=actor.controller_epoch,
        controller_lease_expires_at=actor.controller_lease_expires_at,
    )


def _call_response(record: CallRecord) -> PresenterCallResponse:
    if (
        record.owner_kind != "presenter"
        or record.presenter_session_id is None
        or record.caller_session_id is not None
        or record.agent_session_id is not None
        or record.offer_expires_at is not None
        or record.accepted_at is None
    ):
        raise PresenterError(
            503,
            "LIFECYCLE_STATE_CONFLICT",
            "The call state is inconsistent. Retry the action.",
        )
    return PresenterCallResponse(
        call_id=record.id,
        modality=record.modality,
        audio_transport=record.effective_audio_transport,
        state=record.state,
        created_at=record.created_at,
        updated_at=record.updated_at,
        accepted_at=record.accepted_at,
        active_at=record.active_at,
        ended_at=record.ended_at,
        failure_code=record.failure_code,
    )


def _presenter_error(error: CallLifecycleError) -> PresenterError:
    return PresenterError(
        error.status_code,
        error.code,
        error.message,
        retry_after_seconds=error.retry_after_seconds,
    )


def _validate_presenter_call_graph(
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
) -> None:
    _validate_service_graph(presenter_service)
    presenter = presenter_service.settings
    calls = call_service.settings
    repository = presenter_service.repository
    if (
        type(call_service) is not CallLifecycleService
        or type(call_service.repository) is not CallLifecycleRepository
        or call_service.presenter_repository is not repository
        or call_service.repository.backend is not repository.backend
        or calls.namespace != presenter.namespace
        or calls.room_slug != presenter.room_slug
        or calls.room_generation != presenter.room_generation
    ):
        raise ValueError("presenter call routes require the exact presenter call graph")


def _validate_presenter_event_graph(
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
    event_log_factory: EventLogFactory,
) -> None:
    """Reject event delivery assembled from a sibling runtime graph."""

    _validate_presenter_call_graph(presenter_service, call_service)
    if (
        type(event_log_factory) is not EventLogFactory
        or type(event_log_factory.broadcaster) is not CallEventBroadcaster
        or event_log_factory.document_backend is not presenter_service.repository.backend
        or event_log_factory.document_backend is not call_service.repository.backend
        or event_log_factory._storage.namespace != presenter_service.settings.namespace
        or event_log_factory._document_events is not True
    ):
        raise ValueError("presenter event routes require the exact presenter event graph")


def _validate_presenter_message_graph(
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
    message_service: PresenterMessageService,
    event_log_factory: EventLogFactory,
) -> None:
    """Reject message dispatch assembled from a sibling or partial runtime."""

    _validate_presenter_event_graph(presenter_service, call_service, event_log_factory)
    repository = message_service.repository
    if (
        type(message_service) is not PresenterMessageService
        or type(repository) is not PresenterMessageRepository
        or type(message_service.provider) is not DialogflowProviderLifecycleAdapter
        or repository._backend is not presenter_service.repository.backend
        or repository._backend is not call_service.repository.backend
        or repository._calls is not call_service.repository
        or repository._presenters is not presenter_service.repository
        or repository._namespace != presenter_service.settings.namespace
        or message_service.provider is not call_service.provider_lifecycle
        or message_service.authority is not call_service
        or message_service.publisher is not event_log_factory.broadcaster
    ):
        raise ValueError("presenter message routes require the exact presenter message graph")


def _validate_allowed_modalities(allowed_modalities: frozenset[str]) -> frozenset[CallModality]:
    if not isinstance(allowed_modalities, frozenset) or not allowed_modalities <= {"chat", "voice"}:
        raise ValueError("presenter call routes require configured feature modalities")
    configured: set[CallModality] = set()
    if "chat" in allowed_modalities:
        configured.add("chat")
    if "voice" in allowed_modalities:
        configured.add("voice")
    return frozenset(configured)


def build_presenter_router(
    service: PresenterService,
    *,
    allowed_origin: str,
) -> APIRouter:
    """Build but do not register the purpose-separated presenter boundary."""

    _validate_service_graph(service)
    _validate_allowed_origin(allowed_origin, policy=service.cookie_policy)
    policy = service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter",
        tags=["presenter-session"],
        route_class=_presenter_route_class(allowed_origin),
    )

    @router.get(
        "/browser",
        status_code=204,
        responses={403: {"model": PresenterErrorResponse}},
    )
    def prime_browser(request: Request) -> Response:
        primed = service.prime_browser_cookie(request.cookies.get(policy.browser_name))
        response = Response(status_code=204)
        if primed.cookie is not None:
            _set_cookie(
                response,
                policy=policy,
                name=policy.browser_name,
                value=primed.cookie.value,
                max_age=service.settings.browser_cookie_lifetime_seconds,
            )
        return response

    @router.post(
        "/session",
        status_code=201,
        response_model=PresenterSessionResponse,
        responses={
            **{
                code: {"model": PresenterErrorResponse}
                for code in (400, 403, 409, 413, 422, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    def create_session(
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
    ) -> PresenterSessionResponse:
        created = service.create_session(
            request.cookies.get(policy.browser_name),
            controller_id=controller_id,
        )
        _set_cookie(
            response,
            policy=policy,
            name=policy.session_name,
            value=created.cookie.value,
            max_age=max(1, int((created.session.expires_at - service.clock()).total_seconds())),
        )
        return _created_response(created)

    @router.post(
        "/session/recover",
        response_model=PresenterSessionResponse,
        responses={code: {"model": PresenterErrorResponse} for code in (400, 403, 404, 413, 422, 503)},
    )
    def recover_session(request: Request, response: Response) -> PresenterSessionResponse:
        recovered = service.recover_session(request.cookies.get(policy.browser_name))
        _set_cookie(
            response,
            policy=policy,
            name=policy.session_name,
            value=recovered.cookie.value,
            max_age=max(1, int((recovered.session.expires_at - service.clock()).total_seconds())),
        )
        return _created_response(recovered)

    @router.get(
        "/session",
        response_model=PresenterSessionResponse,
        responses={code: {"model": PresenterErrorResponse} for code in (401, 403, 404, 409, 422, 503)},
    )
    def current_session(
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterSessionResponse:
        actor = service.require_controller(
            request.cookies.get(policy.session_name),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        return _actor_response(actor)

    @router.put(
        "/session/controller",
        response_model=PresenterControllerResponse,
        responses={code: {"model": PresenterErrorResponse} for code in (401, 403, 404, 409, 413, 422, 503)},
    )
    def claim_controller(
        body: PresenterControllerRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
    ) -> PresenterControllerResponse:
        lease = service.claim_controller(
            request.cookies.get(policy.session_name),
            controller_id=controller_id,
            take_over=body.take_over,
        )
        return PresenterControllerResponse(
            epoch=lease.epoch,
            lease_expires_at=lease.lease_expires_at,
        )

    @router.delete(
        "/session",
        status_code=204,
        responses={code: {"model": PresenterErrorResponse} for code in (401, 403, 404, 409, 413, 422, 503)},
    )
    def revoke_session(
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> Response:
        service.revoke_session(
            request.cookies.get(policy.session_name),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        response = Response(status_code=204)
        _delete_cookie(response, policy=policy, name=policy.session_name)
        _delete_cookie(response, policy=policy, name=policy.browser_name)
        return response

    return router


def build_presenter_call_router(
    presenter_service: PresenterService,
    *,
    call_service: CallLifecycleService,
    allowed_origin: str,
    allowed_modalities: frozenset[str],
    allowed_transports: frozenset[CallAudioTransport] | None = None,
) -> APIRouter:
    """Build protected presenter call actions against the composed runtime graph."""

    _validate_presenter_call_graph(presenter_service, call_service)
    _validate_allowed_origin(allowed_origin, policy=presenter_service.cookie_policy)
    modalities = _validate_allowed_modalities(allowed_modalities)
    transports = (
        allowed_transports
        if allowed_transports is not None
        else frozenset({"browser_microphone"})
    )
    policy = presenter_service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter",
        tags=["presenter-calls"],
        route_class=_presenter_route_class(allowed_origin),
    )

    def actor(request: Request, *, controller_id: str, controller_epoch: int) -> PresenterActor:
        return presenter_service.require_controller(
            request.cookies.get(policy.session_name),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    def lifecycle_error(error: CallLifecycleError) -> None:
        raise _presenter_error(error) from None

    @router.get(
        "/calls/current",
        response_model=PresenterCallResponse,
        responses={
            204: {"description": "No presenter call currently owns the room."},
            **{
                code: {"model": PresenterErrorResponse}
                for code in (401, 403, 404, 409, 422, 503)
            },
        },
    )
    def current_call(
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterCallResponse | Response:
        presenter = actor(
            request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        try:
            record = call_service.get_current_presenter_call(presenter)
        except CallLifecycleError as error:
            lifecycle_error(error)
        if record is None:
            return Response(status_code=204)
        return _call_response(record)

    @router.post(
        "/calls",
        status_code=201,
        response_model=PresenterCallResponse,
        responses={
            200: {"model": PresenterCallResponse},
            **{
                code: {"model": PresenterErrorResponse}
                for code in (401, 403, 404, 409, 413, 422, 500, 502, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    def start_call(
        body: PresenterStartCallRequest,
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterCallResponse:
        presenter = actor(
            request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        if body.modality not in modalities:
            raise PresenterError(
                409,
                "PRESENTER_MODALITY_DISABLED",
                "This call modality is not enabled.",
            )
        if body.audio_transport not in transports:
            raise PresenterError(
                409,
                "PRESENTER_TRANSPORT_DISABLED",
                "This audio transport is not enabled.",
            )
        try:
            result = call_service.start_presenter_call(
                presenter,
                modality=body.modality,
                idempotency_key=body.idempotency_key,
                audio_transport=body.audio_transport,
            )
        except CallLifecycleError as error:
            lifecycle_error(error)
        response.status_code = 201 if result.created else 200
        return _call_response(result.call)

    @router.get(
        "/calls/{call_id}",
        response_model=PresenterCallResponse,
        responses={
            code: {"model": PresenterErrorResponse}
            for code in (401, 403, 404, 409, 422, 503)
        },
    )
    def get_call(
        call_id: str,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterCallResponse:
        presenter = actor(
            request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        try:
            record = call_service.get_presenter_call(presenter, call_id=call_id)
        except CallLifecycleError as error:
            lifecycle_error(error)
        return _call_response(record)

    def terminal_action(
        action: str,
        *,
        call_id: str,
        body: PresenterCallActionRequest,
        request: Request,
        controller_id: str,
        controller_epoch: int,
    ) -> PresenterCallResponse:
        presenter = actor(
            request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        try:
            if action == "end":
                record = call_service.end_presenter_call(
                    presenter,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
            else:
                record = call_service.reset_presenter_call(
                    presenter,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
        except CallLifecycleError as error:
            lifecycle_error(error)
        except Exception:
            raise PresenterError(
                500,
                "CALL_INTERNAL_ERROR",
                "The call action could not be completed.",
            ) from None
        return _call_response(record)

    @router.post(
        "/calls/{call_id}/end",
        response_model=PresenterCallResponse,
        responses={
            code: {"model": PresenterErrorResponse}
            for code in (401, 403, 404, 409, 413, 422, 500, 503)
        },
    )
    def end_call(
        call_id: str,
        body: PresenterCallActionRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterCallResponse:
        return terminal_action(
            "end",
            call_id=call_id,
            body=body,
            request=request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    @router.post(
        "/calls/{call_id}/reset",
        response_model=PresenterCallResponse,
        responses={
            code: {"model": PresenterErrorResponse}
            for code in (401, 403, 404, 409, 413, 422, 500, 503)
        },
    )
    def reset_call(
        call_id: str,
        body: PresenterCallActionRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> PresenterCallResponse:
        return terminal_action(
            "reset",
            call_id=call_id,
            body=body,
            request=request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    return router


def build_presenter_message_router(
    presenter_service: PresenterService,
    *,
    call_service: CallLifecycleService,
    message_service: PresenterMessageService,
    event_log_factory: EventLogFactory,
    allowed_origin: str,
) -> APIRouter:
    """Build protected, presenter-owned human transcript mutation routes."""

    _validate_presenter_message_graph(
        presenter_service,
        call_service,
        message_service,
        event_log_factory,
    )
    _validate_allowed_origin(allowed_origin, policy=presenter_service.cookie_policy)
    policy = presenter_service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter",
        tags=["presenter-messages"],
        route_class=_presenter_route_class(
            allowed_origin,
            max_request_bytes=_MAX_PRESENTER_MESSAGE_REQUEST_BYTES,
        ),
    )

    @router.post(
        "/calls/{call_id}/messages",
        status_code=201,
        response_model=CompanionEvent,
        responses={
            200: {"model": CompanionEvent, "description": "Exact idempotent retry."},
            **{
                code: {"model": PresenterErrorResponse}
                for code in (401, 403, 404, 409, 413, 422, 500, 502, 503)
            },
            429: _RATE_LIMIT_RESPONSE,
        },
    )
    def send_message(
        call_id: str,
        body: PresenterMessageRequest,
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
    ) -> CompanionEvent:
        try:
            actor = presenter_service.require_controller(
                request.cookies.get(policy.session_name),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
            result = message_service.send(actor, call_id=call_id, request=body)
        except PresenterError:
            raise
        except CallLifecycleError as error:
            raise _presenter_error(error) from None
        except Exception:
            raise PresenterError(
                500,
                "PRESENTER_MESSAGE_INTERNAL_ERROR",
                "The presenter message could not be processed.",
            ) from None
        response.status_code = 201 if result.created else 200
        return result.event

    return router


def build_presenter_event_router(
    presenter_service: PresenterService,
    *,
    call_service: CallLifecycleService,
    event_log_factory: EventLogFactory,
    allowed_origin: str,
) -> APIRouter:
    """Build protected presenter replay and live event delivery."""

    _validate_presenter_event_graph(presenter_service, call_service, event_log_factory)
    _validate_allowed_origin(allowed_origin, policy=presenter_service.cookie_policy)
    policy = presenter_service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter",
        tags=["presenter-events"],
        route_class=_presenter_route_class(allowed_origin),
    )

    def authority(
        request: Request,
        *,
        call_id: str,
        controller_id: str,
        controller_epoch: int,
    ) -> PresenterCallStreamAuthority:
        return PresenterCallStreamAuthority(
            presenter_service=presenter_service,
            call_service=call_service,
            session_cookie=request.cookies.get(policy.session_name, ""),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            call_id=call_id,
        )

    @router.get(
        "/calls/{call_id}/events",
        response_model=EventReplayResponse,
        responses={
            code: {"model": PresenterErrorResponse}
            for code in (401, 403, 404, 409, 422, 503)
        },
    )
    def replay_events(
        call_id: str,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
        after_sequence: int = Query(default=0, alias="afterSequence", ge=0),
        limit: int = Query(default=200, ge=1, le=200),
    ) -> EventReplayResponse:
        guard = authority(
            request,
            call_id=call_id,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        try:
            guard.require_call(allow_post_call=True)
            page = replay_visible_page(
                event_log_factory(call_id),
                after_sequence=after_sequence,
                limit=limit,
                grant=StreamGrant(audience="agent"),
            )
        except CallLifecycleError as error:
            raise _presenter_error(error) from None
        except EventReplayGap:
            raise PresenterError(
                409,
                "EVENT_REPLAY_GAP",
                "Replay the latest conversation events before continuing.",
            ) from None
        except ValueError:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_REQUEST",
                "The presenter request is invalid.",
            ) from None
        return EventReplayResponse(
            conversation_id=call_id,
            events=[record.envelope for record in page.records],
            latest_sequence=page.latest_sequence,
            next_sequence=page.next_sequence,
            replay_complete=page.replay_complete,
        )

    @router.get(
        "/calls/{call_id}/events/stream",
        response_class=StreamingResponse,
        response_model=None,
        responses={
            code: {"model": PresenterErrorResponse}
            for code in (401, 403, 404, 409, 422, 503)
        },
    )
    async def stream_events(
        call_id: str,
        request: Request,
        controller_id: str = Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Presenter-Controller-Epoch", ge=1),
        after_sequence: int = Query(default=0, alias="afterSequence", ge=0),
    ) -> Response:
        guard = authority(
            request,
            call_id=call_id,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )
        try:
            # Preserve typed initial HTTP failures before StreamingResponse
            # commits a 200; open_event_stream immediately rechecks to close
            # the authorization-to-subscription race.
            guard.require_call()
            frames = await open_event_stream(
                event_log_factory(call_id),
                after_sequence=after_sequence,
                authority=guard,
            )
        except CallLifecycleError as error:
            raise _presenter_error(error) from None
        except StreamAccessRevoked:
            raise PresenterError(
                403,
                "PRESENTER_EVENT_ACCESS_REVOKED",
                "Presenter event access was revoked.",
            ) from None
        except EventReplayGap:
            raise PresenterError(
                409,
                "EVENT_REPLAY_GAP",
                "Replay the latest conversation events before continuing.",
            ) from None
        except ValueError:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_REQUEST",
                "The presenter request is invalid.",
            ) from None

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

    return router


# Public seam for sibling presenter-scoped surfaces (e.g. telephony's phone
# control router): same origin check, body bound, and error envelope.
presenter_error_response = _error_response
presenter_route_class = _presenter_route_class

__all__ = [
    "build_presenter_call_router",
    "build_presenter_event_router",
    "build_presenter_message_router",
    "build_presenter_router",
    "presenter_error_response",
    "presenter_route_class",
]
