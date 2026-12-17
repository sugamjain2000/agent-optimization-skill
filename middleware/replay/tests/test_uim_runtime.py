"""Replay UIM runtime: tape compiler, player cursor, notifier sockets, proxy.

The socket tests reuse the minimal Engine.IO v4 / Socket.IO v5 wire client
shape the gateway notifier tests established: python-socketio's async client
requires aiohttp, which this environment does not install, while
``websockets`` rides in on ``uvicorn[standard]``.
"""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

import pytest
import socketio
import uvicorn
import websockets.asyncio.client
from fastapi.testclient import TestClient

from companion_replay.app import create_app
from companion_replay.contract import load_contract
from companion_replay.evidence import load_catalog
from companion_replay.models import ClickThru, WorkflowDefinition
from companion_replay.package import ReplayConfig
from companion_replay.uim_runtime.notifier import (
    ReplayUimNotifier,
    mint_token,
    strip_location,
)
from companion_replay.uim_runtime.player import ReplayPlayer
from companion_replay.uim_runtime.runtime import (
    CONVERSATION_PROFILE,
    PARENT,
    STANDBY_CONVERSATION,
    replay_conversation_name,
)
from companion_replay.uim_runtime.tape import compile_tape

ROOT = Path(__file__).resolve().parents[3]
PACK = ROOT / "middleware/replay/tests/fixtures/cymbal-compatibility"
SECRET = "replay-uim-notifier-secret-32chars!!"
PACKAGE_ID = "replay-cymbal-compatibility"
CONVERSATION = replay_conversation_name(PACKAGE_ID)
ROOM = strip_location(CONVERSATION)
NAMESPACE = "/api/v1/uim"


def _catalog():
    contract = load_contract(source_root=ROOT / "middleware/gateway/src")
    return load_catalog(ROOT / "middleware/replay/recording-shapes/catalog.json", contract=contract)


@pytest.fixture
def tape():
    return compile_tape(
        ClickThru.model_validate_json((PACK / "click-thru.json").read_bytes()),
        package_id=PACKAGE_ID,
        catalog=_catalog(),
        checklist=WorkflowDefinition.model_validate_json((PACK / "checklist.json").read_bytes()),
        event_delay_ms=1,
    )


def config(pack: Path) -> ReplayConfig:
    return ReplayConfig(
        pack=pack,
        contract_root=ROOT / "middleware/gateway/src",
        catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
    )


# -- Tape compiler -----------------------------------------------------------


def test_tape_opens_and_closes_with_provider_lifecycle(tape):
    first, last = tape.steps[0], tape.steps[-1]
    assert first.data_type == "conversation-lifecycle-event"
    assert first.payload["type"] == "CONVERSATION_STARTED"
    assert last.data_type == "conversation-lifecycle-event"
    assert last.payload["type"] == "CONVERSATION_FINISHED"
    assert len(tape.beats) == 8
    assert [beat.step for beat in tape.beats] == sorted(beat.step for beat in tape.beats)
    # Every step lands at or after the previous — pacing is monotonic.
    times = [step.at_ms for step in tape.steps]
    assert times == sorted(times)


def test_tape_transcript_envelopes_carry_message_resources(tape):
    messages = [step for step in tape.steps if step.data_type == "new-message-event"]
    assert messages, "the tape must carry transcript turns"
    for step in messages:
        assert step.payload["type"] == "NEW_MESSAGE"
        payload = step.payload["newMessagePayload"]
        assert payload["participantRole"] in {"END_USER", "HUMAN_AGENT"}
        assert payload["name"].startswith("{conversation}/messages/")
        assert payload["content"]
        # The conversation reference is a placeholder until a player binds it.
        assert step.payload["conversation"] == "{conversation}"
    assert any(m.payload["newMessagePayload"]["participantRole"] == "END_USER" for m in messages)
    assert any(m.payload["newMessagePayload"]["participantRole"] == "HUMAN_AGENT" for m in messages)


