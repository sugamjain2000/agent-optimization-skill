"""Acceptance tests for the app-owned paired text provider graph."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any, cast

import httpx
import pytest
from fastapi.testclient import TestClient

from companion_gateway.access.models import SessionCreateRequest
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    ProviderConfig,
)
from companion_gateway.main import create_app
from companion_gateway.media.lifecycle import MediaLifecycleCoordinator
from companion_gateway.media.registry import MediaRegistration, MediaSessionKey
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    ProviderReactiveSubmission,
    deterministic_conversation_id,
)
from companion_gateway.provider.lifecycle_adapter import ProviderLifecycleAdapterError
from companion_gateway.provider_events.repository import ProviderEventRepository
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend

PROJECT = "neutral-project"
LOCATION = "us-central1"
PROFILE_ID = "neutral-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"


def _config(
    *,
    project: str = PROJECT,
    profile: str = PROFILE_ID,
    text_enabled: bool = True,
    voice_enabled: bool = False,
) -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(
            project=project,
            location=LOCATION,
            conversation_profile_id=profile,
        ),
        features=FeatureConfig(text=text_enabled, voice=voice_enabled),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
    )


def _secrets() -> RuntimeSecrets:
    return RuntimeSecrets(session_signing_key=b"s" * 32)


class _ProviderClient:
    def __init__(self) -> None:
        self.conversation_profile_name = PROFILE
        self.setup_calls: list[str] = []
        self.reactive_calls: list[tuple[str, str, str]] = []
        self.complete_calls: list[str] = []
        self.cleanup_calls: list[str] = []
        self.owner_loops: list[asyncio.AbstractEventLoop] = []
        self.closed = False

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        conversation_id = deterministic_conversation_id(call_id)
        conversation_name = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{conversation_id}"
        return ProviderBinding(
            conversation_id=conversation_id,
            conversation_name=conversation_name,
            agent_participant_id="agent-participant-0001",
            agent_participant_name=f"{conversation_name}/participants/agent-participant-0001",
            caller_participant_id="caller-participant-0001",
            caller_participant_name=f"{conversation_name}/participants/caller-participant-0001",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        self.owner_loops.append(asyncio.get_running_loop())
        self.setup_calls.append(call_id)
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        self.owner_loops.append(asyncio.get_running_loop())
        return self.binding(call_id)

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
        self.owner_loops.append(asyncio.get_running_loop())
        self.reactive_calls.append((participant_name, query, request_id))
        conversation_name = participant_name.rsplit("/participants/", 1)[0]
        return ProviderReactiveSubmission(
            provider_conversation_name=conversation_name,
            provider_message_name=f"{conversation_name}/messages/reactive-message-0001",
        )

    async def complete_conversation(self, conversation_name: str) -> dict[str, Any]:
        self.owner_loops.append(asyncio.get_running_loop())
        self.complete_calls.append(conversation_name)
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        self.owner_loops.append(asyncio.get_running_loop())
        self.cleanup_calls.append(call_id)
        return True

    async def aclose(self) -> None:
        self.owner_loops.append(asyncio.get_running_loop())
        self.closed = True


def _client(value: _ProviderClient) -> DialogflowClient:
    return cast(DialogflowClient, value)


def _join(app: Any, *, role: str, controller_id: str) -> str:
    service = app.state.runtime.access_service
    assert service is not None
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    joined = service.create_session(
        request=SessionCreateRequest.model_validate(
            {
                "tenantSlug": "demo-tenant",
                "instanceSlug": "demo-room",
                "role": role,
                "controllerId": controller_id,
            }
        ),
        browser_cookie=browser.value,
        idempotency_key=f"join-{role}-0001",
    )
    cookie_value = joined.cookie.value
    assert isinstance(cookie_value, str)
    return cookie_value


def _headers(app: Any, role: str, cookie: str) -> dict[str, str]:
    service = app.state.runtime.access_service
    assert service is not None
    return {
        "Cookie": f"{service.cookie_policy.session_name}={cookie}",
        "X-Pilot-Controller-ID": f"{role}-controller",
        "X-Pilot-Controller-Epoch": "1",
    }


def _active_call(client: TestClient, app: Any) -> tuple[str, dict[str, str]]:
    caller_cookie = _join(app, role="caller", controller_id="caller-controller")
    agent_cookie = _join(app, role="agent", controller_id="agent-controller")
    caller_headers = _headers(app, "caller", caller_cookie)
    agent_headers = _headers(app, "agent", agent_cookie)
    available = client.put(
        "/api/v1/agent/presence",
        headers=agent_headers,
        json={"state": "available", "idempotencyKey": "presence-key-0001"},
    )
    assert available.status_code == 200
    offered = client.post(
        "/api/v1/calls",
        headers=caller_headers,
        json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
    )
    assert offered.status_code == 201
    call_id = str(offered.json()["callId"])
    accepted = client.post(
        f"/api/v1/calls/{call_id}/accept",
        headers=agent_headers,
        json={"idempotencyKey": "accept-key-00001"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["state"] == "active"
    return call_id, agent_headers


@pytest.mark.parametrize(
    ("project", "profile"),
    [(PROJECT, ""), ("", PROFILE_ID)],
)
def test_partial_live_provider_configuration_fails_before_client_construction(
    project: str,
    profile: str,
) -> None:
    constructions = 0

    def factory(_configuration: ProviderConfig) -> DialogflowClient:
        nonlocal constructions
        constructions += 1
        return _client(_ProviderClient())

    with pytest.raises(RuntimeCompositionError, match="provider runtime configuration is incomplete"):
        create_app(
            _config(project=project, profile=profile),
            runtime_secrets=_secrets(),
            provider_client_factory=factory,
        )
    assert constructions == 0


def test_live_graph_shares_one_client_and_repository_across_every_consumer() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    runtime = app.state.runtime

    assert runtime.provider_client is provider
    assert runtime.provider_repository is not None
    assert runtime.provider_lifecycle is not None
    assert runtime.call_repository is not None
    assert runtime.message_repository is not None
    assert runtime.message_service is not None
    assert runtime.provider_lifecycle._client is provider
    assert runtime.provider_lifecycle._bindings is runtime.provider_repository
    assert runtime.call_service.provider_lifecycle is runtime.provider_lifecycle
    assert runtime.provider_application._repository is runtime.provider_repository
    assert runtime.kit_provider._client is provider
    assert runtime.kit_provider._bindings is runtime.provider_repository
    assert runtime.kit_service._correlations is runtime.provider_repository
    assert runtime.kit_authority._service is runtime.call_service
    assert runtime.message_repository._backend is runtime.document_backend
    assert runtime.message_repository._calls is runtime.call_repository
    assert runtime.message_service.authority is runtime.call_service
    assert runtime.message_service.repository is runtime.message_repository
    assert runtime.message_service.provider is runtime.provider_lifecycle
    assert runtime.message_service.publisher is runtime.broadcaster

    wrong_repository = ProviderEventRepository(
        InMemoryDocumentBackend(),
        namespace="other-runtime",
        project_id=PROJECT,
        location_id=LOCATION,
    )
    assert replace(runtime, provider_repository=wrong_repository).live_text_ready is False
    assert replace(runtime, message_service=None).live_text_ready is False


def test_provider_client_must_match_the_configured_neutral_profile() -> None:
    provider = _ProviderClient()
    provider.conversation_profile_name = (
        "projects/other-project/locations/us-central1/conversationProfiles/other-profile"
    )

    with pytest.raises(RuntimeCompositionError, match="provider client configuration mismatch"):
        create_app(
            _config(),
            runtime_secrets=_secrets(),
            provider_client=_client(provider),
        )


def test_lifespan_starts_and_closes_the_single_provider_owner() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    lifecycle = app.state.runtime.provider_lifecycle
    assert lifecycle is not None
    assert lifecycle.state == "new"
    with pytest.raises(ProviderLifecycleAdapterError) as before_start:
        lifecycle.setup(call_id="call-before-start", modality="chat")
    assert before_start.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"

    with TestClient(app):
        assert lifecycle.state == "running"
        assert provider.closed is False

    assert lifecycle.state == "closed"
    assert provider.closed is True
    assert provider.owner_loops[-1] is lifecycle._owner_loop
    with pytest.raises(ProviderLifecycleAdapterError) as after_close:
        lifecycle.setup(call_id="call-after-close", modality="chat")
    assert after_close.value.code == "PROVIDER_LIFECYCLE_NOT_RUNNING"


class _MediaSocket:
    def __init__(self) -> None:
        self.controls: list[dict[str, object]] = []
        self.closed: list[int] = []

    async def send_bytes(self, value: bytes) -> None:
        del value

    async def send_json(self, value: dict[str, object]) -> None:
        self.controls.append(value)

    async def close(self, code: int = 1000, reason: str | None = None) -> None:
        del reason
        self.closed.append(code)


class _MediaProvider:
    def __init__(self) -> None:
        self.closed = 0

    async def send_audio(self, value: bytes) -> None:
        del value

    async def close(self) -> None:
        self.closed += 1


def test_composed_voice_end_closes_both_legs_records_cleanup_and_allows_repeat() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(voice_enabled=True),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    runtime = app.state.runtime
    assert type(runtime.media_lifecycle) is MediaLifecycleCoordinator
    assert runtime.call_service is not None
    assert runtime.call_service.media_lifecycle is runtime.media_lifecycle
    assert runtime.media_registry is not None

    with TestClient(app) as client:
        assert runtime.media_lifecycle.state == "running"
        caller_cookie = _join(app, role="caller", controller_id="caller-controller")
        agent_cookie = _join(app, role="agent", controller_id="agent-controller")
        caller_headers = _headers(app, "caller", caller_cookie)
        agent_headers = _headers(app, "agent", agent_cookie)
        assert (
            client.put(
                "/api/v1/agent/presence",
                headers=agent_headers,
                json={"state": "available", "idempotencyKey": "presence-key-0001"},
            ).status_code
            == 200
        )
        offered = client.post(
            "/api/v1/calls",
            headers=caller_headers,
            json={"modality": "voice", "idempotencyKey": "offer-key-000001"},
        )
        call_id = str(offered.json()["callId"])
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert accepted.json()["state"] == "connecting"

        sockets: list[_MediaSocket] = []
        media_providers: list[_MediaProvider] = []
        assert runtime.call_repository is not None
        now = datetime.now(UTC)
        for role in ("caller", "agent"):
            generation = runtime.call_repository.open_media_generation(
                settings=runtime.call_service.settings,
                call_id=call_id,
                role=role,
                now=now,
            )
            socket = _MediaSocket()
            media_provider = _MediaProvider()
            sockets.append(socket)
            media_providers.append(media_provider)
            key = MediaSessionKey(call_id=call_id, role=role)
            assert client.portal is not None
            assert client.portal.call(runtime.media_registry.claim, key)
            client.portal.call(
                partial(
                    runtime.media_registry.install,
                    MediaRegistration(
                        key=key,
                        participant_session_id=f"{role}-session-0001",
                        controller_id=f"{role}-controller",
                        controller_epoch=1,
                        generation=generation,
                        lease_expires_at=now + timedelta(seconds=30),
                        muted=False,
                    ),
                    socket=socket,
                    provider=media_provider,
                )
            )
            runtime.call_repository.mark_media_ready(
                settings=runtime.call_service.settings,
                call_id=call_id,
                role=role,
                generation=generation,
                now=now,
            )

        assert runtime.call_service.get_call(call_id).state == "active"
        ended = client.post(
            f"/api/v1/calls/{call_id}/end",
            headers=caller_headers,
            json={"idempotencyKey": "end-key-00000001"},
        )
        assert ended.status_code == 200
        completed = runtime.call_service.get_call(call_id)
        assert completed.media_cleanup.state == "complete"
        assert runtime.media_registry.active_count == 0
        assert [stream.closed for stream in media_providers] == [1, 1]
        assert all(socket.controls[-1]["state"] == "complete" for socket in sockets)

        assert (
            client.put(
                "/api/v1/agent/presence",
                headers=agent_headers,
                json={"state": "available", "idempotencyKey": "presence-key-0002"},
            ).status_code
            == 200
        )
        repeated_offer = client.post(
            "/api/v1/calls",
            headers=caller_headers,
            json={"modality": "voice", "idempotencyKey": "offer-key-000002"},
        )
        assert repeated_offer.status_code == 201
        repeated_call_id = str(repeated_offer.json()["callId"])
        assert repeated_call_id != call_id
        repeated_accept = client.post(
            f"/api/v1/calls/{repeated_call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00002"},
        )
        assert repeated_accept.status_code == 200
        assert repeated_accept.json()["state"] == "connecting"
        repeated_end = client.post(
            f"/api/v1/calls/{repeated_call_id}/end",
            headers=agent_headers,
            json={"idempotencyKey": "end-key-00000002"},
        )
        assert repeated_end.status_code == 200
        assert repeated_end.json()["state"] == "complete"

    assert runtime.media_lifecycle.state == "closed"


def test_app_shutdown_drains_composed_media_registry() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(voice_enabled=True),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    runtime = app.state.runtime
    assert runtime.media_registry is not None
    assert runtime.media_lifecycle is not None
    now = datetime.now(UTC)
    socket = _MediaSocket()
    media_provider = _MediaProvider()
    key = MediaSessionKey(call_id="shutdown-call-0001", role="caller")

    with TestClient(app) as client:
        assert client.portal is not None
        assert client.portal.call(runtime.media_registry.claim, key)
        client.portal.call(
            partial(
                runtime.media_registry.install,
                MediaRegistration(
                    key=key,
                    participant_session_id="caller-session-0001",
                    controller_id="caller-controller",
                    controller_epoch=1,
                    generation=1,
                    lease_expires_at=now + timedelta(seconds=30),
                    muted=False,
                ),
                socket=socket,
                provider=media_provider,
            )
        )

    assert runtime.media_lifecycle.state == "closed"
    assert runtime.media_registry.active_count == 0
    assert media_provider.closed == 1
    assert socket.controls[-1]["state"] == "failed"


def test_sync_accept_handler_runs_provider_setup_once_on_the_owner_loop() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    lifecycle = app.state.runtime.provider_lifecycle
    repository = app.state.runtime.provider_repository
    assert lifecycle is not None
    assert repository is not None

    with TestClient(app) as client:
        call_id, agent_headers = _active_call(client, app)
        repeated = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert repeated.status_code == 200
        assert repeated.json()["state"] == "active"
        assert provider.setup_calls == [call_id]
        assert provider.owner_loops[0] is lifecycle._owner_loop
        assert repository.resolve_binding(call_id) == provider.binding(call_id)
        ended = client.post(
            f"/api/v1/calls/{call_id}/end",
            headers=agent_headers,
            json={"idempotencyKey": "end-key-00000001"},
        )
        assert ended.status_code == 200
        assert ended.json()["state"] == "complete"
        assert provider.complete_calls == [provider.binding(call_id).conversation_name]


def test_kit_inquiry_uses_the_call_binding_and_shared_event_log() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )

    with TestClient(app) as client:
        call_id, agent_headers = _active_call(client, app)
        response = client.post(
            "/api/v1/kit/inquiry",
            headers=agent_headers,
            json={
                "conversation": call_id,
                "query": "What should I do next?",
                "operationId": "operation-0001",
                "inquiryId": "inquiry-0001",
                "idempotencyKey": "inquiry-key-0001",
                "lastSequence": 0,
            },
        )

        assert response.status_code == 202
        assert response.json() == {"operationId": "operation-0001", "state": "submitted"}
        assert len(provider.reactive_calls) == 1
        participant, query, request_id = provider.reactive_calls[0]
        assert participant == provider.binding(call_id).agent_participant_name
        assert query == "What should I do next?"
        assert request_id.startswith("kit-")
        replay = app.state.runtime.event_log_factory(call_id).replay_page(after_sequence=0)
        assert [record.envelope.kind for record in replay.records] == [
            "operator.inquiry",
            "operation.update",
        ]


def test_kit_denies_anonymous_cross_site_and_oversized_requests_before_provider_io() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )
    valid = {
        "conversation": "call-00000001",
        "query": "What should I do next?",
        "operationId": "operation-0001",
    }

    with TestClient(app) as client:
        anonymous = client.post(
            "/api/v1/kit/inquiry",
            headers={
                "X-Pilot-Controller-ID": "agent-controller",
                "X-Pilot-Controller-Epoch": "1",
            },
            json=valid,
        )
        cross_site = client.post(
            "/api/v1/kit/inquiry",
            headers={
                "Origin": "https://attacker.example",
                "Sec-Fetch-Site": "cross-site",
                "X-Pilot-Controller-ID": "agent-controller",
                "X-Pilot-Controller-Epoch": "1",
            },
            json=valid,
        )
        oversized = client.post(
            "/api/v1/kit/inquiry",
            headers={
                "Content-Type": "application/json",
                "X-Pilot-Controller-ID": "agent-controller",
                "X-Pilot-Controller-Epoch": "1",
            },
            content=b'{"conversation":"call-00000001","query":"' + b"x" * 70_000 + b'"}',
        )
        stream = client.get(
            "/api/v1/kit/stream",
            params={
                "conversationId": "call-00000001",
                "afterSequence": 0,
                "controllerId": "agent-controller",
                "controllerEpoch": 1,
            },
        )

    assert anonymous.status_code == 401
    assert anonymous.json()["error"]["code"] == "SESSION_REQUIRED"
    assert cross_site.status_code == 403
    assert cross_site.json()["error"]["code"] == "CROSS_SITE_REQUEST_DENIED"
    assert oversized.status_code == 413
    assert oversized.json()["error"]["code"] == "KIT_REQUEST_TOO_LARGE"
    assert stream.status_code == 403
    assert stream.json()["error"]["code"] == "STREAM_ACCESS_REVOKED"
    assert provider.setup_calls == []
    assert provider.reactive_calls == []


def test_disabled_fixture_composition_constructs_no_provider_client() -> None:
    constructions = 0

    def factory(_configuration: ProviderConfig) -> DialogflowClient:
        nonlocal constructions
        constructions += 1
        raise AssertionError("fixture composition must not construct a provider client")

    app = create_app(ConsoleConfig(), provider_client_factory=factory)

    assert app.state.runtime.provider_client is None
    assert TestClient(app).post("/api/v1/kit/inquiry", json={}).status_code == 404
    assert constructions == 0


@pytest.mark.parametrize(
    ("project", "profile"),
    [(PROJECT, PROFILE_ID), (PROJECT, ""), ("", PROFILE_ID)],
)
def test_disabled_text_keeps_provider_placeholders_inert(
    project: str,
    profile: str,
) -> None:
    constructions = 0

    def factory(_configuration: ProviderConfig) -> DialogflowClient:
        nonlocal constructions
        constructions += 1
        return _client(_ProviderClient())

    app = create_app(
        _config(project=project, profile=profile, text_enabled=False),
        runtime_secrets=_secrets(),
        provider_client_factory=factory,
    )
    runtime = app.state.runtime

    assert constructions == 0
    assert runtime.provider_client is None
    assert runtime.provider_lifecycle is None
    assert runtime.provider_repository is None
    assert runtime.provider_application is None
    assert runtime.kit_service is None
    assert runtime.live_text_ready is False

    caller_cookie = _join(app, role="caller", controller_id="caller-controller")
    agent_cookie = _join(app, role="agent", controller_id="agent-controller")
    caller_headers = _headers(app, "caller", caller_cookie)
    agent_headers = _headers(app, "agent", agent_cookie)
    with TestClient(app) as client:
        available = client.put(
            "/api/v1/agent/presence",
            headers=agent_headers,
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
        )
        assert available.status_code == 200
        offered = client.post(
            "/api/v1/calls",
            headers=caller_headers,
            json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
        )
        assert offered.status_code == 201
        call_id = str(offered.json()["callId"])
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        readiness = client.get("/api/readyz")
        kit = client.post("/api/v1/kit/inquiry", json={})

    assert accepted.status_code == 200
    assert accepted.json()["state"] == "connecting"
    assert readiness.json()["capabilities"]["paired_text"] == "unavailable"
    assert kit.status_code == 404
    assert constructions == 0


def test_disabled_text_rejects_injected_provider_client() -> None:
    with pytest.raises(
        RuntimeCompositionError, match="provider client requires an enabled paired text runtime"
    ):
        create_app(
            _config(text_enabled=False),
            runtime_secrets=_secrets(),
            provider_client=_client(_ProviderClient()),
        )


@pytest.mark.asyncio
async def test_chunked_kit_body_is_bounded_without_a_content_length() -> None:
    provider = _ProviderClient()
    app = create_app(
        _config(),
        runtime_secrets=_secrets(),
        provider_client=_client(provider),
    )

    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"conversation":"call-00000001","query":"'
        yield b"x" * 70_000
        yield b'"}'

    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://127.0.0.1:5173",
        ) as client:
            response = await client.post(
                "/api/v1/kit/inquiry",
                headers={
                    "Content-Type": "application/json",
                    "X-Pilot-Controller-ID": "agent-controller",
                    "X-Pilot-Controller-Epoch": "1",
                },
                content=chunks(),
            )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "KIT_REQUEST_TOO_LARGE"
    assert provider.setup_calls == []
    assert provider.reactive_calls == []
