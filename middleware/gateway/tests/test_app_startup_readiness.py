"""Real-app startup reconciliation, readiness, and drain admission contract."""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from fastapi.testclient import TestClient

from companion_gateway.access.models import SessionCreateRequest
from companion_gateway.calls.service import ReconciliationOutcome
from companion_gateway.config import (
    ConsoleConfig,
    FeatureConfig,
    PairedRuntimeConfig,
    PresenterRuntimeConfig,
    ProviderConfig,
)
from companion_gateway.main import create_app
from companion_gateway.presenter.service import PresenterAdmissionPort
from companion_gateway.provider.dialogflow import (
    DialogflowClient,
    ProviderBinding,
    deterministic_conversation_id,
)
from companion_gateway.runtime.composition import RuntimeSecrets
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.lifecycle import RuntimeLifecycleSnapshot

PROJECT = "neutral-project"
LOCATION = "us"
PROFILE_ID = "neutral-profile"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/{PROFILE_ID}"


class _AdmittedPresenter(PresenterAdmissionPort):
    def require_admitted(self) -> None:
        return


class _ProviderClient:
    conversation_profile_name = PROFILE

    def __init__(self) -> None:
        self.closed = False
        self.on_close: Callable[[], None] | None = None
        self.setup_calls: list[str] = []
        self.reconcile_calls: list[str] = []
        self.fail_setup = False
        self.fail_complete = False
        self.setup_started: threading.Event | None = None
        self.release_setup: threading.Event | None = None

    @staticmethod
    def binding(call_id: str) -> ProviderBinding:
        provider_id = deterministic_conversation_id(call_id)
        conversation = f"projects/{PROJECT}/locations/{LOCATION}/conversations/{provider_id}"
        return ProviderBinding(
            conversation_id=provider_id,
            conversation_name=conversation,
            agent_participant_id="agent-participant-0001",
            agent_participant_name=f"{conversation}/participants/agent-participant-0001",
            caller_participant_id="caller-participant-0001",
            caller_participant_name=f"{conversation}/participants/caller-participant-0001",
        )

    async def setup(self, call_id: str) -> ProviderBinding:
        self.setup_calls.append(call_id)
        if self.setup_started is not None:
            self.setup_started.set()
        if self.release_setup is not None:
            await asyncio.to_thread(self.release_setup.wait)
        if self.fail_setup:
            raise RuntimeError("provider setup outcome is unknown")
        return self.binding(call_id)

    async def reconcile_setup(self, call_id: str) -> ProviderBinding:
        self.reconcile_calls.append(call_id)
        if self.fail_setup:
            raise RuntimeError("provider setup outcome is unknown")
        return self.binding(call_id)

    async def complete_conversation(self, conversation_name: str) -> dict[str, object]:
        del conversation_name
        if self.fail_complete:
            raise RuntimeError("provider completion outcome is unknown")
        return {}

    async def cleanup_orphan(self, call_id: str) -> bool:
        del call_id
        return True

    async def aclose(self) -> None:
        if self.on_close is not None:
            self.on_close()
        self.closed = True


def _config(*, voice: bool = False, presenter: bool = False) -> ConsoleConfig:
    return ConsoleConfig(
        provider=ProviderConfig(
            project=PROJECT,
            location=LOCATION,
            conversation_profile_id=PROFILE_ID,
        ),
        features=FeatureConfig(text=True, voice=voice),
        paired=PairedRuntimeConfig(
            enabled=True,
            tenant_slug="neutral-tenant",
            room_slug="neutral-room",
            runtime_revision=1,
            room_generation=1,
            cookie_mode="loopback",
        ),
        presenter=PresenterRuntimeConfig(enabled=presenter),
    )


def _app(
    *,
    voice: bool = False,
    presenter: bool = False,
    provider: _ProviderClient | None = None,
    backend: InMemoryDocumentBackend | None = None,
) -> tuple[Any, _ProviderClient]:
    selected_provider = provider or _ProviderClient()
    app = create_app(
        _config(voice=voice, presenter=presenter),
        runtime_secrets=RuntimeSecrets(session_signing_key=b"s" * 32),
        document_backend=backend,
        provider_client=cast(DialogflowClient, selected_provider),
        presenter_admission=_AdmittedPresenter() if presenter else None,
    )
    return app, selected_provider


