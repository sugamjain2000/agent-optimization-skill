"""Application composition acceptance tests for the paired runtime."""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Literal

import pytest
from fastapi.testclient import TestClient

import companion_gateway.runtime.composition as composition
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.config import (
    ConsoleConfig,
    PairedRuntimeConfig,
    ProviderConfig,
    ServerConfig,
    StorageConfig,
)
from companion_gateway.events.models import CompanionStatusEventPayload
from companion_gateway.main import create_app
from companion_gateway.provider.dialogflow import ProviderBinding
from companion_gateway.provider_events.models import DecodedProviderEvent
from companion_gateway.runtime.composition import RuntimeCompositionError, RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend, validate_document_path
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository


def _paired_config(
    *,
    provider: ProviderConfig | None = None,
    cookie_mode: Literal["loopback", "hosted"] = "loopback",
) -> ConsoleConfig:
    return ConsoleConfig(
        provider=provider or ProviderConfig(),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode=cookie_mode,
        ),
    )


def _secrets() -> RuntimeSecrets:
    return RuntimeSecrets(session_signing_key=b"s" * 32)


def test_one_app_runtime_shares_backend_broadcaster_and_trusted_services() -> None:
    backend = InMemoryDocumentBackend()
    app = create_app(
        _paired_config(),
        runtime_secrets=_secrets(),
        document_backend=backend,
    )

    runtime = app.state.runtime
    assert runtime.document_backend is backend
    assert runtime.event_log_factory.document_backend is backend
    assert runtime.event_log_factory.broadcaster is runtime.broadcaster
    assert runtime.access_repository.backend is backend
    assert runtime.call_repository.backend is backend
    assert type(runtime.access_adapter) is AccessCallAdapter
    assert runtime.access_adapter.service is runtime.access_service
    assert runtime.call_service.access_authority is runtime.access_adapter
    assert runtime.call_service.pair_binding is runtime.access_adapter
    assert runtime.call_repository.room_path == (
        "namespaces/demo-console/components/callLifecycle/state/room"
    )
    validate_document_path(runtime.call_repository.room_path)
    validate_document_path(runtime.call_repository.presence_path)


def test_paired_routes_are_absent_until_paired_runtime_is_enabled() -> None:
    client = TestClient(create_app(ConsoleConfig()))

    assert client.post("/api/demo/conversations", json={}).status_code != 404
    assert client.post("/api/v1/sessions", json={}).status_code == 404
    assert client.post("/api/v1/calls", json={}).status_code == 404
    assert client.post("/api/v1/kit/operations", json={}).status_code == 404


def test_fully_configured_paired_runtime_registers_access_and_call_routes() -> None:
    client = TestClient(create_app(_paired_config(), runtime_secrets=_secrets()))

    assert client.post("/api/v1/sessions", json={}).status_code != 404
    assert client.post("/api/v1/calls", json={}).status_code != 404
    assert client.put("/api/v1/agent/presence", json={}).status_code != 404
    assert client.post("/api/v1/kit/operations", json={}).status_code == 404


def test_configured_provider_composes_one_event_application() -> None:
    provider = ProviderConfig(
        project="neutral-project",
        location="us",
        conversation_profile_id="neutral-profile",
    )

    app = create_app(_paired_config(provider=provider), runtime_secrets=_secrets())

    assert app.state.runtime.provider_application is not None
    assert app.state.runtime.provider_repository._backend is app.state.runtime.document_backend
    assert app.state.runtime.provider_application._publisher is app.state.runtime.broadcaster
    pending_authority = app.state.runtime.provider_application._pending_delivery_has_live_authority
    assert pending_authority is not None
    assert pending_authority() is False


def test_firestore_provider_events_preserve_durable_pending_retry_policy() -> None:
    provider = ProviderConfig(
        project="neutral-project",
        location="us",
        conversation_profile_id="neutral-profile",
    )
    config = _paired_config(provider=provider).model_copy(
        update={
            "storage": StorageConfig(
                mode="firestore",
                namespace="neutral-demo",
                firestore_project="neutral-project",
            )
        }
    )
    app = create_app(
        config,
        runtime_secrets=_secrets(),
        document_backend=InMemoryDocumentBackend(),
    )

    assert app.state.runtime.provider_application is not None
    assert app.state.runtime.provider_application._pending_delivery_has_live_authority is None


