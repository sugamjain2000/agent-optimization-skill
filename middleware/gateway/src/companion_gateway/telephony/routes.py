"""Phone surface: presenter-facing control plus Twilio-signed ingress.

Ported from the voice pilot's ``backend/telephony/routes.py``. Presenter
endpoints resolve the session cookie + controller headers through
``PresenterService.require_controller`` and run on the presenter route class —
the same origin check, body bound, and error envelope every presenter route
gets. Twilio webhooks and the media websocket authenticate by request
signature against the configured public origin, never by cookie.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl

from fastapi import APIRouter, Header, Request, Response, WebSocket
from fastapi.routing import APIRoute

import companion_gateway.calls  # noqa: F401 — initialize before presenter.models:

# calls.repository imports presenter.models, which imports calls.models; the
# cycle only resolves when the calls package finishes initializing first (the
# order main.py already uses).
from companion_gateway.presenter.models import (
    PresenterActor,
    PresenterError,
    PresenterErrorResponse,
)
from companion_gateway.presenter.routes import (
    presenter_error_response,
    presenter_route_class,
)
from companion_gateway.presenter.service import PresenterService
from companion_gateway.telephony.bridge import PhoneMediaBridge
from companion_gateway.telephony.config import TwilioSettings
from companion_gateway.telephony.models import (
    TERMINAL_CALL_STATUSES,
    PhoneAnswerRequest,
    PhoneAvailabilityRequest,
    PhoneCallResponse,
    PhoneDeviceResponse,
    PhonePresenceResponse,
    PhoneStatusResponse,
    TelephonyError,
)
from companion_gateway.telephony.service import PhoneService
from companion_gateway.telephony.validation import canonical_url, signature_ok

_PHONE_ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": PresenterErrorResponse}
    for code in (400, 401, 403, 404, 409, 422, 503)
}


class _TelephonyRoute(APIRoute):
    """Keep signed-webhook failures on the presenter error envelope."""

    def get_route_handler(self) -> Any:
        route_handler = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await route_handler(request)
            except PresenterError as error:
                return presenter_error_response(request, error)

        return handler


def build_telephony_router(
    phone: PhoneService,
    presenter_service: PresenterService,
    *,
    allowed_origin: str,
) -> APIRouter:
    """Build the phone leg's presenter control surface."""

    policy = presenter_service.cookie_policy
    router = APIRouter(
        prefix="/api/demo/presenter/phone",
        tags=["telephony"],
        route_class=presenter_route_class(allowed_origin),
    )

    def _actor(
        request: Request,
        controller_id: str,
        controller_epoch: int,
    ) -> PresenterActor:
        return presenter_service.require_controller(
            request.cookies.get(policy.session_name),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
        )

    _CONTROLLER_HEADERS = {
        "controller_id": Header(
            alias="X-Presenter-Controller-ID",
            min_length=8,
            max_length=128,
            pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$",
        ),
        "controller_epoch": Header(alias="X-Presenter-Controller-Epoch", ge=1),
    }

    @router.post(
        "/device",
        response_model=PhoneDeviceResponse,
        responses=_PHONE_ERRORS,
    )
    def reserve_device(
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhoneDeviceResponse:
        return phone.reserve_device(_actor(request, controller_id, controller_epoch))

    @router.post(
        "/presence",
        response_model=PhonePresenceResponse,
        responses=_PHONE_ERRORS,
    )
    def presence(
        body: PhoneAvailabilityRequest,
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhonePresenceResponse:
        actor = _actor(request, controller_id, controller_epoch)
        return phone.presence(actor, available=body.available)

    @router.get(
        "/status",
        response_model=PhoneStatusResponse,
        responses=_PHONE_ERRORS,
    )
    def status(
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhoneStatusResponse:
        return PhoneStatusResponse.model_validate(
            phone.status(_actor(request, controller_id, controller_epoch))
        )

    @router.post(
        "/calls/{call_id}/answer",
        response_model=PhoneCallResponse,
        responses=_PHONE_ERRORS,
    )
    async def answer(
        call_id: str,
        body: PhoneAnswerRequest,
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhoneCallResponse:
        actor = _actor(request, controller_id, controller_epoch)
        return await phone.answer(call_id, actor, child_sid=body.child_sid)

    @router.post(
        "/calls/{call_id}/accepted",
        response_model=PhoneCallResponse,
        responses=_PHONE_ERRORS,
    )
    async def accepted(
        call_id: str,
        body: PhoneAnswerRequest,
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhoneCallResponse:
        actor = _actor(request, controller_id, controller_epoch)
        return await phone.accepted(call_id, actor, child_sid=body.child_sid)

    @router.post(
        "/calls/{call_id}/reject",
        response_model=PhoneCallResponse,
        responses=_PHONE_ERRORS,
    )
    async def reject(
        call_id: str,
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> PhoneCallResponse:
        return await phone.reject(call_id, _actor(request, controller_id, controller_epoch))

    @router.post(
        "/calls/{call_id}/end",
        status_code=204,
        responses=_PHONE_ERRORS,
    )
    async def end(
        call_id: str,
        request: Request,
        controller_id: str = _CONTROLLER_HEADERS["controller_id"],
        controller_epoch: int = _CONTROLLER_HEADERS["controller_epoch"],
    ) -> Response:
        await phone.end(call_id, actor=_actor(request, controller_id, controller_epoch))
        return Response(status_code=204)

    return router


def build_twilio_webhook_router(
    phone: PhoneService,
) -> APIRouter:
    """Build the Twilio-signed ingress surface; no cookies, signature only."""

    settings = phone.settings
    router = APIRouter(
        prefix="/api/v1/twilio",
        tags=["telephony-webhook"],
        route_class=_TelephonyRoute,
    )

    async def _signed_form(request: Request) -> dict[str, str]:
        raw = await request.body()
        if (
            len(raw) > 32768
            or request.headers.get("content-type", "").split(";")[0]
            != "application/x-www-form-urlencoded"
        ):
            raise TelephonyError(400, "INVALID_TWILIO_FORM", "Invalid Twilio form.")
        try:
            pairs = parse_qsl(
                raw.decode("utf-8"), keep_blank_values=True, max_num_fields=100
            )
        except (UnicodeError, ValueError):
            raise TelephonyError(400, "INVALID_TWILIO_FORM", "Invalid Twilio form.") from None
        url = canonical_url(
            settings.public_origin,
            request.scope["raw_path"],
            request.scope.get("query_string", b""),
        )
        if not signature_ok(
            url,
            pairs,
            request.headers.get("x-twilio-signature", ""),
            settings.auth_token,
        ):
            raise TelephonyError(403, "INVALID_TWILIO_SIGNATURE", "Invalid Twilio signature.")
        values = dict(pairs)
        for field in (
            "AccountSid",
            "CallSid",
            "ParentCallSid",
            "To",
            "CallStatus",
            "DialCallSid",
            "DialCallStatus",
            "Direction",
        ):
            if len([key for key, _ in pairs if key == field]) > 1:
                raise TelephonyError(400, "AMBIGUOUS_TWILIO_FORM", "Ambiguous Twilio identity.")
        if values.get("AccountSid") != settings.account_sid:
            raise TelephonyError(403, "TWILIO_ACCOUNT_MISMATCH", "Unexpected Twilio account.")
        return values

    @router.post("/incoming")
    async def incoming(request: Request) -> Response:
        form = await _signed_form(request)
        if form.get("Direction") != "inbound":
            raise TelephonyError(403, "TWILIO_NOT_INBOUND", "Only inbound calls are supported.")
        if not settings.number or form.get("To") != settings.number:
            raise TelephonyError(403, "TWILIO_NUMBER_MISMATCH", "Unexpected destination number.")
        return Response(
            phone.incoming(form.get("CallSid", "")), media_type="application/xml"
        )

    async def _reconcile(request: Request, call_id: str, *, dial: bool) -> Response:
        form = await _signed_form(request)
        parent = form.get("CallSid") if dial else form.get("ParentCallSid")
        child = form.get("DialCallSid") if dial else form.get("CallSid")
        status = form.get("DialCallStatus") if dial else form.get("CallStatus")
        if not parent:
            raise TelephonyError(400, "TWILIO_PARENT_MISSING", "Missing parent call SID.")
        if not dial and not child:
            raise TelephonyError(400, "TWILIO_CHILD_MISSING", "Missing child call SID.")
        if status not in TERMINAL_CALL_STATUSES | {
            "queued",
            "initiated",
            "ringing",
            "in-progress",
        }:
            raise TelephonyError(400, "TWILIO_STATUS_INVALID", "Invalid call status.")
        await phone.callback(call_id, parent_sid=parent, child_sid=child, status=status)
        return Response(
            "<Response><Hangup/></Response>" if dial else "", media_type="application/xml"
        )

    @router.post("/client-status/{call_id}")
    async def client_status(request: Request, call_id: str) -> Response:
        return await _reconcile(request, call_id, dial=False)

    @router.post("/dial-ended/{call_id}")
    async def dial_ended(request: Request, call_id: str) -> Response:
        return await _reconcile(request, call_id, dial=True)

    return router


def build_twilio_media_router(
    settings: TwilioSettings,
    bridge: PhoneMediaBridge,
) -> APIRouter:
    """Build the media-stream websocket; signature-bound like the webhooks."""

    router = APIRouter(tags=["telephony-media"])

    @router.websocket("/api/v1/twilio/media/{call_id}")
    async def stream(websocket: WebSocket, call_id: str) -> None:
        url = canonical_url(
            settings.public_origin,
            websocket.scope["raw_path"],
            websocket.scope.get("query_string", b""),
            websocket=True,
        )
        if not signature_ok(
            url,
            {},
            websocket.headers.get("x-twilio-signature", ""),
            settings.auth_token,
        ):
            await websocket.close(code=1008)
            return
        await bridge.handle(websocket, call_id)

    return router


__all__ = [
    "build_telephony_router",
    "build_twilio_media_router",
    "build_twilio_webhook_router",
]