def _join(app: Any, *, role: str) -> str:
    controller_id = f"{role}-controller"
    service = app.state.runtime.access_service
    assert service is not None
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    joined = service.create_session(
        request=SessionCreateRequest.model_validate(
            {
                "tenantSlug": "neutral-tenant",
                "instanceSlug": "neutral-room",
                "role": role,
                "controllerId": controller_id,
            }
        ),
        browser_cookie=browser.value,
        idempotency_key=f"join-{role}-0001",
    )
    return cast(str, joined.cookie.value)


def _headers(app: Any, *, role: str, cookie: str) -> dict[str, str]:
    service = app.state.runtime.access_service
    assert service is not None
    return {
        "Cookie": f"{service.cookie_policy.session_name}={cookie}",
        "X-Pilot-Controller-ID": f"{role}-controller",
        "X-Pilot-Controller-Epoch": "1",
    }


def _offer(
    client: TestClient,
    app: Any,
) -> tuple[str, dict[str, str], dict[str, str]]:
    caller_cookie = _join(app, role="caller")
    agent_cookie = _join(app, role="agent")
    caller_headers = _headers(app, role="caller", cookie=caller_cookie)
    agent_headers = _headers(app, role="agent", cookie=agent_cookie)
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
        json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
    )
    assert offered.status_code == 201
    return str(offered.json()["callId"]), caller_headers, agent_headers


def _wait_for_state(runtime: Any, state: str) -> None:
    deadline = time.monotonic() + 1
    while time.monotonic() < deadline:
        if runtime.lifecycle.snapshot().state == state:
            return
        time.sleep(0.001)
    raise AssertionError(f"runtime did not enter {state}")


def test_real_app_reconciles_before_becoming_ready() -> None:
    app, _provider = _app()
    runtime = app.state.runtime
    service = runtime.call_service
    assert service is not None
    observed: list[RuntimeLifecycleSnapshot] = []
    original_reconcile = service.reconcile

    def reconcile() -> ReconciliationOutcome:
        observed.append(runtime.lifecycle.snapshot())
        return cast(ReconciliationOutcome, original_reconcile())

    service.reconcile = reconcile

    before_start = TestClient(app).get("/api/readyz")
    assert before_start.status_code == 503
    assert before_start.json()["lifecycle"] == {
        "state": "starting",
        "reconciliation": "pending",
        "admission": "closed",
    }

    with TestClient(app) as client:
        ready = client.get("/api/readyz")
        assert ready.status_code == 200
        assert ready.json()["lifecycle"] == {
            "state": "ready",
            "reconciliation": "complete",
            "admission": "accepting",
        }

    assert len(observed) == 1
    assert observed[0].state == "starting"
    assert observed[0].reconciliation == "pending"
    assert observed[0].admission == "closed"


def test_restart_reconciles_overdue_accepted_call_before_ready() -> None:
    backend = InMemoryDocumentBackend()
    first, _first_provider = _app(backend=backend)
    with TestClient(first) as client:
        call_id, _caller_headers, agent_headers = _offer(client, first)
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-0001"},
        )
        assert accepted.status_code == 200
    calls = first.state.runtime.call_repository
    assert calls is not None
    call = calls.get_call(call_id)
    assert call is not None
    call.accepted_at = datetime.now(UTC) - timedelta(
        seconds=first.state.runtime.call_service.settings.max_call_seconds
    )
    backend.set(calls.call_path(call_id), call.model_dump(mode="python"))

    restarted, _provider = _app(backend=backend)
    with TestClient(restarted) as client:
        readiness = client.get("/api/readyz")
        assert readiness.status_code == 200
        assert readiness.json()["lifecycle"]["state"] == "ready"
        restarted_calls = restarted.state.runtime.call_repository
        assert restarted_calls is not None
        expired = restarted_calls.get_call(call_id)
        assert expired is not None
        assert expired.failure_code == "CALL_DURATION_EXCEEDED"
        assert restarted_calls.current_call() is None


def test_reconciliation_failure_keeps_liveness_ok_and_readiness_non_ok() -> None:
    app, provider = _app()
    service = app.state.runtime.call_service
    assert service is not None

    def fail_reconciliation() -> None:
        raise RuntimeError("projects/sentinel/locations/us/conversations/private")

    service.reconcile = fail_reconciliation

    with TestClient(app) as client:
        health = client.get("/api/healthz")
        readiness = client.get("/api/readyz")

        assert health.status_code == 200
        assert health.json() == {"status": "ok", "revision": "local"}
        assert readiness.status_code == 503
        assert readiness.json()["status"] == "not_ready"
        assert readiness.json()["lifecycle"] == {
            "state": "reconciliation_failed",
            "reconciliation": "failed",
            "admission": "closed",
        }
        assert "sentinel" not in readiness.text

    assert provider.closed is True