def test_provider_commit_is_replayable_from_the_runtime_event_log() -> None:
    provider = ProviderConfig(
        project="neutral-project",
        location="us",
        conversation_profile_id="neutral-profile",
    )
    app = create_app(_paired_config(provider=provider), runtime_secrets=_secrets())
    runtime = app.state.runtime
    repository = runtime.provider_repository
    assert repository is not None
    conversation_id = "call_0001"
    provider_conversation = "projects/neutral-project/locations/us/conversations/provider-conversation"
    repository.register_binding(
        application_conversation_id=conversation_id,
        conversation_profile_name=(
            "projects/neutral-project/locations/us/conversationProfiles/neutral-profile"
        ),
        binding=ProviderBinding(
            conversation_id="provider-conversation",
            conversation_name=provider_conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{provider_conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{provider_conversation}/participants/end-user",
        ),
    )
    committed = repository.commit(
        DecodedProviderEvent(
            kind="suggestion",
            message_id="provider-event-0001",
            publish_time="2026-08-29T12:00:00Z",
            subscription=None,
            attributes={},
            payload={"safe": "fixture"},
        ),
        provider_conversation_name=provider_conversation,
        latest_message_name=None,
        events=(
            EventAppend(
                kind="companion.surface.upsert",
                payload=CompanionStatusEventPayload(
                    stage="proactive",
                    state="unavailable",
                    code="PROVIDER_READY",
                ),
            ),
        ),
    )

    log = runtime.event_log_factory(conversation_id)
    page = log.replay_page(after_sequence=0)
    assert isinstance(log.repository, FirestoreEventRepository)
    assert page.records == committed.records


def test_paired_runtime_without_session_secret_fails_closed_for_hosted_and_durable() -> None:
    hosted = _paired_config(cookie_mode="hosted").model_copy(
        update={"server": ServerConfig(allowed_origin="https://console.example")}
    )
    durable = _paired_config().model_copy(
        update={"storage": StorageConfig(mode="firestore", firestore_project="audit-proj")}
    )
    for config in (hosted, durable):
        with pytest.raises(RuntimeCompositionError, match="session signing"):
            create_app(config, runtime_secrets=RuntimeSecrets())


def test_paired_runtime_on_loopback_memory_generates_an_ephemeral_key() -> None:
    # Local dev: nothing durable survives a restart, so a per-process key keeps
    # the surface zero-config while hosted/durable modes still fail closed.
    app = create_app(_paired_config(), runtime_secrets=RuntimeSecrets())
    assert app.state.runtime.paired_ready


def test_cookie_policy_is_explicit_for_loopback_and_hosted() -> None:
    loopback = create_app(_paired_config(cookie_mode="loopback"), runtime_secrets=_secrets())
    hosted_config = _paired_config(cookie_mode="hosted").model_copy(
        update={"server": ServerConfig(allowed_origin="https://console.example")}
    )
    hosted = create_app(hosted_config, runtime_secrets=_secrets())

    assert loopback.state.runtime.access_service.cookie_policy.secure is False
    assert loopback.state.runtime.access_service.cookie_policy.allow_insecure_loopback is True
    assert hosted.state.runtime.access_service.cookie_policy.secure is True
    assert hosted.state.runtime.access_service.cookie_policy.allow_insecure_loopback is False


@pytest.mark.parametrize(
    "config",
    [
        _paired_config(cookie_mode="hosted").model_copy(
            update={"server": ServerConfig(allowed_origin="http://127.0.0.1:5173")}
        ),
        _paired_config(cookie_mode="loopback").model_copy(
            update={"server": ServerConfig(allowed_origin="https://console.example")}
        ),
    ],
)
def test_cookie_mode_must_match_the_deployment_origin(config: ConsoleConfig) -> None:
    with pytest.raises(RuntimeCompositionError, match="cookie mode"):
        create_app(config, runtime_secrets=_secrets())


def test_memory_runtime_and_module_import_never_construct_cloud_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_client(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("memory composition must not construct a cloud client")

    monkeypatch.setattr(composition, "_default_firestore_client", fail_client)
    create_app(_paired_config(), runtime_secrets=_secrets())

    environment = os.environ.copy()
    environment["PYTHONPATH"] = "src"
    result = subprocess.run(
        [sys.executable, "-c", "import companion_gateway.main"],
        cwd=".",
        env=environment,
        capture_output=True,
        check=False,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_legacy_demo_is_provider_isolated_and_cannot_start_a_billable_call() -> None:
    provider = ProviderConfig(
        project="neutral-project",
        location="us",
        conversation_profile_id="neutral-profile",
    )
    app = create_app(_paired_config(provider=provider), runtime_secrets=_secrets())

    response = TestClient(app).post(
        "/api/demo/conversations",
        json={"modality": "text", "idempotency_key": "demo-key"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "PROVIDER_NOT_CONFIGURED"


def test_cross_site_browser_mutation_is_rejected_before_access_state_changes() -> None:
    backend = InMemoryDocumentBackend()
    app = create_app(
        _paired_config(),
        runtime_secrets=_secrets(),
        document_backend=backend,
    )

    response = TestClient(app).post(
        "/api/v1/sessions",
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
            "Idempotency-Key": "session-operation-0001",
        },
        json={
            "tenantSlug": "demo-tenant",
            "instanceSlug": "demo-room",
            "role": "caller",
            "controllerId": "controller-caller-0001",
        },
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "CROSS_SITE_REQUEST_DENIED"
    assert backend.dump() == {}
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Correlation-ID"]


@pytest.mark.parametrize("correlation_id", ["a" * 32, "0123456789abcdef" * 4])
def test_safe_correlation_id_is_propagated_through_state_response_and_error(
    correlation_id: str,
) -> None:
    app = create_app(_paired_config(), runtime_secrets=_secrets())

    response = TestClient(app).post(
        "/api/v1/sessions",
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
            "X-Correlation-ID": correlation_id,
        },
        json={},
    )

    assert response.status_code == 403
    assert response.headers["X-Correlation-ID"] == correlation_id
    assert response.json()["error"]["correlationId"] == correlation_id


def test_safe_correlation_id_is_propagated_on_non_error_response() -> None:
    correlation_id = "b" * 32

    response = TestClient(create_app(ConsoleConfig())).get(
        "/api/healthz",
        headers={"X-Correlation-ID": correlation_id},
    )

    assert response.status_code == 200
    assert response.headers["X-Correlation-ID"] == correlation_id


@pytest.mark.parametrize(
    "unsafe_correlation_id",
    ["sentinel", "x" * 129, "bad\nheader-value"],
)
def test_cross_site_error_never_reflects_an_unsafe_correlation_id(
    unsafe_correlation_id: str,
) -> None:
    app = create_app(_paired_config(), runtime_secrets=_secrets())

    response = TestClient(app).post(
        "/api/v1/sessions",
        headers={
            "Origin": "https://attacker.example",
            "Sec-Fetch-Site": "cross-site",
            "X-Correlation-ID": unsafe_correlation_id,
        },
        json={},
    )

    assert response.status_code == 403
    correlation_id = response.headers["X-Correlation-ID"]
    assert correlation_id != unsafe_correlation_id
    assert re.fullmatch(r"[0-9a-f]{32,64}", correlation_id)
    assert response.json()["error"]["correlationId"] == correlation_id


@pytest.mark.parametrize(
    "origin",
    [
        "console.example",
        "ftp://console.example",
        "https://user@console.example",
        "https://console.example/path",
    ],
)
def test_server_config_requires_one_exact_http_origin(origin: str) -> None:
    with pytest.raises(ValueError, match="origin"):
        ServerConfig(allowed_origin=origin)


def test_readiness_reports_only_categorical_runtime_capabilities() -> None:
    app = create_app(_paired_config(), runtime_secrets=_secrets())

    with TestClient(app) as client:
        response = client.get("/api/readyz")

    assert response.status_code == 200
    assert response.json()["capabilities"] == {
        "demo": "fixture_only",
        "paired_runtime": "ready",
        "presenter_runtime": "disabled",
        "presenter_text": "unavailable",
        "presenter_voice": "unavailable",
        "paired_text": "unavailable",
        "paired_voice": "unavailable",
        "provider_pull": "disabled",
        "companion_tools": "disabled",
        "uim_connector": "disabled",
        "telephony": "disabled",
    }
    assert "demo-tenant" not in response.text
    assert "demo-room" not in response.text
    assert "secret" not in response.text.lower()


def test_firestore_runtime_is_lazy_until_startup_reconciliation_and_failure_is_not_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str | None, str]] = []

    def fail_client(project: str | None, database: str) -> object:
        calls.append((project, database))
        raise RuntimeError("cloud boundary reached")

    monkeypatch.setattr(composition, "_default_firestore_client", fail_client)
    config = ConsoleConfig(
        storage=StorageConfig(
            mode="firestore",
            namespace="neutral-demo",
            firestore_project="neutral-project",
            firestore_database="neutral-db",
        ),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="demo-tenant",
            room_slug="demo-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
    )

    app = create_app(config, runtime_secrets=_secrets())
    assert calls == []
    assert TestClient(app).get("/api/readyz").status_code == 503
    assert calls == []

    with TestClient(app) as client:
        readiness = client.get("/api/readyz")
        assert readiness.status_code == 503
        assert readiness.json()["lifecycle"]["reconciliation"] == "failed"
    assert calls == [("neutral-project", "neutral-db")]