def test_tape_guidance_uses_provider_suggestion_shapes(tape):
    guidances = []
    for step in tape.steps:
        if step.data_type != "human-agent-assistant-event":
            continue
        for result in step.payload["suggestionResults"]:
            if "generateCompanionSuggestionsResponse" not in result:
                assert "suggestSmartRepliesResponse" in result
                continue
            response = result["generateCompanionSuggestionsResponse"]
            assert response["answerRecord"].startswith("{conversation}/answerRecords/")
            suggestion = response["companionSuggestion"]
            guidances.extend(suggestion.get("guidances") or [])
    authored = [g for g in guidances if g.get("instructionSource")]
    assert authored, "guidance pushes must carry instructionSource"
    for guidance in authored:
        assert guidance["instructionSource"]["displayName"]
        assert guidance["suggestedAction"] or guidance["suggestedReply"]


def test_tape_summary_uses_generator_suggestion_answers():
    frames = ClickThru.model_validate(
        {
            "schemaVersion": 2,
            "beats": [
                {
                    "title": "Wrap",
                    "highlight": "summary",
                    "summary": {"sections": {"situation": "The example issue."}},
                }
            ],
        }
    )
    tape = compile_tape(frames, package_id="summary-pack", catalog=_catalog())
    step = next(s for s in tape.steps if "generatorSuggestionAnswers" in s.payload)
    answer = step.payload["generatorSuggestionAnswers"][0]
    assert answer["answerRecord"].startswith("{conversation}/answerRecords/")
    sections = answer["generatorSuggestion"]["summarySuggestion"]["summarySections"]
    assert sections == [{"section": "situation", "summary": "The example issue."}]
    # The agent participant carries summary pushes, as the provider does.
    assert step.payload["participant"] == "{conversation}/participants/agent"


def test_tape_workflow_state_matches_provider_shape(tape):
    states = []
    for step in tape.steps:
        for result in step.payload.get("suggestionResults") or []:
            suggestion = (result.get("generateCompanionSuggestionsResponse") or {}).get(
                "companionSuggestion"
            ) or {}
            for guidance in suggestion.get("guidances") or []:
                if guidance.get("workflowState"):
                    states.append(guidance["workflowState"])
    assert states, "the pack authors checklist moves"
    # The tape carries the running progression through to the completed state.
    assert {state["state"] for state in states} >= {"RUNNING"}
    assert states[-1]["state"] == "COMPLETED"
    for workflow in states:
        assert workflow["workflowDetails"]["displayName"] == "Irregular operations rebooking"
        assert workflow["steps"], "workflow pushes require steps"
        for item in workflow["steps"]:
            assert item["details"]["id"] and item["state"]


def test_tape_tool_gates_and_outcomes_use_tool_call_info(tape):
    gates = []
    for step in tape.steps:
        for result in step.payload.get("suggestionResults") or []:
            suggestion = (result.get("generateCompanionSuggestionsResponse") or {}).get(
                "companionSuggestion"
            ) or {}
            for guidance in suggestion.get("guidances") or []:
                gates.extend(guidance.get("toolCalls") or [])
    assert gates, "the pack authors tool calls"
    for entry in gates:
        call = entry["toolCallInfo"]["toolCall"]
        assert call["answerRecord"].startswith("{conversation}/answerRecords/")
        assert call["state"] in {"NEEDS_CONFIRMATION", "TRIGGERED"}
    # Resolved calls ride the same answerRecord through toolCallResult —
    # there is no COMPLETED state on the provider wire.
    assert tape.tool_outcomes, "the pack resolves at least one tool gate"
    for entries in tape.tool_outcomes.values():
        for entry in entries:
            info = entry["toolCallInfo"]
            assert "toolCallResult" in info
            assert info["toolCall"]["state"] == "NEEDS_CONFIRMATION"


def test_tape_reply_table_carries_scripted_answers(tape):
    assert tape.replies, "the pack authors reactive asks"
    for row in tape.replies:
        assert row.match
        results = row.response["humanAgentSuggestionResults"]
        response = results[0]["generateCompanionSuggestionsResponse"]
        reply = response["companionSuggestion"]["reactiveResponse"]
        assert reply["response"]


# -- Player cursor -----------------------------------------------------------