def test_provider_setup_uncertainty_keeps_startup_reconciliation_incomplete() -> None:
    backend = InMemoryDocumentBackend()
    first_provider = _ProviderClient()
    first_provider.fail_setup = True
    first_app, _ = _app(provider=first_provider, backend=backend)

    with TestClient(first_app) as client:
        call_id, _caller_headers, agent_headers = _offer(client, first_app)
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert accepted.status_code == 503
        assert accepted.json()["error"]["code"] == "PROVIDER_SETUP_UNCERTAIN"

    second_provider = _ProviderClient()
    second_provider.fail_setup = True
    restarted, _ = _app(provider=second_provider, backend=backend)
    with TestClient(restarted) as client:
        readiness = client.get("/api/readyz")
        restarted_service = restarted.state.runtime.call_service
        assert restarted_service is not None
        assert restarted_service.reconcile() == "incomplete"
        assert readiness.status_code == 503
        assert readiness.json()["lifecycle"] == {
            "state": "reconciliation_incomplete",
            "reconciliation": "incomplete",
            "admission": "closed",
        }


def test_future_pending_provider_retry_keeps_restarted_app_not_ready() -> None:
    backend = InMemoryDocumentBackend()
    first_provider = _ProviderClient()
    first_provider.setup_started = threading.Event()
    first_provider.release_setup = threading.Event()
    first_app, _ = _app(provider=first_provider, backend=backend)
    restart_backend = InMemoryDocumentBackend()

    with TestClient(first_app) as client:
        call_id, _caller_headers, agent_headers = _offer(client, first_app)
        accept_response: list[Any] = []
        accept_thread = threading.Thread(
            target=lambda: accept_response.append(
                client.post(
                    f"/api/v1/calls/{call_id}/accept",
                    headers=agent_headers,
                    json={"idempotencyKey": "accept-key-00001"},
                )
            )
        )
        accept_thread.start()
        assert first_provider.setup_started.wait(timeout=1)
        try:
            pending = first_app.state.runtime.call_service.get_call(call_id)
            assert pending.provider_setup_state == "pending"
            assert pending.provider_setup_retry_at is not None
            for path, value in backend.dump().items():
                restart_backend.set(path, value)
        finally:
            first_provider.release_setup.set()
            accept_thread.join(timeout=1)
        assert accept_thread.is_alive() is False
        assert accept_response[0].status_code == 200

    restarted_provider = _ProviderClient()
    restarted, _ = _app(provider=restarted_provider, backend=restart_backend)
    with TestClient(restarted) as client:
        readiness = client.get("/api/readyz")
        assert readiness.status_code == 503
        assert readiness.json()["lifecycle"] == {
            "state": "reconciliation_incomplete",
            "reconciliation": "incomplete",
            "admission": "closed",
        }
        assert restarted_provider.setup_calls == []
        assert restarted_provider.reconcile_calls == []


