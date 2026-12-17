"""Canned Dialogflow upstream for the UIM proxy — hermetic and dev paths.

The Google connector's REST calls reach the gateway proxy Dialogflow-shaped;
this answers the module's bound-conversation init reads with canned resources,
mirroring the replay proxy's shapes, so the real gstatic module finishes
mounting without ADC. Records every forwarded call for reports.
"""

from __future__ import annotations

import json
import re

import httpx


class CannedUimUpstream:
    """`UimTokenSource` + `RequestFn` stand-in for Dialogflow."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def token(self) -> str:
        return "hermetic-upstream-token"

    async def request(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> httpx.Response:
        self.calls.append((method, url))
        tail = url.split("/v2beta1/", 1)[-1]

        def respond(payload: dict) -> httpx.Response:
            return httpx.Response(200, json=payload, headers={"content-type": "application/json"})

        participant = re.search(r"/conversations/[^/]+/participants/([^/:]+)$", tail)
        if re.search(r"/conversationProfiles/[^/]+$", tail):
            return respond({
                "name": tail,
                "displayName": "Hermetic surface",
                "humanAgentAssistantConfig": {"suggestionConfig": {"featureConfigs": []}},
            })
        conv = re.search(r"(projects/[^/]+/locations/[^/]+/conversations/[^/:]+)", tail)
        name = conv.group(1) if conv else tail
        if method == "GET" and tail.endswith("/participants"):
            return respond({"participants": [
                {"name": f"{name}/participants/agent", "role": "HUMAN_AGENT"},
                {"name": f"{name}/participants/customer", "role": "END_USER"},
            ]})
        if participant is not None:
            base = {"name": f"{name}/participants/{participant.group(1)}",
                    "role": "HUMAN_AGENT" if participant.group(1) == "agent" else "END_USER"}
            if method == "PATCH" and body:
                try:
                    base.update(json.loads(body))
                except ValueError:
                    pass
            return respond(base)
        if method == "POST" and tail.endswith("/participants"):
            return respond({"name": f"{name}/participants/agent", "role": "HUMAN_AGENT"})
        if method == "GET" and tail.endswith("/messages"):
            return respond({"messages": []})
        if method == "POST" and tail.endswith(":analyzeContent"):
            return respond({"humanAgentSuggestionResults": []})
        if method == "POST" and tail.endswith(":suggestConversationSummary"):
            return respond({"summary": {}})
        if method == "GET" and conv is not None and tail.rstrip("/") == name:
            return respond({
                "name": name,
                "lifecycleState": "IN_PROGRESS",
                "conversationProfile": (
                    "projects/neutral-project/locations/us-central1"
                    "/conversationProfiles/neutral-profile"
                ),
                "conversationStage": "HUMAN_ASSIST_STAGE",
                "startTime": "2026-09-16T12:00:00Z",
            })
        return respond({})