class FakeNotifier:
    """Records relays/restores; joins are always satisfied immediately."""

    def __init__(self) -> None:
        self.relays: list[tuple[str, dict[str, Any], str]] = []
        self.restored: list[tuple[str | None, str]] = []

    async def relay(self, data_type: str, *, conversation: str, data: str, publish_time: Any, message_id: str) -> None:
        self.relays.append((data_type, json.loads(data), message_id))

    def restore_lifecycle(self, *, conversation: str, data: str | None, publish_time: Any = None, message_id: str) -> None:
        self.restored.append((data, message_id))

    async def wait_for_join(self, conversation: str, *, after: float, timeout: float = 20.0) -> bool:
        return True


def _player(tape, notifier: FakeNotifier | None = None) -> tuple[ReplayPlayer, FakeNotifier]:
    sink = notifier or FakeNotifier()
    return ReplayPlayer(tape=tape, conversation=CONVERSATION, notifier=sink), sink


async def test_seek_forward_delivers_missing_steps_without_remount(tape):
    player, sink = _player(tape)
    result = await player.seek(3)
    assert result["step"] == 3 and result["remount"] is False
    assert len(sink.relays) == 3
    # Delivered envelopes are bound to the session conversation.
    assert all(
        json.dumps(payload).find("{conversation}") == -1 for _, payload, _ in sink.relays
    )
    assert sink.relays[0][1]["type"] == "CONVERSATION_STARTED"


async def test_backward_seek_truncates_restores_and_redelivers_prefix(tape):
    player, sink = _player(tape)
    await player.seek(5)
    sink.relays.clear()
    result = await player.seek(2)
    assert result["step"] == 2 and result["remount"] is True
    # The room's remembered lifecycle returns to the truncated boundary.
    assert sink.restored and json.loads(sink.restored[-1][0])["type"] == "CONVERSATION_STARTED"
    # The prefix refresh re-delivers the surviving steps to the fresh join.
    await player._refresh_task
    assert [relay[2] for relay in sink.relays] == ["replay-1-0", "replay-1-1"]
    assert player.step == 2
    await player.aclose()


async def test_restart_requests_remount_and_clears_room_memory(tape):
    player, sink = _player(tape)
    await player.seek(4)
    result = await player.restart()
    assert result["step"] == 0 and result["remount"] is True
    assert sink.restored[-1][0] is None
    await player.aclose()


async def test_play_paces_to_the_tape_end(tape):
    player, _ = _player(tape)
    result = await player.play()
    assert result["playing"] is True
    await player._play_task
    assert player.finished and player.playing is False
    assert await player.play() == player.status()
    await player.aclose()


async def test_seek_rejects_out_of_tape_targets(tape):
    player, _ = _player(tape)
    with pytest.raises(ValueError):
        await player.seek(-1)
    with pytest.raises(ValueError):
        await player.seek(player.total + 1)


def test_player_reply_matches_scripted_asks(tape):
    player, _ = _player(tape)
    row = tape.replies[0]
    result = player.reply(f"agent phrasing around: {row.match}")
    answer = result["humanAgentSuggestionResults"][0]["generateCompanionSuggestionsResponse"]
    assert answer["companionSuggestion"]["reactiveResponse"]["response"]
    assert player.reply("unrelated question")["humanAgentSuggestionResults"] == []


def test_player_tool_outcome_answers_confirm_by_answer_record(tape):
    player, _ = _player(tape)
    record = next(iter(tape.tool_outcomes))
    bound = record.replace("{conversation}", CONVERSATION)
    result = player.tool_outcome(bound)
    suggestion = result["humanAgentSuggestionResults"][0]["generateCompanionSuggestionsResponse"]
    calls = suggestion["companionSuggestion"]["guidances"][0]["toolCalls"]
    assert calls and "toolCallResult" in calls[0]["toolCallInfo"]
    assert player.tool_outcome("unknown")["humanAgentSuggestionResults"] == []


# -- Notifier sockets --------------------------------------------------------


