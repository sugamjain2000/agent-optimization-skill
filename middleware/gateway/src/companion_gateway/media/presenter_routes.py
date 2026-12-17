"""Purpose-separated presenter media WebSocket boundary."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any, Literal
from urllib.parse import urlsplit

from anyio import CancelScope
from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.media.models import MediaHello, parse_presenter_client_control
from companion_gateway.media.presenter_authority import PresenterMediaAuthority
from companion_gateway.media.registry import MediaBackpressure, MediaRateExceeded, StaleMediaGeneration
from companion_gateway.media.service import MediaConnectionContext, MediaError, MediaService
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterService
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.provider_events.bidi import BidiProviderEventAdapter

PresenterMediaRole = Literal["caller", "agent"]


def _presenter_media_close_code(error: MediaError) -> int:
    if error.code in {"PRESENTER_SESSION_REQUIRED", "PRESENTER_SESSION_EXPIRED"}:
        return 4401
    if error.code in {"CALL_NOT_ASSIGNED", "CALL_STATE_CONFLICT"}:
        return 4404
    if error.code in {
        "ORIGIN_NOT_ALLOWED",
        "PRESENTER_MEDIA_AUTHORITY_DENIED",
    }:
        return 4403
    if error.code in {
        "MEDIA_GENERATION_ACTIVE",
        "MEDIA_GENERATION_STALE",
        "PRESENTER_MEDIA_SESSION_MISMATCH",
        "PRESENTER_ROUTE_SEQUENCE_CONFLICT",
        "PRESENTER_ROUTE_ACK_FAILED",
        "STALE_PRESENTER_CONTROLLER",
    }:
        return 4409
    if error.code in {"MEDIA_NOT_AVAILABLE", "PRESENTER_MEDIA_NOT_AVAILABLE"}:
        return 4410
    if error.code in {"RATE_LIMITED", "MEDIA_RATE_EXCEEDED", "CALL_DURATION_EXCEEDED"}:
        return 4429
    return 4403


async def _disconnect_durably(
    service: MediaService,
    context: MediaConnectionContext,
    **values: Any,
) -> None:
    task = asyncio.create_task(service.disconnect(context, **values))
    with CancelScope(shield=True):
        await task


async def _close(
    websocket: WebSocket,
    service: MediaService,
    context: MediaConnectionContext | None,
    *,
    code: int,
    failure_code: str | None = None,
) -> None:
    if context is None:
        try:
            await websocket.close(code=code)
        except Exception:
            pass
        return
    await _disconnect_durably(
        service,
        context,
        close_code=code,
        failure_code=failure_code,
    )


def _validate_graph(
    service: MediaService,
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
    allowed_origin: str,
) -> None:
    presenter_repository = presenter_service.repository
    call_repository = call_service.repository
    lifecycle = service.lifecycle
    provider_events = service.provider_events
    provider_lifecycle = call_service.provider_lifecycle
    parsed_origin = urlsplit(allowed_origin)
    try:
        _ = parsed_origin.port
    except ValueError:
        raise ValueError("presenter media routes require the exact live presenter media graph") from None
    if (
        type(service) is not MediaService
        or type(presenter_service) is not PresenterService
        or type(presenter_service.cookie_codec) is not PresenterCookieCodec
        or type(presenter_service.cookie_policy) is not PresenterCookiePolicy
        or type(presenter_repository) is not PresenterRepository
        or type(call_service) is not CallLifecycleService
        or type(provider_events) is not BidiProviderEventAdapter
        or type(provider_lifecycle) is not DialogflowProviderLifecycleAdapter
        or service.call_service is not call_service
        or call_service.presenter_repository is not presenter_repository
        or call_repository.backend is not presenter_repository.backend
        or call_service.settings.namespace != presenter_service.settings.namespace
        or call_service.settings.room_slug != presenter_service.settings.room_slug
        or call_service.settings.room_generation != presenter_service.settings.room_generation
        or lifecycle.registry is not service.registry
        or lifecycle.runtime is not service
        or call_service.media_lifecycle is not lifecycle
        or provider_lifecycle._bindings is not provider_events.application._repository
        or service.allowed_origins != {allowed_origin}
        or parsed_origin.scheme not in {"http", "https"}
        or parsed_origin.hostname is None
        or parsed_origin.username is not None
        or parsed_origin.password is not None
        or parsed_origin.path
        or parsed_origin.query
        or parsed_origin.fragment
        or (presenter_service.cookie_policy.secure and parsed_origin.scheme != "https")
        or (
            not presenter_service.cookie_policy.secure
            and (
                parsed_origin.scheme != "http"
                or parsed_origin.hostname not in {"127.0.0.1", "localhost", "::1"}
            )
        )
    ):
        raise ValueError("presenter media routes require the exact live presenter media graph")


def build_presenter_media_router(
    service: MediaService,
    *,
    presenter_service: PresenterService,
    call_service: CallLifecycleService,
    allowed_origin: str,
) -> APIRouter:
    """Build the protected presenter WebSocket route from one exact graph."""

    _validate_graph(service, presenter_service, call_service, allowed_origin)
    router = APIRouter(tags=["presenter-voice-media"])
    policy = presenter_service.cookie_policy

    @router.websocket("/api/demo/presenter/calls/{call_id}/media/{role}")
    async def presenter_media_websocket(
        websocket: WebSocket,
        call_id: str,
        role: PresenterMediaRole,
    ) -> None:
        context: MediaConnectionContext | None = None
        await websocket.accept()
        handshake_claimed = await service.claim_handshake()
        if not handshake_claimed:
            await websocket.close(code=4429)
            return
        origin = websocket.headers.get("origin")

        try:
            if origin != allowed_origin:
                await websocket.close(code=4403)
                return
            first = await asyncio.wait_for(websocket.receive(), timeout=5.0)
            first_text = first.get("text")
            if not isinstance(first_text, str):
                await websocket.close(code=4400)
                return
            first_control = parse_presenter_client_control(first_text)
            if not isinstance(first_control, MediaHello):
                await websocket.close(code=4400)
                return
            session_cookie = websocket.cookies.get(policy.session_name)
            authority = PresenterMediaAuthority(
                presenter_service=presenter_service,
                call_service=call_service,
                session_cookie=session_cookie or "",
                controller_id=first_control.controller_id,
                controller_epoch=first_control.controller_epoch,
                call_id=call_id,
            )
            context = await service.connect_presenter(
                authority=authority,
                call_id=call_id,
                role=role,
                origin=origin,
                source_address=(websocket.client.host if websocket.client else "unknown"),
                hello=first_control,
                socket=websocket,
            )
            await service.release_handshake()
            handshake_claimed = False
            await websocket.send_json(service.ready_payload(context))
            await service.announce_ready(context)

            while True:
                message: Mapping[str, Any] = await websocket.receive()
                binary = message.get("bytes")
                text = message.get("text")
                if isinstance(binary, bytes):
                    try:
                        await service.handle_pcm(context, binary)
                    except ValueError:
                        await _close(websocket, service, context, code=4413)
                        return
                elif isinstance(text, str):
                    control = parse_presenter_client_control(text)
                    if isinstance(control, MediaHello):
                        await _close(websocket, service, context, code=4400)
                        return
                    await service.handle_presenter_control(context, control)
                else:
                    raise WebSocketDisconnect(1000)
        except TimeoutError:
            await _close(websocket, service, context, code=4400)
        except asyncio.CancelledError:
            if context is not None:
                await _disconnect_durably(service, context, close_socket=False)
        except WebSocketDisconnect:
            if context is not None:
                await _disconnect_durably(service, context, close_socket=False)
        except MediaError as error:
            await _close(
                websocket,
                service,
                context,
                code=_presenter_media_close_code(error),
                failure_code=error.code if context is not None else None,
            )
        except StaleMediaGeneration:
            await _close(websocket, service, context, code=4409)
        except MediaRateExceeded:
            await _close(
                websocket,
                service,
                context,
                code=4429,
                failure_code="MEDIA_RATE_EXCEEDED",
            )
        except MediaBackpressure:
            await _close(
                websocket,
                service,
                context,
                code=1011,
                failure_code="MEDIA_BACKPRESSURE",
            )
        except ValueError:
            await _close(websocket, service, context, code=4400)
        except Exception:
            await _close(
                websocket,
                service,
                context,
                code=1011,
                failure_code="MEDIA_SERVER_FAILED",
            )
        finally:
            if handshake_claimed:
                await service.release_handshake()

    return router


__all__ = ["build_presenter_media_router"]
