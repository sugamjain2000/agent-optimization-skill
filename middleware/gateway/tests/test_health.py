from fastapi.testclient import TestClient
from pytest import MonkeyPatch

import companion_gateway.runtime.composition as composition
from companion_gateway.config import ConsoleConfig, PairedRuntimeConfig, StorageConfig, load_config
from companion_gateway.main import create_app
from companion_gateway.runtime.composition import RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend


def test_healthz_reports_ok() -> None:
    response = TestClient(create_app(load_config())).get("/api/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "revision": "local"}


def test_healthz_reports_the_serving_revision(monkeypatch: MonkeyPatch) -> None:
    monkeypatch.setenv("K_REVISION", "agent-assist-console-00042-abc")
    response = TestClient(create_app(load_config())).get("/api/healthz")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "revision": "agent-assist-console-00042-abc",
    }


def test_readyz_reports_placeholder_configuration_without_identifiers() -> None:
    with TestClient(create_app(load_config())) as client:
        response = client.get("/api/readyz")
    assert response.status_code == 200
    body = response.json()
    assert body["provider_configured"] is False
    assert body["features"] == {"text": True, "voice": False}
    assert body["storage_mode"] == "memory"
    assert body["persistence"] == {
        "profile": "ephemeral_process",
        "restart_behavior": "resets_room",
    }
    assert body["live_fanout"] == "single_process"
    assert "project" not in response.text
    assert "conversation_profile" not in response.text
    assert "database" not in response.text
    assert "namespace" not in response.text


def test_memory_app_never_constructs_a_firestore_client(monkeypatch: MonkeyPatch) -> None:
    credential_discovery_attempted = False

    def fail_credential_discovery(*_args: object, **_kwargs: object) -> object:
        nonlocal credential_discovery_attempted
        credential_discovery_attempted = True
        raise AssertionError("memory mode must not discover cloud credentials")

    def fail_client_factory(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("memory mode must not construct a Firestore client")

    monkeypatch.setattr("google.auth.default", fail_credential_discovery)
    monkeypatch.setattr(composition, "_default_firestore_client", fail_client_factory)
    config = ConsoleConfig(paired=PairedRuntimeConfig(enabled=True))
    app = create_app(
        config,
        runtime_secrets=RuntimeSecrets(session_signing_key=b"m" * 32),
        firestore_client_factory=fail_client_factory,
    )
    runtime = app.state.runtime

    assert isinstance(runtime.document_backend, InMemoryDocumentBackend)
    assert runtime.access_repository is not None
    assert runtime.call_repository is not None
    assert runtime.access_repository.backend is runtime.document_backend
    assert runtime.call_repository.backend is runtime.document_backend
    assert runtime.event_log_factory.document_backend is runtime.document_backend

    with TestClient(app) as client:
        response = client.get("/api/readyz")
    assert response.status_code == 200
    assert credential_discovery_attempted is False


def test_firestore_readiness_redacts_storage_identifiers() -> None:
    config = ConsoleConfig(
        storage=StorageConfig(
            mode="firestore",
            namespace="neutral-namespace",
            firestore_project="neutral-project",
            firestore_database="neutral-db",
        )
    )

    with TestClient(create_app(config)) as client:
        response = client.get("/api/readyz")

    assert response.status_code == 200
    assert response.json()["storage_mode"] == "firestore"
    assert response.json()["persistence"] == {
        "profile": "durable_firestore",
        "restart_behavior": "recovers_state",
    }
    assert response.json()["live_fanout"] == "single_process"
    assert "neutral-namespace" not in response.text
    assert "neutral-project" not in response.text
    assert "neutral-db" not in response.text


def test_api_responses_carry_security_headers() -> None:
    response = TestClient(create_app(load_config())).get("/api/healthz")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "no-referrer"
    assert response.headers["Cache-Control"] == "no-store"


def test_docs_surfaces_are_disabled() -> None:
    client = TestClient(create_app(load_config()))
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404
