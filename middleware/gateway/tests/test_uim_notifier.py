"""UIM notifier socket protocol: join authorization, relay, lifecycle replay.

python-socketio's async client requires aiohttp, which the gateway environment
does not install; ``websockets`` is present, so these tests drive a real
uvicorn server through a minimal Engine.IO v4 / Socket.IO v5 wire client.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Coroutine
from typing import Any

import pytest
import socketio
import uvicorn
import websockets.asyncio.client

from companion_gateway.uim.notifier import (
    UimNotifier,
    mint_token,
    standby_conversation,
    strip_location,
)

SECRET = "test-uim-notifier-secret-32chars-minimum"
PARENT = "projects/neutral-demo/locations/us/conversations/"
CONVERSATION = PARENT + "conv-0001"
ROOM = "projects/neutral-demo/conversations/conv-0001"
SESSION = "agent-session-0001"
PROFILE = "projects/neutral-demo/locations/us/conversationProfiles/neutral-profile"
STANDBY = "projects/neutral-demo/locations/us/conversations/standby"
STANDBY_ROOM = "projects/neutral-demo/conversations/standby"
NAMESPACE = "/api/v1/uim"


def _socketio_payload(packet: str, prefix: str) -> Any:
    """Split ``<type><nsp>,<payload>`` after the shared packet-type prefix."""
    rest = packet[len(prefix) :]
    if rest.startswith("/"):
        rest = rest.split(",", 1)[1]
    # An ack id may precede the JSON payload.
    return json.loads(rest.lstrip("0123456789"))


class UimSocketClient:
    """Minimal Socket.IO client: namespace connect, events, and acked calls."""

    def __init__(self) -> None:
        self._ws: Any = None
        self._ack_seq = 0
        self._inbox: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        self._acks: dict[int, asyncio.Future[Any]] = {}
        self._reader: asyncio.Task[None] | None = None
        self._handshake = asyncio.Event()
        self._connect_error: str | None = None

    async def connect(self, url: str, *, token: str) -> None:
        ws_url = url.replace("http://", "ws://", 1)
        self._ws = await websockets.asyncio.client.connect(
            f"{ws_url}/api/v1/uim/socket.io/?EIO=4&transport=websocket"
        )
        hello = await self._ws.recv()
        assert str(hello).startswith("0"), hello
        self._reader = asyncio.create_task(self._read())
        await self._ws.send(f"40{NAMESPACE}," + json.dumps({"token": token}))
        try:
            await asyncio.wait_for(self._handshake.wait(), timeout=5)
        except TimeoutError as exc:
            await self.disconnect()
            raise socketio.exceptions.ConnectionError(
                "namespace handshake timed out"
            ) from exc
        if self._connect_error is not None:
            error = self._connect_error
            await self.disconnect()
            raise socketio.exceptions.ConnectionError(error)

    async def _read(self) -> None:
        try:
            async for frame in self._ws:
                await self._dispatch(str(frame))
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            for pending in self._acks.values():
                pending.cancel()
            if not self._handshake.is_set():
                self._connect_error = "socket closed during handshake"
                self._handshake.set()

    async def _dispatch(self, packet: str) -> None:
        if packet.startswith("2"):  # engine.io ping
            await self._ws.send("3")
        elif packet.startswith(f"40{NAMESPACE}"):
            self._handshake.set()
        elif packet.startswith(f"44{NAMESPACE}") or packet.startswith("44"):
            self._connect_error = packet
            self._handshake.set()
        elif packet.startswith("42"):
            args = _socketio_payload(packet, "42")
            event = args[0]
            self._inbox.put_nowait((event, args[1] if len(args) > 1 else None))
        elif packet.startswith("43"):
            rest = packet[2:]
            if rest.startswith("/"):
                rest = rest.split(",", 1)[1]
            ack_id = int(rest[: len(rest) - len(rest.lstrip("0123456789"))])
            pending = self._acks.pop(ack_id, None)
            if pending is not None and not pending.done():
                pending.set_result(json.loads(rest.lstrip("0123456789")))

    async def call(self, event: str, data: Any, timeout: float = 5) -> list[Any]:
        """Emit an event and wait for the server's ack payload."""
        ack_id = self._ack_seq
        self._ack_seq += 1
        pending: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._acks[ack_id] = pending
        await self._ws.send(f"42{NAMESPACE},{ack_id}" + json.dumps([event, data]))
        try:
            return await asyncio.wait_for(pending, timeout)
        finally:
            self._acks.pop(ack_id, None)

    async def receive(self, timeout: float = 5) -> tuple[str, Any]:
        """Wait for the next server-pushed ``(event, data)`` pair."""
        return await asyncio.wait_for(self._inbox.get(), timeout)

    async def disconnect(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.send("1")  # engine.io close
            except websockets.exceptions.ConnectionClosed:
                pass
            await self._ws.close()
            self._ws = None
        if self._reader is not None:
            await self._reader
            self._reader = None


class NotifierServer:
    """Run a UimNotifier's ASGI app on a loopback port for real socket tests.

    The notifier's ``relay``/``wait_for_join`` must run on the server loop —
    engine.io queues are not safe to feed from a foreign thread — so the
    uvicorn loop is captured and :meth:`call` hops coroutines across.
    """

    def __init__(self, notifier: UimNotifier):
        self.notifier = notifier
        self.loop: asyncio.AbstractEventLoop | None = None
        import socket as socket_mod

        probe = socket_mod.socket()
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        from starlette.applications import Starlette
        from starlette.routing import Mount

        app = Starlette(routes=[Mount("/api/v1/uim", notifier.app)])
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        async def main() -> None:
            self.loop = asyncio.get_running_loop()
            await self.server.serve()

        asyncio.run(main())

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self) -> None:
        self.thread.start()
        for _ in range(500):
            if self.server.started:
                return
            await asyncio.sleep(0.01)
        raise RuntimeError("notifier test server did not start")

    async def stop(self) -> None:
        self.server.should_exit = True
        await asyncio.to_thread(self.thread.join, 5)

    async def call(self, coro: Coroutine[Any, Any, Any]) -> Any:
        """Await a notifier coroutine on the notifier's own loop."""
        assert self.loop is not None
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return await asyncio.wrap_future(future)


