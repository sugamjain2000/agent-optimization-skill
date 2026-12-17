"""The module's Dialogflow-shaped REST surface, answered entirely locally.

Every request carries the replay notifier token as its ``Authorization``
header, paths must hang under the reserved ``projects/replay`` parent, and a
token minted for one replay conversation cannot touch another's. Reads are
canned resources bound to the session conversation; ``analyzeContent`` is
answered from the tape's reply table and tool-outcome map — there is no
upstream provider to forward to.
"""

from __future__ import annotations

import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response

from companion_replay.uim_runtime.player import ReplayPlayer
from companion_replay.uim_runtime.runtime import (
    CONVERSATION_PROFILE,
    PARENT,
    STANDBY_CONVERSATION,
    ReplayUimRuntime,
    _json,
    _now,
)
from companion_replay.uim_runtime.tape import substitute
from companion_replay.uim_runtime.workflow_state import WorkflowTransitionError

_STANDBY_TAIL = re.compile(
    r"^conversations/standby(?:/participants(?:/(?P<pid>[A-Za-z0-9_-]+))?|/messages)?$"
)
_PARTICIPANTS = {
    "agent": ("HUMAN_AGENT", "agent"),
    "customer": ("END_USER", "customer"),
}


def _participant(conversation: str, pid: str, patch: dict[str, Any] | None = None) -> dict[str, Any]:
    role, _ = _PARTICIPANTS.get(pid, ("HUMAN_AGENT", pid))
    participant = {"name": f"{conversation}/participants/{pid}", "role": role}
    if patch:
        participant.update(patch)
    return participant


def _conversation_resource(player: ReplayPlayer) -> dict[str, Any]:
    return {
        "name": player.conversation,
        "lifecycleState": "COMPLETED" if player.finished else "IN_PROGRESS",
        "conversationProfile": CONVERSATION_PROFILE,
        "conversationStage": "HUMAN_ASSIST_STAGE",
        "startTime": _now(),
    }


def _standby_reply(method: str, tail: str, body: bytes | None) -> Response | None:
    """Answer the standby conversation locally; display-only, never written."""
    match = _STANDBY_TAIL.fullmatch(tail)
    agent = _participant(STANDBY_CONVERSATION, "agent")
    customer = _participant(STANDBY_CONVERSATION, "customer")
    if method == "GET" and match:
        if tail.endswith("/messages"):
            payload: dict[str, Any] = {"messages": []}
        elif match.group("pid"):
            payload = agent if match.group("pid") == "agent" else customer
        elif tail.endswith("/participants"):
            payload = {"participants": [agent, customer]}
        else:
            payload = {
                "name": STANDBY_CONVERSATION,
                "lifecycleState": "IN_PROGRESS",
                "conversationProfile": CONVERSATION_PROFILE,
                "startTime": _now(),
            }
        return _json(payload)
    if method == "PATCH" and match and match.group("pid"):
        patch: dict[str, Any] = {}
        if body:
            try:
                parsed = json.loads(body)
                if isinstance(parsed, dict):
                    patch = parsed
            except ValueError:
                patch = {}
        base = agent if match.group("pid") == "agent" else customer
        return _json({**base, **patch})
    if tail.startswith("conversations/standby"):
        raise HTTPException(409, "The standby conversation is display-only.")
    return None


async def _analyze_content(player: ReplayPlayer, body: bytes | None) -> Response:
    request: dict[str, Any] = {}
    if body:
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                request = parsed
        except ValueError:
            request = {}
    text_input = request.get("textInput") or {}
    suggestion_input = request.get("suggestionInput") or {}
    companion_input = request.get("companionSuggestionInput") or {}
    if isinstance(text_input.get("companionQuery"), str):
        return _json(player.reply(text_input["companionQuery"]))
    if isinstance(suggestion_input.get("answerRecord"), str):
        # Tool gate actions (CONFIRM and friends) resolve through the tape's
        # outcome table or local /answerRecords/local-tool-* confirmation.
        return _json(player.tool_outcome(suggestion_input["answerRecord"], request))
    if isinstance(companion_input.get("workflowState"), dict) or isinstance(
        request.get("action"), str
    ):
        try:
            return _json(await player.apply_workflow_action(request))
        except WorkflowTransitionError as error:
            raise HTTPException(409, str(error)) from None
    return _json({"humanAgentSuggestionResults": []})