def test_uncertain_terminal_cleanup_keeps_startup_reconciliation_incomplete() -> None:
    backend = InMemoryDocumentBackend()
    first_app, first_provider = _app(backend=backend)

    with TestClient(first_app) as client:
        call_id, caller_headers, agent_headers = _offer(client, first_app)
        accepted = client.post(
            f"/api/v1/calls/{call_id}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert accepted.status_code == 200
        first_provider.fail_complete = True
        ended = client.post(
            f"/api/v1/calls/{call_id}/end",
            headers=caller_headers,
            json={"idempotencyKey": "end-key-00000001"},
        )
        assert ended.status_code == 200

    second_provider = _ProviderClient()
    second_provider.fail_complete = True
    restarted, _ = _app(provider=second_provider, backend=backend)
    with TestClient(restarted) as client:
        readiness = client.get("/api/readyz")
        restarted_service = restarted.state.runtime.call_service
        assert restarted_service is not None
        assert restarted_service.reconcile() == "incomplete"
        assert readiness.status_code == 503
        assert readiness.json()["lifecycle"] == {
            "state": "reconciliation_incomplete",
            "reconciliation": "incomplete",
            "admission": "closed",
        }


def test_shared_drain_gate_rejects_paired_starts_but_permits_existing_end_cleanup() -> None:
    app, provider = _app()
    runtime = app.state.runtime
    service = runtime.call_service
    assert service is not None
    assert service.new_call_admission is runtime.lifecycle

    caller_cookie = _join(app, role="caller")
    agent_cookie = _join(app, role="agent")
    caller_headers = _headers(app, role="caller", cookie=caller_cookie)
    agent_headers = _headers(app, role="agent", cookie=agent_cookie)

    with TestClient(app) as client:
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

        runtime.lifecycle.begin_drain()
        readiness = client.get("/api/readyz")
        refused = client.post(
            "/api/v1/calls",
            headers=caller_headers,
            json={"modality": "chat", "idempotencyKey": "offer-key-000002"},
        )
        ended = client.post(
            f"/api/v1/calls/{call_id}/end",
            headers=caller_headers,
            json={"idempotencyKey": "end-key-00000001"},
        )

        assert readiness.status_code == 503
        assert readiness.json()["lifecycle"] == {
            "state": "draining",
            "reconciliation": "complete",
            "admission": "closed",
        }
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "RUNTIME_DRAINING"
        assert ended.status_code == 200
        assert ended.json()["state"] == "complete"
        assert provider.closed is False

    assert provider.closed is True


def test_shared_drain_gate_rejects_presenter_and_paired_provider_activation() -> None:
    paired_app, _paired_provider = _app()
    paired_runtime = paired_app.state.runtime
    caller_cookie = _join(paired_app, role="caller")
    agent_cookie = _join(paired_app, role="agent")
    caller_headers = _headers(paired_app, role="caller", cookie=caller_cookie)
    agent_headers = _headers(paired_app, role="agent", cookie=agent_cookie)

    with TestClient(paired_app) as client:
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
            json={"modality": "chat", "idempotencyKey": "offer-key-000001"},
        )
        assert offered.status_code == 201
        paired_runtime.lifecycle.begin_drain()
        refused = client.post(
            f"/api/v1/calls/{offered.json()['callId']}/accept",
            headers=agent_headers,
            json={"idempotencyKey": "accept-key-00001"},
        )
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "RUNTIME_DRAINING"

    presenter_app, _presenter_provider = _app(presenter=True)
    presenter_runtime = presenter_app.state.runtime
    presenter_service = presenter_runtime.presenter_service
    assert presenter_service is not None

    with TestClient(presenter_app, base_url=_config(presenter=True).server.allowed_origin) as client:
        headers = {
            "Origin": _config(presenter=True).server.allowed_origin,
            "Sec-Fetch-Site": "same-origin",
            "X-Presenter-Controller-ID": "presenter-tab-one",
        }
        assert client.get("/api/demo/presenter/browser", headers=headers).status_code == 204
        session = client.post("/api/demo/presenter/session", headers=headers)
        assert session.status_code == 201
        presenter_runtime.lifecycle.begin_drain()
        refused = client.post(
            "/api/demo/presenter/calls",
            headers={
                **headers,
                "X-Presenter-Controller-Epoch": str(session.json()["controllerEpoch"]),
            },
            json={"modality": "chat", "idempotencyKey": "presenter-start-0001"},
        )
        assert refused.status_code == 503
        assert refused.json()["error"]["code"] == "RUNTIME_DRAINING"


def test_shutdown_enters_drain_before_media_and_provider_cleanup() -> None:
    app, provider = _app(voice=True)
    runtime = app.state.runtime
    media_lifecycle = runtime.media_lifecycle
    assert media_lifecycle is not None
    deadline_monitor = runtime.deadline_monitor
    assert deadline_monitor is not None
    order: list[tuple[str, RuntimeLifecycleSnapshot]] = []
    original_media_close = media_lifecycle.aclose
    original_monitor_close = deadline_monitor.aclose

    async def close_monitor() -> None:
        order.append(("monitor", runtime.lifecycle.snapshot()))
        await original_monitor_close()
        assert deadline_monitor.running is False

    async def close_media() -> None:
        order.append(("media", runtime.lifecycle.snapshot()))
        await original_media_close()

    media_lifecycle.aclose = close_media
    deadline_monitor.aclose = close_monitor
    provider.on_close = lambda: order.append(("provider", runtime.lifecycle.snapshot()))

    with TestClient(app) as client:
        assert client.get("/api/readyz").status_code == 200

    assert [name for name, _snapshot in order] == ["monitor", "media", "provider"]
    assert all(snapshot.state == "draining" for _name, snapshot in order)
    assert all(snapshot.admission == "closed" for _name, snapshot in order)
    assert runtime.lifecycle.snapshot().state == "stopped"
    assert provider.closed is True


