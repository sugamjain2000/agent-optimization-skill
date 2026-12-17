"""Composition contract for the protected standalone presenter boundary."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from typing import Any, Literal, cast

import pytest
from fastapi.testclient import TestClient

from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    LimitConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
    ServerConfig,
)
from companion_gateway.kit.authority import PresenterKitAuthority
from companion_gateway.kit.service import KitOperationService
from companion_gateway.main import create_app
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.messages import PresenterMessageRepository, PresenterMessageService
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderMessageSubmission,
    ProviderReactiveSubmission,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend


class _AdmittedAtDeploymentEdge(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _ConfiguredProvider:
    conversation_profile_name = (
        "projects/neutral-project/locations/us-central1/conversationProfiles/neutral-profile"
    )

    def __init__(self) -> None:
        self.reactive_calls: list[tuple[str, str, str]] = []

    @staticmethod
    def _binding(call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        conversation = f"projects/neutral-project/locations/us-central1/conversations/{conversation_id}"
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation,
            agent_participant_id="agent-participant-0001",
            agent_participant_name=f"{conversation}/participants/agent-participant-0001",
            caller_participant_id="caller-participant-0001",
            caller_participant_name=f"{conversation}/participants/caller-participant-0001",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        return self._binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        return self._binding(call_id)

    async def send_human_message(
        self,
        participant_name: str,
        text: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderMessageSubmission:
        del text, message_send_time, language_code
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderMessageSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def reactive_query(
        self,
        participant_name: str,
        query: str,
        *,
        request_id: str,
        message_send_time: datetime,
        language_code: str = "en-US",
    ) -> ProviderReactiveSubmission:
        del message_send_time, language_code
        self.reactive_calls.append((participant_name, query, request_id))
        conversation = participant_name.rsplit("/participants/", 1)[0]
        return ProviderReactiveSubmission(
            provider_conversation_name=conversation,
            provider_message_name=f"{conversation}/messages/{request_id}",
        )

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        return {"name": conversation_name}

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        return


def _config(
    *,
    presenter_enabled: bool = True,
    paired_enabled: bool = True,
    cookie_mode: Literal["loopback", "hosted"] = "loopback",
) -> ConsoleConfig:
    origin = "http://127.0.0.1:5173" if cookie_mode == "loopback" else "https://console.example"
    return ConsoleConfig(
        server=ServerConfig(allowed_origin=origin),
        paired=PairedRuntimeConfig(
            enabled=paired_enabled,
            tenant_slug="neutral-tenant",
            room_slug="neutral-room",
            runtime_revision=7,
            room_generation=3,
            cookie_mode=cookie_mode,
        ),
        presenter=PresenterRuntimeConfig(enabled=presenter_enabled),
    )


def _secrets() -> RuntimeSecrets:
    return RuntimeSecrets(session_signing_key=b"shared-session-signing-secret-001")


def test_presenter_routes_are_absent_from_default_and_paired_only_apps() -> None:
    default_app = create_app(ConsoleConfig())
    paired_app = create_app(
        _config(presenter_enabled=False),
        runtime_secrets=_secrets(),
    )

    for app in (default_app, paired_app):
        runtime = app.state.runtime
        assert runtime.presenter_ready is False
        assert runtime.presenter_service is None
        assert TestClient(app).get("/api/demo/presenter/browser").status_code == 404
        assert TestClient(app).get("/api/demo/presenter/calls/call-00000001/events").status_code == 404
        assert TestClient(app).post("/api/demo/presenter/kit/inquiry", json={}).status_code == 404


@pytest.mark.parametrize(
    ("config", "admission", "message"),
    [
        (_config(paired_enabled=False), _AdmittedAtDeploymentEdge(), "paired runtime"),
        (_config(), None, "admission"),
        (_config(presenter_enabled=False), _AdmittedAtDeploymentEdge(), "disabled"),
        (_config(), cast(PresenterAdmissionPort, object()), "admission"),
    ],
)
def test_partial_or_hidden_presenter_composition_fails_closed(
    config: ConsoleConfig,
    admission: PresenterAdmissionPort | None,
    message: str,
) -> None:
    with pytest.raises(RuntimeCompositionError, match=message):
        create_app(
            config,
            runtime_secrets=_secrets(),
            presenter_admission=admission,
        )


def test_presenter_composition_reuses_the_exact_runtime_transaction_graph() -> None:
    backend = InMemoryDocumentBackend()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        document_backend=backend,
        presenter_admission=_AdmittedAtDeploymentEdge(),
    )
    runtime = app.state.runtime

    assert runtime.presenter_ready is True
    assert type(runtime.presenter_repository) is PresenterRepository
    assert type(runtime.presenter_service) is PresenterService
    assert type(runtime.presenter_service.cookie_codec) is PresenterCookieCodec
    assert type(runtime.presenter_service.cookie_policy) is PresenterCookiePolicy
    assert runtime.presenter_repository.backend is backend
    assert runtime.presenter_service.repository is runtime.presenter_repository
    assert runtime.call_service.presenter_repository is runtime.presenter_repository
    assert runtime.presenter_service.settings.namespace == runtime.call_service.settings.namespace
    assert runtime.presenter_service.settings.room_slug == runtime.call_service.settings.room_slug
    assert (
        runtime.presenter_service.settings.room_generation
        == runtime.call_service.settings.room_generation
        == 3
    )
    assert runtime.presenter_service.settings.runtime_revision == 7
    assert runtime.presenter_service.settings.tenant_slug == "neutral-tenant"
    assert TestClient(app).get("/api/readyz").json()["capabilities"]["presenter_runtime"] == "ready"
    presenter_paths = {
        path for path in app.openapi()["paths"] if path.startswith("/api/demo/presenter/calls")
    }
    assert presenter_paths == {
        "/api/demo/presenter/calls",
        "/api/demo/presenter/calls/current",
        "/api/demo/presenter/calls/{call_id}",
        "/api/demo/presenter/calls/{call_id}/end",
        "/api/demo/presenter/calls/{call_id}/events",
        "/api/demo/presenter/calls/{call_id}/events/stream",
        "/api/demo/presenter/calls/{call_id}/reset",
    }
    assert runtime.event_log_factory.document_backend is backend
    assert runtime.event_log_factory.broadcaster is runtime.broadcaster


def test_composed_presenter_calls_fail_closed_without_live_provider_graph() -> None:
    config = _config()
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
    )
    client = TestClient(app, base_url=config.server.allowed_origin)
    origin_headers = {
        "Origin": config.server.allowed_origin,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": "presenter-tab-one",
    }
    assert client.get("/api/demo/presenter/browser", headers=origin_headers).status_code == 204
    session = client.post("/api/demo/presenter/session", headers=origin_headers)
    assert session.status_code == 201
    call_headers = {
        **origin_headers,
        "X-Presenter-Controller-Epoch": str(session.json()["controllerEpoch"]),
    }

    disabled_voice = client.post(
        "/api/demo/presenter/calls",
        headers=call_headers,
        json={"modality": "voice", "idempotencyKey": "voice-start-0001"},
    )
    assert disabled_voice.status_code == 409
    assert disabled_voice.json()["error"]["code"] == "PRESENTER_MODALITY_DISABLED"

    disabled_chat = client.post(
        "/api/demo/presenter/calls",
        headers=call_headers,
        json={"modality": "chat", "idempotencyKey": "chat-start-00001"},
    )
    assert disabled_chat.status_code == 409
    assert disabled_chat.json()["error"]["code"] == "PRESENTER_MODALITY_DISABLED"
    assert app.state.runtime.provider_lifecycle is None
    assert app.state.runtime.presenter_kit_ready is False
    assert app.state.runtime.presenter_kit_service is None
    assert client.post("/api/demo/presenter/kit/inquiry", json={}).status_code == 404
    assert app.state.runtime.call_repository.current_call() is None


def test_exact_shared_voice_graph_exposes_presenter_voice_independently() -> None:
    config = _config().model_copy(
        update={
            "features": FeatureConfig(text=True, voice=True),
            "provider": ProviderConfig(
                project="neutral-project",
                location="us-central1",
                conversation_profile_id="neutral-profile",
            ),
        }
    )
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
        provider_client=cast(DialogflowClient, _ConfiguredProvider()),
    )
    runtime = app.state.runtime
    fence = runtime.rate_fence
    assert fence is not None
    assert fence.backend is runtime.document_backend
    assert runtime.access_service.rate_fence is fence
    assert runtime.call_service.rate_fence is fence
    assert runtime.presenter_service.rate_fence is fence
    assert runtime.message_service.rate_fence is fence
    assert runtime.presenter_message_service.rate_fence is fence
    assert runtime.kit_service._rate_fence is fence
    assert runtime.presenter_kit_service._rate_fence is fence
    assert runtime.live_text_ready is True
    assert runtime.live_voice_ready is True
    assert runtime.presenter_voice_ready is True
    assert (
        TestClient(app).get("/api/readyz").json()["capabilities"]["presenter_voice"]
        == "configured"
    )
    with TestClient(app, base_url=config.server.allowed_origin) as client:
        origin_headers = {
            "Origin": config.server.allowed_origin,
            "Sec-Fetch-Site": "same-origin",
            "X-Presenter-Controller-ID": "presenter-tab-one",
        }
        assert client.get("/api/demo/presenter/browser", headers=origin_headers).status_code == 204
        session = client.post("/api/demo/presenter/session", headers=origin_headers)
        assert session.status_code == 201

        voice = client.post(
            "/api/demo/presenter/calls",
            headers={
                **origin_headers,
                "X-Presenter-Controller-Epoch": str(session.json()["controllerEpoch"]),
            },
            json={"modality": "voice", "idempotencyKey": "voice-start-0001"},
        )
        assert voice.status_code == 201
        assert voice.json()["state"] == "connecting"
        assert voice.json()["modality"] == "voice"

        voice_call_id = voice.json()["callId"]
        typed = client.post(
            f"/api/demo/presenter/calls/{voice_call_id}/messages",
            headers={
                **origin_headers,
                "X-Presenter-Controller-Epoch": str(session.json()["controllerEpoch"]),
            },
            json={
                "authorRole": "human_agent",
                "messageId": "msg-voice-turn-refused-001",
                "text": "Typed turn on voice call",
                "idempotencyKey": "idem-voice-turn-refused-001",
                "lastSequence": 0,
            },
        )
        assert typed.status_code == 409
        assert typed.json()["error"]["code"] == "CALL_MODALITY_CONFLICT"

    assert replace(runtime, presenter_service=None).presenter_voice_ready is False
    assert replace(runtime, media_service=None).presenter_voice_ready is False
    assert replace(runtime, provider_bidi_events=None).presenter_voice_ready is False
    assert (
        replace(
            runtime,
            call_repository=CallLifecycleRepository(
                InMemoryDocumentBackend(), namespace="other-runtime"
            ),
        ).presenter_voice_ready
        is False
    )


def test_presenter_text_graph_is_composed_only_from_the_exact_live_runtime() -> None:
    config = _config().model_copy(
        update={
            "features": FeatureConfig(text=True, voice=False),
            "provider": ProviderConfig(
                project="neutral-project",
                location="us-central1",
                conversation_profile_id="neutral-profile",
            ),
        }
    )
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
        provider_client=cast(DialogflowClient, _ConfiguredProvider()),
    )
    runtime = app.state.runtime

    assert runtime.presenter_text_ready is True
    assert type(runtime.presenter_message_repository) is PresenterMessageRepository
    assert type(runtime.presenter_message_service) is PresenterMessageService
    assert runtime.presenter_message_repository._backend is runtime.document_backend
    assert runtime.presenter_message_repository._calls is runtime.call_repository
    assert runtime.presenter_message_repository._presenters is runtime.presenter_repository
    assert runtime.presenter_message_service.repository is runtime.presenter_message_repository
    assert runtime.presenter_message_service.provider is runtime.provider_lifecycle
    assert runtime.presenter_message_service.publisher is runtime.broadcaster
    assert runtime.presenter_kit_ready is True
    assert type(runtime.presenter_kit_authority) is PresenterKitAuthority
    assert type(runtime.presenter_kit_service) is KitOperationService
    assert runtime.presenter_kit_service is not runtime.kit_service
    assert runtime.presenter_kit_authority._presenter_service is runtime.presenter_service
    assert runtime.presenter_kit_authority._call_service is runtime.call_service
    assert runtime.presenter_kit_service._authority is runtime.presenter_kit_authority
    assert runtime.presenter_kit_service._repository is runtime.kit_repository
    assert runtime.presenter_kit_service._correlations is runtime.provider_repository
    assert runtime.presenter_kit_service._provider is runtime.kit_provider
    assert runtime.presenter_kit_service._publisher is runtime.broadcaster
    assert {
        path for path in app.openapi()["paths"] if path.startswith("/api/demo/presenter/kit")
    } == {
        "/api/demo/presenter/kit/stream",
        "/api/demo/presenter/kit/inquiry",
        "/api/demo/presenter/kit/summary",
        "/api/demo/presenter/kit/feedback",
        "/api/demo/presenter/kit/gate",
        "/api/demo/presenter/kit/workflow",
    }
    assert replace(runtime, presenter_message_service=None).presenter_text_ready is False
    assert replace(runtime, presenter_message_service=None).presenter_kit_ready is False
    assert replace(runtime, presenter_kit_service=runtime.kit_service).presenter_kit_ready is False
    assert (
        replace(
            runtime,
            call_repository=CallLifecycleRepository(
                InMemoryDocumentBackend(), namespace="other-runtime"
            ),
        ).presenter_text_ready
        is False
    )
    assert (
        replace(
            runtime,
            presenter_repository=PresenterRepository(
                InMemoryDocumentBackend(), namespace="other-runtime"
            ),
        ).presenter_text_ready
        is False
    )
    assert "/api/demo/presenter/calls/{call_id}/messages" in app.openapi()["paths"]


def test_composed_presenter_kit_inquiry_uses_presenter_cookie_and_shared_provider() -> None:
    config = _config().model_copy(
        update={
            "features": FeatureConfig(text=True, voice=False),
            "limits": LimitConfig(max_turn_chars=2000),
            "provider": ProviderConfig(
                project="neutral-project",
                location="us-central1",
                conversation_profile_id="neutral-profile",
            ),
        }
    )
    provider = _ConfiguredProvider()
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
        provider_client=cast(DialogflowClient, provider),
    )
    headers = {
        "Origin": config.server.allowed_origin,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": "presenter-tab-one",
    }

    with TestClient(app, base_url=config.server.allowed_origin) as client:
        assert client.get("/api/demo/presenter/browser", headers=headers).status_code == 204
        session = client.post("/api/demo/presenter/session", headers=headers)
        assert session.status_code == 201
        authority = {
            **headers,
            "X-Presenter-Controller-Epoch": str(session.json()["controllerEpoch"]),
        }
        started = client.post(
            "/api/demo/presenter/calls",
            headers=authority,
            json={"modality": "chat", "idempotencyKey": "presenter-start-0001"},
        )
        assert started.status_code == 201
        call_id = str(started.json()["callId"])

        inquiry = client.post(
            "/api/demo/presenter/kit/inquiry",
            headers=authority,
            json={
                "conversation": call_id,
                "query": "a" * 2000,
                "operationId": "presenter-operation-0001",
                "inquiryId": "presenter-inquiry-0001",
                "idempotencyKey": "presenter-inquiry-key-0001",
                "lastSequence": 0,
            },
        )
        before_documents = app.state.runtime.document_backend.dump()
        rejected = client.post(
            "/api/demo/presenter/kit/inquiry",
            headers=authority,
            json={
                "conversation": call_id,
                "query": "private-sentinel-" + "b" * 1984,
                "operationId": "presenter-operation-0002",
                "inquiryId": "presenter-inquiry-0002",
                "idempotencyKey": "presenter-inquiry-key-0002",
                "lastSequence": 2,
            },
        )

    assert inquiry.status_code == 202
    assert inquiry.json() == {
        "operationId": "presenter-operation-0001",
        "state": "submitted",
    }
    assert len(provider.reactive_calls) == 1
    participant, query, request_id = provider.reactive_calls[0]
    assert participant.endswith("/participants/agent-participant-0001")
    assert query == "a" * 2000
    assert request_id.startswith("kit-")
    assert rejected.status_code == 422
    assert rejected.json()["error"]["code"] == "TURN_TEXT_TOO_LONG"
    assert "private-sentinel" not in rejected.text
    assert app.state.runtime.document_backend.dump() == before_documents
    assert len(provider.reactive_calls) == 1
    assert app.state.runtime.presenter_message_service._max_turn_chars == 2000
    assert app.state.runtime.presenter_kit_service._max_turn_chars == 2000


def test_presenter_message_route_is_absent_without_presenter_or_live_text() -> None:
    without_presenter = create_app(
        _config(presenter_enabled=False),
        runtime_secrets=_secrets(),
    )
    without_provider = create_app(
        _config(),
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
    )

    for app in (without_presenter, without_provider):
        assert app.state.runtime.presenter_text_ready is False
        assert app.state.runtime.presenter_message_repository is None
        assert app.state.runtime.presenter_message_service is None
        assert (
            TestClient(app)
            .post(
                "/api/demo/presenter/calls/presenter-call-0001/messages",
                json={
                    "authorRole": "end_user",
                    "messageId": "presenter-message-0001",
                    "text": "hello",
                    "idempotencyKey": "message-key-0001",
                    "lastSequence": 0,
                },
            )
            .status_code
            == 404
        )


@pytest.mark.parametrize(
    ("cookie_mode", "secure", "cookie_name"),
    [
        ("loopback", False, "companion_presenter_browser_dev"),
        ("hosted", True, "__Host-companion_presenter_browser"),
    ],
)
def test_presenter_registration_uses_the_configured_origin_and_cookie_policy(
    cookie_mode: Literal["loopback", "hosted"],
    secure: bool,
    cookie_name: str,
) -> None:
    config = _config(cookie_mode=cookie_mode)
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        presenter_admission=_AdmittedAtDeploymentEdge(),
    )
    client = TestClient(app, base_url=config.server.allowed_origin)

    accepted = client.get(
        "/api/demo/presenter/browser",
        headers={"Origin": config.server.allowed_origin, "Sec-Fetch-Site": "same-origin"},
    )
    rejected = client.get(
        "/api/demo/presenter/browser",
        headers={"Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
    )

    assert accepted.status_code == 204
    assert accepted.headers["Cache-Control"] == "no-store"
    assert cookie_name in accepted.headers["set-cookie"]
    assert app.state.runtime.presenter_service.cookie_policy.secure is secure
    assert rejected.status_code == 403
    assert rejected.json()["error"] == {
        "code": "CROSS_SITE_PRESENTER_REQUEST_DENIED",
        "correlationId": rejected.headers["X-Correlation-ID"],
        "message": "The request origin is not allowed.",
    }


def test_presenter_secret_is_repr_hidden_and_never_returned_on_configuration_failure() -> None:
    private = b"PRIVATE-PRESENTER-SIGNING-MATERIAL"
    secrets = RuntimeSecrets(session_signing_key=private)
    assert private.decode() not in repr(secrets)

    with pytest.raises(RuntimeCompositionError) as raised:
        create_app(
            _config(),
            runtime_secrets=secrets,
            presenter_admission=None,
        )

    assert private.decode() not in str(raised.value)
    assert private.decode() not in repr(raised.value)
