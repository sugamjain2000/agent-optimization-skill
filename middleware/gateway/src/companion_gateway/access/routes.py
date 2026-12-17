"""Composable FastAPI routes for one-room browser access."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import APIRouter, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import (
    ControllerRequest,
    ControllerResponse,
    ErrorDetail,
    ErrorResponse,
    PublicAccessResponse,
    PublicRoomsResponse,
    SessionCreateRequest,
    SessionResponse,
)
from companion_gateway.access.service import AccessService
from companion_gateway.access.tenant import (
    TenantAuthService,
    is_tenant_mode,
    resolve_authenticated_user,
)

_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_MAX_ACCESS_BODY_BYTES = 4 * 1024
_BODY_METHODS = frozenset({"POST", "PUT"})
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


def _error_response(request: Request, error: AccessError) -> JSONResponse:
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
    content = body.model_dump(mode="json", by_alias=True)
    if error.code.startswith("TENANT_"):
        content["code"] = error.code
        content["message"] = error.message
        content["detail"] = {"code": error.code, "message": error.message}
    return JSONResponse(
        status_code=error.status_code,
        content=content,
        headers=headers,
    )


def _set_cookie(
    response: Response,
    *,
    name: str,
    value: str,
    secure: bool,
    max_age: int,
) -> None:
    response.set_cookie(
        key=name,
        value=value,
        secure=secure,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=max_age,
    )


def _delete_cookie(response: Response, *, name: str, secure: bool) -> None:
    response.delete_cookie(
        key=name,
        secure=secure,
        httponly=True,
        samesite="lax",
        path="/",
    )


class _AccessRoute(APIRoute):
    """Keep validation failures on the access API's stable error envelope."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                if request.method in _BODY_METHODS:
                    await _buffer_bounded_access_body(request)
                response = await route_handler(request)
            except AccessError as error:
                response = _error_response(request, error)
            except RequestValidationError:
                response = _error_response(
                    request,
                    AccessError(422, "INVALID_REQUEST", "The request is invalid."),
                )
            response.headers["Cache-Control"] = "no-store"
            response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
            return response

        return handler


async def _buffer_bounded_access_body(request: Request) -> None:
    """Bound access JSON before FastAPI allocates or validates its models."""

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError:
            raise AccessError(422, "INVALID_REQUEST", "The request is invalid.") from None
        if content_length < 0:
            raise AccessError(422, "INVALID_REQUEST", "The request is invalid.")
        if content_length > _MAX_ACCESS_BODY_BYTES:
            raise AccessError(
                413,
                "ACCESS_REQUEST_TOO_LARGE",
                "The access request is too large.",
            )

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_ACCESS_BODY_BYTES:
            raise AccessError(
                413,
                "ACCESS_REQUEST_TOO_LARGE",
                "The access request is too large.",
            )
        body.extend(chunk)
    request._body = bytes(body)