def _socketio_payload(packet: str, prefix: str) -> Any:
    rest = packet[len(prefix) :]
    if rest.startswith("/"):
        rest = rest.split(",", 1)[1]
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
            raise socketio.exceptions.ConnectionError("namespace handshake timed out") from exc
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
        if packet.startswith("2"):
            await self._ws.send("3")
        elif packet.startswith(f"40{NAMESPACE}"):
            self._handshake.set()
        elif packet.startswith("44"):
            self._connect_error = packet
            self._handshake.set()
        elif packet.startswith("42"):
            args = _socketio_payload(packet, "42")
            self._inbox.put_nowait((args[0], args[1] if len(args) > 1 else None))
        elif packet.startswith("43"):
            rest = packet[2:]
            if rest.startswith("/"):
                rest = rest.split(",", 1)[1]
            ack_id = int(rest[: len(rest) - len(rest.lstrip("0123456789"))])
            pending = self._acks.pop(ack_id, None)
            if pending is not None and not pending.done():
                pending.set_result(json.loads(rest.lstrip("0123456789")))

    async def call(self, event: str, data: Any, timeout: float = 5) -> list[Any]:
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
        return await asyncio.wait_for(self._inbox.get(), timeout)

    async def disconnect(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.send("1")
            except websockets.exceptions.ConnectionClosed:
                pass
            await self._ws.close()
            self._ws = None
        if self._reader is not None:
            await self._reader
            self._reader = None


class NotifierServer:
    """Run the notifier's ASGI app on a loopback port for real socket tests."""

    def __init__(self, notifier: ReplayUimNotifier):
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
        assert self.loop is not None
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return await asyncio.wrap_future(future)


def _notifier(rooms: set[str] | None = None, standby: str | None = None) -> ReplayUimNotifier:
    return ReplayUimNotifier(
        secret=SECRET,
        room_lookup=lambda: rooms or {ROOM},
        standby=standby,
    )


async def test_socket_handshake_rejects_bad_tokens_and_accepts_minted() -> None:
    notifier = _notifier()
    server = NotifierServer(notifier)
    await server.start()
    try:
        client = UimSocketClient()
        with pytest.raises(socketio.exceptions.ConnectionError):
            await client.connect(server.url, token="not-a-jwt")
        token = mint_token(SECRET, session_id="s-1", conversation=CONVERSATION)
        client = UimSocketClient()
        await client.connect(server.url, token=token)
        await client.disconnect()
    finally:
        await server.stop()


async def test_join_relay_and_leave_round_trip() -> None:
    notifier = _notifier()
    token = mint_token(SECRET, session_id="s-1", conversation=CONVERSATION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        assert await client.call("join-conversation", CONVERSATION) == [True, ROOM]
        payload = {"conversation": CONVERSATION, "type": "NEW_MESSAGE", "newMessagePayload": {"content": "hi"}}
        await server.call(
            notifier.relay(
                "new-message-event",
                conversation=CONVERSATION,
                data=json.dumps(payload),
                publish_time="2026-09-15T10:00:00Z",
                message_id="m-1",
            )
        )
        event_name, body = await client.receive(timeout=5)
        assert event_name == "new-message-event"
        assert body["conversation_name"] == ROOM
        assert body["data"] == json.dumps(payload)
        assert body["data_type"] == "new-message-event"
        assert await client.call("leave-conversation", CONVERSATION) == [True, ROOM]
    finally:
        await client.disconnect()
        await server.stop()


async def test_join_rejects_unknown_room_and_foreign_conversation() -> None:
    notifier = _notifier()
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        # A bound token may only join its own replay room.
        token = mint_token(SECRET, session_id="s-1", conversation=STANDBY_CONVERSATION)
        await client.connect(server.url, token=token)
        assert await client.call("join-conversation", CONVERSATION) == [False]
        # Even unbound tokens cannot join a room no player serves.
        open_client = UimSocketClient()
        await open_client.connect(server.url, token=mint_token(SECRET, session_id="s-2"))
        unknown = f"{PARENT}/conversations/not-a-replay"
        assert await open_client.call("join-conversation", unknown) == [False]
        await open_client.disconnect()
    finally:
        await client.disconnect()
        await server.stop()


async def test_lifecycle_remembered_for_late_joiners_and_restored_on_rewind() -> None:
    notifier = _notifier()
    server = NotifierServer(notifier)
    await server.start()
    started = {"type": "CONVERSATION_STARTED", "conversation": CONVERSATION}
    await server.call(
        notifier.relay(
            "conversation-lifecycle-event",
            conversation=CONVERSATION,
            data=json.dumps(started),
            publish_time=None,
            message_id="lc-1",
        )
    )
    token = mint_token(SECRET, session_id="s-1")
    try:
        client = UimSocketClient()
        await client.connect(server.url, token=token)
        join = asyncio.create_task(client.call("join-conversation", CONVERSATION))
        event_name, body = await client.receive(timeout=5)
        assert await join == [True, ROOM]
        assert event_name == "conversation-lifecycle-event"
        assert body["message_id"] == "lc-1"
        await client.disconnect()

        # A backward seek restores the remembered boundary; the next joiner
        # replays the restored envelope, not the discarded tail's.
        await server.call(_restore(notifier, CONVERSATION, started))
        second = UimSocketClient()
        await second.connect(server.url, token=token)
        join = asyncio.create_task(second.call("join-conversation", CONVERSATION))
        event_name, body = await second.receive(timeout=5)
        assert await join == [True, ROOM]
        assert body["message_id"] == "lc-restored"
        await second.disconnect()
    finally:
        await server.stop()


def _restore(notifier: ReplayUimNotifier, conversation: str, payload: dict[str, Any]):
    async def run() -> None:
        notifier.restore_lifecycle(
            conversation=conversation,
            data=json.dumps(payload),
            publish_time=None,
            message_id="lc-restored",
        )

    return run()


async def test_standby_join_paints_idle_chrome() -> None:
    notifier = _notifier(rooms=set(), standby=STANDBY_CONVERSATION)
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=mint_token(SECRET, session_id="s-1"))
        join = asyncio.create_task(client.call("join-conversation", STANDBY_CONVERSATION))
        event_name, body = await client.receive(timeout=5)
        assert await join == [True, strip_location(STANDBY_CONVERSATION)]
        assert event_name == "conversation-lifecycle-event"
        assert json.loads(body["data"]) == {
            "type": "CONVERSATION_STARTED",
            "conversation": STANDBY_CONVERSATION,
        }
    finally:
        await client.disconnect()
        await server.stop()


async def test_wait_for_join_reports_only_joins_after_the_stamp() -> None:
    notifier = _notifier()
    token = mint_token(SECRET, session_id="s-1")
    server = NotifierServer(notifier)
    await server.start()
    client = UimSocketClient()
    try:
        await client.connect(server.url, token=token)
        await client.call("join-conversation", CONVERSATION)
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


# -- HTTP app: token, controls, proxy ----------------------------------------


def _uim_app(pack: Path) -> Any:
    """A bare app seating the runtime routers with a known token secret, so
    tests can mint foreign-room tokens for the proxy authorization checks."""
    from fastapi import FastAPI

    from companion_replay.package import library_from_artifacts, load_selected_pack
    from companion_replay.uim_runtime.proxy import build_proxy_router
    from companion_replay.uim_runtime.runtime import (
        ReplayUimRuntime,
        build_control_router,
        build_token_router,
    )

    artifact = load_selected_pack(config(pack))
    library = library_from_artifacts((artifact,), artifact)
    runtime = ReplayUimRuntime(lambda: library, secret=SECRET)
    app = FastAPI()
    app.include_router(build_token_router(runtime))
    app.include_router(build_proxy_router(runtime))
    app.include_router(build_control_router(runtime), prefix="/api/replay")
    return app


@pytest.fixture
def client():
    with TestClient(_uim_app(PACK)) as test_client:
        yield test_client


@pytest.fixture
def summary_pack(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "packageId": "summary-pack",
                "displayName": "Summary pack",
                "disclaimer": "Scripted demo",
                "customerCard": {"fields": [], "activity": []},
                "source": {"kind": "authored", "frames": "click-thru.json"},
            }
        )
    )
    (tmp_path / "click-thru.json").write_text(
        json.dumps(
            {
                "schemaVersion": 2,
                "beats": [
                    {"title": "Open", "highlight": "transcript", "caller": "An example question."},
                    {
                        "title": "Wrap",
                        "highlight": "summary",
                        "summary": {"sections": {"situation": "The example issue."}},
                    },
                ],
            }
        )
    )
    return tmp_path