def test_monitor_close_failure_is_reported_after_media_and_provider_close() -> None:
    app, provider = _app(voice=True)
    runtime = app.state.runtime
    monitor = runtime.deadline_monitor
    media = runtime.media_lifecycle
    assert monitor is not None and media is not None
    order: list[str] = []
    original_monitor_close = monitor.aclose
    original_media_close = media.aclose

    async def fail_after_monitor_join() -> None:
        await original_monitor_close()
        order.append("monitor")
        raise RuntimeError("synthetic monitor close failure")

    async def close_media() -> None:
        order.append("media")
        await original_media_close()

    monitor.aclose = fail_after_monitor_join
    media.aclose = close_media
    provider.on_close = lambda: order.append("provider")

    try:
        with TestClient(app) as client:
            assert client.get("/api/readyz").status_code == 200
    except RuntimeError as error:
        assert str(error) == "synthetic monitor close failure"
    else:
        raise AssertionError("monitor close failure must remain visible")

    assert order == ["monitor", "media", "provider"]
    assert monitor.running is False
    assert media.state == "closed"
    assert provider.closed is True
    assert runtime.lifecycle.snapshot().state == "stopped"


def test_drain_waits_for_provider_setup_lease_and_no_new_operation_enters() -> None:
    provider = _ProviderClient()
    provider.setup_started = threading.Event()
    provider.release_setup = threading.Event()
    app, _ = _app(provider=provider)
    runtime = app.state.runtime

    with TestClient(app) as client:
        call_id, caller_headers, agent_headers = _offer(client, app)
        accept_response: list[Any] = []
        accept_thread = threading.Thread(
            target=lambda: accept_response.append(
                client.post(
                    f"/api/v1/calls/{call_id}/accept",
                    headers=agent_headers,
                    json={"idempotencyKey": "accept-key-00001"},
                )
            )
        )
        accept_thread.start()
        assert provider.setup_started.wait(timeout=1)

        drain_result: list[bool] = []
        drain_finished = threading.Event()

        def drain() -> None:
            drain_result.append(runtime.lifecycle.begin_drain())
            drain_finished.set()

        drain_thread = threading.Thread(target=drain)
        drain_thread.start()
        try:
            _wait_for_state(runtime, "draining")
            assert drain_finished.is_set() is False

            refused = client.post(
                "/api/v1/calls",
                headers=caller_headers,
                json={"modality": "chat", "idempotencyKey": "offer-key-000002"},
            )
            assert refused.status_code == 503
            assert refused.json()["error"]["code"] == "RUNTIME_DRAINING"
        finally:
            provider.release_setup.set()
            accept_thread.join(timeout=1)
            drain_thread.join(timeout=1)
        assert accept_thread.is_alive() is False
        assert drain_thread.is_alive() is False
        assert accept_response[0].status_code == 200
        assert drain_result == [True]


def test_shutdown_drain_timeout_is_visible_after_monitor_media_and_provider_teardown() -> None:
    app, provider = _app(voice=True)
    runtime = app.state.runtime
    media = runtime.media_lifecycle
    assert media is not None
    client = TestClient(app)
    client.__enter__()
    original_begin_drain = runtime.lifecycle.begin_drain
    runtime.lifecycle.begin_drain = lambda: original_begin_drain(timeout_seconds=0.01)
    lease_entered = threading.Event()
    release_lease = threading.Event()

    def hold_lease() -> None:
        with runtime.lifecycle.new_call_lease():
            lease_entered.set()
            release_lease.wait()

    holder = threading.Thread(target=hold_lease)
    holder.start()
    assert lease_entered.wait(timeout=1)
    try:
        try:
            client.__exit__(None, None, None)
        except RuntimeError as error:
            assert str(error) == "runtime drain did not complete"
        else:
            raise AssertionError("shutdown drain timeout must fail visibly")
        assert runtime.lifecycle.snapshot().state == "drain_timeout"
        assert runtime.deadline_monitor is not None
        assert runtime.deadline_monitor.running is False
        assert media.state == "closed"
        assert provider.closed is True
    finally:
        release_lease.set()
        holder.join(timeout=1)
        assert holder.is_alive() is False