def build_proxy_router(runtime: ReplayUimRuntime) -> APIRouter:
    """The module's Dialogflow REST surface, answered entirely locally."""
    router = APIRouter(prefix="/api/v1/uim/df/v2beta1", tags=["uim-connector"])

    @router.api_route("/{path:path}", methods=["GET", "POST", "PATCH"])
    async def forward(path: str, request: Request) -> Response:
        claims = runtime.decode(request)
        if claims is None:
            raise HTTPException(401, "A replay notifier token is required.")
        if not path.startswith(PARENT + "/"):
            raise HTTPException(403, "The provider path is not allowed.")
        tail = path[len(PARENT) + 1 :]
        body = await request.body()

        profile = re.fullmatch(r"conversationProfiles/(?P<pid>[A-Za-z0-9_-]+)", tail)
        if profile is not None:
            if request.method != "GET" or f"{PARENT}/{tail}" != CONVERSATION_PROFILE:
                raise HTTPException(404, "No such replay conversation profile.")
            return _json(
                {
                    "name": CONVERSATION_PROFILE,
                    "displayName": "Companion Replay",
                    "humanAgentAssistantConfig": {
                        "suggestionConfig": {"featureConfigs": []},
                    },
                }
            )

        bound = claims.get("conv")
        standby = _standby_reply(request.method, tail, body)
        if standby is not None:
            return standby

        if tail == "conversations" and request.method == "POST":
            # Defensive create: the GET path always succeeds, but a retried
            # init must still see a plausible resource name.
            if not isinstance(bound, str):
                raise HTTPException(403, "The token names no replay conversation.")
            return _json({"name": bound})

        conv = re.match(r"^conversations/(?P<cid>[A-Za-z0-9_-]+)(?P<rest>/.*|:.*)?$", tail)
        if conv is None:
            free = re.fullmatch(
                r"answerRecords/[A-Za-z0-9_-]+"
                r"|suggestions:searchKnowledge"
                r"|statelessSuggestion:generate",
                tail,
            )
            if free is not None and request.method in {"POST", "PATCH"}:
                if tail.startswith("answerRecords/"):
                    return _json({"name": f"{PARENT}/{tail}"})
                return _json({})
            raise HTTPException(404, "The provider path is not a replay resource.")

        conversation = f"{PARENT}/conversations/{conv.group('cid')}"
        player = runtime.player_for_conversation(conversation)
        if player is None:
            raise HTTPException(404, "No such replay conversation.")
        if isinstance(bound, str) and bound != conversation:
            raise HTTPException(403, "The token is bound to another replay conversation.")

        rest = (conv.group("rest") or "").lstrip("/")
        if request.method == "GET" and rest == "":
            return _json(_conversation_resource(player))
        if rest == "participants":
            if request.method == "GET":
                return _json(
                    {
                        "participants": [
                            _participant(conversation, "agent"),
                            _participant(conversation, "customer"),
                        ]
                    }
                )
            if request.method == "POST":
                pid = "participant"
                try:
                    request_body = json.loads(body) if body else {}
                    if isinstance(request_body.get("participant"), dict):
                        role = request_body["participant"].get("role")
                        pid = next(
                            (
                                key
                                for key, value in _PARTICIPANTS.items()
                                if value[0] == role
                            ),
                            pid,
                        )
                except ValueError:
                    pass
                return _json(_participant(conversation, pid))
        member = re.fullmatch(r"participants/(?P<pid>[A-Za-z0-9_-]+)", rest)
        if member is not None:
            pid = member.group("pid")
            if request.method == "GET":
                return _json(_participant(conversation, pid))
            if request.method == "PATCH":
                patch: dict[str, Any] = {}
                if body:
                    try:
                        parsed = json.loads(body)
                        if isinstance(parsed, dict):
                            patch = parsed
                    except ValueError:
                        patch = {}
                return _json(_participant(conversation, pid, patch))
        if rest == "messages" and request.method == "GET":
            messages = [
                step.payload["newMessagePayload"]
                for step in player.tape.steps[: player.step]
                if step.data_type == "new-message-event"
            ]
            return _json(
                {
                    "messages": [
                        substitute(message, conversation) for message in messages
                    ]
                }
            )
        if rest.endswith(":analyzeContent") and request.method == "POST":
            return await _analyze_content(player, body)
        if rest == ":complete" and request.method == "POST":
            resource = _conversation_resource(player)
            resource["lifecycleState"] = "COMPLETED"
            return _json(resource)
        if rest == "suggestions:suggestConversationSummary" and request.method == "POST":
            return _json({"summary": player.latest_summary() or {}})
        if rest.startswith("suggestions:") and request.method == "POST":
            return _json({})
        raise HTTPException(404, "The provider path is not a replay resource.")

    return router


__all__ = ["build_proxy_router"]