def _token(client: TestClient) -> dict[str, Any]:
    response = client.post("/api/v1/uim/notifier-token", json={})
    assert response.status_code == 200
    return response.json()


def test_full_app_composes_runtime_routes():
    """create_app mounts token, controls and the proxy alongside artifacts."""
    with TestClient(create_app(config(PACK))) as client:
        session = client.post("/api/v1/uim/notifier-token", json={})
        assert session.status_code == 200
        headers = {"Authorization": f"Bearer {session.json()['token']}"}
        conversation = session.json()["conversation"]
        path = f"/api/v1/uim/df/v2beta1/{conversation}"
        assert client.get(path, headers=headers).status_code == 200
        assert client.get("/api/replay/uim/status").json()["total"] > 0
        assert client.get("/api/replay/recording").status_code == 200


def test_notifier_token_route_mints_bound_session(client):
    session = _token(client)
    assert session["token"]
    assert session["conversationProfile"] == CONVERSATION_PROFILE
    assert session["standbyConversation"] == STANDBY_CONVERSATION
    assert session["conversation"] == CONVERSATION
    unknown = client.post("/api/v1/uim/notifier-token", json={"replayId": "missing"})
    assert unknown.status_code == 404
    bad = client.post("/api/v1/uim/notifier-token", json={"replayId": 42})
    assert bad.status_code == 422


