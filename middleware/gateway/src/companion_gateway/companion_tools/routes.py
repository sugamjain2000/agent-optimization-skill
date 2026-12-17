"""Composable, OIDC-gated routes for the companion's tool operations (REQ-C3).

Ports ``optum-financial-aa-pilot/backend/companion_tools/routes.py``'s eight
POST routes. Unlike the pilot's CURRENT routes (that pilot dropped OIDC in
commit ``34e7f06`` once its companion moved to an internal-ingress-only
transport), this console's tool endpoints are reached from CES over a public
tunnel — see ``docs/specs/live-portal-spec.md``'s "dev ingress, as built" — so
every route here verifies a Google OIDC identity token from the configured
CES service agent first.

The router is built from already-composed services, not FastAPI
``Depends``-resolved ones.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError

from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.models import (
    CompanionToolError,
    DuplicateCaseResult,
    FindDuplicateCasesRequest,
    IdentityProbeResponse,
    MemberContextRequest,
    MemberContextResult,
    OrderNewCardPreview,
    OrderNewCardRequest,
)
from companion_gateway.companion_tools.service import CompanionToolService

_SessionIdHeader = Annotated[
    str | None,
    Header(alias="X-CES-Session-Id", min_length=5, max_length=512),
]
_SessionIdQuery = Annotated[str | None, Query(alias="session_id", min_length=5, max_length=512)]


def _missing_session_id() -> RequestValidationError:
    return RequestValidationError(
        [
            {
                "type": "missing",
                "loc": ("header", "X-CES-Session-Id"),
                "msg": "Provide the session id via the X-CES-Session-Id header "
                "or the session_id query parameter.",
            }
        ]
    )


def _resolve_session_id(header: str | None, query: str | None) -> str:
    """The session id resolves from the header or the query parameter.

    CES's sandboxed Python tools call this BFF over plain HTTP through a
    bridge that cannot rely on custom-header support, so the id is also
    accepted as ``?session_id=<context.session_id>``. The header wins when
    both are present; both absent is a 422.
    """
    resolved = header or query
    if resolved is None:
        raise _missing_session_id()
    return resolved


def _http_error(error: CompanionToolError) -> HTTPException:
    return HTTPException(status_code=error.status_code, detail={"code": error.code, "message": error.message})


def build_companion_tools_router(
    service: CompanionToolService,
    *,
    authenticator: CompanionToolAuthenticator,
) -> APIRouter:
    """Build routes without registering or constructing downstream runtime state."""

    router = APIRouter(prefix="/api/v1/companion-tools", tags=["companion-tools"])

    async def _authorize(authorization: str | None, http_request: Request) -> None:
        # CES mints the ID token's audience per operation (server URL + path),
        # so the route's own request path is part of what we verify.
        try:
            await asyncio.to_thread(
                authenticator.verify, authorization, operation_path=http_request.url.path
            )
        except CompanionToolError as error:
            raise _http_error(error) from None

    @router.post(
        "/identity-probe",
        operation_id="probe_companion_identity",
        response_model=IdentityProbeResponse,
    )
    async def identity_probe(
        http_request: Request,
        session_id: _SessionIdHeader = None,
        session_id_query: _SessionIdQuery = None,
        authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    ) -> IdentityProbeResponse:
        await _authorize(authorization, http_request)
        resolved = _resolve_session_id(session_id, session_id_query)
        try:
            return await asyncio.to_thread(service.identity_probe, resolved)
        except CompanionToolError as error:
            raise _http_error(error) from None

    @router.post(
        "/member-context",
        operation_id="get_member_context",
        response_model=MemberContextResult,
    )
    async def member_context(
        http_request: Request,
        request: MemberContextRequest,
        session_id: _SessionIdHeader = None,
        session_id_query: _SessionIdQuery = None,
        authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    ) -> MemberContextResult:
        await _authorize(authorization, http_request)
        resolved = _resolve_session_id(session_id, session_id_query)
        return await asyncio.to_thread(service.get_member_context, resolved, request)

    @router.post(
        "/find-duplicate-cases",
        operation_id="find_duplicate_cases",
        response_model=DuplicateCaseResult,
    )
    async def find_duplicate_cases(
        http_request: Request,
        request: FindDuplicateCasesRequest,
        session_id: _SessionIdHeader = None,
        session_id_query: _SessionIdQuery = None,
        authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    ) -> DuplicateCaseResult:
        await _authorize(authorization, http_request)
        resolved = _resolve_session_id(session_id, session_id_query)
        return await asyncio.to_thread(service.find_duplicate_cases, resolved, request)

    @router.post(
        "/order-new-card",
        operation_id="order_new_card",
        response_model=OrderNewCardPreview,
    )
    async def order_new_card(
        http_request: Request,
        request: OrderNewCardRequest,
        session_id: _SessionIdHeader = None,
        session_id_query: _SessionIdQuery = None,
        authorization: Annotated[str | None, Header(alias="Authorization")] = None,
    ) -> OrderNewCardPreview:
        await _authorize(authorization, http_request)
        resolved = _resolve_session_id(session_id, session_id_query)
        try:
            return await asyncio.to_thread(service.order_new_card, resolved, request)
        except CompanionToolError as error:
            raise _http_error(error) from None

    return router
