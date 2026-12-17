"""Replay-owned Socket.IO notifier matching the live UIM connector protocol.

Same wire contract as the gateway's notifier — JWT handshake via
``auth.token``, the ``/api/v1/uim`` namespace, rooms named by the conversation
with its ``/locations/<id>`` segment stripped, ``join-conversation`` /
``leave-conversation`` client events, and verbatim envelope relay — but rooms
are authorized against the replay session's synthetic conversations rather
than a live call binding. The most recent lifecycle envelope per room is
remembered and replayed to each joiner before the join ack, and
``restore_lifecycle`` lets a backward seek put the remembered envelope back to
the truncated boundary before the fresh module joins.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import jwt
import socketio  # type: ignore[import-untyped]

LOG = logging.getLogger(__name__)

TOKEN_TTL_SECONDS = 3600
MAX_LIFECYCLE_ROOMS = 50


def strip_location(conversation_name: str) -> str:
    """Return a conversation name without its location id, as the connector does."""
    if "/locations/" in conversation_name:
        parts = conversation_name.split("/")
        return "/".join(parts[i] for i in (0, 1, -2, -1))
    return conversation_name


def mint_token(
    secret: str,
    *,
    session_id: str,
    conversation: str | None = None,
    now: float | None = None,
) -> str:
    now = now if now is not None else datetime.now(tz=UTC).timestamp()
    claims: dict[str, Any] = {"sub": session_id, "iat": int(now), "exp": int(now) + TOKEN_TTL_SECONDS}
    if conversation:
        claims["conv"] = conversation
    return jwt.encode(claims, secret, algorithm="HS256")


def decode_token(secret: str, token: str) -> dict[str, Any] | None:
    """Validated claims or None — shared by the socket handshake and proxy."""
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return claims if isinstance(claims.get("sub"), str) else None


class ReplayUimNotifier:
    """Socket.IO server plus the verbatim relay the player delivers through.

    ``room_lookup`` returns the synthetic conversation names replay rooms
    exist for; a join is authorized when the room is the standby placeholder
    or a known replay room — and, when the handshake token carries a ``conv``
    claim, only the room that claim names.
    """

    def __init__(
        self,
        *,
        secret: str,
        room_lookup: Callable[[], set[str]],
        standby: str | None = None,
    ):
        if len(secret) < 32:
            raise ValueError("ReplayUimNotifier requires a 32+ character secret")
        self._secret = secret
        self._room_lookup = room_lookup
        self._standby = standby
        self._lifecycle: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._joins: dict[str, float] = {}
        self._claims: dict[str, dict[str, Any]] = {}
        # The bundled client calls io(notifierServerEndpoint), so the endpoint
        # path becomes the Socket.IO namespace: '/api/v1/uim', never '/'.
        self.namespace = "/api/v1/uim"
        self.sio = socketio.AsyncServer(
            async_mode="asgi", cors_allowed_origins=[], namespaces=self.namespace
        )
        # Mounted at /api/v1/uim. Engine.IO matches the absolute scope path,
        # which a Starlette mount leaves un-stripped, so the socketio_path must
        # include the mount prefix.
        self.app = socketio.ASGIApp(self.sio, socketio_path="api/v1/uim/socket.io")

        @self.sio.event(namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def connect(sid: str, environ: dict[str, Any], auth: Any) -> bool:
            if isinstance(auth, dict) and isinstance(auth.get("token"), str):
                claims = decode_token(self._secret, auth["token"])
                if claims is not None:
                    self._claims[sid] = claims
                    return True
            await self.sio.emit("unauthenticated", to=sid, namespace=self.namespace)
            raise ConnectionRefusedError("authentication failed")

        @self.sio.event(namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def disconnect(sid: str) -> None:
            self._claims.pop(sid, None)

        @self.sio.on("join-conversation", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def join_conversation(sid: str, message: Any) -> Any:
            if not isinstance(message, str):
                return False
            room = strip_location(message)
            claims = self._claims.get(sid) or {}
            bound = claims.get("conv")
            # The standby room is the panel's idle placeholder: any
            # authenticated session may join, and the joiner gets a synthetic
            # CONVERSATION_STARTED so the module paints its chrome.
            if self._standby and room == strip_location(self._standby):
                await self.sio.enter_room(sid, room, namespace=self.namespace)
                now = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                await self.sio.emit(
                    "conversation-lifecycle-event",
                    {
                        "conversation_name": room,
                        "data": json.dumps(
                            {"type": "CONVERSATION_STARTED", "conversation": self._standby}
                        ),
                        "data_type": "conversation-lifecycle-event",
                        "publish_time": now,
                        "message_id": "standby",
                        "ack_time": now,
                    },
                    to=sid,
                    namespace=self.namespace,
                )
                self._joins[room] = asyncio.get_running_loop().time()
                return True, room
            try:
                rooms = self._room_lookup()
            except Exception:
                LOG.warning("Replay join room lookup failed", exc_info=True)
                return False
            if room not in rooms:
                LOG.info("Rejected join-conversation for an unknown replay room")
                return False
            if isinstance(bound, str) and strip_location(bound) != room:
                LOG.info("Rejected join-conversation outside the token's replay room")
                return False
            await self.sio.enter_room(sid, room, namespace=self.namespace)
            self._joins[room] = asyncio.get_running_loop().time()
            # A joiner that missed the lifecycle push still gets the most
            # recent one — and after a backward seek, the restored boundary's.
            remembered = self._lifecycle.get(room)
            if remembered is not None:
                await self.sio.emit(
                    "conversation-lifecycle-event", remembered, to=sid, namespace=self.namespace
                )
            return True, room

        @self.sio.on("leave-conversation", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def leave_conversation(sid: str, message: Any) -> Any:
            if not isinstance(message, str):
                return False
            await self.sio.leave_room(sid, strip_location(message), namespace=self.namespace)
            return True, strip_location(message)

    def mint_token(self, *, session_id: str, conversation: str | None = None) -> str:
        """Mint a join credential, optionally bound to one replay room."""
        return mint_token(self._secret, session_id=session_id, conversation=conversation)

    def _envelope(
        self, data_type: str, *, conversation: str, data: str, publish_time: str | None, message_id: str
    ) -> dict[str, Any]:
        return {
            "conversation_name": strip_location(conversation),
            "data": data,
            "data_type": data_type,
            "publish_time": publish_time,
            "message_id": message_id,
            "ack_time": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    def restore_lifecycle(
        self,
        *,
        conversation: str,
        data: str | None,
        publish_time: str | None = None,
        message_id: str,
    ) -> None:
        """Reset the room's remembered lifecycle to a truncated boundary.

        A backward seek rewinds tape state; the fresh module join must replay
        the boundary's lifecycle, not the now-undelivered tail's. ``data`` of
        None clears the room's memory entirely.
        """
        room = strip_location(conversation)
        if data is None:
            self._lifecycle.pop(room, None)
            return
        self._lifecycle[room] = self._envelope(
            "conversation-lifecycle-event",
            conversation=conversation,
            data=data,
            publish_time=publish_time,
            message_id=message_id,
        )
        self._lifecycle.move_to_end(room)

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None:
        """Forward one provider-shaped payload to the conversation room, unmodified."""
        room = strip_location(conversation)
        envelope = self._envelope(
            data_type,
            conversation=conversation,
            data=data,
            publish_time=publish_time,
            message_id=message_id,
        )
        if data_type == "conversation-lifecycle-event":
            finished = False
            try:
                finished = (json.loads(data) or {}).get("type") == "CONVERSATION_FINISHED"
            except (TypeError, ValueError):
                finished = False
            if finished:
                self._lifecycle.pop(room, None)
            else:
                self._lifecycle[room] = envelope
                self._lifecycle.move_to_end(room)
                while len(self._lifecycle) > MAX_LIFECYCLE_ROOMS:
                    self._lifecycle.popitem(last=False)
        if not any(self.sio.manager.get_participants(self.namespace, room)):
            LOG.info("Replay notifier relay skipped: no joined room for the conversation")
            return
        await self.sio.emit(
            data_type,
            envelope,
            room=room,
            namespace=self.namespace,
        )

    async def wait_for_join(
        self, conversation: str, *, after: float, timeout: float = 20.0
    ) -> bool:
        """Wait until a client joins the conversation's room after ``after``.

        ``after`` is a ``loop.time()`` reading; the caller stamps it before
        asking the client to remount so an earlier join cannot satisfy a wait
        for a *new* join.
        """
        room = strip_location(conversation)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if self._joins.get(room, 0.0) > after:
                return True
            await asyncio.sleep(0.05)
        return False


__all__ = [
    "TOKEN_TTL_SECONDS",
    "ReplayUimNotifier",
    "decode_token",
    "mint_token",
    "strip_location",
]