def test_control_routes_drive_the_tape_cursor(client):
    status = client.get("/api/replay/uim/status")
    assert status.status_code == 200
    body = status.json()
    assert body["step"] == 0 and body["total"] > 0 and len(body["beats"]) == 8

    forward = client.post("/api/replay/uim/seek", json={"step": 4})
    assert forward.status_code == 200 and forward.json()["remount"] is False
    assert forward.json()["step"] == 4

    backward = client.post("/api/replay/uim/seek", json={"step": 1})
    assert backward.status_code == 200 and backward.json()["remount"] is True

    out_of_range = client.post("/api/replay/uim/seek", json={"step": 9999})
    assert out_of_range.status_code == 422
    not_an_int = client.post("/api/replay/uim/seek", json={"step": "3"})
    assert not_an_int.status_code == 422

    pause = client.post("/api/replay/uim/pause", json={})
    assert pause.json()["playing"] is False
    restart = client.post("/api/replay/uim/restart", json={})
    assert restart.json()["step"] == 0 and restart.json()["remount"] is True


def test_proxy_requires_token_and_scopes_to_replay_names(client):
    path = f"/api/v1/uim/df/v2beta1/{CONVERSATION}"
    assert client.get(path).status_code == 401
    session = _token(client)
    headers = {"Authorization": f"Bearer {session['token']}"}
    conversation = client.get(path, headers=headers)
    assert conversation.status_code == 200
    assert conversation.json()["name"] == CONVERSATION
    assert conversation.json()["lifecycleState"] == "IN_PROGRESS"

    # A token bound to another replay room cannot read this conversation.
    foreign = mint_token(SECRET, session_id="s-x", conversation=f"{PARENT}/conversations/other")
    response = client.get(path, headers={"Authorization": f"Bearer {foreign}"})
    assert response.status_code == 403
    # Paths outside the reserved replay parent are refused outright.
    assert client.get(
        "/api/v1/uim/df/v2beta1/projects/live/locations/us/conversations/x",
        headers=headers,
    ).status_code == 403


