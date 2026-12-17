"""Socket.IO notifier matching Google's ui-connector protocol.

Mirrors ui-connector/main.py: JWT handshake via ``auth.token``, rooms named by
the conversation name with its ``/locations/<id>`` segment stripped,
``join-conversation``/``leave-conversation`` client events, and ``stream-request``
/``end-stream`` 3-step gRPC-WebChannel bridging for
``StreamingReactiveCompanionSuggestions``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
import jwt
import socketio  # type: ignore[import-untyped]

from companion_gateway.uim.webchannel import (
    STREAMING_METHODS,
    WebChannelStream,
    conversation_of,
)

LOG = logging.getLogger(__name__)

TOKEN_TTL_SECONDS = 3600
MAX_LIFECYCLE_ROOMS = 50
ReplayAnswerLookup = Callable[[str, str], dict[str, Any] | None]


def strip_location(conversation_name: str) -> str:
    """Return a conversation name without its location id, as Google's connector does."""

    if "/locations/" in conversation_name:
        parts = conversation_name.split("/")
        return "/".join(parts[i] for i in (0, 1, -2, -1))
    return conversation_name


def standby_conversation(conversation_profile: str) -> str:
    """Reserved conversation the module subscribes to while no call is bound."""

    parent = conversation_profile.split("/conversationProfiles/", 1)[0]
    return f"{parent}/conversations/standby"


def mint_token(
    secret: str,
    *,
    session_id: str,
    conversation: str | None = None,
    now: float | None = None,
) -> str:
    now = now if now is not None else datetime.now(tz=UTC).timestamp()
    claims: dict[str, Any] = {
        "sub": session_id,
        "iat": int(now),
        "exp": int(now) + TOKEN_TTL_SECONDS,
    }
    if conversation:
        claims["conv"] = conversation
    return jwt.encode(claims, secret, algorithm="HS256")


def _envelope_has_suggestions(data: str) -> bool:
    try:
        parsed = json.loads(data)
    except (TypeError, ValueError):
        return False
    if not isinstance(parsed, dict):
        return False
    for key in ("suggestionResults", "humanAgentSuggestionResults"):
        items = parsed.get(key)
        if isinstance(items, list) and len(items) > 0:
            return True
    if isinstance(parsed.get("guidance"), dict) and parsed["guidance"]:
        return True
    if isinstance(parsed.get("guidances"), list) and len(parsed["guidances"]) > 0:
        return True
    return False


