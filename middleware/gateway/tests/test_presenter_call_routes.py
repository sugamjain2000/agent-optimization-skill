"""HTTP contract for presenter-owned call lifecycle actions."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleError,
    CallLifecycleSettings,
    ProviderBindingRecord,
    RoomLifecycleRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.routes import build_presenter_call_router, build_presenter_router
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.runtime.documents import InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
ORIGIN = "http://127.0.0.1:5173"
CONTROLLER = "presenter-tab-one"
NAMESPACE = "demo"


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
        raise AssertionError("presenter routes must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter routes must not manufacture a pair")


class _UnusedPairBinding:
    def bind_paired_call(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> object:
        del session_cookie, controller_id, controller_epoch, conversation_id
        raise AssertionError("presenter routes must not bind paired access")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        del conversation_id
        raise AssertionError("presenter routes must not unbind paired access")


class _Provider:
    def __init__(self) -> None:
        self.setup_calls: list[str] = []
        self.complete_calls: list[str] = []

    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        del modality
        self.setup_calls.append(call_id)
        conversation = f"projects/neutral-project/locations/us/conversations/{call_id}"
        return ProviderBindingRecord(
            conversation_id=call_id,
            conversation_name=conversation,
            agent_participant_id="human-agent",
            agent_participant_name=f"{conversation}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{conversation}/participants/end-user",
        )

    def reconcile_setup(self, *, call_id: str, modality: str) -> object | None:
        del call_id, modality
        return None

    def complete(self, *, call_id: str, binding: ProviderBindingRecord) -> None:
        assert binding.conversation_id == call_id
        self.complete_calls.append(call_id)

    def cleanup_orphan(self, *, call_id: str) -> None:
        self.complete_calls.append(call_id)


def _headers(*, controller: str = CONTROLLER, epoch: int = 1) -> dict[str, str]:
    return {
        "Origin": ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        "X-Presenter-Controller-ID": controller,
        "X-Presenter-Controller-Epoch": str(epoch),
        "X-Correlation-ID": "a" * 32,
    }


def _harness(
    *,
    allowed_modalities: frozenset[str] = frozenset({"chat", "voice"}),
) -> tuple[TestClient, PresenterService, CallLifecycleService, _Provider, InMemoryDocumentBackend]:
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
    identities = iter(f"presenter-call-{number:04d}" for number in range(1, 20))
    calls = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=_UnusedPairedAuthority(),
        pair_binding=_UnusedPairBinding(),
        provider_lifecycle=provider,
        presenter_repository=presenter.repository,
        identity_factory=lambda: next(identities),
        clock=lambda: NOW,
    )
    app = FastAPI()
    app.include_router(build_presenter_router(presenter, allowed_origin=ORIGIN))
    app.include_router(
        build_presenter_call_router(
            presenter,
            call_service=calls,
            allowed_origin=ORIGIN,
            allowed_modalities=allowed_modalities,
        )
    )
    client = TestClient(app, base_url=ORIGIN)
    assert client.get("/api/demo/presenter/browser", headers=_headers()).status_code == 204
    created = client.post(
        "/api/demo/presenter/session",
        headers={key: value for key, value in _headers().items() if key != "X-Presenter-Controller-Epoch"},
    )
    assert created.status_code == 201
    return client, presenter, calls, provider, backend


def _start(client: TestClient, *, key: str = "start-key-0001", modality: str = "chat"):
    return client.post(
        "/api/demo/presenter/calls",
        headers=_headers(),
        json={"modality": modality, "idempotencyKey": key},
    )


def test_presenter_start_rate_limit_preserves_safe_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _presenter, calls, _provider, _backend = _harness()

    def reject(*_args: object, **_kwargs: object) -> object:
        raise CallLifecycleError(
            429,
            "RATE_LIMITED",
            "Too many requests. Try again shortly.",
            retry_after_seconds=19,
        )

    monkeypatch.setattr(calls, "start_presenter_call", reject)
    response = _start(client)

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "19"
    assert response.json() == {
        "error": {
            "code": "RATE_LIMITED",
            "correlationId": "a" * 32,
            "message": "Too many requests. Try again shortly.",
        }
    }


def test_presenter_call_http_lifecycle_is_direct_typed_and_exactly_idempotent() -> None:
    client, _presenter, _calls, provider, _backend = _harness()

    first = _start(client)
    replay = _start(client)

    assert first.status_code == 201
    assert replay.status_code == 200
    assert replay.json() == first.json()
    call = first.json()
    assert call == {
        "callId": call["callId"],
        "modality": "chat",
        "audioTransport": "browser_microphone",
        "state": "active",
        "createdAt": NOW.isoformat().replace("+00:00", "Z"),
        "updatedAt": NOW.isoformat().replace("+00:00", "Z"),
        "acceptedAt": NOW.isoformat().replace("+00:00", "Z"),
        "activeAt": NOW.isoformat().replace("+00:00", "Z"),
        "endedAt": None,
        "failureCode": None,
    }
    assert provider.setup_calls == [call["callId"]]
    idempotency_conflict = _start(client, key="start-key-0001", modality="voice")
    assert idempotency_conflict.status_code == 409
    assert idempotency_conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert provider.setup_calls == [call["callId"]]

    current = client.get("/api/demo/presenter/calls/current", headers=_headers())
    fetched = client.get(f"/api/demo/presenter/calls/{call['callId']}", headers=_headers())
    assert current.status_code == fetched.status_code == 200
    assert current.json() == fetched.json() == call

    ended = client.post(
        f"/api/demo/presenter/calls/{call['callId']}/end",
        headers=_headers(),
        json={"idempotencyKey": "end-key-000001"},
    )
    ended_replay = client.post(
        f"/api/demo/presenter/calls/{call['callId']}/end",
        headers=_headers(),
        json={"idempotencyKey": "end-key-000001"},
    )
    assert ended.status_code == ended_replay.status_code == 200
    assert ended.json() == ended_replay.json()
    assert ended.json()["state"] == "complete"
    assert provider.complete_calls == [call["callId"]]
    assert client.get("/api/demo/presenter/calls/current", headers=_headers()).status_code == 204

    second = _start(client, key="start-key-0002")
    reset = client.post(
        f"/api/demo/presenter/calls/{second.json()['callId']}/reset",
        headers=_headers(),
        json={"idempotencyKey": "reset-key-0001"},
    )
    assert reset.status_code == 200
    assert reset.json()["state"] == "complete"


def test_presenter_calls_derive_authority_only_from_cookie_and_headers() -> None:
    client, _presenter, _calls, provider, _backend = _harness()

    client.cookies.clear()
    denied = _start(client)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "PRESENTER_SESSION_REQUIRED"
    assert provider.setup_calls == []

    # Actor, owner, room, and tenant cannot be supplied through request JSON.
    client, _presenter, _calls, provider, _backend = _harness()
    injected = client.post(
        "/api/demo/presenter/calls",
        headers=_headers(),
        json={
            "modality": "chat",
            "idempotencyKey": "start-key-0001",
            "role": "agent",
            "ownerKind": "paired",
            "tenantSlug": "other",
            "roomSlug": "other-room",
        },
    )
    assert injected.status_code == 422
    assert injected.json()["error"]["code"] == "INVALID_PRESENTER_REQUEST"
    assert provider.setup_calls == []


def test_disabled_modality_and_shared_capacity_fail_before_provider_io() -> None:
    client, _presenter, calls, provider, backend = _harness(
        allowed_modalities=frozenset({"chat"})
    )

    disabled = _start(client, modality="voice")
    assert disabled.status_code == 409
    assert disabled.json()["error"]["code"] == "PRESENTER_MODALITY_DISABLED"
    assert provider.setup_calls == []

    backend.set(
        calls.repository.room_path,
        RoomLifecycleRecord(
            room_slug="main-room",
            room_generation=1,
            active_call_id="paired-call-0001",
            updated_at=NOW,
        ).model_dump(mode="python"),
    )
    # A corrupt/dangling capacity pointer is rejected before any provider call.
    busy = _start(client, key="start-key-0002")
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "LIFECYCLE_STATE_CONFLICT"
    assert provider.setup_calls == []


def test_current_and_get_reject_cross_owner_and_corrupt_state() -> None:
    client, _presenter, calls, _provider, backend = _harness()
    paired_call = {
        "id": "paired-call-0001",
        "room_slug": "main-room",
        "room_generation": 1,
        "owner_kind": "paired",
        "caller_session_id": "caller-session-0001",
        "agent_session_id": "agent-session-00001",
        "modality": "chat",
        "state": "offering",
        "offer_expires_at": NOW,
        "created_at": NOW,
        "updated_at": NOW,
    }
    backend.set(calls.repository.call_path("paired-call-0001"), paired_call)
    backend.set(
        calls.repository.room_path,
        RoomLifecycleRecord(
            room_slug="main-room",
            room_generation=1,
            active_call_id="paired-call-0001",
            updated_at=NOW,
        ).model_dump(mode="python"),
    )

    current = client.get("/api/demo/presenter/calls/current", headers=_headers())
    fetched = client.get("/api/demo/presenter/calls/paired-call-0001", headers=_headers())
    assert current.status_code == fetched.status_code == 404
    assert current.json()["error"]["code"] == "CALL_NOT_ASSIGNED"
    assert fetched.json()["error"]["code"] == "CALL_NOT_ASSIGNED"
    terminal = client.post(
        "/api/demo/presenter/calls/paired-call-0001/end",
        headers=_headers(),
        json={"idempotencyKey": "end-key-000001"},
    )
    assert terminal.status_code == 404
    assert terminal.json()["error"]["code"] == "CALL_NOT_ASSIGNED"

    corrupt = {**paired_call, "owner_kind": "unknown"}
    backend.set(calls.repository.call_path("paired-call-0001"), corrupt)
    current = client.get("/api/demo/presenter/calls/current", headers=_headers())
    assert current.status_code == 409
    assert current.json()["error"]["code"] == "LIFECYCLE_STATE_CONFLICT"


def test_presenter_call_boundary_has_exact_origin_body_correlation_and_graph() -> None:
    client, presenter, calls, provider, _backend = _harness()

    cross_site = client.post(
        "/api/demo/presenter/calls",
        headers={**_headers(), "Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
        json={"modality": "chat", "idempotencyKey": "start-key-0001"},
    )
    assert cross_site.status_code == 403
    assert cross_site.headers["Cache-Control"] == "no-store"
    assert cross_site.headers["X-Correlation-ID"] == "a" * 32
    assert provider.setup_calls == []

    bodyless_action = client.post(
        "/api/demo/presenter/calls",
        headers={**_headers(), "Content-Type": "application/json"},
        content=b"",
    )
    assert bodyless_action.status_code == 422
    assert bodyless_action.headers["Cache-Control"] == "no-store"
    assert provider.setup_calls == []

    _other_client, _other_presenter, mismatched_calls, _other_provider, _other_backend = _harness()
    with pytest.raises(ValueError, match="exact presenter call graph"):
        build_presenter_call_router(
            presenter,
            call_service=mismatched_calls,
            allowed_origin=ORIGIN,
            allowed_modalities=frozenset({"chat"}),
        )


def test_presenter_call_openapi_is_strict_and_role_free() -> None:
    client, _presenter, _calls, _provider, _backend = _harness()
    document = client.app.openapi()
    paths = document["paths"]
    assert set(paths["/api/demo/presenter/calls"]) == {"post"}
    assert set(paths["/api/demo/presenter/calls/current"]) == {"get"}
    assert set(paths["/api/demo/presenter/calls/{call_id}"]) == {"get"}
    assert set(paths["/api/demo/presenter/calls/{call_id}/end"]) == {"post"}
    assert set(paths["/api/demo/presenter/calls/{call_id}/reset"]) == {"post"}
    start_schema = document["components"]["schemas"]["PresenterStartCallRequest"]
    assert start_schema["additionalProperties"] is False
    assert set(start_schema["properties"]) == {
        "modality",
        "audioTransport",
        "idempotencyKey",
    }
    response_schema = document["components"]["schemas"]["PresenterCallResponse"]
    assert "offerExpiresAt" not in response_schema["properties"]
    assert "ownerKind" not in response_schema["properties"]
