"""Protected HTTP contract for standalone presenter transcript messages."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleError,
    CallLifecycleSettings,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.config import StorageConfig
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.messages import PresenterMessageRepository, PresenterMessageService
from companion_gateway.presenter.models import PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.routes import (
    build_presenter_call_router,
    build_presenter_message_router,
    build_presenter_router,
)
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.provider.dialogflow import ProviderMessageSubmission
from companion_gateway.provider.lifecycle_adapter import DialogflowProviderLifecycleAdapter
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import CommittedEventPublisher

NOW = datetime(2026, 8, 29, 16, tzinfo=UTC)
ORIGIN = "http://127.0.0.1:5173"
NAMESPACE = "demo"
CONTROLLER = "presenter-tab-one"


class _Admission(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _UnusedPairedAuthority:
    def require_actor(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        expected_role: str,
        now: datetime,
    ) -> AuthorizedActor:
        del session_cookie, controller_id, controller_epoch, expected_role, now
        raise AssertionError("presenter messages must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter messages must not manufacture a pair")


class _UnusedPairBinding:
    def bind_paired_call(self, *args: object, **kwargs: object) -> object:
        del args, kwargs
        raise AssertionError("presenter messages must not bind paired access")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        del conversation_id
        raise AssertionError("presenter messages must not unbind paired access")


class _Provider:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []
        self.error: Exception | None = None

    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        del modality
        conversation = f"projects/neutral/locations/us/conversations/{call_id}"
        return ProviderBindingRecord(
            conversation_id=call_id,
            conversation_name=conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{conversation}/participants/end-user",
        )

    def reconcile_setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        return self.setup(call_id=call_id, modality=modality)

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        del call_id, binding

    def cleanup_orphan(self, *, call_id: str) -> None:
        del call_id

    def send_human_message(
        self,
        *,
        call_id: str,
        binding: ProviderBindingRecord,
        role: str,
        text: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderMessageSubmission:
        del call_id, message_send_time
        if self.error is not None:
            raise self.error
        participant = binding.caller_participant_name if role == "caller" else binding.agent_participant_name
        self.sent.append((participant, text))
        return ProviderMessageSubmission(
            provider_conversation_name=binding.conversation_name,
            provider_message_name=f"{binding.conversation_name}/messages/{request_id}",
        )


def _headers(*, controller: str = CONTROLLER, epoch: int = 1) -> dict[str, str]:
    return {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": controller,
        "X-Presenter-Controller-Epoch": str(epoch),
        "X-Correlation-ID": "a" * 32,
    }


def _body(
    *,
    role: str = "end_user",
    message_id: str = "presenter-message-0001",
    text: str = "I need help with my policy.",
    key: str = "presenter-message-key-0001",
    last_sequence: int = 0,
) -> dict[str, object]:
    return {
        "authorRole": role,
        "messageId": message_id,
        "text": text,
        "idempotencyKey": key,
        "lastSequence": last_sequence,
    }


def _harness() -> tuple[
    TestClient,
    PresenterService,
    CallLifecycleService,
    _Provider,
    EventLogFactory,
    PresenterMessageService,
]:
    backend = InMemoryDocumentBackend()
    presenter = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(backend, namespace=NAMESPACE),
        cookie_codec=PresenterCookieCodec(b"presenter-route-signing-key-0001"),
        cookie_policy=PresenterCookiePolicy(secure=False, allow_insecure_loopback=True),
        admission=_Admission(),
        clock=lambda: NOW,
    )
    provider = _Provider()
    provider_adapter = DialogflowProviderLifecycleAdapter(
        client=cast(Any, object()),
        bindings=cast(Any, object()),
    )
    provider_adapter.setup = provider.setup  # type: ignore[method-assign]
    provider_adapter.reconcile_setup = provider.reconcile_setup  # type: ignore[method-assign]
    provider_adapter.complete = provider.complete  # type: ignore[method-assign]
    provider_adapter.cleanup_orphan = provider.cleanup_orphan  # type: ignore[method-assign]
    provider_adapter.send_human_message = provider.send_human_message  # type: ignore[method-assign]
    identities = iter(f"presenter-call-{number:04d}" for number in range(1, 20))
    calls = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=cast(object, _UnusedPairedAuthority()),
        pair_binding=cast(object, _UnusedPairBinding()),
        provider_lifecycle=provider_adapter,
        presenter_repository=presenter.repository,
        identity_factory=lambda: next(identities),
        clock=lambda: NOW,
    )
    event_logs = EventLogFactory(
        StorageConfig(mode="memory", namespace=NAMESPACE),
        document_backend=backend,
        broadcaster=None,
        document_events=True,
    )
    messages = PresenterMessageService(
        repository=PresenterMessageRepository(
            backend,
            namespace=NAMESPACE,
            calls=calls.repository,
            presenters=presenter.repository,
            clock=lambda: NOW,
        ),
        provider=provider_adapter,
        publisher=cast(CommittedEventPublisher, event_logs.broadcaster),
        authority=calls,
    )
    app = FastAPI()
    app.include_router(build_presenter_router(presenter, allowed_origin=ORIGIN))
    app.include_router(
        build_presenter_call_router(
            presenter,
            call_service=calls,
            allowed_origin=ORIGIN,
            allowed_modalities=frozenset({"chat"}),
        )
    )
    app.include_router(
        build_presenter_message_router(
            presenter,
            call_service=calls,
            message_service=messages,
            event_log_factory=event_logs,
            allowed_origin=ORIGIN,
        )
    )
    client = TestClient(app, base_url=ORIGIN, raise_server_exceptions=False)
    assert client.get("/api/demo/presenter/browser", headers=_headers()).status_code == 204
    session = client.post(
        "/api/demo/presenter/session",
        headers={key: value for key, value in _headers().items() if "Epoch" not in key},
    )
    assert session.status_code == 201
    return client, presenter, calls, provider, event_logs, messages


def _start(client: TestClient) -> str:
    response = client.post(
        "/api/demo/presenter/calls",
        headers=_headers(),
        json={"modality": "chat", "idempotencyKey": "start-key-0001"},
    )
    assert response.status_code == 201
    return str(response.json()["callId"])


def test_presenter_message_rate_limit_preserves_safe_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _presenter, _calls, _provider, _events, messages = _harness()
    call_id = _start(client)

    def reject(*_args: object, **_kwargs: object) -> object:
        raise CallLifecycleError(
            429,
            "RATE_LIMITED",
            "Too many requests. Try again shortly.",
            retry_after_seconds=7,
        )

    monkeypatch.setattr(messages, "send", reject)
    response = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers=_headers(),
        json=_body(),
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "7"
    assert response.json() == {
        "error": {
            "code": "RATE_LIMITED",
            "correlationId": "a" * 32,
            "message": "Too many requests. Try again shortly.",
        }
    }


def test_presenter_message_http_supports_both_roles_and_exact_retry_status() -> None:
    client, _presenter, _calls, provider, _events, _messages = _harness()
    call_id = _start(client)

    escaped_max_body = json.dumps(
        _body(text="\U0001f600" * 4_000),
        ensure_ascii=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert 48_000 < len(escaped_max_body) < 64 * 1024
    first = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers={**_headers(), "Content-Type": "application/json"},
        content=escaped_max_body,
    )
    replay = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers={**_headers(), "Content-Type": "application/json"},
        content=escaped_max_body,
    )
    agent = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers=_headers(),
        json=_body(
            role="human_agent",
            message_id="presenter-message-0002",
            text="I can help with that.",
            key="presenter-message-key-0002",
            last_sequence=1,
        ),
    )

    assert (first.status_code, replay.status_code, agent.status_code) == (201, 200, 201)
    assert replay.json() == first.json()
    assert first.json()["payload"]["authorRole"] == "end_user"
    assert agent.json()["payload"]["authorRole"] == "human_agent"
    assert len(provider.sent) == 2
    assert provider.sent[0][0].endswith("/participants/end-user")
    assert provider.sent[1][0].endswith("/participants/human-agent")


def test_presenter_message_http_is_role_free_bounded_and_private() -> None:
    client, _presenter, _calls, provider, _events, messages = _harness()
    call_id = _start(client)
    url = f"/api/demo/presenter/calls/{call_id}/messages"

    injected = client.post(url, headers=_headers(), json={**_body(), "ownerKind": "paired"})
    malformed = client.post(url, headers=_headers(), content=b"not-json")
    cross_site = client.post(
        url,
        headers={**_headers(), "Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
        json=_body(),
    )
    oversize = client.post(
        url,
        headers={**_headers(), "Content-Type": "application/json"},
        content=b"{" + b" " * (64 * 1024) + b"}",
    )
    provider.error = RuntimeError("PRIVATE_PROVIDER_SENTINEL")
    private = client.post(url, headers=_headers(), json=_body())

    assert injected.status_code == malformed.status_code == 422
    assert cross_site.status_code == 403
    assert oversize.status_code == 413
    assert private.status_code == 503
    assert private.json()["error"]["code"] == "PROVIDER_MESSAGE_OUTCOME_UNKNOWN"
    assert "PRIVATE_PROVIDER_SENTINEL" not in private.text
    assert private.headers["X-Correlation-ID"] == "a" * 32
    assert provider.sent == []

    def private_service_failure(*args: object, **kwargs: object) -> object:
        del args, kwargs
        raise RuntimeError("PRIVATE_SERVICE_SENTINEL")

    messages.send = private_service_failure  # type: ignore[method-assign,assignment]
    unexpected = client.post(
        url,
        headers=_headers(),
        json=_body(message_id="presenter-message-0002", key="presenter-message-key-0002"),
    )
    assert unexpected.status_code == 500
    assert unexpected.json()["error"]["code"] == "PRESENTER_MESSAGE_INTERNAL_ERROR"
    assert "PRIVATE_SERVICE_SENTINEL" not in unexpected.text
    assert unexpected.headers["Cache-Control"] == "no-store"


def test_presenter_message_http_rechecks_takeover_and_terminal_call() -> None:
    client, presenter, _calls, provider, _events, _messages = _harness()
    call_id = _start(client)

    presenter.claim_controller(
        client.cookies.get(presenter.cookie_policy.session_name),
        controller_id="presenter-tab-two",
        take_over=True,
    )
    stale = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers=_headers(),
        json=_body(),
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_PRESENTER_CONTROLLER"
    assert provider.sent == []


def test_overdue_presenter_message_reconciles_before_event_or_provider_io() -> None:
    client, _presenter, calls, provider, events, _messages = _harness()
    call_id = _start(client)
    stored = calls.repository.get_call(call_id)
    assert stored is not None
    accepted_at = NOW - timedelta(seconds=calls.settings.max_call_seconds)
    stored.accepted_at = accepted_at
    stored.created_at = accepted_at
    calls.repository.backend.set(
        calls.repository.call_path(call_id),
        stored.model_dump(mode="python"),
    )
    before_events = events(call_id).latest_sequence

    rejected = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers=_headers(),
        json=_body(),
    )

    assert (rejected.status_code, rejected.json()) == (
        429,
        {
            "error": {
                "code": "CALL_DURATION_EXCEEDED",
                "correlationId": "a" * 32,
                "message": "This call reached its duration limit.",
            }
        },
    )
    assert rejected.json()["error"]["code"] == "CALL_DURATION_EXCEEDED"
    assert events(call_id).latest_sequence == before_events
    assert provider.sent == []
    assert calls.repository.get_call(call_id).failure_code == "CALL_DURATION_EXCEEDED"  # type: ignore[union-attr]

    client, _presenter, _calls, provider, _events, _messages = _harness()
    call_id = _start(client)
    ended = client.post(
        f"/api/demo/presenter/calls/{call_id}/end",
        headers=_headers(),
        json={"idempotencyKey": "end-key-000001"},
    )
    assert ended.status_code == 200
    denied = client.post(
        f"/api/demo/presenter/calls/{call_id}/messages",
        headers=_headers(),
        json=_body(),
    )
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "CALL_NOT_ACTIVE"
    assert provider.sent == []


def test_presenter_message_router_rejects_mismatched_runtime_graph() -> None:
    _client_one, presenter, calls, _provider, events, _messages = _harness()
    foreign_backend = InMemoryDocumentBackend()
    foreign_messages = PresenterMessageService(
        repository=PresenterMessageRepository(
            foreign_backend,
            namespace=NAMESPACE,
            calls=CallLifecycleRepository(foreign_backend, namespace=NAMESPACE),
            presenters=PresenterRepository(foreign_backend, namespace=NAMESPACE),
        ),
        provider=cast(DialogflowProviderLifecycleAdapter, _Provider()),
        publisher=cast(CommittedEventPublisher, events.broadcaster),
    )

    with pytest.raises(ValueError, match="exact presenter message graph"):
        build_presenter_message_router(
            presenter,
            call_service=calls,
            message_service=foreign_messages,
            event_log_factory=events,
            allowed_origin=ORIGIN,
        )


def test_presenter_message_openapi_has_no_ownership_or_cookie_fields() -> None:
    client, _presenter, _calls, _provider, _events, _messages = _harness()
    document = client.app.openapi()
    schema = document["components"]["schemas"]["PresenterMessageRequest"]

    assert schema["additionalProperties"] is False
    assert set(schema["properties"]) == {
        "authorRole",
        "messageId",
        "text",
        "idempotencyKey",
        "lastSequence",
    }
    assert schema["properties"]["authorRole"]["enum"] == ["end_user", "human_agent"]
    assert schema["properties"]["text"]["maxLength"] == 4_000
