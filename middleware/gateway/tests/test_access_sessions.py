"""Atomic seat, recovery, and controller authority contracts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest

from companion_gateway.access.authority import SessionStreamAuthority
from companion_gateway.access.cookies import CookiePolicy, SessionCookieCodec
from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import AccessSettings, SessionCreateRequest
from companion_gateway.access.repository import AccessRepository
from companion_gateway.access.service import AccessService
from companion_gateway.events.stream import StreamAccessRevoked
from companion_gateway.runtime.documents import InMemoryDocumentBackend

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
AccessRuntime = tuple[AccessService, InMemoryDocumentBackend]


@pytest.fixture
def access_runtime() -> AccessRuntime:
    backend = InMemoryDocumentBackend()
    service = AccessService(
        settings=AccessSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=AccessRepository(backend, namespace="demo"),
        cookie_codec=SessionCookieCodec(b"a" * 32),
        cookie_policy=CookiePolicy(),
        clock=lambda: NOW,
    )
    return service, backend


def _browser(service: AccessService) -> str:
    cookie = service.prime_browser_cookie(None).cookie
    assert cookie is not None
    return cookie.value


def _request(role: str = "caller", controller: str = "controller-one") -> SessionCreateRequest:
    return SessionCreateRequest.model_validate(
        {
            "tenantSlug": "gecx",
            "instanceSlug": "main-room",
            "role": role,
            "controllerId": controller,
        }
    )


def test_claim_stores_only_digests_and_replays_same_intent(access_runtime: AccessRuntime) -> None:
    service, backend = access_runtime
    browser_cookie = _browser(service)

    first = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    replay = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )

    assert first.session.id == replay.session.id
    assert first.cookie.value == replay.cookie.value
    assert first.response.role == "caller"
    assert first.response.instance.slug == "main-room"
    assert first.response.controller.epoch == 1
    browser = service.cookie_codec.decode_browser(browser_cookie, now=NOW)
    participant = service.cookie_codec.decode_session(first.cookie.value, now=NOW)
    stored = repr(backend.dump())
    assert service.cookie_codec.encode_token(browser.token) not in stored
    assert service.cookie_codec.encode_token(participant.token) not in stored


def test_same_browser_cannot_replace_its_active_role(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    service.create_session(
        request=_request("caller", "controller-one"),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )

    with pytest.raises(AccessError) as caught:
        service.create_session(
            request=_request("agent", "controller-two"),
            browser_cookie=browser_cookie,
            idempotency_key="join-agent-00002",
        )

    assert caught.value.status_code == 409
    assert caught.value.code == "SESSION_ALREADY_ACTIVE"


def test_exact_seat_race_has_one_winner(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    one = _browser(service)
    two = _browser(service)

    def claim(browser_cookie: str, controller_id: str) -> str:
        try:
            service.create_session(
                request=_request("caller", controller_id),
                browser_cookie=browser_cookie,
                idempotency_key=f"join-{controller_id}",
            )
        except AccessError as error:
            return error.code
        return "CREATED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda args: claim(*args),
                [(one, "controller-one"), (two, "controller-two")],
            )
        )

    assert sorted(results) == ["CALLER_ROLE_TAKEN", "CREATED"]


def test_idempotency_key_cannot_be_reused_for_another_intent(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    service.create_session(
        request=_request("caller", "controller-one"),
        browser_cookie=browser_cookie,
        idempotency_key="same-intent-key",
    )

    with pytest.raises(AccessError) as caught:
        service.create_session(
            request=_request("caller", "controller-two"),
            browser_cookie=browser_cookie,
            idempotency_key="same-intent-key",
        )

    assert caught.value.code == "IDEMPOTENCY_CONFLICT"


def test_recovery_requires_the_same_signed_browser(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    owner = _browser(service)
    stranger = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=owner,
        idempotency_key="join-caller-0001",
    )

    recovered = service.recover_session(owner)
    assert recovered.session.id == created.session.id
    assert recovered.cookie.value == created.cookie.value

    with pytest.raises(AccessError) as caught:
        service.recover_session(stranger)
    assert caught.value.status_code == 404
    assert caught.value.code == "SESSION_REQUIRED"


def test_controller_takeover_renew_release_and_stale_rejection(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )

    renewed = service.claim_controller(
        created.cookie.value,
        controller_id="controller-one",
        take_over=False,
    )
    assert renewed.epoch == 1

    with pytest.raises(AccessError) as blocked:
        service.claim_controller(
            created.cookie.value,
            controller_id="controller-two",
            take_over=False,
        )
    assert blocked.value.code == "SESSION_CONTROLLED_ELSEWHERE"

    transferred = service.claim_controller(
        created.cookie.value,
        controller_id="controller-two",
        take_over=True,
    )
    assert transferred.epoch == 2

    with pytest.raises(AccessError) as stale:
        service.require_controller(
            created.cookie.value,
            controller_id="controller-one",
            controller_epoch=1,
        )
    assert stale.value.code == "STALE_CONTROLLER"

    released = service.release_controller(
        created.cookie.value,
        controller_id="controller-two",
        controller_epoch=2,
    )
    assert released.epoch == 3
    with pytest.raises(AccessError) as released_access:
        service.require_controller(
            created.cookie.value,
            controller_id="controller-two",
            controller_epoch=2,
        )
    assert released_access.value.code == "STALE_CONTROLLER"

    reclaimed = service.claim_controller(
        created.cookie.value,
        controller_id="controller-three",
        take_over=False,
    )
    assert reclaimed.epoch == 4


def test_continuous_controller_authority_accepts_renewal_and_classifies_takeover(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-00000001",
    )
    service.clock = lambda: NOW + timedelta(seconds=20)
    renewed = service.claim_controller(
        created.cookie.value,
        controller_id="controller-one",
        take_over=False,
    )
    service.clock = lambda: NOW + timedelta(seconds=31)

    current = service.require_continuous_controller(
        session_id=created.session.id,
        token_digest=created.session.token_digest,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-00000001",
    )

    assert current.controller.lease_expires_at == renewed.lease_expires_at
    service.claim_controller(
        created.cookie.value,
        controller_id="controller-two",
        take_over=True,
    )
    with pytest.raises(AccessError) as takeover:
        service.require_continuous_controller(
            session_id=created.session.id,
            token_digest=created.session.token_digest,
            controller_id="controller-one",
            controller_epoch=1,
            conversation_id="call-00000001",
        )
    assert takeover.value.code == "CONTROLLER_TAKEN_OVER"


def test_continuous_controller_authority_classifies_expiry_and_call_release(
    access_runtime: AccessRuntime,
) -> None:
    service, backend = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-00000001",
    )
    service.clock = lambda: NOW + timedelta(seconds=31)

    with pytest.raises(AccessError) as expired:
        service.require_continuous_controller(
            session_id=created.session.id,
            token_digest=created.session.token_digest,
            controller_id="controller-one",
            controller_epoch=1,
            conversation_id="call-00000001",
        )
    assert expired.value.code == "CONTROLLER_LEASE_EXPIRED"

    service.clock = lambda: NOW
    session_path = service.repository.session_path(created.session.id)
    session = backend.get(session_path)
    assert session is not None
    session["active_call_id"] = None
    backend.set(session_path, session)
    with pytest.raises(AccessError) as released:
        service.require_continuous_controller(
            session_id=created.session.id,
            token_digest=created.session.token_digest,
            controller_id="controller-one",
            controller_epoch=1,
            conversation_id="call-00000001",
        )
    assert released.value.code == "MEDIA_AUTHORITY_REVOKED"


def test_continuous_controller_authority_rejects_a_different_token_digest(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-00000001",
    )

    with pytest.raises(AccessError) as rejected:
        service.require_continuous_controller(
            session_id=created.session.id,
            token_digest="b" * 64,
            controller_id="controller-one",
            controller_epoch=1,
            conversation_id="call-00000001",
        )

    assert rejected.value.code == "MEDIA_AUTHORITY_REVOKED"


def test_continuous_controller_authority_classifies_controller_release(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-00000001",
    )
    service.release_controller(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
    )

    with pytest.raises(AccessError) as released:
        service.require_continuous_controller(
            session_id=created.session.id,
            token_digest=created.session.token_digest,
            controller_id="controller-one",
            controller_epoch=1,
            conversation_id="call-00000001",
        )

    assert released.value.code == "MEDIA_AUTHORITY_REVOKED"


def test_controller_authority_expires_after_thirty_seconds(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.clock = lambda: NOW + timedelta(seconds=30)

    with pytest.raises(AccessError) as caught:
        service.require_controller(
            created.cookie.value,
            controller_id="controller-one",
            controller_epoch=1,
        )

    assert caught.value.code == "STALE_CONTROLLER"


def test_abandoned_seat_cannot_be_renewed_after_disconnected_grace(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.clock = lambda: NOW + timedelta(minutes=7, seconds=31)

    with pytest.raises(AccessError) as caught:
        service.claim_controller(
            created.cookie.value,
            controller_id="controller-one",
            take_over=False,
        )

    assert caught.value.code == "SESSION_REQUIRED"


def test_idempotent_create_cannot_resurrect_abandoned_seat(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.clock = lambda: NOW + timedelta(minutes=7, seconds=31)

    with pytest.raises(AccessError) as caught:
        service.create_session(
            request=_request(),
            browser_cookie=browser_cookie,
            idempotency_key="join-caller-0001",
        )

    assert caught.value.code == "SESSION_EXPIRED"


def test_idempotent_create_requires_the_session_to_own_the_seat(
    access_runtime: AccessRuntime,
) -> None:
    service, backend = access_runtime
    browser_cookie = _browser(service)
    service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    room = backend.get(service.repository.room_path)
    assert room is not None
    backend.set(service.repository.room_path, {**room, "caller_session_id": "other-session"})

    with pytest.raises(AccessError) as caught:
        service.create_session(
            request=_request(),
            browser_cookie=browser_cookie,
            idempotency_key="join-caller-0001",
        )

    assert caught.value.code == "SESSION_EXPIRED"


@pytest.mark.asyncio
async def test_stream_authority_rechecks_controller_on_every_call(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request("agent"),
        browser_cookie=browser_cookie,
        idempotency_key="join-agent-00001",
    )
    authority = SessionStreamAuthority(
        service=service,
        session_cookie=created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-12345678",
    )

    with pytest.raises(StreamAccessRevoked):
        await authority.authorize("call-12345678")
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-12345678",
    )
    assert (await authority.authorize("call-12345678")).audience == "agent"
    with pytest.raises(StreamAccessRevoked):
        await authority.authorize("call-arbitrary")
    service.claim_controller(
        created.cookie.value,
        controller_id="controller-two",
        take_over=True,
    )
    with pytest.raises(StreamAccessRevoked):
        await authority.authorize("call-12345678")


def test_active_call_blocks_idle_cleanup_and_session_end(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.bind_active_call(
        created.cookie.value,
        controller_id="controller-one",
        controller_epoch=1,
        conversation_id="call-12345678",
    )

    service.clock = lambda: NOW + timedelta(days=2)
    assert service.room_status().caller_status.occupancy == "claimed"
    with pytest.raises(AccessError) as caught:
        service.end_session(
            created.cookie.value,
            controller_id="controller-one",
            controller_epoch=1,
        )
    assert caught.value.code == "SESSION_EXPIRED"

    service.clock = lambda: NOW
    with pytest.raises(AccessError) as active:
        service.end_session(
            created.cookie.value,
            controller_id="controller-one",
            controller_epoch=1,
        )
    assert active.value.code == "ACTIVE_CALL"


def test_expired_idle_session_releases_after_controller_grace(access_runtime: AccessRuntime) -> None:
    service, _ = access_runtime
    browser_cookie = _browser(service)
    created = service.create_session(
        request=_request(),
        browser_cookie=browser_cookie,
        idempotency_key="join-caller-0001",
    )
    service.clock = lambda: NOW + timedelta(seconds=31)
    disconnected = service.room_status()
    assert disconnected.caller_status.occupancy == "claimed"
    assert disconnected.caller_status.tab_state == "disconnected"
    assert disconnected.caller_status.release_at == NOW + timedelta(minutes=7, seconds=30)

    service.clock = lambda: NOW + timedelta(minutes=7, seconds=31)

    current = service.room_status()
    assert current.caller_status.occupancy == "open"
    with pytest.raises(AccessError) as caught:
        service.current_session(created.cookie.value)
    assert caught.value.code == "SESSION_REQUIRED"


def test_end_requires_current_controller_and_releases_only_owned_seat(
    access_runtime: AccessRuntime,
) -> None:
    service, _ = access_runtime
    caller_browser = _browser(service)
    agent_browser = _browser(service)
    caller = service.create_session(
        request=_request("caller", "caller-controller"),
        browser_cookie=caller_browser,
        idempotency_key="join-caller-0001",
    )
    service.create_session(
        request=_request("agent", "agent-controller"),
        browser_cookie=agent_browser,
        idempotency_key="join-agent-00001",
    )

    with pytest.raises(AccessError) as stale:
        service.end_session(
            caller.cookie.value,
            controller_id="other-controller",
            controller_epoch=1,
        )
    assert stale.value.code == "STALE_CONTROLLER"

    service.end_session(
        caller.cookie.value,
        controller_id="caller-controller",
        controller_epoch=1,
    )
    room = service.room_status()
    assert room.caller_status.occupancy == "open"
    assert room.agent_status.occupancy == "claimed"