async def _connect(server: NotifierServer, token: str) -> UimSocketClient:
    client = UimSocketClient()
    await client.connect(server.url, token=token)
    return client


def test_strip_location_matches_google_shape() -> None:
    assert strip_location(CONVERSATION) == ROOM
    assert strip_location(ROOM) == ROOM


def test_standby_conversation_derives_profile_parent() -> None:
    assert standby_conversation(PROFILE) == STANDBY


async def test_notifier_refuses_bad_and_expired_handshakes() -> None:
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: None)
    emitted: list[str] = []
    original_emit = notifier.sio.emit

    async def record_emit(event, data=None, **kwargs):
        emitted.append(event)
        return await original_emit(event, data, **kwargs)

    notifier.sio.emit = record_emit
    server = NotifierServer(notifier)
    await server.start()
    try:
        client = UimSocketClient()
        with pytest.raises(socketio.exceptions.ConnectionError):
            await client.connect(server.url, token="not-a-jwt")
        assert "unauthenticated" in emitted

        expired = mint_token(
            SECRET, session_id=SESSION, conversation=CONVERSATION, now=time.time() - 7200
        )
        client = UimSocketClient()
        with pytest.raises(socketio.exceptions.ConnectionError):
            await client.connect(server.url, token=expired)
    finally:
        await server.stop()


