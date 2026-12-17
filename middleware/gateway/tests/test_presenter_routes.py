"""HTTP contract for purpose-separated standalone presenter sessions."""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI

from companion_gateway.access.cookies import SessionCookieCodec
from companion_gateway.config import ConsoleConfig
from companion_gateway.main import create_app
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterError, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.routes import build_presenter_router
from companion_gateway.presenter.service import PresenterAdmissionPort, PresenterService
from companion_gateway.runtime.documents import InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
ALLOWED_ORIGIN = "https://demo.test"
CONTROLLER_ONE = "presenter-tab-one"
CONTROLLER_TWO = "presenter-tab-two"
SAFE_CORRELATION_ID = "0123456789abcdef" * 2


class MutableAdmission(PresenterAdmissionPort):
    def __init__(self, *, admitted: bool = True) -> None:
        self.admitted = admitted
        self.checks = 0

    def require_admitted(self) -> None:
        self.checks += 1
        if not self.admitted:
            raise PresenterError(
                403,
                "PRESENTER_ADMISSION_REQUIRED",
                "Presenter access is not authorized.",
            )


def _service(
    *,
    namespace: str = "demo",
    repository_namespace: str | None = None,
    policy: PresenterCookiePolicy | None = None,
    admission: MutableAdmission | None = None,
) -> tuple[PresenterService, MutableAdmission]:
    actual_admission = admission or MutableAdmission()
    service = PresenterService(
        settings=PresenterSettings(
            namespace=namespace,
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(
            InMemoryDocumentBackend(),
            namespace=repository_namespace or namespace,
        ),
        cookie_codec=PresenterCookieCodec(b"p" * 32),
        cookie_policy=policy or PresenterCookiePolicy(),
        admission=actual_admission,
        clock=lambda: NOW,
    )
    return service, actual_admission


def _app(service: PresenterService, *, allowed_origin: str = ALLOWED_ORIGIN) -> FastAPI:
    app = FastAPI()
    app.include_router(build_presenter_router(service, allowed_origin=allowed_origin))
    return app


def _same_origin_headers(**values: str) -> dict[str, str]:
    return {
        "Origin": ALLOWED_ORIGIN,
        "Sec-Fetch-Site": "same-origin",
        **values,
    }


async def _prime(client: httpx.AsyncClient) -> httpx.Response:
    response = await client.get(
        "/api/demo/presenter/browser",
        headers=_same_origin_headers(**{"X-Correlation-ID": SAFE_CORRELATION_ID}),
    )
    assert response.status_code == 204
    return response


async def _create(client: httpx.AsyncClient, controller_id: str = CONTROLLER_ONE) -> httpx.Response:
    return await client.post(
        "/api/demo/presenter/session",
        headers=_same_origin_headers(**{"X-Presenter-Controller-ID": controller_id}),
    )


@pytest.mark.asyncio
async def test_presenter_http_lifecycle_is_no_store_and_rechecks_admission() -> None:
    service, admission = _service()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(service)),
        base_url=ALLOWED_ORIGIN,
    ) as client:
        primed = await _prime(client)
        created = await _create(client)
        current = await client.get(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_ONE,
                    "X-Presenter-Controller-Epoch": "1",
                }
            ),
        )
        renewed = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
            json={"takeOver": False},
        )
        takeover = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_TWO}),
            json={"takeOver": True},
        )
        stale = await client.get(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_ONE,
                    "X-Presenter-Controller-Epoch": "1",
                }
            ),
        )

        client.cookies.delete(service.cookie_policy.session_name)
        recovered = await client.post(
            "/api/demo/presenter/session/recover",
            headers=_same_origin_headers(),
        )
        revoked = await client.delete(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_TWO,
                    "X-Presenter-Controller-Epoch": "2",
                }
            ),
        )

    assert primed.headers["X-Correlation-ID"] == SAFE_CORRELATION_ID
    browser_cookie = primed.headers["set-cookie"]
    assert "__Host-companion_presenter_browser=" in browser_cookie
    assert "Secure" in browser_cookie
    assert "HttpOnly" in browser_cookie
    assert "SameSite=lax" in browser_cookie
    assert "Path=/" in browser_cookie
    assert "Domain=" not in browser_cookie

    assert created.status_code == 201
    assert created.json() == {
        "tenantSlug": "gecx",
        "roomSlug": "main-room",
        "roomGeneration": 1,
        "runtimeRevision": 3,
        "state": "active",
        "sessionExpiresAt": (NOW + timedelta(days=1)).isoformat().replace("+00:00", "Z"),
        "controllerEpoch": 1,
        "controllerLeaseExpiresAt": (NOW + timedelta(seconds=30)).isoformat().replace("+00:00", "Z"),
    }
    session_cookie = created.headers["set-cookie"]
    assert "__Host-companion_presenter_session=" in session_cookie
    assert "Secure" in session_cookie
    assert "HttpOnly" in session_cookie
    assert "SameSite=lax" in session_cookie
    assert "Path=/" in session_cookie
    assert "Domain=" not in session_cookie

    assert current.status_code == 200
    assert current.json() == created.json()
    assert renewed.status_code == 200
    assert renewed.json() == {
        "epoch": 1,
        "leaseExpiresAt": (NOW + timedelta(seconds=30)).isoformat().replace("+00:00", "Z"),
    }
    assert takeover.status_code == 200
    assert takeover.json()["epoch"] == 2
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "STALE_PRESENTER_CONTROLLER"
    assert recovered.status_code == 200
    assert recovered.json() == {
        **created.json(),
        "controllerEpoch": 2,
    }
    raw_session_cookie = session_cookie.split(";", maxsplit=1)[0].split("=", maxsplit=1)[1]
    for response in (created, current, recovered):
        serialized = response.text.lower()
        assert raw_session_cookie not in response.text
        assert "digest" not in serialized
        assert "sessionid" not in serialized
    assert service.cookie_policy.session_name in recovered.headers["set-cookie"]
    assert revoked.status_code == 204
    deleted = revoked.headers.get_list("set-cookie")
    assert any(service.cookie_policy.session_name in value and "Max-Age=0" in value for value in deleted)
    assert any(service.cookie_policy.browser_name in value and "Max-Age=0" in value for value in deleted)
    for response in (primed, created, current, renewed, takeover, stale, recovered, revoked):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Correlation-ID"]
    assert admission.checks == 8