def test_proxy_participants_messages_and_standby(client):
    session = _token(client)
    headers = {"Authorization": f"Bearer {session['token']}"}
    base = f"/api/v1/uim/df/v2beta1/{CONVERSATION}"
    participants = client.get(f"{base}/participants", headers=headers)
    assert {p["role"] for p in participants.json()["participants"]} == {"HUMAN_AGENT", "END_USER"}

    # The transcript listing only serves the delivered prefix.
    assert client.get(f"{base}/messages", headers=headers).json()["messages"] == []
    client.post("/api/replay/uim/seek", json={"step": 6})
    messages = client.get(f"{base}/messages", headers=headers).json()["messages"]
    assert messages and all(m["name"].startswith(CONVERSATION) for m in messages)

    # The standby conversation answers locally and stays display-only.
    standby = f"/api/v1/uim/df/v2beta1/{STANDBY_CONVERSATION}"
    assert client.get(standby, headers=headers).json()["lifecycleState"] == "IN_PROGRESS"
    assert client.get(f"{standby}/participants", headers=headers).json()["participants"]
    assert client.post(f"{standby}/messages", headers=headers, json={}).status_code == 409


def test_proxy_analyze_content_answers_scripted_replies_and_tool_confirms(client, tape):
    session = _token(client)
    headers = {"Authorization": f"Bearer {session['token']}"}
    base = f"/api/v1/uim/df/v2beta1/{CONVERSATION}"

    # Advance the tape so the scripted ask's beat has played.
    client.post("/api/replay/uim/seek", json={"step": 20})
    assert tape.replies
    row = tape.replies[0]
    response = client.post(
        f"{base}/participants/agent:analyzeContent",
        headers=headers,
        json={"textInput": {"companionQuery": row.match}},
    )
    assert response.status_code == 200
    results = response.json()["humanAgentSuggestionResults"]
    assert results[0]["generateCompanionSuggestionsResponse"]["companionSuggestion"]["reactiveResponse"]["response"]

    record = next(iter(tape.tool_outcomes)).replace("{conversation}", CONVERSATION)
    confirmed = client.post(
        f"{base}/participants/agent:analyzeContent",
        headers=headers,
        json={"suggestionInput": {"answerRecord": record}},
    )
    calls = confirmed.json()["humanAgentSuggestionResults"][0][
        "generateCompanionSuggestionsResponse"
    ]["companionSuggestion"]["guidances"][0]["toolCalls"]
    assert "toolCallResult" in calls[0]["toolCallInfo"]

    # Unrelated asks return an empty provider-shaped result set.
    empty = client.post(
        f"{base}/participants/agent:analyzeContent",
        headers=headers,
        json={"textInput": {"companionQuery": "nothing scripted here"}},
    )
    assert empty.json()["humanAgentSuggestionResults"] == []


def test_proxy_summary_and_conversation_profile(client, summary_pack):
    session = _token(client)
    headers = {"Authorization": f"Bearer {session['token']}"}
    profile = client.get(
        f"/api/v1/uim/df/v2beta1/{CONVERSATION_PROFILE}", headers=headers
    )
    assert profile.status_code == 200
    assert profile.json()["name"] == CONVERSATION_PROFILE

    base = f"/api/v1/uim/df/v2beta1/{CONVERSATION}"
    completed = client.post(f"{base}:complete", headers=headers, json={})
    assert completed.json()["lifecycleState"] == "COMPLETED"

    # A pack that authors a summary serves it once that beat has delivered.
    with TestClient(_uim_app(summary_pack)) as summary_client:
        conversation = replay_conversation_name("summary-pack")
        summary_base = f"/api/v1/uim/df/v2beta1/{conversation}"
        session = summary_client.post("/api/v1/uim/notifier-token", json={})
        headers = {"Authorization": f"Bearer {session.json()['token']}"}
        summary = summary_client.post(
            f"{summary_base}/suggestions:suggestConversationSummary", headers=headers, json={}
        )
        assert summary.status_code == 200 and summary.json()["summary"] == {}
        total = summary_client.get("/api/replay/uim/status").json()["total"]
        summary_client.post("/api/replay/uim/seek", json={"step": total})
        summary = summary_client.post(
            f"{summary_base}/suggestions:suggestConversationSummary", headers=headers, json={}
        )
        body = summary.json()["summary"]
        assert body["answerRecord"].startswith(conversation)
        assert body["text"] == "The example issue."