class UimNotifier:
    """Socket.IO server plus raw-payload relay and gRPC-WebChannel reactive bridge."""

    def __init__(
        self,
        *,
        secret: str,
        binding_lookup: Callable[[], str | None],
        standby: str | None = None,
        agent_participant_lookup: Callable[[], str | None] | None = None,
        replay_answer_lookup: ReplayAnswerLookup | None = None,
        webchannel_client_factory: Callable[[], httpx.AsyncClient] | None = None,
        webchannel_token_provider: (
            Callable[[str], dict[str, str] | Awaitable[dict[str, str]]] | None
        ) = None,
    ) -> None:
        if len(secret) < 32:
            raise ValueError("UimNotifier requires a 32+ character secret")
        self._secret = secret
        self._binding_lookup = binding_lookup
        self._standby = standby
        self._agent_participant_lookup = agent_participant_lookup
        self._replay_answer_lookup = replay_answer_lookup
        self._webchannel_client_factory = webchannel_client_factory
        self._webchannel_token_provider = webchannel_token_provider
        self._active_streams: dict[tuple[str, str], WebChannelStream] = {}
        self._lifecycle: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._history: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._reactive_pushes: OrderedDict[str, list[dict[str, Any]]] = OrderedDict()
        self._joins: dict[str, float] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self.namespace = "/api/v1/uim"
        self.sio = socketio.AsyncServer(
            async_mode="asgi", cors_allowed_origins=[], namespaces=self.namespace
        )
        self.app = socketio.ASGIApp(self.sio, socketio_path="api/v1/uim/socket.io")

        @self.sio.event(namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def connect(sid: str, environ: dict[str, Any], auth: Any) -> bool:
            del environ
            self._loop = asyncio.get_running_loop()
            if isinstance(auth, dict) and isinstance(auth.get("token"), str):
                try:
                    claims = jwt.decode(auth["token"], self._secret, algorithms=["HS256"])
                except jwt.PyJWTError:
                    claims = None
                if claims and claims.get("sub"):
                    return True
            await self.sio.emit("unauthenticated", to=sid, namespace=self.namespace)
            raise ConnectionRefusedError("authentication failed")

        @self.sio.on("join-conversation", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def join_conversation(sid: str, message: Any) -> Any:
            if not isinstance(message, str):
                return False
            room = strip_location(message)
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
                return True, room
            try:
                bound = await asyncio.to_thread(self._binding_lookup)
            except Exception:
                LOG.warning("UIM join authorization lookup failed", exc_info=True)
                return False
            if not bound or room != strip_location(bound):
                LOG.info("Rejected join-conversation outside the bound conversation")
                return False
            await self.sio.enter_room(sid, room, namespace=self.namespace)
            self._joins[room] = asyncio.get_running_loop().time()
            remembered = self._lifecycle.get(room)
            if remembered is not None:
                await self.sio.emit(
                    "conversation-lifecycle-event", remembered, to=sid, namespace=self.namespace
                )
            prior_history = list(self._history.get(room, ()))
            for past in prior_history:
                await self.sio.emit(
                    past["data_type"], past, to=sid, namespace=self.namespace
                )
            if prior_history:

                async def _post_bootstrap_replay(target_sid: str, target_room: str) -> None:
                    await asyncio.sleep(0.75)
                    if target_sid not in self.sio.manager.get_participants(
                        self.namespace, target_room
                    ):
                        return
                    for item in list(self._history.get(target_room, ())):
                        await self.sio.emit(
                            item["data_type"], item, to=target_sid, namespace=self.namespace
                        )

                asyncio.create_task(_post_bootstrap_replay(sid, room))
            return True, room

        @self.sio.on("leave-conversation", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def leave_conversation(sid: str, message: Any) -> Any:
            if not isinstance(message, str):
                return False
            await self.sio.leave_room(sid, strip_location(message), namespace=self.namespace)
            return True, strip_location(message)

        @self.sio.on("stream-request", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def stream_request(sid: str, message: Any) -> Any:
            if not isinstance(message, dict):
                return False
            stream_id = message.get("streamId")
            payload = message.get("payload")
            if not isinstance(stream_id, str) or not isinstance(payload, dict):
                return False
            if payload.get("cancelReactiveQuery") is not None:
                active = self._active_streams.pop((sid, stream_id), None)
                if active is not None:
                    await active.cancel(payload)
                return True
            try:
                bound = await asyncio.to_thread(self._binding_lookup)
            except Exception:
                LOG.warning("UIM stream-request binding lookup failed", exc_info=True)
                return False
            if not bound:
                return False

            query = payload.get("textInput")
            if isinstance(query, str) and query.strip() and self._replay_answer_lookup is not None:
                matched = await asyncio.to_thread(self._replay_answer_lookup, bound, query.strip())
                if matched is not None:
                    results = (
                        matched.get("humanAgentSuggestionResults")
                        or matched.get("suggestionResults")
                        or []
                    )
                    first = results[0] if results and isinstance(results[0], dict) else {}
                    gen = first.get("generateCompanionSuggestionsResponse") or {}
                    cs = gen.get("companionSuggestion") or {}
                    rr = cs.get("reactiveResponse") or {}
                    resp_text = str(rr.get("response") or rr.get("answer") or "").strip()
                    if resp_text:
                        final_obj: dict[str, Any] = {"response": resp_text}
                        if isinstance(rr.get("groundingMetadata"), dict):
                            final_obj["groundingMetadata"] = rr["groundingMetadata"]
                        await self.sio.emit(
                            "stream-data",
                            {
                                "streamId": stream_id,
                                "payload": {
                                    "isFinal": True,
                                    "textMessageId": (
                                        f"msg-{int(datetime.now(tz=UTC).timestamp() * 1000)}"
                                    ),
                                    "answerRecord": gen.get("answerRecord")
                                    or f"{bound.rsplit('/conversations/', 1)[0]}/answerRecords/replay-reactive",
                                    "reactiveModeFinalResponse": final_obj,
                                },
                            },
                            to=sid,
                            namespace=self.namespace,
                        )
                    return True

            method = message.get("method")
            if method is not None and method not in STREAMING_METHODS:
                await self.sio.emit(
                    "stream-error",
                    {
                        "streamId": stream_id,
                        "payload": {
                            "error": {
                                "code": 12,
                                "status": "UNIMPLEMENTED",
                                "message": f"Unsupported streaming method: {method}",
                            }
                        },
                    },
                    to=sid,
                    namespace=self.namespace,
                )
                return False

            participant = payload.get("participant")
            if not participant:
                resolved_agent = (
                    await asyncio.to_thread(self._agent_participant_lookup)
                    if self._agent_participant_lookup is not None
                    else None
                )
                participant = resolved_agent or f"{bound}/participants/human-agent"
            if not isinstance(participant, str) or "/participants/" not in participant:
                await self.sio.emit(
                    "stream-error",
                    {
                        "streamId": stream_id,
                        "payload": {
                            "error": {
                                "code": 3,
                                "status": "INVALID_ARGUMENT",
                                "message": "payload.participant must be a participant resource name",
                            }
                        },
                    },
                    to=sid,
                    namespace=self.namespace,
                )
                return False
            if strip_location(conversation_of(participant)) != strip_location(bound):
                await self.sio.emit(
                    "stream-error",
                    {
                        "streamId": stream_id,
                        "payload": {
                            "error": {
                                "code": 7,
                                "status": "PERMISSION_DENIED",
                                "message": "Conversation is not owned by this session",
                            }
                        },
                    },
                    to=sid,
                    namespace=self.namespace,
                )
                return False

            prior = self._active_streams.pop((sid, stream_id), None)
            if prior is not None:
                await prior.close("replaced")

            forward_payload = dict(payload)
            forward_payload["participant"] = participant

            async def _emit_to_sid(event: str, data: dict[str, Any]) -> None:
                await self.sio.emit(event, data, to=sid, namespace=self.namespace)

            def _on_finished(finished: WebChannelStream) -> None:
                if self._active_streams.get((sid, stream_id)) is finished:
                    self._active_streams.pop((sid, stream_id), None)

            stream = WebChannelStream(
                stream_id,
                forward_payload,
                _emit_to_sid,
                on_finished=_on_finished,
                client_factory=self._webchannel_client_factory,
                token_provider=self._webchannel_token_provider,
            )
            self._active_streams[(sid, stream_id)] = stream
            stream.start()
            return True

        @self.sio.on("end-stream", namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def end_stream(sid: str, message: Any = None) -> Any:
            stream_id = (
                message.get("streamId")
                if isinstance(message, dict)
                else (message if isinstance(message, str) else None)
            )
            if not isinstance(stream_id, str) or not stream_id:
                return False
            active = self._active_streams.pop((sid, stream_id), None)
            if active is not None:
                await active.close("end-stream")
            return True

        @self.sio.event(namespace=self.namespace)  # type: ignore[untyped-decorator]
        async def disconnect(sid: str, *_reason: Any) -> None:
            for key in [k for k in self._active_streams if k[0] == sid]:
                active = self._active_streams.pop(key, None)
                if active is not None:
                    await active.close("disconnect")

    def mint_token(self, *, session_id: str, conversation: str | None = None) -> str:
        """Mint a join credential bound to one authorized session identity."""

        return mint_token(self._secret, session_id=session_id, conversation=conversation)

    def decode_token(self, token: str) -> dict[str, Any] | None:
        """Validate one minted token (with or without ``Bearer `` prefix)."""

        cleaned = token.removeprefix("Bearer ").strip() if token else ""
        try:
            claims = jwt.decode(cleaned, self._secret, algorithms=["HS256"])
        except jwt.PyJWTError:
            return None
        if not claims.get("sub"):
            return None
        return claims

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None:
        """Forward one raw provider payload to the conversation room, unmodified."""

        self._loop = asyncio.get_running_loop()
        room = strip_location(conversation)
        envelope = {
            "conversation_name": room,
            "data": data,
            "data_type": data_type,
            "publish_time": publish_time,
            "message_id": message_id,
            "ack_time": datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        if data_type == "conversation-lifecycle-event":
            finished = False
            try:
                finished = (json.loads(data) or {}).get("type") == "CONVERSATION_FINISHED"
            except (TypeError, ValueError):
                finished = False
            if finished:
                self._lifecycle.pop(room, None)
                self._history.pop(room, None)
                self._reactive_pushes.pop(room, None)
            else:
                self._lifecycle[room] = envelope
                self._lifecycle.move_to_end(room)
                while len(self._lifecycle) > MAX_LIFECYCLE_ROOMS:
                    self._lifecycle.popitem(last=False)
        elif _envelope_has_suggestions(data):
            history = self._history.setdefault(room, [])
            history.append(envelope)
            if len(history) > 64:
                del history[:-64]
            self._history.move_to_end(room)
            while len(self._history) > MAX_LIFECYCLE_ROOMS:
                self._history.popitem(last=False)
        if not any(self.sio.manager.get_participants(self.namespace, room)):
            LOG.info("UIM notifier relay skipped: no joined room for the conversation")
            return
        await self.sio.emit(
            data_type,
            envelope,
            room=room,
            namespace=self.namespace,
        )

    def record_reactive_push(self, conversation: str, payload: dict[str, Any]) -> None:
        """Buffer suggestion payloads in memory for immediate `:analyzeContent` reactive pickup."""

        room = strip_location(conversation)
        bucket = self._reactive_pushes.setdefault(room, [])
        bucket.append(payload)
        if len(bucket) > 64:
            del bucket[:-64]
        self._reactive_pushes.move_to_end(room)
        while len(self._reactive_pushes) > MAX_LIFECYCLE_ROOMS:
            self._reactive_pushes.popitem(last=False)

    def get_reactive_pushes(self, conversation: str) -> list[dict[str, Any]]:
        """Return buffered suggestion payloads for ``conversation``."""

        room = strip_location(conversation)
        return list(self._reactive_pushes.get(room, ()))

    def clear_history(self, conversation: str) -> None:
        """Clear buffered room history and reactive pushes on replay rewind/restart."""

        room = strip_location(conversation)
        self._history.pop(room, None)
        self._reactive_pushes.pop(room, None)

    def publish_workflow_state(
        self,
        conversation: str,
        workflow_state: dict[str, Any],
        sequence: int | None = None,
    ) -> None:
        """Broadcast a synthesized nonce-less workflowState frame to the UIM room."""

        answer_record = (
            f"{conversation}/answerRecords/workflow-{sequence}"
            if sequence is not None
            else f"{conversation}/answerRecords/workflow"
        )
        guidance: dict[str, Any] = {"workflowState": workflow_state}
        details = workflow_state.get("workflowDetails")
        if isinstance(details, dict) and details.get("workflow"):
            guidance["suggestedWorkflows"] = [
                {
                    "workflow": details["workflow"],
                    "displayName": details.get("displayName") or details["workflow"],
                }
            ]
        payload = {
            "conversation": conversation,
            "participant": f"{conversation}/participants/customer",
            "suggestionResults": [
                {
                    "generateCompanionSuggestionsResponse": {
                        "answerRecord": answer_record,
                        "suggestionIndex": 0,
                        "companionSuggestion": {
                            "guidances": [guidance],
                        },
                    }
                }
            ],
        }
        now = datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        message_id = f"workflow-{sequence}" if sequence is not None else "workflow-push"
        data_json = json.dumps(payload)

        def _schedule() -> None:
            asyncio.create_task(
                self.relay(
                    "human-agent-assistant-event",
                    conversation=conversation,
                    data=data_json,
                    publish_time=now,
                    message_id=message_id,
                )
            )

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        target_loop = running_loop or self._loop
        if target_loop is None:
            return
        if running_loop is target_loop:
            _schedule()
        else:
            try:
                target_loop.call_soon_threadsafe(_schedule)
            except RuntimeError:
                pass

    async def wait_for_join(
        self, conversation: str, *, after: float, timeout: float = 20.0
    ) -> bool:
        """Wait until a client joins the conversation's room after ``after``."""

        room = strip_location(conversation)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while loop.time() < deadline:
            if self._joins.get(room, 0.0) > after:
                return True
            await asyncio.sleep(0.05)
        return False

    async def wait_for_streams(self) -> None:
        """Wait for all active WebChannel streams to finish."""

        for stream in list(self._active_streams.values()):
            await stream.wait()


__all__ = [
    "ReplayAnswerLookup",
    "TOKEN_TTL_SECONDS",
    "UimNotifier",
    "mint_token",
    "standby_conversation",
    "strip_location",
]
