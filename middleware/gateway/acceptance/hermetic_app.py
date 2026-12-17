"""Test-only Uvicorn factory for paired and presenter browser acceptance.

This composes the production FastAPI graph with memory-backed state and
synthetic provider seams. It never discovers credentials or constructs a
cloud client.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any, cast

from fastapi import FastAPI, HTTPException, Response

from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ServerConfig,
    UimConfig,
)
from companion_gateway.main import create_app as create_production_app
from companion_gateway.media.provider_stream import (
    NormalizedBidiResponse,
    StartedProviderAudioStream,
)
from companion_gateway.presenter.service import PresenterAdmissionPort
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderMessageSubmission,
    deterministic_conversation_id,
)
from companion_gateway.provider_events.decoder import decode_provider_event
from companion_gateway.provider_events.models import PubSubEnvelope
from companion_gateway.runtime.composition import RuntimeSecrets

from .uim_upstream import CannedUimUpstream

_PROJECT = "neutral-project"
_LOCATION = "us-central1"
_PROFILE_ID = "neutral-profile"
_PROFILE = f"projects/{_PROJECT}/locations/{_LOCATION}/conversationProfiles/{_PROFILE_ID}"


class _SyntheticProvider:
    """Hermetic implementation of the production-owned provider port."""

    def __init__(self) -> None:
        self.conversation_profile_name = _PROFILE
        self.latest_messages: dict[str, str] = {}
        self.human_messages = 0
        self.reactive_queries = 0
        self.summaries = 0

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        conversation_name = (
            f"projects/{_PROJECT}/locations/{_LOCATION}/conversations/{conversation_id}"
        )
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation_name,
            agent_participant_id="synthetic-agent",
            agent_participant_name=f"{conversation_name}/participants/synthetic-agent",
            caller_participant_id="synthetic-caller",
            caller_participant_name=f"{conversation_name}/participants/synthetic-caller",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self.binding(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        self.human_messages += 1
        return self._submission(participant_name, request_id=request_id)

    def _submission(
        self,
        participant_name: str,
        *,
        request_id: str,
    ) -> ProviderMessageSubmission:
        conversation_name = participant_name.rsplit("/participants/", 1)[0]
        message_name = f"{conversation_name}/messages/{request_id}"
        self.latest_messages[conversation_name] = message_name
        return ProviderMessageSubmission(
            provider_conversation_name=conversation_name,
            provider_message_name=message_name,
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del query, message_send_time, language_code
        self.reactive_queries += 1
        return self._submission(participant_name, request_id=request_id)

    async def generate_summary(self, conversation_name: str) -> dict[str, object]:
        del conversation_name
        self.summaries += 1
        return {
            "generatorSuggestionAnswers": [
                {
                    "generatorSuggestion": {
                        "summarySuggestion": {
                            "summarySections": [
                                {
                                    "section": "OVERVIEW",
                                    "summary": "The hermetic call reached a safe resolution.",
                                }
                            ]
                        }
                    }
                }
            ]
        }

    async def complete_conversation(self, conversation_name: str) -> dict[str, object]:
        del conversation_name
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        return None


class _SilentAudioStream(StartedProviderAudioStream):
    """Accepts audio and returns nothing, so voice sessions set up offline."""

    async def start(self) -> None:
        return None

    async def send_audio(self, value: bytes) -> None:
        del value

    async def close(self) -> None:
        return None


def _silent_audio_stream(
    participant_name: str,
    on_response: Callable[[NormalizedBidiResponse], Awaitable[None]],
    on_failure: Callable[[Exception], Awaitable[None]],
) -> StartedProviderAudioStream:
    del participant_name, on_response, on_failure
    return _SilentAudioStream()


class _SyntheticPresenterAdmission(PresenterAdmissionPort):
    """Deterministic deployment admission for the hermetic presenter only."""

    def require_admitted(self) -> None:
        return None


def create_app() -> FastAPI:
    """Create a fresh memory-only runtime for one Playwright worker."""

    provider = _SyntheticProvider()
    config = ConsoleConfig(
        provider=ProviderConfig(
            project=_PROJECT,
            location=_LOCATION,
            conversation_profile_id=_PROFILE_ID,
        ),
        features=FeatureConfig(text=True, voice=True),
        server=ServerConfig(
            allowed_origin=os.environ.get("CONSOLE_ALLOWED_ORIGIN", "http://127.0.0.1:5173")
        ),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        presenter=PresenterRuntimeConfig(enabled=True),
        # The UI-module surface runs hermetically too: the notifier relays
        # synthetic provider events and the proxy's Dialogflow-shaped reads
        # are answered locally, so `make offline` mounts the real module.
        uim=UimConfig(enabled=True),
    )
    uim_upstream = CannedUimUpstream()
    app = create_production_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=b"h" * 32),
        provider_client=cast(DialogflowClient, provider),
        presenter_admission=_SyntheticPresenterAdmission(),
        uim_request_fn=uim_upstream.request,
        uim_token_source=uim_upstream,
    )
    assert app.state.runtime.media_service is not None
    app.state.runtime.media_service.provider_stream_factory = _silent_audio_stream

    @app.get("/api/__acceptance/calls/{call_id}/provider-correlation")
    async def provider_correlation(call_id: str) -> dict[str, str]:
        binding = provider.binding(call_id)
        latest_message = provider.latest_messages.get(binding.conversation_name)
        if latest_message is None:
            raise HTTPException(status_code=409, detail="No provider message is available yet.")
        return {
            "conversationName": binding.conversation_name,
            "latestMessageName": latest_message,
        }

    @app.post("/api/__acceptance/provider-events/suggestions", status_code=204)
    async def provider_suggestion_event(envelope: dict[str, Any]) -> Response:
        # Stands in for Pub/Sub: one synthetic message goes to the handler pull uses.
        application = app.state.runtime.provider_application
        assert application is not None
        await application.ingest(decode_provider_event(PubSubEnvelope.model_validate(envelope), "suggestion"))
        return Response(status_code=204)

    @app.get("/api/__acceptance/calls/{call_id}/provider-operations")
    async def provider_operations(call_id: str) -> dict[str, int]:
        binding = provider.binding(call_id)
        call_service = app.state.runtime.call_service
        assert call_service is not None
        if call_service.get_call(call_id) is None:
            raise HTTPException(status_code=404, detail="Call not found.")
        if binding.conversation_name not in provider.latest_messages:
            raise HTTPException(status_code=409, detail="No provider operation is available yet.")
        return {
            "humanMessages": provider.human_messages,
            "reactiveQueries": provider.reactive_queries,
            "summaries": provider.summaries,
        }

    return app
