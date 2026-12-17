"""UIM token and Dialogflow proxy routes against console session authority."""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt
import pytest
from fastapi import FastAPI

from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.calls.access_adapter import AccessCallAdapter
from companion_gateway.calls.models import (
    CallRecord,
    ProviderBindingRecord,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import LocalPresenterAdmission, PresenterService
from companion_gateway.runtime.documents import InMemoryDocumentBackend
from companion_gateway.uim.authority import UimSessionAuthority, bound_conversation_lookup
from companion_gateway.uim.notifier import UimNotifier, standby_conversation
from companion_gateway.uim.proxy import build_uim_proxy_router
from companion_gateway.uim.token import build_uim_token_router

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
SECRET = "test-uim-notifier-secret-32chars-minimum"
PROJECT = "neutral-demo"
LOCATION = "us"
PROFILE = f"projects/{PROJECT}/locations/{LOCATION}/conversationProfiles/neutral-profile"
STANDBY = f"projects/{PROJECT}/locations/{LOCATION}/conversations/standby"
CONVERSATION = f"projects/{PROJECT}/locations/{LOCATION}/conversations/provider-call"
CALL_ID = "call_0001"

AGENT_HEADERS = {
    "X-Pilot-Controller-ID": "agent-controller",
    "X-Pilot-Controller-Epoch": "1",
}
PRESENTER_HEADERS = {
    "X-Presenter-Controller-ID": "presenter-controller",
    "X-Presenter-Controller-Epoch": "1",
}


@dataclass
class _Harness:
    backend: InMemoryDocumentBackend
    access: AccessService
    presenter: PresenterService
    calls: CallLifecycleRepository
    authority: UimSessionAuthority
    notifier: UimNotifier
    conversation_lookup: Callable[[], str | None]
    agent_cookie: str
    caller_cookie: str
    presenter_cookie: str
    presenter_session_id: str

    def agent_headers(self, **extra: str) -> dict[str, str]:
        return {
            **AGENT_HEADERS,
            "Cookie": f"{self.access.cookie_policy.session_name}={self.agent_cookie}",
            **extra,
        }

    def caller_headers(self, **extra: str) -> dict[str, str]:
        return {
            "X-Pilot-Controller-ID": "caller-controller",
            "X-Pilot-Controller-Epoch": "1",
            "Cookie": f"{self.access.cookie_policy.session_name}={self.caller_cookie}",
            **extra,
        }

    def presenter_headers(self, **extra: str) -> dict[str, str]:
        return {
            **PRESENTER_HEADERS,
            "Cookie": f"{self.presenter.cookie_policy.session_name}={self.presenter_cookie}",
            **extra,
        }

    def bind_call(self) -> None:
        """Persist one active call carrying the provider binding."""
        binding = ProviderBindingRecord(
            conversation_id="provider-call",
            conversation_name=CONVERSATION,
            agent_participant_id="human-agent",
            agent_participant_name=f"{CONVERSATION}/participants/human-agent",
            caller_participant_id="end-user",
            caller_participant_name=f"{CONVERSATION}/participants/end-user",
        )
        self.backend.set(
            "namespaces/demo/components/callLifecycle/calls/call_0001",
            CallRecord(
                id=CALL_ID,
                room_slug="main-room",
                room_generation=1,
                caller_session_id="caller-session-0001",
                agent_session_id="agent-session-0001",
                modality="chat",
                state="active",
                pair_binding_state="ready",
                provider_setup_state="ready",
                provider_binding=binding,
                media_readiness_state="not_required",
                offer_expires_at=NOW + timedelta(seconds=30),
                created_at=NOW,
                updated_at=NOW,
                accepted_at=NOW,
                active_at=NOW,
            ).model_dump(mode="python"),
        )
        self.backend.set(
            "namespaces/demo/components/callLifecycle/state/room",
            RoomLifecycleRecord(
                room_slug="main-room",
                room_generation=1,
                active_call_id=CALL_ID,
                updated_at=NOW,
            ).model_dump(mode="python"),
        )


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
    presenter = PresenterService(
        settings=PresenterSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(backend, namespace="demo"),
        cookie_codec=PresenterCookieCodec(b"r" * 32),
        cookie_policy=PresenterCookiePolicy(),
        admission=LocalPresenterAdmission(),
        clock=lambda: NOW,
    )
    presenter_browser = presenter.prime_browser_cookie(None).cookie
    assert presenter_browser is not None
    presenter_created = presenter.create_session(
        presenter_browser.value,
        controller_id="presenter-controller",
    )
    calls = CallLifecycleRepository(backend, namespace="demo")
    lookup = bound_conversation_lookup(calls)
    notifier = UimNotifier(secret=SECRET, binding_lookup=lookup, standby=STANDBY)
    return _Harness(
        backend=backend,
        access=access,
        presenter=presenter,
        calls=calls,
        authority=UimSessionAuthority(
            access_adapter=AccessCallAdapter(access),
            presenter_service=presenter,
        ),
        notifier=notifier,
        conversation_lookup=lookup,
        agent_cookie=_join(access, role="agent", controller_id="agent-controller", suffix="0001"),
        caller_cookie=_join(access, role="caller", controller_id="caller-controller", suffix="0002"),
        presenter_cookie=presenter_created.cookie.value,
        presenter_session_id=presenter_created.session.id,
    )


def _token_app(harness: _Harness) -> FastAPI:
    app = FastAPI()
    app.include_router(
        build_uim_token_router(
            harness.authority,
            notifier=harness.notifier,
            conversation_profile=PROFILE,
            conversation_lookup=harness.conversation_lookup,
        )
    )
    return app


def _proxy_app(
    harness: _Harness,
    *,
    request_fn: Callable[..., Any] | None = None,
    token_source: Any = None,
) -> FastAPI:
    app = FastAPI()
    app.include_router(
        build_uim_proxy_router(
            harness.authority,
            conversation_profile=PROFILE,
            conversation_lookup=harness.conversation_lookup,
            notifier=harness.notifier,
            token_source=token_source or _FakeTokens(),
            request_fn=request_fn,
        )
    )
    return app


class _FakeTokens:
    """Stand-in for AdcTokenSource; counts how often a bearer is requested."""

    def __init__(self) -> None:
        self.calls = 0

    async def token(self) -> str:
        self.calls += 1
        return "test-sa-token"


async def _client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://demo.test") as client:
        yield client


# --- notifier-token ---------------------------------------------------------


@pytest.mark.asyncio
async def test_token_route_requires_an_authorized_agent_session() -> None:
    harness = _harness()
    app = _token_app(harness)
    async for client in _client(app):
        # No session cookie at all.
        response = await client.post("/api/v1/uim/notifier-token")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UIM_SESSION_REQUIRED"

        # Session cookie without controller headers.
        response = await client.post(
            "/api/v1/uim/notifier-token",
            headers={"Cookie": f"{harness.access.cookie_policy.session_name}={harness.agent_cookie}"},
        )
        assert response.status_code == 401

        # The caller role is not the agent-side UIM authority.
        response = await client.post(
            "/api/v1/uim/notifier-token", headers=harness.caller_headers()
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "AUTHORITY_DENIED"


@pytest.mark.asyncio
async def test_token_route_binds_session_identity_and_optional_conversation() -> None:
    harness = _harness()
    app = _token_app(harness)
    async for client in _client(app):
        # The panel mounts before a call binds: a valid token, no conv claim.
        response = await client.post(
            "/api/v1/uim/notifier-token", headers=harness.agent_headers()
        )
        assert response.status_code == 200
        body = response.json()
        assert body["conversationProfile"] == PROFILE
        assert body["standbyConversation"] == STANDBY
        assert body.get("conversation") is None
        claims = jwt.decode(body["token"], SECRET, algorithms=["HS256"])
        assert claims["sub"]
        assert "conv" not in claims
        assert 0 < claims["exp"] - time.time() <= 3600

        # Once the room's call binds, the same route carries the conversation —
        # in the JWT claim and on the body so the host can join its room.
        harness.bind_call()
        response = await client.post(
            "/api/v1/uim/notifier-token", headers=harness.agent_headers()
        )
        body = response.json()
        assert body["conversation"] == CONVERSATION
        claims = jwt.decode(body["token"], SECRET, algorithms=["HS256"])
        assert claims["conv"] == CONVERSATION


@pytest.mark.asyncio
async def test_token_route_accepts_a_presenter_session() -> None:
    harness = _harness()
    app = _token_app(harness)
    async for client in _client(app):
        response = await client.post(
            "/api/v1/uim/notifier-token", headers=harness.presenter_headers()
        )
    assert response.status_code == 200
    claims = jwt.decode(response.json()["token"], SECRET, algorithms=["HS256"])
    assert claims["sub"] == harness.presenter_session_id


# --- proxy ------------------------------------------------------------------


@pytest.mark.asyncio
async def test_proxy_forwards_allowlisted_path_with_adc_bearer() -> None:
    harness = _harness()
    harness.bind_call()
    sent: dict[str, Any] = {}
    tokens = _FakeTokens()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        sent.update(method=method, url=url, headers=headers, body=body)
        return httpx.Response(
            200,
            json={"suggestions": []},
            headers={"content-type": "application/json"},
        )

    app = _proxy_app(harness, request_fn=fake_request, token_source=tokens)
    tail = f"{CONVERSATION}/participants/human-agent:analyzeContent"
    async for client in _client(app):
        response = await client.post(
            f"/api/v1/uim/df/v2beta1/{tail}",
            json={"textInput": {"text": "hi"}},
            headers=harness.agent_headers(),
        )
    assert response.status_code == 200
    assert response.json() == {"suggestions": []}
    assert sent["method"] == "POST"
    assert sent["url"] == f"https://us-dialogflow.googleapis.com/v2beta1/{tail}"
    assert sent["headers"]["Authorization"] == "Bearer test-sa-token"
    assert sent["headers"]["x-goog-user-project"] == PROJECT
    assert json.loads(sent["body"]) == {"textInput": {"text": "hi"}}
    assert tokens.calls == 1


@pytest.mark.asyncio
async def test_proxy_allows_module_init_reads_on_the_bound_conversation() -> None:
    harness = _harness()
    harness.bind_call()
    sent: list[tuple[str, str]] = []

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        sent.append((method, url))
        return httpx.Response(200, json={})

    app = _proxy_app(harness, request_fn=fake_request)
    prefix = f"projects/{PROJECT}/locations/{LOCATION}"
    allowed = [
        f"{CONVERSATION}",
        f"{CONVERSATION}/participants",
        f"{CONVERSATION}/participants/human-agent",
        f"{CONVERSATION}/messages",
        f"{prefix}/conversationProfiles/neutral-profile",
    ]
    async for client in _client(app):
        for tail in allowed:
            response = await client.get(
                f"/api/v1/uim/df/v2beta1/{tail}", headers=harness.agent_headers()
            )
            assert response.status_code == 200, tail
        # Foreign conversation and foreign profile stay forbidden.
        foreign = f"{prefix}/conversations/conv-foreign"
        for tail in [
            foreign,
            f"{foreign}/participants",
            f"{foreign}/messages",
            f"{prefix}/conversationProfiles/other-profile",
        ]:
            response = await client.get(
                f"/api/v1/uim/df/v2beta1/{tail}", headers=harness.agent_headers()
            )
            assert response.status_code == 403, tail
        # Create and writes on read paths stay forbidden.
        assert (
            await client.post(
                f"/api/v1/uim/df/v2beta1/{prefix}/conversations",
                json={},
                headers=harness.agent_headers(),
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/uim/df/v2beta1/{CONVERSATION}",
                json={},
                headers=harness.agent_headers(),
            )
        ).status_code == 403
        # The module stamps agentDesktopSource on the agent participant at init.
        participant = f"{CONVERSATION}/participants/human-agent"
        assert (
            await client.patch(
                f"/api/v1/uim/df/v2beta1/{participant}",
                json={"agentDesktopSource": "OTHER"},
                headers=harness.agent_headers(),
            )
        ).status_code == 200
        assert (
            await client.patch(
                f"/api/v1/uim/df/v2beta1/{foreign}/participants/agent",
                json={"agentDesktopSource": "OTHER"},
                headers=harness.agent_headers(),
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/uim/df/v2beta1/{participant}",
                json={},
                headers=harness.agent_headers(),
            )
        ).status_code == 403
    assert len(sent) == len(allowed) + 1
    assert [method for method, _ in sent] == ["GET"] * len(allowed) + ["PATCH"]


@pytest.mark.asyncio
async def test_proxy_rejects_foreign_conversation_without_any_upstream_call() -> None:
    harness = _harness()
    harness.bind_call()
    calls: list[str] = []
    tokens = _FakeTokens()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        calls.append(url)
        return httpx.Response(200, json={})

    app = _proxy_app(harness, request_fn=fake_request, token_source=tokens)
    async for client in _client(app):
        foreign = f"projects/{PROJECT}/locations/{LOCATION}/conversations/conv-foreign:complete"
        assert (
            await client.post(
                f"/api/v1/uim/df/v2beta1/{foreign}", json={}, headers=harness.agent_headers()
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/uim/df/v2beta1/../x", json={}, headers=harness.agent_headers()
            )
        ).status_code in {403, 404}
    assert calls == []
    assert tokens.calls == 0


@pytest.mark.asyncio
async def test_proxy_rejects_everything_while_no_call_is_bound() -> None:
    harness = _harness()
    calls: list[str] = []

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        calls.append(url)
        return httpx.Response(200, json={})

    app = _proxy_app(harness, request_fn=fake_request)
    async for client in _client(app):
        response = await client.post(
            f"/api/v1/uim/df/v2beta1/{CONVERSATION}:complete",
            json={},
            headers=harness.agent_headers(),
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "UIM_PATH_FORBIDDEN"
    assert calls == []


@pytest.mark.asyncio
async def test_proxy_requires_authentication() -> None:
    harness = _harness()
    harness.bind_call()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        raise AssertionError("unauthenticated requests never reach upstream")

    app = _proxy_app(harness, request_fn=fake_request)
    async for client in _client(app):
        response = await client.post(
            f"/api/v1/uim/df/v2beta1/{CONVERSATION}:complete", json={}
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "UIM_SESSION_REQUIRED"

        # A forged notifier token is not authority either.
        response = await client.post(
            f"/api/v1/uim/df/v2beta1/{CONVERSATION}:complete",
            json={},
            headers={"Authorization": "forged-token"},
        )
        assert response.status_code == 401


@pytest.mark.asyncio
async def test_proxy_accepts_the_notifier_token_as_verbatim_authorization() -> None:
    """The gstatic connector sends the minted JWT as the raw Authorization
    header — no Bearer prefix, no controller headers it cannot produce."""
    harness = _harness()
    harness.bind_call()
    sent: dict[str, Any] = {}

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        sent.update(method=method, url=url)
        return httpx.Response(200, json={})

    token = harness.notifier.mint_token(
        session_id="agent-session-0001", conversation=CONVERSATION
    )
    app = _proxy_app(harness, request_fn=fake_request)
    async for client in _client(app):
        response = await client.get(
            f"/api/v1/uim/df/v2beta1/{CONVERSATION}",
            headers={"Authorization": token},
        )
        assert response.status_code == 200
        # Path scoping still applies: the token does not open foreign rooms.
        foreign = f"projects/{PROJECT}/locations/{LOCATION}/conversations/other"
        response = await client.get(
            f"/api/v1/uim/df/v2beta1/{foreign}", headers={"Authorization": token}
        )
        assert response.status_code == 403
        # The standby conversation is answered locally under the same token.
        response = await client.get(
            f"/api/v1/uim/df/v2beta1/{STANDBY}", headers={"Authorization": token}
        )
        assert response.status_code == 200
    assert sent["url"].endswith(f"/v2beta1/{CONVERSATION}")


@pytest.mark.asyncio
async def test_proxy_passes_upstream_error_through() -> None:
    harness = _harness()
    harness.bind_call()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        return httpx.Response(
            400,
            json={"error": {"code": 400, "message": "bad request"}},
            headers={"content-type": "application/json"},
        )

    app = _proxy_app(harness, request_fn=fake_request)
    async for client in _client(app):
        response = await client.post(
            f"/api/v1/uim/df/v2beta1/{CONVERSATION}:complete",
            json={},
            headers=harness.agent_headers(),
        )
    assert response.status_code == 400
    assert response.json()["error"]["message"] == "bad request"


@pytest.mark.asyncio
async def test_proxy_answers_standby_reads_locally_with_zero_upstream_calls() -> None:
    harness = _harness()
    calls: list[str] = []
    tokens = _FakeTokens()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        calls.append(url)
        return httpx.Response(200, json={})

    app = _proxy_app(harness, request_fn=fake_request, token_source=tokens)
    base = "/api/v1/uim/df/v2beta1/"
    async for client in _client(app):
        headers = harness.agent_headers()
        conversation = await client.get(base + STANDBY, headers=headers)
        participants = await client.get(base + STANDBY + "/participants", headers=headers)
        agent = await client.get(base + STANDBY + "/participants/agent", headers=headers)
        customer = await client.get(base + STANDBY + "/participants/customer", headers=headers)
        messages = await client.get(base + STANDBY + "/messages", headers=headers)
        patched = await client.patch(
            base + STANDBY + "/participants/agent",
            json={"agentDesktopSource": "OTHER"},
            headers=headers,
        )
    assert calls == []
    assert tokens.calls == 0
    assert conversation.status_code == 200
    assert conversation.json()["name"] == STANDBY
    assert conversation.json()["lifecycleState"] == "IN_PROGRESS"
    assert conversation.json()["conversationProfile"] == PROFILE
    assert participants.json()["participants"] == [
        {"name": STANDBY + "/participants/agent", "role": "HUMAN_AGENT"},
        {"name": STANDBY + "/participants/customer", "role": "END_USER"},
    ]
    assert agent.json()["role"] == "HUMAN_AGENT"
    assert customer.json()["role"] == "END_USER"
    assert messages.json() == {"messages": []}
    assert patched.status_code == 200
    assert patched.json()["agentDesktopSource"] == "OTHER"
    assert patched.json()["role"] == "HUMAN_AGENT"


@pytest.mark.asyncio
async def test_proxy_standby_writes_conflict_and_never_reach_upstream() -> None:
    harness = _harness()

    async def fake_request(method: str, url: str, headers: dict[str, str], body: bytes | None):
        raise AssertionError("standby must never be forwarded upstream")

    app = _proxy_app(harness, request_fn=fake_request)
    base = "/api/v1/uim/df/v2beta1/"
    async for client in _client(app):
        headers = harness.agent_headers()
        for tail in (
            STANDBY + "/participants/agent:analyzeContent",
            STANDBY + "/suggestions:generate",
            STANDBY + ":complete",
        ):
            response = await client.post(base + tail, json={}, headers=headers)
            assert response.status_code == 409, tail
            assert response.json()["error"]["code"] == "UIM_STANDBY_READ_ONLY"
        # A standby under a different project/location is not diverted.
        foreign = "projects/other/locations/us/conversations/standby"
        assert (await client.get(base + foreign, headers=headers)).status_code == 403
        # Standby still requires an authorized session.
        assert (await client.get(base + STANDBY)).status_code == 401


def test_standby_conversation_name_is_derived_from_the_profile() -> None:
    assert standby_conversation(PROFILE) == STANDBY
