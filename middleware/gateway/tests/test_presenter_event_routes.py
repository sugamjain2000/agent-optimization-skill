"""Protected replay and SSE delivery for presenter-owned calls."""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import cast

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from companion_gateway.calls.models import (
    AuthorizedActor,
    CallLifecycleSettings,
    ProviderBindingRecord,
    RoomPair,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.config import StorageConfig
from companion_gateway.events.models import HumanMessageEventPayload
from companion_gateway.events.stream import StreamAccessRevoked, open_event_stream
from companion_gateway.presenter.authority import PresenterCallStreamAuthority
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterError, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.routes import build_presenter_event_router
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.runtime.composition import EventLogFactory
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import EventAudience

NOW = datetime(2026, 8, 29, 12, tzinfo=UTC)
ORIGIN = "http://127.0.0.1:5173"
CONTROLLER = "presenter-tab-one"
CALL_ID = "presenter-call-0001"
NAMESPACE = "demo"


class _Admission(PresenterAdmissionPort):
    allowed = True
    checks = 0

    def require_admitted(self) -> None:
        self.checks += 1
        if not self.allowed:
            raise PresenterError(403, "PRESENTER_ADMISSION_REQUIRED", "Presenter access is not authorized.")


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
        raise AssertionError("presenter events must not use paired authority")

    def require_room_pair(self, actor: AuthorizedActor, *, now: datetime) -> RoomPair:
        del actor, now
        raise AssertionError("presenter events must not manufacture a pair")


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
        raise AssertionError("presenter events must not bind paired access")

    def unbind_paired_call(self, conversation_id: str) -> bool:
        del conversation_id
        raise AssertionError("presenter events must not unbind paired access")


class _Provider:
    def setup(self, *, call_id: str, modality: str) -> ProviderBindingRecord:
        del modality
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

    def cleanup_orphan(self, *, call_id: str) -> None:
        del call_id


@dataclass
class _Harness:
    client: TestClient
    presenter: PresenterService
    calls: CallLifecycleService
    events: EventLogFactory
    backend: InMemoryDocumentBackend
    admission: _Admission
    session_cookie: str
    clock: list[datetime]

    @property
    def headers(self) -> dict[str, str]:
        return {
            "Origin": ORIGIN,
            "Sec-Fetch-Site": "same-origin",
            "X-Presenter-Controller-ID": CONTROLLER,
            "X-Presenter-Controller-Epoch": "1",
            "X-Correlation-ID": "a" * 32,
        }

    def authority(self) -> PresenterCallStreamAuthority:
        return PresenterCallStreamAuthority(
            presenter_service=self.presenter,
            call_service=self.calls,
            session_cookie=self.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
            call_id=CALL_ID,
        )


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    admission = _Admission()
    clock = [NOW]
    presenter = PresenterService(
        settings=PresenterSettings(
            namespace=NAMESPACE,
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(backend, namespace=NAMESPACE),
        cookie_codec=PresenterCookieCodec(b"presenter-event-signing-key-0001"),
        cookie_policy=PresenterCookiePolicy(secure=False, allow_insecure_loopback=True),
        admission=admission,
        clock=lambda: clock[0],
    )
    calls = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace=NAMESPACE,
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace=NAMESPACE),
        access_authority=_UnusedPairedAuthority(),
        pair_binding=_UnusedPairBinding(),
        provider_lifecycle=_Provider(),
        presenter_repository=presenter.repository,
        identity_factory=lambda: CALL_ID,
        clock=lambda: clock[0],
    )
    browser = presenter.prime_browser_cookie(None).cookie
    assert browser is not None
    created = presenter.create_session(browser.value, controller_id=CONTROLLER)
    actor = presenter.require_controller(
        created.cookie.value,
        controller_id=CONTROLLER,
        controller_epoch=1,
    )
    started = calls.start_presenter_call(
        actor,
        modality="chat",
        idempotency_key="start-key-0001",
    )
    assert started.call.state == "active"
    events = EventLogFactory(
        StorageConfig(mode="memory", namespace=NAMESPACE),
        document_backend=backend,
        document_events=True,
    )
    app = FastAPI()
    app.include_router(
        build_presenter_event_router(
            presenter,
            call_service=calls,
            event_log_factory=events,
            allowed_origin=ORIGIN,
        )
    )
    client = TestClient(app, base_url=ORIGIN)
    client.cookies.set(presenter.cookie_policy.session_name, created.cookie.value)
    harness = _Harness(
        client=client,
        presenter=presenter,
        calls=calls,
        events=events,
        backend=backend,
        admission=admission,
        session_cookie=created.cookie.value,
        clock=clock,
    )
    return harness