@pytest.mark.asyncio
async def test_admission_denial_and_cross_site_requests_fail_before_cookie_issue() -> None:
    service, admission = _service(admission=MutableAdmission(admitted=False))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(service)),
        base_url=ALLOWED_ORIGIN,
    ) as client:
        denied = await client.get(
            "/api/demo/presenter/browser",
            headers=_same_origin_headers(),
        )
        checks_after_admission = admission.checks
        cross_site = await client.get(
            "/api/demo/presenter/browser",
            headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"},
        )
        checks_after_cross_site = admission.checks
        admission.admitted = True
        assert (await _prime(client)).status_code == 204
        checks_before_mutation = admission.checks
        cross_site_mutation = await client.post(
            "/api/demo/presenter/session",
            headers={
                "Origin": "https://evil.example",
                "Sec-Fetch-Site": "cross-site",
                "X-Presenter-Controller-ID": CONTROLLER_ONE,
            },
        )

    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "PRESENTER_ADMISSION_REQUIRED"
    assert "set-cookie" not in denied.headers
    assert cross_site.status_code == 403
    assert cross_site.json()["error"]["code"] == "CROSS_SITE_PRESENTER_REQUEST_DENIED"
    assert "set-cookie" not in cross_site.headers
    assert checks_after_cross_site == checks_after_admission
    assert admission.checks == checks_before_mutation
    assert cross_site_mutation.status_code == 403
    assert cross_site_mutation.json()["error"]["code"] == "CROSS_SITE_PRESENTER_REQUEST_DENIED"
    for response in (denied, cross_site, cross_site_mutation):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Correlation-ID"]


@pytest.mark.asyncio
async def test_paired_cookies_cannot_enter_presenter_session_routes() -> None:
    service, _ = _service()
    paired = SessionCookieCodec(b"p" * 32)
    paired_browser = paired.issue_browser(now=NOW, lifetime=timedelta(days=1))
    paired_session = paired.issue_session(
        session_id="participant-session-12345678",
        browser_token=paired_browser.decoded.token,
        expires_at=NOW + timedelta(hours=1),
    )
    app = _app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=ALLOWED_ORIGIN,
    ) as client:
        wrong_browser = await client.post(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_ONE,
                    "Cookie": f"{service.cookie_policy.browser_name}={paired_browser.value}",
                }
            ),
        )
        wrong_session = await client.get(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_ONE,
                    "X-Presenter-Controller-Epoch": "1",
                    "Cookie": f"{service.cookie_policy.session_name}={paired_session.value}",
                }
            ),
        )

    assert wrong_browser.status_code == 400
    assert wrong_browser.json()["error"]["code"] == "PRESENTER_COOKIES_REQUIRED"
    assert wrong_session.status_code == 401
    assert wrong_session.json()["error"]["code"] == "PRESENTER_SESSION_EXPIRED"


