"""Safe, no-store HTTP contract for one-room call lifecycle actions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.models import CallLifecycleSettings
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.routes import build_call_router
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import (
    HumanMessageEventPayload,
    ToolExecutionEventPayload,
    ToolExecutionRecordPayload,
)
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.store import EventAudience, EventLog

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
CONTROLLER_HEADERS = {
    "caller": {
        "X-Pilot-Controller-ID": "caller-controller",
        "X-Pilot-Controller-Epoch": "1",
    },
    "agent": {
        "X-Pilot-Controller-ID": "agent-controller",
        "X-Pilot-Controller-Epoch": "1",
    },
}


@dataclass
class _Harness:
    access: AccessService
    lifecycle: CallLifecycleService
    backend: InMemoryDocumentBackend
    caller_cookie: str
    agent_cookie: str

    def headers(self, role: str, **extra: str) -> dict[str, str]:
        value = self.caller_cookie if role == "caller" else self.agent_cookie
        return {
            **CONTROLLER_HEADERS[role],
            "Cookie": f"{self.access.cookie_policy.session_name}={value}",
            **extra,
        }


def _join(service: AccessService, *, role: str, controller_id: str, suffix: str) -> str:
    browser = service.prime_browser_cookie(None).cookie
    assert browser is not None
    return service.create_session(
        request=SessionCreateRequest.model_validate(
            {
                "tenantSlug": "gecx",
                "instanceSlug": "main-room",
                "role": role,
                "controllerId": controller_id,
            }
        ),
        browser_cookie=browser.value,
        idempotency_key=f"join-{role}-{suffix}",
    ).cookie.value


def _harness() -> _Harness:
    backend = InMemoryDocumentBackend()
    access = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(backend, namespace="demo"),
        cookie_codec=SessionCookieCodec(b"r" * 32),
        cookie_policy=CookiePolicy(),
        clock=lambda: NOW,
    )
    caller_cookie = _join(
        access,
        role="caller",
        controller_id="caller-controller",
        suffix="0001",
    )
    agent_cookie = _join(
        access,
        role="agent",
        controller_id="agent-controller",
        suffix="00001",
    )
    identities = iter(f"call-{number:08d}" for number in range(1, 100))
    adapter = AccessCallAdapter(access)
    lifecycle = CallLifecycleService(
        settings=CallLifecycleSettings(
            namespace="demo",
            room_slug="main-room",
            room_generation=1,
        ),
        repository=CallLifecycleRepository(backend, namespace="demo"),
        access_authority=adapter,
        pair_binding=adapter,
        identity_factory=lambda: next(identities),
        clock=lambda: NOW,
    )
    return _Harness(
        access=access,
        lifecycle=lifecycle,
        backend=backend,
        caller_cookie=caller_cookie,
        agent_cookie=agent_cookie,
    )


@pytest_asyncio.fixture
async def call_client() -> AsyncIterator[tuple[httpx.AsyncClient, _Harness]]:
    harness = _harness()
    app = FastAPI()
    app.include_router(build_call_router(harness.lifecycle, access_service=harness.access))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://demo.test") as client:
        yield client, harness


_EXPORT_PACKAGE_ID = "cymbal-health"


@dataclass
class _ExportHarness:
    harness: _Harness
    event_logs: dict[str, EventLog]

    def log(self, call_id: str) -> EventLog:
        if call_id not in self.event_logs:
            self.event_logs[call_id] = EventLog(call_id)
        return self.event_logs[call_id]


@pytest_asyncio.fixture
async def export_client() -> AsyncIterator[tuple[httpx.AsyncClient, _ExportHarness]]:
    harness = _harness()
    event_logs: dict[str, EventLog] = {}
    export_harness = _ExportHarness(harness=harness, event_logs=event_logs)
    app = FastAPI()
    app.include_router(
        build_call_router(
            harness.lifecycle,
            access_service=harness.access,
            event_log_factory=export_harness.log,
            selected_package_id=_EXPORT_PACKAGE_ID,
        )
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://demo.test") as client:
        yield client, export_harness


def _assert_safe_headers(response: httpx.Response) -> None:
    assert response.headers["Cache-Control"] == "no-store"
    correlation_id = response.headers["X-Correlation-ID"]
    assert 8 <= len(correlation_id) <= 128
    if response.is_error:
        assert response.json()["error"]["correlationId"] == correlation_id


def _assert_safe_call(body: dict[str, object]) -> None:
    assert set(body) == {
        "callId",
        "modality",
        "audioTransport",
        "state",
        "offerExpiresAt",
        "createdAt",
        "updatedAt",
        "acceptedAt",
        "activeAt",
        "endedAt",
        "failureCode",
    }
    serialized = repr(body)
    for forbidden in (
        "session",
        "controller",
        "pairBinding",
        "roomSlug",
        "roomGeneration",
        "provider",
        "token",
        "idempotency",
    ):
        assert forbidden not in serialized


async def _available(client: httpx.AsyncClient, harness: _Harness) -> httpx.Response:
    return await client.put(
        "/api/v1/agent/presence",
        json={"state": "available", "idempotencyKey": "presence-key-0001"},
        headers=harness.headers("agent"),
    )


async def _offer(client: httpx.AsyncClient, harness: _Harness) -> httpx.Response:
    available = await _available(client, harness)
    assert available.status_code == 200
    return await client.post(
        "/api/v1/calls",
        json={"modality": "voice", "idempotencyKey": "start-key-000001"},
        headers=harness.headers("caller"),
    )


async def _accept(client: httpx.AsyncClient, harness: _Harness) -> str:
    offered = await _offer(client, harness)
    assert offered.status_code == 201
    call_id = offered.json()["callId"]
    accepted = await client.post(
        f"/api/v1/calls/{call_id}/accept",
        json={"idempotencyKey": "accept-key-00001"},
        headers=harness.headers("agent"),
    )
    assert accepted.status_code == 200
    return cast(str, call_id)


@pytest.mark.asyncio
async def test_agent_offer_discovery_is_absent_until_the_server_reserves_an_offer(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client

    absent = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )

    assert absent.status_code == 204
    assert absent.content == b""
    _assert_safe_headers(absent)


@pytest.mark.asyncio
async def test_agent_offer_discovery_expires_and_releases_a_stale_reservation(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    call_id = offered.json()["callId"]
    clock_calls = 0

    def expired_clock() -> datetime:
        nonlocal clock_calls
        clock_calls += 1
        return NOW + timedelta(seconds=60)

    harness.lifecycle.clock = expired_clock

    expired = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )
    harness.lifecycle.clock = lambda: NOW + timedelta(seconds=60)

    assert expired.status_code == 204
    assert expired.content == b""
    # One sample authorizes the Agent; one shared sample fences reconciliation
    # and the subsequent read against an offer-expiry boundary race.
    assert clock_calls == 2
    assert harness.lifecycle.get_call(call_id).state == "expired"
    room = harness.backend.get(harness.lifecycle.repository.room_path)
    assert room is not None
    assert room["active_call_id"] is None
    presence = harness.lifecycle.current_presence()
    assert presence.state == "offline"
    assert presence.reserved_call_id is None

    unsolicited = await client.post(
        "/api/v1/calls",
        json={"modality": "voice", "idempotencyKey": "start-key-000002"},
        headers=harness.headers("caller"),
    )
    assert unsolicited.status_code == 409
    assert unsolicited.json()["error"]["code"] == "AGENT_UNAVAILABLE"

    available = await client.put(
        "/api/v1/agent/presence",
        json={"state": "available", "idempotencyKey": "presence-key-0002"},
        headers=harness.headers("agent"),
    )
    assert available.status_code == 200
    assert available.json()["state"] == "available"

    second = await client.post(
        "/api/v1/calls",
        json={"modality": "voice", "idempotencyKey": "start-key-000003"},
        headers=harness.headers("caller"),
    )
    assert second.status_code == 201
    assert second.json()["callId"] != call_id
    assert second.json()["state"] == "offering"
    _assert_safe_headers(expired)
    _assert_safe_headers(unsolicited)
    _assert_safe_headers(available)
    _assert_safe_headers(second)


@pytest.mark.asyncio
async def test_agent_offer_discovery_returns_only_the_exact_reserved_offer_family(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)

    discovered = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )

    assert discovered.status_code == 200
    assert discovered.json() == offered.json()
    _assert_safe_call(discovered.json())
    _assert_safe_headers(discovered)

    accepted = await client.post(
        f"/api/v1/calls/{offered.json()['callId']}/accept",
        json={"idempotencyKey": "accept-key-00001"},
        headers=harness.headers("agent"),
    )
    assert accepted.status_code == 200
    assert accepted.json()["state"] == "connecting"

    connecting = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )
    assert connecting.status_code == 200
    assert connecting.json() == accepted.json()
    _assert_safe_headers(connecting)


@pytest.mark.asyncio
async def test_agent_offer_discovery_denies_caller_and_stale_controller_without_leaking_call(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    call_id = offered.json()["callId"]

    caller = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("caller"),
    )
    assert caller.status_code == 403
    assert call_id not in caller.text

    harness.access.claim_controller(
        harness.agent_cookie,
        controller_id="replacement-controller",
        take_over=True,
    )
    stale = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_CONTROLLER"
    assert call_id not in stale.text
    _assert_safe_headers(caller)
    _assert_safe_headers(stale)


@pytest.mark.asyncio
async def test_agent_offer_discovery_fails_closed_on_corrupt_reservation_family(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    presence = harness.backend.get(harness.lifecycle.repository.presence_path)
    assert presence is not None
    harness.backend.set(
        harness.lifecycle.repository.presence_path,
        {**presence, "reserved_call_id": "call-corrupt-0001"},
    )

    corrupt = await client.get(
        "/api/v1/agent/offer",
        headers=harness.headers("agent"),
    )

    assert corrupt.status_code == 409
    assert corrupt.json()["error"]["code"] == "LIFECYCLE_STATE_CONFLICT"
    assert offered.json()["callId"] not in corrupt.text
    assert "call-corrupt-0001" not in corrupt.text
    _assert_safe_headers(corrupt)


@pytest.mark.asyncio
async def test_presence_offer_replay_visibility_and_accept_are_exact_camel_case(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    available = await _available(client, harness)
    assert available.status_code == 200
    assert set(available.json()) == {"state", "availableSince", "leaseExpiresAt"}
    _assert_safe_headers(available)

    heartbeat = await client.post(
        "/api/v1/agent/heartbeat",
        headers=harness.headers("agent"),
    )
    assert heartbeat.status_code == 200
    assert heartbeat.json()["state"] == "available"
    _assert_safe_headers(heartbeat)

    request = {"modality": "voice", "idempotencyKey": "start-key-000001"}
    offered = await client.post(
        "/api/v1/calls",
        json=request,
        headers=harness.headers("caller", **{"X-Correlation-ID": "route-test-1234"}),
    )
    assert offered.status_code == 201
    assert offered.headers["X-Correlation-ID"] == "route-test-1234"
    assert offered.json()["state"] == "offering"
    _assert_safe_call(offered.json())
    _assert_safe_headers(offered)

    replay = await client.post(
        "/api/v1/calls",
        json=request,
        headers=harness.headers("caller"),
    )
    assert replay.status_code == 200
    assert replay.json() == offered.json()
    _assert_safe_headers(replay)

    call_id = offered.json()["callId"]
    for role in ("caller", "agent"):
        visible = await client.get(
            f"/api/v1/calls/{call_id}",
            headers=harness.headers(role),
        )
        assert visible.status_code == 200
        assert visible.json()["state"] == "offering"
        _assert_safe_headers(visible)

    accepted = await client.post(
        f"/api/v1/calls/{call_id}/accept",
        json={"idempotencyKey": "accept-key-00001"},
        headers=harness.headers("agent"),
    )
    assert accepted.status_code == 200
    assert accepted.json()["state"] == "connecting"
    assert accepted.json()["activeAt"] is None
    _assert_safe_call(accepted.json())
    _assert_safe_headers(accepted)


@pytest.mark.asyncio
async def test_decline_is_visible_to_both_assigned_participants(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    call_id = offered.json()["callId"]

    declined = await client.post(
        f"/api/v1/calls/{call_id}/decline",
        json={"idempotencyKey": "decline-key-0001"},
        headers=harness.headers("agent"),
    )
    assert declined.status_code == 200
    assert declined.json()["state"] == "declined"
    assert declined.json()["endedAt"] is not None
    _assert_safe_headers(declined)

    for role in ("caller", "agent"):
        visible = await client.get(
            f"/api/v1/calls/{call_id}",
            headers=harness.headers(role),
        )
        assert visible.status_code == 200
        assert visible.json()["state"] == "declined"


@pytest.mark.asyncio
async def test_role_confusion_and_stale_controller_cannot_mutate_lifecycle(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    before = harness.backend.dump()

    wrong_presence = await client.put(
        "/api/v1/agent/presence",
        json={"state": "available", "idempotencyKey": "presence-key-0001"},
        headers=harness.headers("caller"),
    )
    wrong_start = await client.post(
        "/api/v1/calls",
        json={"modality": "voice", "idempotencyKey": "start-key-000001"},
        headers=harness.headers("agent"),
    )
    assert wrong_presence.status_code == 403
    assert wrong_start.status_code == 403
    assert harness.backend.dump() == before

    harness.access.claim_controller(
        harness.agent_cookie,
        controller_id="replacement-controller",
        take_over=True,
    )
    before_stale = harness.backend.dump()
    stale = await client.put(
        "/api/v1/agent/presence",
        json={"state": "available", "idempotencyKey": "presence-key-0001"},
        headers=harness.headers("agent"),
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_CONTROLLER"
    assert harness.backend.dump() == before_stale
    for response in (wrong_presence, wrong_start, stale):
        _assert_safe_headers(response)


@pytest.mark.asyncio
async def test_caller_cannot_accept_or_decline_the_agent_offer(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    call_id = offered.json()["callId"]
    before = harness.backend.dump()

    accept = await client.post(
        f"/api/v1/calls/{call_id}/accept",
        json={"idempotencyKey": "accept-key-00001"},
        headers=harness.headers("caller"),
    )
    decline = await client.post(
        f"/api/v1/calls/{call_id}/decline",
        json={"idempotencyKey": "decline-key-0001"},
        headers=harness.headers("caller"),
    )

    assert accept.status_code == 403
    assert decline.status_code == 403
    assert harness.backend.dump() == before
    _assert_safe_headers(accept)
    _assert_safe_headers(decline)


@pytest.mark.asyncio
async def test_cookie_tampering_missing_authority_and_validation_are_redacted(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    sentinel = "do-not-reflect-this-provider-resource"
    cases = [
        await client.put(
            "/api/v1/agent/presence",
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
            headers=CONTROLLER_HEADERS["agent"],
        ),
        await client.put(
            "/api/v1/agent/presence",
            json={"state": "available", "idempotencyKey": "presence-key-0001"},
            headers={
                **CONTROLLER_HEADERS["agent"],
                "Cookie": (f"{harness.access.cookie_policy.session_name}={harness.agent_cookie}tampered"),
            },
        ),
        await client.put(
            "/api/v1/agent/presence",
            json={
                "state": "available",
                "idempotencyKey": "presence-key-0001",
                "providerResource": sentinel,
            },
            headers=harness.headers("agent"),
        ),
        await client.post(
            "/api/v1/calls",
            json={"modality": "voice", "idempotencyKey": sentinel * 10},
            headers=harness.headers("caller"),
        ),
        await client.post(
            "/api/v1/calls",
            json={"modality": "voice", "idempotencyKey": "start-key-000001"},
            headers={
                "X-Pilot-Controller-ID": "caller-controller",
                "Cookie": (f"{harness.access.cookie_policy.session_name}={harness.caller_cookie}"),
            },
        ),
    ]

    assert [response.status_code for response in cases] == [401, 401, 422, 422, 422]
    for response in cases:
        _assert_safe_headers(response)
        assert sentinel not in response.text
        assert set(response.json()["error"]) == {"code", "correlationId", "message"}


@pytest.mark.asyncio
async def test_wrong_call_enumeration_returns_not_found_after_real_authentication(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    assert offered.status_code == 201

    missing = await client.get(
        "/api/v1/calls/call-99999999",
        headers=harness.headers("caller"),
    )

    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "CALL_NOT_ASSIGNED"
    _assert_safe_headers(missing)


@pytest.mark.asyncio
async def test_get_call_requires_exact_active_binding_after_pair_is_ready(
    call_client: tuple[httpx.AsyncClient, _Harness],
) -> None:
    client, harness = call_client
    offered = await _offer(client, harness)
    call_id = offered.json()["callId"]
    accepted = await client.post(
        f"/api/v1/calls/{call_id}/accept",
        json={"idempotencyKey": "accept-key-00001"},
        headers=harness.headers("agent"),
    )
    assert accepted.status_code == 200

    room = harness.backend.get(harness.access.repository.room_path)
    assert room is not None
    caller_id = room["caller_session_id"]
    assert isinstance(caller_id, str)
    path = harness.access.repository.session_path(caller_id)
    caller = harness.backend.get(path)
    assert caller is not None
    harness.backend.set(path, {**caller, "active_call_id": "call-unrelated"})

    denied = await client.get(
        f"/api/v1/calls/{call_id}",
        headers=harness.headers("caller"),
    )
    agent_visible = await client.get(
        f"/api/v1/calls/{call_id}",
        headers=harness.headers("agent"),
    )

    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "CALL_NOT_ASSIGNED"
    assert agent_visible.status_code == 200
    assert agent_visible.json()["state"] == "connecting"


def test_openapi_uses_only_the_public_camel_case_call_contract() -> None:
    harness = _harness()
    app = FastAPI()
    app.include_router(build_call_router(harness.lifecycle, access_service=harness.access))

    schema = app.openapi()["components"]["schemas"]["CallResponse"]

    assert set(schema["properties"]) == {
        "callId",
        "modality",
        "audioTransport",
        "state",
        "offerExpiresAt",
        "createdAt",
        "updatedAt",
        "acceptedAt",
        "activeAt",
        "endedAt",
        "failureCode",
    }
    validation_schema = app.openapi()["paths"]["/api/v1/calls"]["post"]["responses"]["422"]
    assert validation_schema["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorResponse"
    }


def test_router_rejects_fake_or_mismatched_production_authority() -> None:
    fake = _harness()
    fake.lifecycle.access_authority = cast(Any, object())
    with pytest.raises(ValueError, match="trusted access adapter"):
        build_call_router(fake.lifecycle, access_service=fake.access)

    mismatched_service = _harness()
    other_access = _harness().access
    with pytest.raises(ValueError, match="trusted access adapter"):
        build_call_router(mismatched_service.lifecycle, access_service=other_access)

    mismatched_binding = _harness()
    mismatched_binding.lifecycle.pair_binding = AccessCallAdapter(mismatched_binding.access)
    with pytest.raises(ValueError, match="trusted access adapter"):
        build_call_router(mismatched_binding.lifecycle, access_service=mismatched_binding.access)


@pytest.mark.parametrize("bound_roles", [("caller",), ("agent",), ("caller", "agent")])
@pytest.mark.asyncio
async def test_existing_access_binding_rejects_new_offer_without_lifecycle_mutation(
    call_client: tuple[httpx.AsyncClient, _Harness],
    bound_roles: tuple[str, ...],
) -> None:
    client, harness = call_client
    available = await _available(client, harness)
    assert available.status_code == 200
    room = harness.backend.get(harness.access.repository.room_path)
    assert room is not None
    ids = {"caller": room["caller_session_id"], "agent": room["agent_session_id"]}
    for role in bound_roles:
        session_id = ids[role]
        assert isinstance(session_id, str)
        path = harness.access.repository.session_path(session_id)
        session = harness.backend.get(path)
        assert session is not None
        harness.backend.set(path, {**session, "active_call_id": "call-old-000001"})
    before = harness.backend.dump()

    denied = await client.post(
        "/api/v1/calls",
        json={"modality": "voice", "idempotencyKey": "start-key-000001"},
        headers=harness.headers("caller"),
    )

    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "PAIR_UNAVAILABLE"
    assert harness.backend.dump() == before


@pytest.mark.parametrize("role", ["caller", "agent"])
@pytest.mark.asyncio
async def test_assigned_participant_can_end_and_exact_retry_after_cleanup_is_stable(
    call_client: tuple[httpx.AsyncClient, _Harness],
    role: str,
) -> None:
    client, harness = call_client
    call_id = await _accept(client, harness)
    request = {"idempotencyKey": f"end-{role}-key-0001"}

    ended = await client.post(
        f"/api/v1/calls/{call_id}/end",
        json=request,
        headers=harness.headers(role, **{"X-Correlation-ID": "terminal-end-test-01"}),
    )

    assert ended.status_code == 200
    assert ended.headers["X-Correlation-ID"] == "terminal-end-test-01"
    assert ended.json()["state"] == "complete"
    assert ended.json()["endedAt"] is not None
    _assert_safe_call(ended.json())
    _assert_safe_headers(ended)
    after_cleanup = harness.backend.dump()

    replay = await client.post(
        f"/api/v1/calls/{call_id}/end",
        json=request,
        headers=harness.headers(role),
    )

    assert replay.status_code == 200
    assert replay.json() == ended.json()
    assert harness.backend.dump() == after_cleanup
    _assert_safe_headers(replay)


@pytest.mark.parametrize("role", ["caller", "agent"])
@pytest.mark.asyncio
async def test_assigned_participant_can_reset_only_the_assigned_call(
    call_client: tuple[httpx.AsyncClient, _Harness],
    role: str,
) -> None:
    client, harness = call_client
    call_id = await _accept(client, harness)
    request = {"idempotencyKey": f"reset-{role}-key-01"}

    reset = await client.post(
        f"/api/v1/calls/{call_id}/reset",
        json=request,
        headers=harness.headers(role, **{"X-Correlation-ID": "terminal-reset-test-01"}),
    )

    assert reset.status_code == 200
    assert reset.headers["X-Correlation-ID"] == "terminal-reset-test-01"
    assert reset.json()["state"] == "complete"
    assert reset.json()["endedAt"] is not None
    durable = harness.lifecycle.get_call(call_id)
    assert durable.terminal_intent is not None
    assert durable.terminal_intent.reason == "reset"
    _assert_safe_call(reset.json())
    _assert_safe_headers(reset)
    after_cleanup = harness.backend.dump()

    replay = await client.post(
        f"/api/v1/calls/{call_id}/reset",
        json=request,
        headers=harness.headers(role),
    )

    assert replay.status_code == 200
    assert replay.json() == reset.json()
    assert harness.backend.dump() == after_cleanup
    _assert_safe_headers(replay)


@pytest.mark.parametrize("action", ["end", "reset"])
@pytest.mark.asyncio
async def test_terminal_routes_reject_untrusted_requests_without_any_side_effects(
    call_client: tuple[httpx.AsyncClient, _Harness],
    action: str,
) -> None:
    client, harness = call_client
    call_id = await _accept(client, harness)
    request = {"idempotencyKey": f"{action}-security-key-01"}
    path = f"/api/v1/calls/{call_id}/{action}"

    rejected: list[httpx.Response] = []
    before = harness.backend.dump()
    rejected.append(await client.post(path, json=request, headers=CONTROLLER_HEADERS["caller"]))
    assert harness.backend.dump() == before

    rejected.append(
        await client.post(
            path,
            json=request,
            headers={
                **CONTROLLER_HEADERS["caller"],
                "Cookie": (f"{harness.access.cookie_policy.session_name}={harness.caller_cookie}tampered"),
            },
        )
    )
    assert harness.backend.dump() == before

    harness.access.claim_controller(
        harness.caller_cookie,
        controller_id="replacement-controller",
        take_over=True,
    )
    after_takeover = harness.backend.dump()
    rejected.append(await client.post(path, json=request, headers=harness.headers("caller")))
    assert harness.backend.dump() == after_takeover

    replacement_headers = harness.headers(
        "caller",
        **{
            "X-Pilot-Controller-ID": "replacement-controller",
            "X-Pilot-Controller-Epoch": "2",
        },
    )
    rejected.append(
        await client.post(
            f"/api/v1/calls/call-99999999/{action}",
            json=request,
            headers=replacement_headers,
        )
    )
    assert harness.backend.dump() == after_takeover

    assert [response.status_code for response in rejected] == [401, 401, 409, 404]
    assert [response.json()["error"]["code"] for response in rejected] == [
        "SESSION_REQUIRED",
        "SESSION_EXPIRED",
        "STALE_CONTROLLER",
        "CALL_NOT_ASSIGNED",
    ]
    for response in rejected:
        _assert_safe_headers(response)


@pytest.mark.parametrize("action", ["end", "reset"])
@pytest.mark.asyncio
async def test_terminal_validation_is_bounded_redacted_and_side_effect_free(
    call_client: tuple[httpx.AsyncClient, _Harness],
    action: str,
) -> None:
    client, harness = call_client
    call_id = await _accept(client, harness)
    sentinel = "projects/secret/locations/global/conversations/private"
    before = harness.backend.dump()

    responses = [
        await client.post(
            f"/api/v1/calls/{call_id}/{action}",
            json={"idempotencyKey": "terminal-key-0001", "providerResource": sentinel},
            headers=harness.headers("caller"),
        ),
        await client.post(
            f"/api/v1/calls/{call_id}/{action}",
            json={"idempotencyKey": sentinel * 4},
            headers=harness.headers("caller"),
        ),
    ]

    assert [response.status_code for response in responses] == [422, 422]
    assert harness.backend.dump() == before
    for response in responses:
        assert sentinel not in response.text
        assert set(response.json()["error"]) == {"code", "correlationId", "message"}
        _assert_safe_headers(response)


@pytest.mark.parametrize("action", ["end", "reset"])
@pytest.mark.asyncio
async def test_terminal_idempotency_conflict_has_no_cleanup_or_lifecycle_side_effects(
    call_client: tuple[httpx.AsyncClient, _Harness],
    action: str,
) -> None:
    client, harness = call_client
    call_id = await _accept(client, harness)
    request = {"idempotencyKey": f"{action}-conflict-key-01"}
    path = f"/api/v1/calls/{call_id}/{action}"
    first = await client.post(path, json=request, headers=harness.headers("caller"))
    assert first.status_code == 200

    harness.access.claim_controller(
        harness.caller_cookie,
        controller_id="replacement-controller",
        take_over=True,
    )
    before_conflict = harness.backend.dump()
    conflict = await client.post(
        path,
        json=request,
        headers=harness.headers(
            "caller",
            **{
                "X-Pilot-Controller-ID": "replacement-controller",
                "X-Pilot-Controller-Epoch": "2",
            },
        ),
    )

    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert harness.backend.dump() == before_conflict
    _assert_safe_headers(conflict)


def test_openapi_exposes_bounded_terminal_call_actions_not_session_reset() -> None:
    harness = _harness()
    app = FastAPI()
    app.include_router(build_call_router(harness.lifecycle, access_service=harness.access))
    paths = app.openapi()["paths"]

    for action in ("end", "reset"):
        operation = paths[f"/api/v1/calls/{{call_id}}/{action}"]["post"]
        assert operation["requestBody"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/IdempotentCallRequest"
        }
        assert operation["responses"]["200"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/CallResponse"
        }
        assert operation["responses"]["422"]["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }
    assert "/api/v1/session/reset" not in paths


@pytest.mark.parametrize("action", ["end", "reset"])
@pytest.mark.asyncio
async def test_unexpected_terminal_failure_is_bounded_redacted_and_no_store(
    call_client: tuple[httpx.AsyncClient, _Harness],
    monkeypatch: pytest.MonkeyPatch,
    action: str,
) -> None:
    client, harness = call_client
    sentinel = "projects/secret/locations/global/conversations/private"

    def fail_terminal(*args: object, **kwargs: object) -> None:
        del args, kwargs
        raise RuntimeError(sentinel)

    monkeypatch.setattr(harness.lifecycle, f"{action}_call", fail_terminal)
    before = harness.backend.dump()
    response = await client.post(
        f"/api/v1/calls/call-00000001/{action}",
        json={"idempotencyKey": f"{action}-failure-key-01"},
        headers=harness.headers(
            "caller",
            **{"X-Correlation-ID": "terminal-failure-test-01"},
        ),
    )

    assert response.status_code == 500
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Correlation-ID"] == "terminal-failure-test-01"
    assert response.json() == {
        "error": {
            "code": "CALL_INTERNAL_ERROR",
            "correlationId": "terminal-failure-test-01",
            "message": "The call action could not be completed.",
        }
    }
    assert sentinel not in response.text
    assert harness.backend.dump() == before


_EXPORT_SENTINEL = "projects/secret/locations/global/conversations/private"


async def _seeded_export_call(
    client: httpx.AsyncClient, export_harness: _ExportHarness
) -> str:
    """A hermetic, ended call carrying one caller-only and two agent-visible events."""

    call_id = await _accept(client, export_harness.harness)
    log = export_harness.log(call_id)
    log.append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id="message-0001",
            author_role="end_user",
            text="My card was declined at checkout.",
        ),
        visible_to=None,
    )
    log.append(
        "message.upsert",
        HumanMessageEventPayload(
            message_id="message-0002",
            author_role="end_user",
            text=f"caller-only aside referencing {_EXPORT_SENTINEL}",
        ),
        visible_to=cast(frozenset[EventAudience], frozenset({"caller"})),
    )
    log.append(
        "tool.execution",
        ToolExecutionEventPayload(
            execution=ToolExecutionRecordPayload(
                execution_id="exec-0001",
                display_name="Member lookup",
                tool="member_lookup",
                action="lookup_member",
                state="COMPLETED",
                parameter_summary={"memberId": "CH-40218"},
                result_preview="Member found: Riley Okafor.",
            ),
        ),
        visible_to=cast(frozenset[EventAudience], frozenset({"agent"})),
    )
    ended = await client.post(
        f"/api/v1/calls/{call_id}/end",
        json={"idempotencyKey": "export-end-key-01"},
        headers=export_harness.harness.headers("caller"),
    )
    assert ended.status_code == 200
    assert ended.json()["state"] == "complete"
    return call_id


@pytest.mark.asyncio
async def test_export_call_recording_refuses_caller_seat(
    export_client: tuple[httpx.AsyncClient, _ExportHarness],
) -> None:
    client, export_harness = export_client
    call_id = await _seeded_export_call(client, export_harness)

    response = await client.get(
        f"/api/v1/calls/{call_id}/export",
        headers=export_harness.harness.headers("caller"),
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "AUTHORITY_DENIED"
    _assert_safe_headers(response)


@pytest.mark.asyncio
async def test_export_call_recording_refuses_without_session(
    export_client: tuple[httpx.AsyncClient, _ExportHarness],
) -> None:
    client, export_harness = export_client
    call_id = await _seeded_export_call(client, export_harness)

    response = await client.get(
        f"/api/v1/calls/{call_id}/export",
        headers=CONTROLLER_HEADERS["agent"],
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "SESSION_REQUIRED"
    _assert_safe_headers(response)


@pytest.mark.asyncio
async def test_export_call_recording_shape(
    export_client: tuple[httpx.AsyncClient, _ExportHarness],
) -> None:
    client, export_harness = export_client
    call_id = await _seeded_export_call(client, export_harness)

    response = await client.get(
        f"/api/v1/calls/{call_id}/export",
        headers=export_harness.harness.headers("agent"),
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"schemaVersion", "package", "golden", "recordedAt", "events", "checkpoints"}
    assert body["schemaVersion"] == "companion_recording_v1"
    assert body["package"] == _EXPORT_PACKAGE_ID
    assert body["golden"] is None
    assert body["checkpoints"] == []
    assert isinstance(body["recordedAt"], str)

    # Same masking as the events route: the caller-only aside never appears,
    # the unrestricted turn and the agent-only tool execution both do, in
    # sequence order.
    kinds = [event["kind"] for event in body["events"]]
    assert kinds == ["message.upsert", "tool.execution"]
    texts = [event["payload"].get("text") for event in body["events"] if "text" in event["payload"]]
    assert texts == ["My card was declined at checkout."]

    replay = await client.get(
        f"/api/v1/calls/{call_id}/events",
        headers=export_harness.harness.headers("agent"),
    )
    assert replay.status_code == 200
    assert body["events"] == replay.json()["events"]
    _assert_safe_headers(response)


@pytest.mark.asyncio
async def test_export_call_recording_has_no_secrets(
    export_client: tuple[httpx.AsyncClient, _ExportHarness],
) -> None:
    client, export_harness = export_client
    call_id = await _seeded_export_call(client, export_harness)

    response = await client.get(
        f"/api/v1/calls/{call_id}/export",
        headers=export_harness.harness.headers("agent"),
    )

    assert response.status_code == 200
    assert _EXPORT_SENTINEL not in response.text
    assert "projects/" not in response.text
    assert "dialogflow" not in response.text.lower()