def _append(harness: _Harness, index: int, *, visible_to: frozenset[str] | None = None) -> None:
    harness.events(CALL_ID).append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id=f"message-{index:04d}",
            author_role="end_user",
            text=f"message {index}",
        ),
        visible_to=cast(frozenset[EventAudience] | None, visible_to),
    )


def _sequence(frame: bytes) -> int:
    return cast(int, json.loads(frame.removeprefix(b"data: "))["sequence"])


def test_replay_derives_agent_audience_and_preserves_bounded_cursor_semantics() -> None:
    harness = _harness()
    _append(harness, 1)
    _append(harness, 2, visible_to=frozenset({"caller"}))
    _append(harness, 3, visible_to=frozenset({"agent"}))

    first = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events",
        params={"afterSequence": 0, "limit": 2},
        headers=harness.headers,
    )
    second = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events",
        params={"afterSequence": first.json()["nextSequence"], "limit": 2},
        headers=harness.headers,
    )

    assert first.status_code == second.status_code == 200
    assert [event["sequence"] for event in first.json()["events"]] == [1]
    assert first.json()["nextSequence"] == 2
    assert first.json()["replayComplete"] is False
    assert [event["sequence"] for event in second.json()["events"]] == [3]
    assert second.json()["replayComplete"] is True
    assert first.headers["Cache-Control"] == "no-store"
    assert first.headers["X-Correlation-ID"] == "a" * 32


def test_initial_replay_and_stream_authorization_fail_closed_with_private_errors() -> None:
    harness = _harness()
    harness.client.cookies.clear()

    replay = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events",
        headers=harness.headers,
    )
    stream = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events/stream",
        headers=harness.headers,
    )
    cross_site = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events",
        headers={**harness.headers, "Origin": "https://attacker.example", "Sec-Fetch-Site": "cross-site"},
    )

    assert replay.status_code == stream.status_code == 404
    assert replay.json()["error"]["code"] == "PRESENTER_SESSION_REQUIRED"
    assert stream.json()["error"]["code"] == "PRESENTER_SESSION_REQUIRED"
    assert cross_site.status_code == 403
    for response in (replay, stream, cross_site):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Correlation-ID"] == "a" * 32