@pytest.mark.asyncio
async def test_controller_body_is_required_bounded_strict_and_redacted() -> None:
    service, admission = _service()
    app = _app(service)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url=ALLOWED_ORIGIN,
    ) as client:
        await _prime(client)
        assert (await _create(client)).status_code == 201
        checks_before_invalid_requests = admission.checks
        missing = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
        )
        sentinel = "PRIVATE_BODY_SENTINEL"
        malformed = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(
                **{
                    "X-Presenter-Controller-ID": CONTROLLER_ONE,
                    "X-Correlation-ID": "<unsafe-correlation>",
                    "Content-Type": "application/json",
                }
            ),
            content=b'{"takeOver":"' + sentinel.encode() + b'"',
        )
        unknown = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
            json={"takeOver": False, "role": "agent", "mode": "paired"},
        )
        oversized = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
            content=b'{"takeOver":false,"padding":"' + b"x" * 5_000 + b'"}',
        )

        async def chunks() -> AsyncIterator[bytes]:
            yield b'{"takeOver":false,"padding":"'
            yield b"x" * 5_000
            yield b'"}'

        chunked = await client.put(
            "/api/demo/presenter/session/controller",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
            content=chunks(),
        )
        unexpected_create_body = await client.post(
            "/api/demo/presenter/session",
            headers=_same_origin_headers(**{"X-Presenter-Controller-ID": CONTROLLER_ONE}),
            json={"role": "agent", "mode": "paired"},
        )

    for response in (missing, malformed, unknown, unexpected_create_body):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "INVALID_PRESENTER_REQUEST"
        assert response.headers["Cache-Control"] == "no-store"
    for response in (oversized, chunked):
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "PRESENTER_REQUEST_TOO_LARGE"
        assert response.headers["Cache-Control"] == "no-store"
    assert sentinel not in malformed.text
    correlation_id = malformed.headers["X-Correlation-ID"]
    assert correlation_id != "<unsafe-correlation>"
    assert re.fullmatch(r"[0-9a-f]{32,64}", correlation_id)
    assert malformed.json()["error"]["correlationId"] == correlation_id
    assert admission.checks == checks_before_invalid_requests


@pytest.mark.asyncio
async def test_loopback_cookie_policy_is_explicit_on_the_http_boundary() -> None:
    policy = PresenterCookiePolicy(secure=False, allow_insecure_loopback=True)
    service, _ = _service(policy=policy)
    origin = "http://127.0.0.1:5173"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=_app(service, allowed_origin=origin)),
        base_url=origin,
    ) as client:
        response = await client.get(
            "/api/demo/presenter/browser",
            headers={"Origin": origin, "Sec-Fetch-Site": "same-origin"},
        )

    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "companion_presenter_browser_dev=" in cookie
    assert "__Host-" not in cookie
    assert "Secure" not in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/" in cookie


def test_router_construction_rejects_mismatched_or_untrusted_graphs() -> None:
    mismatched, _ = _service(namespace="demo", repository_namespace="other")
    with pytest.raises(ValueError, match="exact presenter service graph"):
        build_presenter_router(mismatched, allowed_origin=ALLOWED_ORIGIN)

    service, _ = _service()

    class UntrustedPresenterService(PresenterService):
        pass

    untrusted = UntrustedPresenterService(
        settings=service.settings,
        repository=service.repository,
        cookie_codec=service.cookie_codec,
        cookie_policy=service.cookie_policy,
        admission=service.admission,
        clock=service.clock,
    )
    with pytest.raises(ValueError, match="exact presenter service graph"):
        build_presenter_router(untrusted, allowed_origin=ALLOWED_ORIGIN)
    with pytest.raises(ValueError, match="hosted presenter cookies require HTTPS"):
        build_presenter_router(service, allowed_origin="http://127.0.0.1:5173")

    loopback, _ = _service(policy=PresenterCookiePolicy(secure=False, allow_insecure_loopback=True))
    with pytest.raises(ValueError, match="loopback"):
        build_presenter_router(loopback, allowed_origin="http://demo.example")


def test_presenter_openapi_is_exact_role_free_and_not_registered_by_default() -> None:
    service, _ = _service()
    app = _app(service)
    document = app.openapi()
    paths = document["paths"]

    assert set(paths) == {
        "/api/demo/presenter/browser",
        "/api/demo/presenter/session",
        "/api/demo/presenter/session/recover",
        "/api/demo/presenter/session/controller",
    }
    assert set(paths["/api/demo/presenter/session"]) == {"get", "post", "delete"}
    assert "requestBody" not in paths["/api/demo/presenter/session"]["post"]
    assert paths["/api/demo/presenter/session"]["post"]["parameters"] == [
        {
            "name": "X-Presenter-Controller-ID",
            "in": "header",
            "required": True,
            "schema": {
                "type": "string",
                "minLength": 8,
                "maxLength": 128,
                "pattern": "^[A-Za-z0-9][A-Za-z0-9._:-]*$",
                "title": "X-Presenter-Controller-Id",
            },
        }
    ]
    controller_schema = document["components"]["schemas"]["PresenterControllerRequest"]
    assert controller_schema["additionalProperties"] is False
    assert set(controller_schema["properties"]) == {"takeOver"}
    session_schema = document["components"]["schemas"]["PresenterSessionResponse"]
    assert set(session_schema["properties"]) == {
        "tenantSlug",
        "roomSlug",
        "roomGeneration",
        "runtimeRevision",
        "state",
        "sessionExpiresAt",
        "controllerEpoch",
        "controllerLeaseExpiresAt",
    }
    serialized = json.dumps(document)
    assert '"name": "role"' not in serialized
    assert '"name": "mode"' not in serialized
    for path in paths.values():
        for operation in path.values():
            for parameter in operation.get("parameters", []):
                assert parameter["in"] != "query"

    baseline = create_app(ConsoleConfig())
    assert not any(getattr(route, "path", "").startswith("/api/demo/presenter") for route in baseline.routes)
