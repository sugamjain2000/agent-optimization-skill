"""Authenticated same-origin browser media WebSocket."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from anyio import CancelScope
from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from companion_gateway.media.models import MediaHello, parse_client_control
from companion_gateway.media.registry import (
    MediaBackpressure,
    MediaRateExceeded,
    StaleMediaGeneration,
)
from companion_gateway.media.service import MediaConnectionContext, MediaError, MediaService

router = APIRouter(tags=["voice-media"])


def _media_close_code(error: MediaError) -> int:
    if error.code in {
        "SESSION_REQUIRED",
        "SESSION_EXPIRED",
        "AGENT_SESSION_EXPIRED",
    }:
        return 4401
    if error.code == "CALL_NOT_ASSIGNED":
        return 4404
    if error.code in {
        "SESSION_CONTROLLED_ELSEWHERE",
        "CALLER_ROLE_REQUIRED",
        "AGENT_ROLE_REQUIRED",
        "ORIGIN_NOT_ALLOWED",
    }:
        return 4403
    if error.code in {"MEDIA_GENERATION_ACTIVE", "MEDIA_GENERATION_STALE"}:
        return 4409
    if error.code == "MEDIA_NOT_AVAILABLE":
        return 4410
    if error.code == "RATE_LIMITED":
        return 4429
    if error.code == "CALL_DURATION_EXCEEDED":
        return 4429
    if error.code == "EVENT_REPLAY_GAP":
        return 4400
    return 4403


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


async def _disconnect_durably(
    service: MediaService,
    context: MediaConnectionContext,
    **values: Any,
) -> None:
    task = asyncio.create_task(service.disconnect(context, **values))
    with CancelScope(shield=True):
        await task


@router.websocket("/api/v1/calls/{call_id}/media")
async def media_websocket(
    websocket: WebSocket,
    call_id: str,
) -> None:
    """Own one role's exact media generation until disconnect or revocation."""

    service = getattr(websocket.app.state, "media_service", None)
    if service is None or not isinstance(service, MediaService):
        await websocket.close(code=4410)
        return

    context: MediaConnectionContext | None = None
    await websocket.accept()
    handshake_claimed = await service.claim_handshake()
    if not handshake_claimed:
        await websocket.close(code=4429)
        return
    origin = websocket.headers.get("origin")

    try:
        if origin is None or (service.allowed_origins and origin not in service.allowed_origins):
            await websocket.close(code=4403)
            return
        first = await asyncio.wait_for(websocket.receive(), timeout=5.0)
        first_text = first.get("text")
        if not isinstance(first_text, str):
            await websocket.close(code=4400)
            return
        first_control = parse_client_control(first_text)
        if not isinstance(first_control, MediaHello):
            await websocket.close(code=4400)
            return
        session_cookie = websocket.cookies.get("__Host-companion_session") or websocket.cookies.get(
            "companion_session_dev"
        )
        context = await service.connect(
            cookie_value=session_cookie,
            call_id=call_id,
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
                control = parse_client_control(text)
                if isinstance(control, MediaHello):
                    await _close(websocket, service, context, code=4400)
                    return
                await service.handle_control(context, control)
            else:
                raise WebSocketDisconnect(1000)
    except TimeoutError:
        await _close(websocket, service, context, code=4400)
    except asyncio.CancelledError:
        if context is not None:
            await _disconnect_durably(
                service,
                context,
                close_socket=False,
            )
    except WebSocketDisconnect:
        if context is not None:
            await _disconnect_durably(
                service,
                context,
                close_socket=False,
            )
    except MediaError as error:
        await _close(
            websocket,
            service,
            context,
            code=_media_close_code(error),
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
