"""Console session authority and shared route plumbing for the UIM surface.

The pilot authorized the connector against its portal session record. The
console's equivalent is the room's agent-side authority: a paired Agent
session with a live controller lease, or an admitted presenter session. Both
resolve through the already-composed access/presenter services — no browser
input manufactures them.
"""

from __future__ import annotations

import logging
import re
import secrets
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from companion_gateway.access.models import ErrorDetail, ErrorResponse
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.models import CallLifecycleError
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.presenter.models import PresenterError
from companion_gateway.presenter.service import PresenterService

LOG = logging.getLogger(__name__)

_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_MAX_UIM_BODY_BYTES = 256 * 1024
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})
_PAIRED_CONTROLLER_ID = "X-Pilot-Controller-ID"
_PAIRED_CONTROLLER_EPOCH = "X-Pilot-Controller-Epoch"
_PRESENTER_CONTROLLER_ID = "X-Presenter-Controller-ID"
_PRESENTER_CONTROLLER_EPOCH = "X-Presenter-Controller-Epoch"


class UimError(RuntimeError):
    """A stable, redacted UIM-surface failure on the console error envelope."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


def _correlation_id(request: Request) -> str:
    existing = getattr(request.state, "correlation_id", None)
    if isinstance(existing, str) and _SAFE_CORRELATION_ID.fullmatch(existing):
        return existing
    supplied = request.headers.get("X-Correlation-ID")
    if supplied is not None and _SAFE_CORRELATION_ID.fullmatch(supplied):
        return supplied
    return secrets.token_hex(12)


def _error_response(request: Request, error: UimError) -> JSONResponse:
    correlation_id = _correlation_id(request)
    body = ErrorResponse(
        error=ErrorDetail(
            code=error.code,
            correlation_id=correlation_id,
            message=error.message,
        )
    )
    return JSONResponse(
        status_code=error.status_code,
        content=body.model_dump(mode="json", by_alias=True),
        headers={"Cache-Control": "no-store", "X-Correlation-ID": correlation_id},
    )


async def _buffer_bounded_body(request: Request) -> None:
    """Bound a proxied module body before it is read or forwarded."""

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError:
            raise UimError(422, "INVALID_REQUEST", "The request is invalid.") from None
        if content_length < 0:
            raise UimError(422, "INVALID_REQUEST", "The request is invalid.")
        if content_length > _MAX_UIM_BODY_BYTES:
            raise UimError(413, "UIM_REQUEST_TOO_LARGE", "The request is too large.")

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_UIM_BODY_BYTES:
            raise UimError(413, "UIM_REQUEST_TOO_LARGE", "The request is too large.")
        body.extend(chunk)
    request._body = bytes(body)


class UimRoute(APIRoute):
    """Keep UIM failures on the shared console error envelope."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                if request.method in _BODY_METHODS:
                    await _buffer_bounded_body(request)
                response = await route_handler(request)
            except UimError as error:
                response = _error_response(request, error)
            except RequestValidationError:
                response = _error_response(
                    request,
                    UimError(422, "INVALID_REQUEST", "The request is invalid."),
                )
            response.headers["Cache-Control"] = "no-store"
            response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
            return response

        return handler


class UimSessionAuthority:
    """Resolve the agent-side session that minted a UIM request.

    A paired-session cookie resolves through the call access adapter with a
    live controller lease and the Agent role; a presenter-session cookie
    resolves through the presenter service (admission included). The returned
    identity becomes the notifier token's ``sub`` claim.
    """

    def __init__(
        self,
        *,
        access_adapter: AccessCallAdapter | None,
        presenter_service: PresenterService | None,
    ) -> None:
        self._access = access_adapter
        self._presenter = presenter_service

    def require_session(self, request: Request) -> str:
        """Return the authorized session identity or fail closed."""

        now = datetime.now(UTC)
        if self._access is not None:
            cookie = request.cookies.get(self._access.session_cookie_name)
            if cookie:
                return self._require_paired_agent(cookie, request, now)
        if self._presenter is not None:
            cookie = request.cookies.get(self._presenter.cookie_policy.session_name)
            if cookie:
                return self._require_presenter(cookie, request, now)
        raise UimError(401, "UIM_SESSION_REQUIRED", "Join the room as the Agent or presenter first.")

    def _require_paired_agent(self, cookie: str, request: Request, now: datetime) -> str:
        assert self._access is not None
        controller_id = request.headers.get(_PAIRED_CONTROLLER_ID, "")
        raw_epoch = request.headers.get(_PAIRED_CONTROLLER_EPOCH, "")
        try:
            epoch = int(raw_epoch)
        except ValueError:
            epoch = 0
        if not controller_id or epoch < 1:
            raise UimError(401, "UIM_SESSION_REQUIRED", "Controller authority is required.")
        try:
            actor = self._access.require_actor(
                cookie,
                controller_id=controller_id,
                controller_epoch=epoch,
                expected_role="agent",
                now=now,
            )
        except CallLifecycleError as error:
            raise UimError(error.status_code, error.code, error.message) from None
        return actor.session_id

    def _require_presenter(self, cookie: str, request: Request, now: datetime) -> str:
        del now
        assert self._presenter is not None
        controller_id = request.headers.get(_PRESENTER_CONTROLLER_ID, "")
        raw_epoch = request.headers.get(_PRESENTER_CONTROLLER_EPOCH, "")
        try:
            epoch = int(raw_epoch)
        except ValueError:
            epoch = 0
        if not controller_id or epoch < 1:
            raise UimError(401, "UIM_SESSION_REQUIRED", "Controller authority is required.")
        try:
            actor = self._presenter.require_controller(
                cookie,
                controller_id=controller_id,
                controller_epoch=epoch,
            )
        except PresenterError as error:
            raise UimError(error.status_code, error.code, error.message) from None
        return actor.presenter_session_id


def bound_conversation_lookup(repository: CallLifecycleRepository) -> Callable[[], str | None]:
    """Read the room's current bound provider conversation, failing closed.

    The notifier's room authorization and the proxy's conversation scoping
    both key off this one lookup — the call's durable provider binding, never
    a request-supplied name.
    """

    def lookup() -> str | None:
        try:
            call = repository.current_call()
        except Exception:
            LOG.warning("UIM bound-conversation lookup failed", exc_info=True)
            return None
        if call is None or call.provider_binding is None:
            return None
        return call.provider_binding.conversation_name

    return lookup


__all__ = [
    "UimError",
    "UimRoute",
    "UimSessionAuthority",
    "bound_conversation_lookup",
]
