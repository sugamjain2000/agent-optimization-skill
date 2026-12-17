"""Composable, no-store HTTP routes for paired call lifecycle actions."""

from __future__ import annotations

import re
import secrets
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime
from typing import Annotated, Any, Literal, cast

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import ErrorDetail, ErrorResponse
from companion_gateway.access.service import AccessService
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.messages import PairedMessageRequest, PairedMessageService
from companion_gateway.calls.models import (
    AgentPresenceRecord,
    CallLifecycleError,
    CallRecord,
    CallResponse,
    IdempotentCallRequest,
    PresenceChangeRequest,
    PresenceResponse,
    StartCallRequest,
)
from companion_gateway.calls.recording import CompanionRecordingV1
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import CompanionEvent, EventReplayResponse
from companion_gateway.events.stream import StreamGrant, replay_visible_page
from companion_gateway.runtime.store import REPLAY_PAGE_LIMIT, EventLog, EventReplayGap

_SAFE_CORRELATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_CONTROLLER_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]*$"
_MAX_CALL_REQUEST_BYTES = 64 * 1024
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


def _error_response(
    request: Request,
    error: AccessError | CallLifecycleError,
) -> JSONResponse:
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


class _CallRoute(APIRoute):
    """Redact validation details and stamp every response as private state."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                if request.method in {"POST", "PUT", "PATCH"}:
                    await _buffer_bounded_body(request)
                response = await route_handler(request)
            except CallLifecycleError as error:
                response = _error_response(request, error)
            except RequestValidationError:
                response = _error_response(
                    request,
                    CallLifecycleError(422, "INVALID_REQUEST", "The request is invalid."),
                )
            response.headers["Cache-Control"] = "no-store"
            response.headers.setdefault("X-Correlation-ID", _correlation_id(request))
            return response

        return handler


async def _buffer_bounded_body(request: Request) -> None:
    """Bound paired mutation JSON before FastAPI allocates request models."""

    raw_length = request.headers.get("content-length")
    if raw_length is not None:
        try:
            content_length = int(raw_length)
        except ValueError:
            raise CallLifecycleError(422, "INVALID_REQUEST", "The request is invalid.") from None
        if content_length < 0:
            raise CallLifecycleError(422, "INVALID_REQUEST", "The request is invalid.")
        if content_length > _MAX_CALL_REQUEST_BYTES:
            raise CallLifecycleError(
                413,
                "CALL_REQUEST_TOO_LARGE",
                "The call request is too large.",
            )

    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > _MAX_CALL_REQUEST_BYTES:
            raise CallLifecycleError(
                413,
                "CALL_REQUEST_TOO_LARGE",
                "The call request is too large.",
            )
        body.extend(chunk)
    request._body = bytes(body)


def _presence_response(record: AgentPresenceRecord) -> PresenceResponse:
    return PresenceResponse(
        state=record.state,
        available_since=record.available_since,
        lease_expires_at=record.lease_expires_at,
    )


def _call_response(record: CallRecord) -> CallResponse:
    if record.owner_kind != "paired" or record.offer_expires_at is None:
        raise CallLifecycleError(
            503,
            "CALL_STATE_CONFLICT",
            "The call state is inconsistent. Retry the action.",
        )
    return CallResponse(
        call_id=record.id,
        modality=record.modality,
        audio_transport=record.effective_audio_transport,
        state=record.state,
        offer_expires_at=record.offer_expires_at,
        created_at=record.created_at,
        updated_at=record.updated_at,
        accepted_at=record.accepted_at,
        active_at=record.active_at,
        ended_at=record.ended_at,
        failure_code=record.failure_code,
    )


def build_call_router(
    service: CallLifecycleService,
    *,
    access_service: AccessService,
    message_service: PairedMessageService | None = None,
    event_log_factory: EventLogFactory | None = None,
    selected_package_id: str | None = None,
) -> APIRouter:
    """Build routes without registering them or creating alternate authority."""

    trusted_adapter = service.access_authority
    if (
        type(trusted_adapter) is not AccessCallAdapter
        or trusted_adapter.service is not access_service
        or service.pair_binding is not trusted_adapter
    ):
        raise ValueError("call routes require one trusted access adapter")
    if message_service is not None and (
        type(message_service) is not PairedMessageService
        or message_service.authority is not service
        or message_service.provider is not service.provider_lifecycle
        or message_service.repository._calls is not service.repository
        or message_service.repository._backend is not service.repository.backend
    ):
        raise ValueError("message routes require the exact live call graph")
    if event_log_factory is not None and not selected_package_id:
        raise ValueError("the export route requires the selected package id")
    router = APIRouter(prefix="/api/v1", tags=["call-lifecycle"], route_class=_CallRoute)
    session_cookie_name = access_service.cookie_policy.session_name

    def session_cookie(request: Request) -> str:
        return request.cookies.get(session_cookie_name, "")

    @router.put(
        "/agent/presence",
        response_model=PresenceResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: _RATE_LIMIT_RESPONSE,
            503: {"model": ErrorResponse},
        },
    )
    def set_presence(
        body: PresenceChangeRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> PresenceResponse | JSONResponse:
        try:
            record = service.set_presence(
                session_cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                target_state=body.state,
                idempotency_key=body.idempotency_key,
            )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        return _presence_response(record)

    @router.post(
        "/agent/heartbeat",
        response_model=PresenceResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    def heartbeat(
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> PresenceResponse | JSONResponse:
        try:
            record = service.heartbeat_presence(
                session_cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        return _presence_response(record)

    @router.get(
        "/agent/offer",
        response_model=CallResponse,
        responses={
            204: {"description": "No offer is currently reserved for this Agent."},
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    def get_agent_offer(
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse | Response:
        try:
            record = service.get_current_agent_offer(
                session_cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
            )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        if record is None:
            return Response(status_code=204)
        return _call_response(record)

    @router.post(
        "/calls",
        status_code=201,
        response_model=CallResponse,
        responses={
            200: {"model": CallResponse},
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: _RATE_LIMIT_RESPONSE,
            503: {"model": ErrorResponse},
        },
    )
    def start_call(
        body: StartCallRequest,
        request: Request,
        response: Response,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
        try:
            result = service.start_call(
                session_cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                modality=body.modality,
                idempotency_key=body.idempotency_key,
            )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        response.status_code = 201 if result.created else 200
        return _call_response(result.call)

    @router.get(
        "/calls/{call_id}",
        response_model=CallResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
        },
    )
    def get_call(
        call_id: str,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
        try:
            record = service.get_assigned_call(
                session_cookie(request),
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                call_id=call_id,
            )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        return _call_response(record)

    if event_log_factory is not None:

        @router.get(
            "/calls/{call_id}/events",
            response_model=EventReplayResponse,
            responses={
                401: {"model": ErrorResponse},
                403: {"model": ErrorResponse},
                404: {"model": ErrorResponse},
                409: {"model": ErrorResponse},
                422: {"model": ErrorResponse},
            },
        )
        def replay_call_events(
            call_id: str,
            request: Request,
            controller_id: str = Header(
                alias="X-Pilot-Controller-ID",
                min_length=8,
                max_length=128,
                pattern=_CONTROLLER_PATTERN,
            ),
            controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
            after_sequence: Annotated[int, Query(alias="afterSequence", ge=0)] = 0,
            limit: Annotated[int, Query(ge=1, le=200)] = 200,
        ) -> EventReplayResponse | JSONResponse:
            try:
                actor, _call = service.require_assigned_participant(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                )
                page = replay_visible_page(
                    event_log_factory(call_id),
                    after_sequence=after_sequence,
                    limit=limit,
                    grant=StreamGrant(audience=actor.role),
                )
            except (AccessError, CallLifecycleError) as error:
                return _error_response(request, error)
            except EventReplayGap:
                return _error_response(
                    request,
                    CallLifecycleError(
                        409,
                        "EVENT_REPLAY_GAP",
                        "Replay the latest conversation events before continuing.",
                    ),
                )
            return EventReplayResponse(
                conversation_id=call_id,
                events=[record.envelope for record in page.records],
                latest_sequence=page.latest_sequence,
                next_sequence=page.next_sequence,
                replay_complete=page.replay_complete,
            )

        @router.get(
            "/calls/{call_id}/export",
            response_model=CompanionRecordingV1,
            responses={
                401: {"model": ErrorResponse},
                403: {"model": ErrorResponse},
                404: {"model": ErrorResponse},
                422: {"model": ErrorResponse},
            },
        )
        def export_call_recording(
            call_id: str,
            request: Request,
            controller_id: str = Header(
                alias="X-Pilot-Controller-ID",
                min_length=8,
                max_length=128,
                pattern=_CONTROLLER_PATTERN,
            ),
            controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
        ) -> CompanionRecordingV1 | JSONResponse:
            """Export one call's agent-visible events as a recording skeleton.

            Agent controller authority only — a caller seat is refused with
            ``AUTHORITY_DENIED`` (403) before the call is looked up. Allowed
            while the call is live or complete; the same G2 masking as the
            events/replay route applies, and ``checkpoints`` is always empty
            here — the author adds them offline before committing the file
            under ``demo-build/03-build/companion-replay/recordings/``.
            """

            try:
                service.require_assigned_agent(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                )
                log = event_log_factory(call_id)
                grant = StreamGrant(audience="agent")
                envelopes: list[CompanionEvent] = []
                after_sequence = 0
                while True:
                    page = replay_visible_page(
                        log,
                        after_sequence=after_sequence,
                        limit=REPLAY_PAGE_LIMIT,
                        grant=grant,
                    )
                    envelopes.extend(record.envelope for record in page.records)
                    if page.replay_complete:
                        break
                    after_sequence = page.next_sequence
            except (AccessError, CallLifecycleError) as error:
                return _error_response(request, error)
            except EventReplayGap:
                return _error_response(
                    request,
                    CallLifecycleError(
                        409,
                        "EVENT_REPLAY_GAP",
                        "Replay the latest conversation events before continuing.",
                    ),
                )
            return CompanionRecordingV1(
                package=cast(str, selected_package_id),
                golden=None,
                recorded_at=datetime.now(UTC),
                events=envelopes,
                checkpoints=[],
            )

    if message_service is not None:

        @router.post(
            "/calls/{call_id}/messages",
            status_code=201,
            response_model=CompanionEvent,
            responses={
                200: {"model": CompanionEvent},
                401: {"model": ErrorResponse},
                403: {"model": ErrorResponse},
                404: {"model": ErrorResponse},
                409: {"model": ErrorResponse},
                413: {"model": ErrorResponse},
                422: {"model": ErrorResponse},
                429: _RATE_LIMIT_RESPONSE,
                500: {"model": ErrorResponse},
                502: {"model": ErrorResponse},
                503: {"model": ErrorResponse},
            },
        )
        def send_message(
            call_id: str,
            body: PairedMessageRequest,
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
                result = message_service.send(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                    request=body,
                )
            except (AccessError, CallLifecycleError) as error:
                return _error_response(request, error)
            except Exception:
                return _error_response(
                    request,
                    CallLifecycleError(
                        500,
                        "MESSAGE_INTERNAL_ERROR",
                        "The message could not be completed.",
                    ),
                )
            response.status_code = 201 if result.created else 200
            return result.event

    def call_action(
        action: str,
        *,
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str,
        controller_epoch: int,
    ) -> CallResponse | JSONResponse:
        try:
            if action == "accept":
                record = service.accept_call(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
            else:
                record = service.decline_call(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        return _call_response(record)

    @router.post(
        "/calls/{call_id}/accept",
        response_model=CallResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: _RATE_LIMIT_RESPONSE,
            503: {"model": ErrorResponse},
        },
    )
    def accept_call(
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
        return call_action(
            "accept",
            call_id=call_id,
            body=body,
            request=request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    @router.post(
        "/calls/{call_id}/decline",
        response_model=CallResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            429: _RATE_LIMIT_RESPONSE,
            503: {"model": ErrorResponse},
        },
    )
    def decline_call(
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
        return call_action(
            "decline",
            call_id=call_id,
            body=body,
            request=request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    def terminal_action(
        action: Literal["end", "reset"],
        *,
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str,
        controller_epoch: int,
    ) -> CallResponse | JSONResponse:
        try:
            if action == "end":
                record = service.end_call(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
            else:
                record = service.reset_call(
                    session_cookie(request),
                    controller_id=controller_id,
                    controller_epoch=controller_epoch,
                    call_id=call_id,
                    idempotency_key=body.idempotency_key,
                )
        except (AccessError, CallLifecycleError) as error:
            return _error_response(request, error)
        except Exception:
            return _error_response(
                request,
                CallLifecycleError(
                    500,
                    "CALL_INTERNAL_ERROR",
                    "The call action could not be completed.",
                ),
            )
        return _call_response(record)

    @router.post(
        "/calls/{call_id}/end",
        response_model=CallResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )
    def end_call(
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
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
        response_model=CallResponse,
        responses={
            401: {"model": ErrorResponse},
            403: {"model": ErrorResponse},
            404: {"model": ErrorResponse},
            409: {"model": ErrorResponse},
            422: {"model": ErrorResponse},
            500: {"model": ErrorResponse},
        },
    )
    def reset_call(
        call_id: str,
        body: IdempotentCallRequest,
        request: Request,
        controller_id: str = Header(
            alias="X-Pilot-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=_CONTROLLER_PATTERN,
        ),
        controller_epoch: int = Header(alias="X-Pilot-Controller-Epoch", ge=1),
    ) -> CallResponse | JSONResponse:
        return terminal_action(
            "reset",
            call_id=call_id,
            body=body,
            request=request,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    return router


__all__ = ["build_call_router"]
