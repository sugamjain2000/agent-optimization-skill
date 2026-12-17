"""HTTP contract for the composable access router."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI, Request

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import AccessSettings
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.routes import _buffer_bounded_access_body, build_access_router
from companion_gateway.access.service import AccessService
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.runtime.rate_limit import RateLimitExceeded

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)


class _RejectingRateFence:
    def session(self, **_values: object) -> None:
        raise RateLimitExceeded(17)


@pytest.fixture
def access_service() -> AccessService:
    return AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(InMemoryDocumentBackend(), namespace="demo"),
        cookie_codec=SessionCookieCodec(b"r" * 32),
        cookie_policy=CookiePolicy(),
        clock=lambda: NOW,
    )


@pytest.fixture
async def client(access_service: AccessService) -> AsyncIterator[httpx.AsyncClient]:
    app = FastAPI()
    app.include_router(build_access_router(access_service))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://demo.test") as value:
        yield value


@pytest.mark.asyncio
async def test_session_rate_limit_is_typed_and_exports_integer_retry_after(
    client: httpx.AsyncClient,
    access_service: AccessService,
) -> None:
    access_service.rate_fence = _RejectingRateFence()  # type: ignore[assignment]
    await client.get("/api/v1/tenants/gecx/public")
    response = await client.post(
        "/api/v1/sessions",
        json={
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": "caller",
            "controllerId": "controller-one",
        },
        headers={"Idempotency-Key": "join-caller-0001"},
    )

    assert response.status_code == 429
    assert response.headers["Retry-After"] == "17"
    assert response.json()["error"]["code"] == "RATE_LIMITED"
    contract_app = FastAPI()
    contract_app.include_router(build_access_router(access_service))
    retry_header = contract_app.openapi()["paths"]["/api/v1/sessions"]["post"]["responses"][
        "429"
    ]["headers"]["Retry-After"]["schema"]
    assert retry_header == {"type": "integer", "minimum": 1}


@pytest.mark.asyncio
async def test_public_room_primes_host_cookie_without_identity_leak(client: httpx.AsyncClient) -> None:
    response = await client.get(
        "/api/v1/tenants/gecx/public",
        headers={"X-Correlation-ID": "access-test-1234"},
    )

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Correlation-ID"] == "access-test-1234"
    assert response.json() == {
        "tenantSlug": "gecx",
        "roomSlug": "main-room",
        "runtimeRevision": 3,
        "callerStatus": {"occupancy": "open", "tabState": "none", "releaseAt": None},
        "agentStatus": {"occupancy": "open", "tabState": "none", "releaseAt": None},
    }
    cookie = response.headers["set-cookie"]
    assert "__Host-companion_browser=" in cookie
    assert "Secure" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie
    assert "Domain=" not in cookie

    instances = await client.get("/api/v1/tenants/gecx/instances")
    assert instances.status_code == 200
    assert instances.json() == {
        "instances": [
            {
                "slug": "main-room",
                "generation": 1,
                "callerStatus": {
                    "occupancy": "open",
                    "tabState": "none",
                    "releaseAt": None,
                },
                "agentStatus": {
                    "occupancy": "open",
                    "tabState": "none",
                    "releaseAt": None,
                },
            }
        ]
    }


@pytest.mark.asyncio
async def test_session_lifecycle_returns_safe_typed_errors(
    client: httpx.AsyncClient,
    access_service: AccessService,
) -> None:
    missing = await client.post(
        "/api/v1/sessions",
        json={
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": "caller",
            "controllerId": "controller-one",
        },
        headers={"Idempotency-Key": "join-caller-0001"},
    )
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "COOKIES_REQUIRED"
    assert set(missing.json()["error"]) == {"code", "correlationId", "message"}

    await client.get("/api/v1/tenants/gecx/public")
    created = await client.post(
        "/api/v1/sessions",
        json={
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": "caller",
            "controllerId": "controller-one",
        },
        headers={"Idempotency-Key": "join-caller-0001"},
    )
    assert created.status_code == 201
    assert created.headers["Cache-Control"] == "no-store"
    assert created.json()["controller"]["epoch"] == 1
    assert access_service.cookie_policy.session_name in created.headers["set-cookie"]

    current = await client.get(
        "/api/v1/session",
        headers={"X-Pilot-Controller-ID": "controller-one"},
    )
    assert current.status_code == 200
    assert current.headers["Cache-Control"] == "no-store"
    assert current.json()["controller"]["controlledByThisTab"] is True

    takeover = await client.put(
        "/api/v1/session/controller",
        json={"controllerId": "controller-two", "takeOver": True},
    )
    assert takeover.status_code == 200
    assert takeover.headers["Cache-Control"] == "no-store"
    assert takeover.json()["epoch"] == 2

    stale_end = await client.delete(
        "/api/v1/session",
        headers={
            "X-Pilot-Controller-ID": "controller-one",
            "X-Pilot-Controller-Epoch": "1",
        },
    )
    assert stale_end.status_code == 409
    assert stale_end.json()["error"]["code"] == "STALE_CONTROLLER"

    ended = await client.delete(
        "/api/v1/session",
        headers={
            "X-Pilot-Controller-ID": "controller-two",
            "X-Pilot-Controller-Epoch": "2",
        },
    )
    assert ended.status_code == 204
    assert ended.headers["Cache-Control"] == "no-store"
    assert access_service.cookie_policy.session_name in ended.headers["set-cookie"]


@pytest.mark.asyncio
async def test_request_models_reject_unknown_and_unbounded_fields(client: httpx.AsyncClient) -> None:
    await client.get("/api/v1/tenants/gecx/public")
    unknown = await client.post(
        "/api/v1/sessions",
        json={
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": "caller",
            "controllerId": "controller-one",
            "admin": True,
        },
        headers={"Idempotency-Key": "join-caller-0001"},
    )
    oversized = await client.post(
        "/api/v1/sessions",
        json={
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": "caller",
            "controllerId": "x" * 129,
        },
        headers={"Idempotency-Key": "join-caller-0001"},
    )

    assert unknown.status_code == 422
    assert oversized.status_code == 422
    assert unknown.json()["error"]["code"] == "INVALID_REQUEST"
    assert oversized.json()["error"]["code"] == "INVALID_REQUEST"


@pytest.mark.asyncio
async def test_access_mutation_bodies_are_bounded_before_handler_and_redacted(
    client: httpx.AsyncClient,
    access_service: AccessService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recover_calls = 0
    controller_calls = 0

    def observe_recover(_cookie: str | None) -> object:
        nonlocal recover_calls
        recover_calls += 1
        raise AssertionError("oversized body reached the access handler")

    monkeypatch.setattr(access_service, "recover_session", observe_recover)

    def observe_controller(*_args: object, **_kwargs: object) -> object:
        nonlocal controller_calls
        controller_calls += 1
        raise AssertionError("oversized body reached the controller handler")

    monkeypatch.setattr(access_service, "claim_controller", observe_controller)
    content_length = await client.post(
        "/api/v1/session/recover",
        content=b'"private-content-length-sentinel-' + b"x" * 4096,
    )

    async def chunks() -> AsyncIterator[bytes]:
        yield b'"private-chunked-sentinel-'
        yield b"x" * 4096

    chunked = await client.post("/api/v1/session/recover", content=chunks())
    put = await client.put(
        "/api/v1/session/controller",
        content=b'"private-put-sentinel-' + b"x" * 4096,
    )

    for response in (content_length, chunked, put):
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "ACCESS_REQUEST_TOO_LARGE"
        assert "private" not in response.text
        assert response.headers["Cache-Control"] == "no-store"
    assert recover_calls == 0
    assert controller_calls == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("content_length", ["invalid", "-1"])
async def test_invalid_access_content_length_fails_closed_and_redacted(
    client: httpx.AsyncClient,
    access_service: AccessService,
    monkeypatch: pytest.MonkeyPatch,
    content_length: str,
) -> None:
    recover_calls = 0

    def observe_recover(_cookie: str | None) -> object:
        nonlocal recover_calls
        recover_calls += 1
        raise AssertionError("invalid length reached handler")

    monkeypatch.setattr(access_service, "recover_session", observe_recover)
    response = await client.post(
        "/api/v1/session/recover",
        headers={"Content-Length": content_length},
        content=b"private-invalid-length-sentinel",
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "INVALID_REQUEST"
    assert "private" not in response.text
    assert response.headers["Cache-Control"] == "no-store"
    assert recover_calls == 0


@pytest.mark.asyncio
async def test_exact_access_body_limit_without_content_length_reaches_handler(
    client: httpx.AsyncClient,
    access_service: AccessService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recover_calls = 0

    def observe_recover(_cookie: str | None) -> object:
        nonlocal recover_calls
        recover_calls += 1
        raise AccessError(400, "HANDLER_REACHED", "The handler was reached.")

    async def exact_chunks() -> AsyncIterator[bytes]:
        yield b"x" * 2048
        yield b"y" * 2048

    monkeypatch.setattr(access_service, "recover_session", observe_recover)
    response = await client.post("/api/v1/session/recover", content=exact_chunks())

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "HANDLER_REACHED"
    assert recover_calls == 1


@pytest.mark.asyncio
async def test_access_body_limiter_reuses_an_already_cached_body() -> None:
    received = 0

    async def receive() -> dict[str, object]:
        nonlocal received
        received += 1
        raise AssertionError("cached body should not read the ASGI channel")

    request = Request({"type": "http", "method": "POST", "headers": []}, receive)
    request._body = b"{}"

    await _buffer_bounded_access_body(request)

    assert await request.body() == b"{}"
    assert received == 0

    oversized = Request({"type": "http", "method": "POST", "headers": []}, receive)
    oversized._body = b"private-cached-sentinel-" + b"x" * 4096
    with pytest.raises(AccessError) as rejected:
        await _buffer_bounded_access_body(oversized)
    assert rejected.value.status_code == 413
    assert rejected.value.code == "ACCESS_REQUEST_TOO_LARGE"
    assert "private" not in rejected.value.message
    assert received == 0


@pytest.mark.asyncio
async def test_normal_access_post_body_reaches_handler(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/session/recover", content=b"")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "COOKIES_REQUIRED"


def test_all_access_body_mutations_export_typed_413_contract(
    access_service: AccessService,
) -> None:
    app = FastAPI()
    app.include_router(build_access_router(access_service))
    paths = app.openapi()["paths"]

    for path, method in (
        ("/api/v1/sessions", "post"),
        ("/api/v1/session/recover", "post"),
        ("/api/v1/session/controller", "put"),
    ):
        response = paths[path][method]["responses"]["413"]
        assert response["content"]["application/json"]["schema"] == {
            "$ref": "#/components/schemas/ErrorResponse"
        }


@pytest.mark.asyncio
async def test_loopback_cookie_relaxation_is_explicit_and_drops_host_prefix() -> None:
    service = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(InMemoryDocumentBackend(), namespace="demo"),
        cookie_codec=SessionCookieCodec(b"l" * 32),
        cookie_policy=CookiePolicy(secure=False, allow_insecure_loopback=True),
        clock=lambda: NOW,
    )
    app = FastAPI()
    app.include_router(build_access_router(service))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as local:
        response = await local.get("/api/v1/tenants/gecx/public")

    cookie = response.headers["set-cookie"]
    assert "companion_browser_dev=" in cookie
    assert "__Host-" not in cookie
    assert "Secure" not in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