async def test_notifier_join_relay_envelope_and_leave() -> None:
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: CONVERSATION)
    token = mint_token(SECRET, session_id=SESSION, conversation=CONVERSATION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        ack = await client.call("join-conversation", CONVERSATION)
        assert ack == [True, ROOM]

        payload = {"conversation": CONVERSATION, "suggestionResults": [{"stub": True}]}
        await server.call(
            notifier.relay(
                "human-agent-assistant-event",
                conversation=CONVERSATION,
                data=json.dumps(payload),
                publish_time="2026-09-15T10:00:00Z",
                message_id="msg-1",
            )
        )
        event_name, body = await client.receive(timeout=5)
        assert event_name == "human-agent-assistant-event"
        assert body["conversation_name"] == ROOM
        assert body["data"] == json.dumps(payload)
        assert body["data_type"] == "human-agent-assistant-event"
        assert body["publish_time"] == "2026-09-15T10:00:00Z"
        assert body["message_id"] == "msg-1"
        assert body["ack_time"]

        ack = await client.call("leave-conversation", CONVERSATION)
        assert ack == [True, ROOM]
        await server.call(
            notifier.relay(
                "human-agent-assistant-event",
                conversation=CONVERSATION,
                data="{}",
                publish_time=None,
                message_id="msg-2",
            )
        )
        with pytest.raises(TimeoutError):
            await client.receive(timeout=1)
    finally:
        await client.disconnect()
        await server.stop()


async def test_join_rejects_foreign_conversation() -> None:
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: CONVERSATION)
    token = mint_token(SECRET, session_id=SESSION, conversation=CONVERSATION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        ack = await client.call(
            "join-conversation",
            "projects/neutral-demo/locations/us/conversations/conv-9999",
        )
        assert ack == [False]
    finally:
        await client.disconnect()
        await server.stop()


async def test_join_refused_without_a_binding() -> None:
    # A token minted before any call connects fine, but a join is authorized
    # against the room's live binding — absent means refused.
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: None)
    token = mint_token(SECRET, session_id=SESSION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        ack = await client.call("join-conversation", CONVERSATION)
        assert ack == [False]
    finally:
        await client.disconnect()
        await server.stop()


async def test_join_refused_when_binding_lookup_fails() -> None:
    def explode() -> str | None:
        raise RuntimeError("binding store unavailable")

    notifier = UimNotifier(secret=SECRET, binding_lookup=explode)
    token = mint_token(SECRET, session_id=SESSION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        assert await client.call("join-conversation", CONVERSATION) == [False]
    finally:
        await client.disconnect()
        await server.stop()


async def test_late_join_replays_lifecycle_but_not_suggestions() -> None:
    # The lifecycle push lands before the browser joins the room; the joiner
    # receives the remembered lifecycle envelope before the ack, while
    # suggestion pushes are never replayed.
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: CONVERSATION)
    server = NotifierServer(notifier)
    await server.start()
    lifecycle = {"type": "CONVERSATION_STARTED", "conversation": CONVERSATION}
    await server.call(
        notifier.relay(
            "conversation-lifecycle-event",
            conversation=CONVERSATION,
            data=json.dumps(lifecycle),
            publish_time="2026-09-15T10:00:00Z",
            message_id="lifecycle-1",
        )
    )
    await server.call(
        notifier.relay(
            "human-agent-assistant-event",
            conversation=CONVERSATION,
            data=json.dumps({"conversation": CONVERSATION, "suggestionResults": []}),
            publish_time="2026-09-15T10:00:01Z",
            message_id="suggestion-1",
        )
    )
    token = mint_token(SECRET, session_id=SESSION)

    async def join_and_read():
        client = UimSocketClient()
        await client.connect(server.url, token=token)
        join = asyncio.create_task(client.call("join-conversation", CONVERSATION))
        event_name, body = await client.receive(timeout=5)
        ack = await join
        return client, ack, event_name, body

    try:
        client, ack, event_name, body = await join_and_read()
        assert ack == [True, ROOM]
        assert event_name == "conversation-lifecycle-event"
        assert body["data"] == json.dumps(lifecycle)
        assert body["message_id"] == "lifecycle-1"
        # The earlier suggestion push is not replayed.
        with pytest.raises(TimeoutError):
            await client.receive(timeout=1)
        await client.disconnect()

        # A second joiner receives the same replay.
        second, ack2, name2, body2 = await join_and_read()
        assert ack2 == [True, ROOM]
        assert name2 == "conversation-lifecycle-event"
        assert body2["message_id"] == "lifecycle-1"
        await second.disconnect()

        # CONVERSATION_FINISHED evicts the remembered lifecycle envelope.
        await server.call(
            notifier.relay(
                "conversation-lifecycle-event",
                conversation=CONVERSATION,
                data=json.dumps({"type": "CONVERSATION_FINISHED", "conversation": CONVERSATION}),
                publish_time="2026-09-15T11:00:00Z",
                message_id="lifecycle-2",
            )
        )
        third = UimSocketClient()
        await third.connect(server.url, token=token)
        assert await third.call("join-conversation", CONVERSATION) == [True, ROOM]
        with pytest.raises(TimeoutError):
            await third.receive(timeout=1)
        await third.disconnect()
    finally:
        await server.stop()


async def test_standby_join_needs_no_binding_and_gets_synthetic_lifecycle() -> None:
    # The panel subscribes standby before any call binds: the join is
    # authorized for any authenticated session and answered with a synthetic
    # CONVERSATION_STARTED so the module paints its idle chrome.
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: None, standby=STANDBY)
    token = mint_token(SECRET, session_id=SESSION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        join = asyncio.create_task(client.call("join-conversation", STANDBY))
        event_name, body = await client.receive(timeout=5)
        ack = await join
        assert ack == [True, STANDBY_ROOM]
        assert event_name == "conversation-lifecycle-event"
        assert body["message_id"] == "standby"
        assert json.loads(body["data"]) == {
            "type": "CONVERSATION_STARTED",
            "conversation": STANDBY,
        }
        # A real conversation is still refused without a binding.
        assert await client.call("join-conversation", CONVERSATION) == [False]
    finally:
        await client.disconnect()
        await server.stop()


async def test_wait_for_join_reports_only_joins_after_the_stamp() -> None:
    notifier = UimNotifier(secret=SECRET, binding_lookup=lambda: CONVERSATION)
    token = mint_token(SECRET, session_id=SESSION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        await client.call("join-conversation", CONVERSATION)

        # A join that already happened cannot satisfy a wait stamped now.
        # loop.time() is time.monotonic() on every loop, so the stamp is
        # comparable with the joins recorded on the server loop.
        assert (
            await server.call(
                notifier.wait_for_join(CONVERSATION, after=time.monotonic(), timeout=0.3)
            )
            is False
        )

        stamp = time.monotonic()
        second = UimSocketClient()
        await second.connect(server.url, token=token)
        await second.call("join-conversation", CONVERSATION)
        assert (
            await server.call(notifier.wait_for_join(CONVERSATION, after=stamp, timeout=5.0))
            is True
        )
        await second.disconnect()
    finally:
        await client.disconnect()
        await server.stop()
