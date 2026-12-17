"""Replay UIM runtime composition: synthetic names, token, proxy, controls.

One ``ReplayUimRuntime`` owns the notifier, one player per compiled artifact,
and the two HTTP surfaces the module talks to — the connector's
``notifier-token`` POST and the local-only ``df/v2beta1`` REST proxy — plus
the replay control routes the host page drives (status/play/pause/seek/
restart). Every name lives under a reserved ``projects/replay/locations/global``
parent so proxy paths are validated against replay conversations only; nothing
here can name a live provider resource.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from companion_replay.package import ReplayArtifact, ReplayLibrary
from companion_replay.uim_runtime.notifier import (
    ReplayUimNotifier,
    decode_token,
    strip_location,
)
from companion_replay.uim_runtime.player import ReplayPlayer
from companion_replay.uim_runtime.workflow_state import WorkflowTransitionError

# Reserved synthetic parent every replay name hangs under.
PROJECT = "replay"
LOCATION = "global"
PARENT = f"projects/{PROJECT}/locations/{LOCATION}"
CONVERSATION_PROFILE = f"{PARENT}/conversationProfiles/replay-profile"
STANDBY_CONVERSATION = f"{PARENT}/conversations/standby"


def replay_conversation_name(package_id: str) -> str:
    """The synthetic provider conversation a pack's tape plays through."""
    return f"{PARENT}/conversations/replay-{package_id}"


def _now() -> str:
    return datetime.now(tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json(payload: Any, status: int = 200) -> Response:
    return Response(
        content=json.dumps(payload), status_code=status, media_type="application/json"
    )


class ReplayUimRuntime:
    """Owns notifier + players for one loaded library; cheap to construct."""

    def __init__(
        self,
        get_library: Callable[[], ReplayLibrary | None],
        *,
        secret: str | None = None,
    ):
        self._get_library = get_library
        self._secret = secret or secrets.token_hex(32)
        self._players: dict[str, ReplayPlayer] = {}  # package_id -> player
        self._by_conversation: dict[str, ReplayPlayer] = {}
        self.notifier = ReplayUimNotifier(
            secret=self._secret,
            room_lookup=self._rooms,
            standby=STANDBY_CONVERSATION,
        )

    # -- Player resolution ---------------------------------------------------

    def _artifact(self, replay_id: str | None) -> ReplayArtifact | None:
        library = self._get_library()
        if library is None:
            return None
        if replay_id is None:
            return library.default
        return next(
            (artifact for artifact in library.artifacts if artifact.replay_id == replay_id),
            None,
        )

    def player_for(self, replay_id: str | None) -> ReplayPlayer | None:
        """Resolve (creating on demand) the player a replayId selects."""
        artifact = self._artifact(replay_id)
        if artifact is None or artifact.tape is None:
            return None
        player = self._players.get(artifact.package_id)
        if player is None:
            player = ReplayPlayer(
                tape=artifact.tape,
                conversation=replay_conversation_name(artifact.package_id),
                notifier=self.notifier,
            )
            self._players[artifact.package_id] = player
            self._by_conversation[player.conversation] = player
        return player

    def player_for_conversation(self, conversation: str) -> ReplayPlayer | None:
        return self._by_conversation.get(conversation)

    def _rooms(self) -> set[str]:
        return {
            strip_location(player.conversation) for player in self._players.values()
        }

    def mint_token(self, player: ReplayPlayer) -> dict[str, Any]:
        session = f"replay-{uuid.uuid4().hex[:16]}"
        return {
            "token": self.notifier.mint_token(
                session_id=session, conversation=player.conversation
            ),
            "conversationProfile": CONVERSATION_PROFILE,
            "standbyConversation": STANDBY_CONVERSATION,
            "conversation": player.conversation,
        }

    def decode(self, request: Request) -> dict[str, Any] | None:
        header = request.headers.get("authorization", "")
        token = header.removeprefix("Bearer ").strip()
        return decode_token(self._secret, token) if token else None

    async def aclose(self) -> None:
        await asyncio.gather(
            *(player.aclose() for player in self._players.values()),
            return_exceptions=True,
        )


def build_token_router(runtime: ReplayUimRuntime) -> APIRouter:
    """``POST /api/v1/uim/notifier-token`` — same shape as the live route."""
    router = APIRouter(prefix="/api/v1/uim", tags=["uim-connector"])

    @router.post("/notifier-token")
    async def notifier_token(request: Request) -> Response:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        replay_id = body.get("replayId") if isinstance(body, dict) else None
        if replay_id is not None and not isinstance(replay_id, str):
            return JSONResponse({"detail": "replayId must be a string."}, status_code=422)
        player = runtime.player_for(replay_id)
        if player is None:
            return JSONResponse(
                {"detail": "The selected replay has no UI-module tape."}, status_code=404
            )
        return JSONResponse(runtime.mint_token(player))

    return router


def build_control_router(runtime: ReplayUimRuntime) -> APIRouter:
    """Replay control endpoints the host page drives; mounted under /api/replay."""
    router = APIRouter(prefix="/uim", tags=["replay-uim"])

    async def status_player(request: Request) -> ReplayPlayer:
        replay_id = request.query_params.get("replayId")
        player = runtime.player_for(replay_id)
        if player is None:
            raise HTTPException(404, "The selected replay has no UI-module tape.")
        return player

    async def control_player(request: Request) -> tuple[ReplayPlayer, dict[str, Any]]:
        try:
            body = await request.json()
        except ValueError:
            body = {}
        replay_id = body.get("replayId") if isinstance(body, dict) else None
        if replay_id is not None and not isinstance(replay_id, str):
            raise HTTPException(422, "replayId must be a string.")
        player = runtime.player_for(replay_id)
        if player is None:
            raise HTTPException(404, "The selected replay has no UI-module tape.")
        return player, body

    @router.get("/status")
    async def status(request: Request) -> Response:
        player = await status_player(request)
        return _json(player.status())

    @router.post("/play")
    async def play(request: Request) -> Response:
        player, _ = await control_player(request)
        return _json(await player.play())

    @router.post("/pause")
    async def pause(request: Request) -> Response:
        player, _ = await control_player(request)
        return _json(player.pause())

    @router.post("/seek")
    async def seek(request: Request) -> Response:
        player, body = await control_player(request)
        target = body.get("step")
        if not isinstance(target, int) or isinstance(target, bool):
            raise HTTPException(422, "step must be an integer inside the tape.")
        try:
            result = await player.seek(target)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return _json(result)

    @router.post("/restart")
    async def restart(request: Request) -> Response:
        player, _ = await control_player(request)
        return _json(await player.restart())

    @router.post("/workflow-action")
    async def workflow_action(request: Request) -> Response:
        player, body = await control_player(request)
        try:
            result = await player.apply_workflow_action(body)
        except WorkflowTransitionError as error:
            raise HTTPException(409, str(error)) from None
        return _json(result)

    return router


__all__ = [
    "CONVERSATION_PROFILE",
    "PARENT",
    "STANDBY_CONVERSATION",
    "ReplayUimRuntime",
    "build_control_router",
    "build_token_router",
    "replay_conversation_name",
]