def test_sse_delivers_replay_then_live_agent_events_and_stops_before_post_takeover_data() -> None:
    harness = _harness()
    checks_before_stream = harness.admission.checks
    _append(harness, 1)
    _append(harness, 2, visible_to=frozenset({"caller"}))

    def read_stream():
        return harness.client.get(
            f"/api/demo/presenter/calls/{CALL_ID}/events/stream",
            headers=harness.headers,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
        response_future = executor.submit(read_stream)
        deadline = time.monotonic() + 2
        while harness.events.broadcaster.subscriber_count(CALL_ID) != 1:
            assert time.monotonic() < deadline
            time.sleep(0.01)

        _append(harness, 3, visible_to=frozenset({"agent"}))
        deadline = time.monotonic() + 2
        while harness.admission.checks < checks_before_stream + 5:
            assert time.monotonic() < deadline
            time.sleep(0.01)
        harness.presenter.claim_controller(
            harness.session_cookie,
            controller_id="presenter-tab-two",
            take_over=True,
        )
        _append(harness, 4)
        response = response_future.result(timeout=2)

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Accel-Buffering"] == "no"
    assert '"sequence":1' in response.text
    assert '"sequence":2' not in response.text
    assert '"sequence":3' in response.text
    assert '"sequence":4' not in response.text


def test_replay_rejects_gap_wrong_call_corrupt_owner_and_invalid_bounds() -> None:
    harness = _harness()
    _append(harness, 1)
    route = "/api/demo/presenter/calls/{call}/events"

    gap = harness.client.get(
        route.format(call=CALL_ID),
        params={"afterSequence": 2},
        headers=harness.headers,
    )
    wrong = harness.client.get(route.format(call="other-call-0001"), headers=harness.headers)
    invalid = harness.client.get(
        route.format(call=CALL_ID),
        params={"afterSequence": -1, "limit": 201},
        headers=harness.headers,
    )
    stored = harness.backend.get(harness.calls.repository.call_path(CALL_ID))
    assert stored is not None
    harness.backend.set(
        harness.calls.repository.call_path(CALL_ID),
        {**stored, "owner_kind": "paired"},
    )
    corrupt = harness.client.get(route.format(call=CALL_ID), headers=harness.headers)

    assert gap.status_code == 409
    assert gap.json()["error"]["code"] == "EVENT_REPLAY_GAP"
    assert wrong.status_code in {404, 409}
    assert wrong.json()["error"]["code"] in {"CALL_NOT_ASSIGNED", "LIFECYCLE_STATE_CONFLICT"}
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "INVALID_PRESENTER_REQUEST"
    assert corrupt.status_code in {404, 409, 503}
    assert "owner" not in corrupt.text.lower()


@pytest.mark.asyncio
async def test_stream_rechecks_each_replay_record_and_never_emits_after_admission_revocation() -> None:
    harness = _harness()
    _append(harness, 1)
    _append(harness, 2)
    frames = await open_event_stream(
        harness.events(CALL_ID),
        after_sequence=0,
        authority=harness.authority(),
    )

    assert _sequence(await anext(frames)) == 1
    harness.admission.allowed = False
    with pytest.raises(StopAsyncIteration):
        await anext(frames)


@pytest.mark.asyncio
async def test_stream_closes_on_takeover_before_live_event_and_on_terminal_call() -> None:
    takeover = _harness()
    frames = await open_event_stream(
        takeover.events(CALL_ID),
        after_sequence=0,
        authority=takeover.authority(),
    )
    pending = asyncio.create_task(anext(frames))
    await asyncio.sleep(0)
    takeover.presenter.claim_controller(
        takeover.session_cookie,
        controller_id="presenter-tab-two",
        take_over=True,
    )
    _append(takeover, 1)
    with pytest.raises(StopAsyncIteration):
        await pending

    for action in ("end", "reset"):
        terminal = _harness()
        terminal_frames = await open_event_stream(
            terminal.events(CALL_ID),
            after_sequence=0,
            authority=terminal.authority(),
        )
        terminal_pending = asyncio.create_task(anext(terminal_frames))
        await asyncio.sleep(0)
        actor = terminal.presenter.require_controller(
            terminal.session_cookie,
            controller_id=CONTROLLER,
            controller_epoch=1,
        )
        if action == "end":
            terminal.calls.end_presenter_call(
                actor,
                call_id=CALL_ID,
                idempotency_key="end-key-000001",
            )
        else:
            terminal.calls.reset_presenter_call(
                actor,
                call_id=CALL_ID,
                idempotency_key="reset-key-0001",
            )
        _append(terminal, 1)
        with pytest.raises(StopAsyncIteration):
            await terminal_pending
        with pytest.raises(StreamAccessRevoked):
            await open_event_stream(
                terminal.events(CALL_ID),
                after_sequence=0,
                authority=terminal.authority(),
            )


@pytest.mark.asyncio
async def test_stream_closes_on_durable_session_revoke_and_cross_owner_corruption() -> None:
    revoked = _harness()
    revoked_frames = await open_event_stream(
        revoked.events(CALL_ID),
        after_sequence=0,
        authority=revoked.authority(),
    )
    revoked_pending = asyncio.create_task(anext(revoked_frames))
    await asyncio.sleep(0)
    actor = revoked.presenter.require_controller(
        revoked.session_cookie,
        controller_id=CONTROLLER,
        controller_epoch=1,
    )
    session_path = revoked.presenter.repository.session_path(actor.presenter_session_id)
    session = revoked.backend.get(session_path)
    assert session is not None
    revoked.backend.set(session_path, {**session, "revoked_at": NOW})
    _append(revoked, 1)
    with pytest.raises(StopAsyncIteration):
        await revoked_pending

    cross_owner = _harness()
    owner_frames = await open_event_stream(
        cross_owner.events(CALL_ID),
        after_sequence=0,
        authority=cross_owner.authority(),
    )
    owner_pending = asyncio.create_task(anext(owner_frames))
    await asyncio.sleep(0)
    call_path = cross_owner.calls.repository.call_path(CALL_ID)
    call = cross_owner.backend.get(call_path)
    assert call is not None
    cross_owner.backend.set(call_path, {**call, "owner_kind": "paired"})
    _append(cross_owner, 1)
    with pytest.raises(StopAsyncIteration):
        await owner_pending


@pytest.mark.asyncio
async def test_stream_rechecks_expiry_on_heartbeat_and_lag_closes_for_replay() -> None:
    harness = _harness()
    frames = await open_event_stream(
        harness.events(CALL_ID),
        after_sequence=0,
        authority=harness.authority(),
        heartbeat_seconds=0,
    )
    harness.clock[0] = NOW + timedelta(seconds=31)
    with pytest.raises(StopAsyncIteration):
        await anext(frames)

    lagging = _harness()
    lagged = await open_event_stream(
        lagging.events(CALL_ID),
        after_sequence=0,
        authority=lagging.authority(),
    )
    pending = asyncio.create_task(anext(lagged))
    await asyncio.sleep(0)
    for index in range(1, 258):
        _append(lagging, index)
    assert _sequence(await pending) in {1, 2}
    with pytest.raises(StopAsyncIteration):
        await anext(lagged)
    replay = await open_event_stream(
        lagging.events(CALL_ID),
        after_sequence=0,
        authority=lagging.authority(),
    )
    assert _sequence(await anext(replay)) == 1
    await replay.aclose()


def test_presenter_event_graph_and_openapi_are_exact_and_browser_inputs_are_role_free() -> None:
    harness = _harness()
    other_backend = InMemoryDocumentBackend()
    wrong_factory = EventLogFactory(
        StorageConfig(mode="memory", namespace=NAMESPACE),
        document_backend=other_backend,
        document_events=True,
    )
    with pytest.raises(ValueError, match="exact presenter event graph"):
        build_presenter_event_router(
            harness.presenter,
            call_service=harness.calls,
            event_log_factory=wrong_factory,
            allowed_origin=ORIGIN,
        )
    wrong_namespace = EventLogFactory(
        StorageConfig(mode="memory", namespace="other"),
        document_backend=harness.backend,
        document_events=True,
    )
    with pytest.raises(ValueError, match="exact presenter event graph"):
        build_presenter_event_router(
            harness.presenter,
            call_service=harness.calls,
            event_log_factory=wrong_namespace,
            allowed_origin=ORIGIN,
        )

    paths = harness.client.app.openapi()["paths"]
    replay = paths["/api/demo/presenter/calls/{call_id}/events"]["get"]
    stream = paths["/api/demo/presenter/calls/{call_id}/events/stream"]["get"]
    for operation in (replay, stream):
        inputs = {parameter["name"] for parameter in operation["parameters"]}
        assert not inputs & {"role", "audience", "room", "roomSlug", "tenantSlug"}


def test_presenter_post_call_event_replay_allowed_while_stream_inactive() -> None:
    harness = _harness()
    actor = harness.presenter.require_controller(
        harness.session_cookie, controller_id=CONTROLLER, controller_epoch=1
    )
    harness.calls.end_presenter_call(actor, call_id=CALL_ID, idempotency_key="end-key-0001")

    # Replay works post-call
    response = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events",
        headers=harness.headers,
    )
    assert response.status_code == 200
    assert response.json()["conversationId"] == CALL_ID

    # Stream is rejected post-call
    stream_response = harness.client.get(
        f"/api/demo/presenter/calls/{CALL_ID}/events/stream",
        headers=harness.headers,
    )
    assert stream_response.status_code == 409
    assert stream_response.json()["error"]["code"] == "PRESENTER_CALL_INACTIVE"