def build_access_router(
    service: AccessService,
    *,
    tenant_service: TenantAuthService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", tags=["room-access"], route_class=_AccessRoute)

    @router.get(
        "/tenants/{tenant_slug}/public",
        response_model=PublicAccessResponse,
        responses={404: {"model": ErrorResponse}},
    )
    def public_access(
        tenant_slug: str,
        request: Request,
        response: Response,
    ) -> PublicAccessResponse | JSONResponse:
        try:
            result = service.public_access(tenant_slug)
            primed = service.prime_browser_cookie(request.cookies.get(service.cookie_policy.browser_name))
        except AccessError as error:
            return _error_response(request, error)
        if primed.cookie is not None:
            _set_cookie(
                response,
                name=service.cookie_policy.browser_name,
                value=primed.cookie.value,
                secure=service.cookie_policy.secure,
                max_age=service.settings.browser_cookie_lifetime_seconds,
            )
        return result

    @router.get(
        "/tenants/{tenant_slug}/instances",
        response_model=PublicRoomsResponse,
        responses={404: {"model": ErrorResponse}},
    )
    def public_rooms(tenant_slug: str, request: Request) -> PublicRoomsResponse | JSONResponse:
        try:
            return service.public_rooms(tenant_slug)
        except AccessError as error:
            return _error_response(request, error)

    @router.post(
        "/sessions",
        status_code=201,
        response_model=SessionResponse,
        responses={
            400: {"model": ErrorResponse},
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            413: {"model": ErrorResponse},
            429: _RATE_LIMIT_RESPONSE,
            503: {"model": ErrorResponse},
        },
    )
    def create_session(
        body: SessionCreateRequest,
        request: Request,
        response: Response,
        idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=128),
    ) -> SessionResponse | JSONResponse:
        active_tenant_service = tenant_service or getattr(request.app.state, "tenant_service", None)
        user = resolve_authenticated_user(
            request,
            active_tenant_service,
            tenant_id=body.tenant_slug,
        )
        if is_tenant_mode() and user is None:
            return _error_response(
                request,
                AccessError(
                    401,
                    "TENANT_AUTH_REQUIRED",
                    "Authentication is required to claim a room seat.",
                ),
            )
        if user is not None and user.role == "caller" and body.role == "agent":
            return _error_response(
                request,
                AccessError(
                    403,
                    "TENANT_ROLE_FORBIDDEN",
                    "Caller role is only permitted to claim the caller seat.",
                ),
            )
        try:
            created = service.create_session(
                request=body,
                browser_cookie=request.cookies.get(service.cookie_policy.browser_name),
                idempotency_key=idempotency_key,
                user_email=user.email if user is not None else None,
                tenant_role=user.role if user is not None else None,
            )
        except AccessError as error:
            return _error_response(request, error)
        _set_cookie(
            response,
            name=service.cookie_policy.session_name,
            value=created.cookie.value,
            secure=service.cookie_policy.secure,
            max_age=max(1, int((created.session.expires_at - service.clock()).total_seconds())),
        )
        return created.response

    @router.get(
        "/session",
        response_model=SessionResponse,
        responses={401: {"model": ErrorResponse}, 404: {"model": ErrorResponse}},
    )
    def current_session(
        request: Request,
        controller_id: str | None = Header(
            default=None,
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
        ),
    ) -> SessionResponse | JSONResponse:
        try:
            return service.current_session(
                request.cookies.get(service.cookie_policy.session_name),
                controller_id=controller_id,
            )
        except AccessError as error:
            return _error_response(request, error)

    @router.post(
        "/session/recover",
        response_model=SessionResponse,
        responses={
            400: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            413: {"model": ErrorResponse},
        },
    )
    def recover_session(request: Request, response: Response) -> SessionResponse | JSONResponse:
        try:
            recovered = service.recover_session(request.cookies.get(service.cookie_policy.browser_name))
        except AccessError as error:
            return _error_response(request, error)
        _set_cookie(
            response,
            name=service.cookie_policy.session_name,
            value=recovered.cookie.value,
            secure=service.cookie_policy.secure,
            max_age=max(1, int((recovered.session.expires_at - service.clock()).total_seconds())),
        )
        return recovered.response

    @router.put(
        "/session/controller",
        response_model=ControllerResponse,
        responses={
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            413: {"model": ErrorResponse},
        },
    )
    def claim_controller(body: ControllerRequest, request: Request) -> ControllerResponse | JSONResponse:
        try:
            lease = service.claim_controller(
                request.cookies.get(service.cookie_policy.session_name),
                controller_id=body.controller_id,
                take_over=body.take_over,
            )
        except AccessError as error:
            return _error_response(request, error)
        return ControllerResponse(epoch=lease.epoch, lease_expires_at=lease.lease_expires_at)

    @router.delete(
        "/session/controller",
        response_model=ControllerResponse,
        responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}},
    )
    def release_controller(
        request: Request,
        controller_id: str = Header(alias="X-Pilot-Controller-ID", min_length=8, max_length=128),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> ControllerResponse | JSONResponse:
        try:
            lease = service.release_controller(
                request.cookies.get(service.cookie_policy.session_name),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
        except AccessError as error:
            return _error_response(request, error)
        return ControllerResponse(epoch=lease.epoch, lease_expires_at=lease.lease_expires_at)

    @router.delete(
        "/session",
        status_code=204,
        responses={
            401: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
        },
    )
    def end_session(
        request: Request,
        controller_id: str = Header(alias="X-Pilot-Controller-ID", min_length=8, max_length=128),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> Response:
        try:
            service.end_session(
                request.cookies.get(service.cookie_policy.session_name),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
        except AccessError as error:
            return _error_response(request, error)
        response = Response(status_code=204)
        _delete_cookie(
            response,
            name=service.cookie_policy.session_name,
            secure=service.cookie_policy.secure,
        )
        return response

    return router
