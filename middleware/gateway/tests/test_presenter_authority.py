"""Durable presenter admission, recovery, and controller authority contracts."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import TypeVar

import pytest

from companion_gateway.access.cookies import SessionCookieCodec
from companion_gateway.presenter.authority import PresenterControllerAuthority
from companion_gateway.presenter.cookies import PresenterCookieCodec, PresenterCookiePolicy
from companion_gateway.presenter.models import PresenterActor, PresenterError, PresenterSettings
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.presenter.service import (
    CreatedPresenterSession,
    PresenterAdmissionPort,
    PresenterService,
)
from companion_gateway.runtime.documents import (
    Document,
    DocumentBackend,
    DocumentTransaction,
    InMemoryDocumentBackend,
)

NOW = datetime(2026, 8, 29, 12, 0, tzinfo=UTC)
SIGNING_KEY = b"p" * 32
T = TypeVar("T")


class MutableAdmission(PresenterAdmissionPort):
    def __init__(self, *, admitted: bool) -> None:
        self.admitted = admitted

    def require_admitted(self) -> None:
        if not self.admitted:
            raise PresenterError(
                403,
                "PRESENTER_ADMISSION_REQUIRED",
                "Presenter access is not authorized.",
            )


class _FailingTransaction:
    def __init__(self, delegate: DocumentTransaction) -> None:
        self._delegate = delegate
        self._sets = 0

    def get(self, path: str) -> Document | None:
        return self._delegate.get(path)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        self._sets += 1
        self._delegate.set(path, value, merge=merge)
        if self._sets == 3:
            raise RuntimeError("injected commit failure")

    def delete(self, path: str) -> None:
        self._delegate.delete(path)


class FailingCreateBackend:
    """Inject a failure after staged writes to prove transaction rollback."""

    def __init__(self) -> None:
        self.delegate = InMemoryDocumentBackend()

    def get(self, path: str) -> Document | None:
        return self.delegate.get(path)

    def list_collection(self, path: str, *, limit: int) -> list[Document]:
        return self.delegate.list_collection(path, limit=limit)

    def set(self, path: str, value: Document, *, merge: bool = False) -> None:
        self.delegate.set(path, value, merge=merge)

    def delete(self, path: str) -> None:
        self.delegate.delete(path)

    def run_transaction(self, operation: Callable[[DocumentTransaction], T]) -> T:
        return self.delegate.run_transaction(lambda transaction: operation(_FailingTransaction(transaction)))


def _service(
    *,
    backend: DocumentBackend | None = None,
    admission: PresenterAdmissionPort | None = None,
) -> tuple[PresenterService, InMemoryDocumentBackend | FailingCreateBackend, MutableAdmission]:
    actual_backend = backend or InMemoryDocumentBackend()
    actual_admission = admission or MutableAdmission(admitted=True)
    service = PresenterService(
        settings=PresenterSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(actual_backend, namespace="demo"),
        cookie_codec=PresenterCookieCodec(SIGNING_KEY),
        cookie_policy=PresenterCookiePolicy(),
        admission=actual_admission,
        clock=lambda: NOW,
    )
    assert isinstance(actual_backend, (InMemoryDocumentBackend, FailingCreateBackend))
    assert isinstance(actual_admission, MutableAdmission)
    return service, actual_backend, actual_admission


def _browser(service: PresenterService) -> str:
    issued = service.prime_browser_cookie(None).cookie
    assert issued is not None
    return issued.value


def _create(
    service: PresenterService,
    browser: str,
    controller: str = "presenter-tab-one",
) -> CreatedPresenterSession:
    return service.create_session(browser, controller_id=controller)


def test_presenter_admission_is_deny_by_default_and_rechecked_after_issue() -> None:
    service = PresenterService(
        settings=PresenterSettings(
            namespace="demo",
            tenant_slug="gecx",
            room_slug="main-room",
            runtime_revision=3,
        ),
        repository=PresenterRepository(InMemoryDocumentBackend(), namespace="demo"),
        cookie_codec=PresenterCookieCodec(SIGNING_KEY),
        cookie_policy=PresenterCookiePolicy(),
        clock=lambda: NOW,
    )
    with pytest.raises(PresenterError) as denied:
        service.prime_browser_cookie(None)
    assert denied.value.status_code == 403
    assert denied.value.code == "PRESENTER_ADMISSION_REQUIRED"

    service, _, admission = _service()
    browser = _browser(service)
    created = _create(service, browser)
    admission.admitted = False
    with pytest.raises(PresenterError) as revoked:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert revoked.value.code == "PRESENTER_ADMISSION_REQUIRED"


def test_session_is_durable_recoverable_only_by_same_browser_and_stores_no_raw_tokens() -> None:
    service, backend, _ = _service()
    assert isinstance(backend, InMemoryDocumentBackend)
    owner = _browser(service)
    stranger = _browser(service)
    created = _create(service, owner)
    replay = _create(service, owner)

    recovered = service.recover_session(owner)
    assert replay.session.id == created.session.id
    assert replay.cookie.value == created.cookie.value
    assert recovered.session.id == created.session.id
    assert recovered.cookie.value == created.cookie.value
    with pytest.raises(PresenterError) as denied:
        service.recover_session(stranger)
    assert denied.value.status_code == 404
    assert denied.value.code == "PRESENTER_SESSION_REQUIRED"

    browser = service.cookie_codec.decode_browser(owner, now=NOW)
    session = service.cookie_codec.decode_session(created.cookie.value, now=NOW)
    stored = repr(backend.dump())
    assert service.cookie_codec.encode_token(browser.token) not in stored
    assert service.cookie_codec.encode_token(session.token) not in stored
    assert owner not in stored
    assert created.cookie.value not in stored


def test_presenter_authority_rejects_paired_session_cookie() -> None:
    service, _, _ = _service()
    paired = SessionCookieCodec(SIGNING_KEY)
    browser = paired.issue_browser(now=NOW, lifetime=timedelta(days=1)).decoded
    paired_session = paired.issue_session(
        session_id="participant-session-12345678",
        browser_token=browser.token,
        expires_at=NOW + timedelta(hours=1),
    )

    with pytest.raises(PresenterError) as denied:
        service.require_controller(
            paired_session.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert denied.value.code == "PRESENTER_SESSION_EXPIRED"


def test_controller_renews_takeover_fences_stale_epoch_and_expiry_fences_authority() -> None:
    service, _, _ = _service()
    created = _create(service, _browser(service))

    service.clock = lambda: NOW + timedelta(seconds=10)
    renewed = service.claim_controller(
        created.cookie.value,
        controller_id="presenter-tab-one",
        take_over=False,
    )
    assert renewed.epoch == 1
    assert renewed.lease_expires_at == NOW + timedelta(seconds=40)

    with pytest.raises(PresenterError) as occupied:
        service.claim_controller(
            created.cookie.value,
            controller_id="presenter-tab-two",
            take_over=False,
        )
    assert occupied.value.code == "PRESENTER_CONTROLLED_ELSEWHERE"

    takeover = service.claim_controller(
        created.cookie.value,
        controller_id="presenter-tab-two",
        take_over=True,
    )
    assert takeover.epoch == 2
    with pytest.raises(PresenterError) as stale:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert stale.value.code == "STALE_PRESENTER_CONTROLLER"

    service.clock = lambda: NOW + timedelta(seconds=40)
    with pytest.raises(PresenterError) as expired:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-two",
            controller_epoch=2,
        )
    assert expired.value.code == "STALE_PRESENTER_CONTROLLER"

    reclaimed = service.claim_controller(
        created.cookie.value,
        controller_id="presenter-tab-two",
        take_over=False,
    )
    assert reclaimed.epoch == 3


def test_expired_presenter_session_can_restart_from_its_still_valid_browser() -> None:
    service, _, _ = _service()
    browser = _browser(service)
    created = _create(service, browser)
    service.clock = lambda: NOW + timedelta(days=1)

    with pytest.raises(PresenterError) as expired:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert expired.value.code == "PRESENTER_SESSION_EXPIRED"

    restarted = _create(service, browser)
    assert restarted.session.id == created.session.id
    assert restarted.session.created_at == NOW + timedelta(days=1)
    assert restarted.session.expires_at == NOW + timedelta(days=2)
    assert restarted.controller.epoch == 2
    assert restarted.cookie.value != created.cookie.value
    assert (
        service.require_controller(
            restarted.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=2,
        ).presenter_session_id
        == restarted.session.id
    )
    with pytest.raises(PresenterError) as still_expired:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert still_expired.value.code == "PRESENTER_SESSION_EXPIRED"
    with pytest.raises(PresenterError) as stale_epoch:
        service.require_controller(
            restarted.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert stale_epoch.value.code == "STALE_PRESENTER_CONTROLLER"


def test_concurrent_expired_session_restart_commits_one_exact_state() -> None:
    service, backend, _ = _service()
    assert isinstance(backend, InMemoryDocumentBackend)
    browser = _browser(service)
    created = _create(service, browser)
    service.clock = lambda: NOW + timedelta(days=1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        restarted = list(pool.map(lambda _: _create(service, browser), range(2)))

    assert {result.session.id for result in restarted} == {created.session.id}
    assert {result.cookie.value for result in restarted} == {restarted[0].cookie.value}
    assert {result.controller.epoch for result in restarted} == {2}
    assert restarted[0].session.created_at == NOW + timedelta(days=1)
    assert set(backend.dump()) == {
        service.repository.session_path(created.session.id),
        service.repository.controller_path(created.session.id),
        service.repository.browser_claim_path(created.session.browser_claim_digest),
    }


def test_presenter_authority_returns_narrow_actor_and_rechecks_revocation() -> None:
    service, _, _ = _service()
    browser = _browser(service)
    created = _create(service, browser)
    authority = PresenterControllerAuthority(
        service=service,
        session_cookie=created.cookie.value,
        controller_id="presenter-tab-one",
        controller_epoch=1,
    )

    actor = authority.require_actor()
    assert isinstance(actor, PresenterActor)
    assert actor.presenter_session_id == created.session.id
    assert actor.controller_id == "presenter-tab-one"
    assert actor.controller_epoch == 1
    assert actor.room_slug == "main-room"
    assert not hasattr(actor, "role")

    service.revoke_session(
        created.cookie.value,
        controller_id="presenter-tab-one",
        controller_epoch=1,
    )
    with pytest.raises(PresenterError) as revoked:
        authority.require_actor()
    assert revoked.value.code == "PRESENTER_SESSION_REQUIRED"
    with pytest.raises(PresenterError) as cannot_restart:
        _create(service, browser)
    assert cannot_restart.value.code == "PRESENTER_SESSION_REQUIRED"


def test_corrupt_persisted_session_and_controller_fail_closed() -> None:
    service, backend, _ = _service()
    assert isinstance(backend, InMemoryDocumentBackend)
    browser = _browser(service)
    created = _create(service, browser)
    session_path = service.repository.session_path(created.session.id)
    original_session = backend.get(session_path)
    assert original_session is not None

    backend.set(session_path, {**original_session, "token_digest": "raw-secret"})
    with pytest.raises(PresenterError) as corrupt_session:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert corrupt_session.value.status_code == 503
    assert corrupt_session.value.code == "PRESENTER_STATE_UNAVAILABLE"
    with pytest.raises(PresenterError) as no_corrupt_restart:
        _create(service, browser)
    assert no_corrupt_restart.value.code == "PRESENTER_STATE_UNAVAILABLE"

    backend.set(session_path, original_session)
    controller_path = service.repository.controller_path(created.session.id)
    controller = backend.get(controller_path)
    assert controller is not None
    backend.set(controller_path, {**controller, "epoch": "1"})
    with pytest.raises(PresenterError) as corrupt_controller:
        service.require_controller(
            created.cookie.value,
            controller_id="presenter-tab-one",
            controller_epoch=1,
        )
    assert corrupt_controller.value.code == "PRESENTER_STATE_UNAVAILABLE"


def test_same_browser_controller_race_has_one_winner_and_one_explicit_conflict() -> None:
    service, _, _ = _service()
    browser = _browser(service)

    def create(controller_id: str) -> str:
        try:
            _create(service, browser, controller_id)
        except PresenterError as error:
            return error.code
        return "CREATED"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(create, ["presenter-tab-one", "presenter-tab-two"]))

    assert sorted(results) == ["CREATED", "PRESENTER_CONTROLLED_ELSEWHERE"]


def test_failed_multi_document_create_rolls_back_every_presenter_record() -> None:
    failing_backend = FailingCreateBackend()
    service, backend, _ = _service(backend=failing_backend)
    assert isinstance(backend, FailingCreateBackend)
    browser = _browser(service)

    with pytest.raises(RuntimeError, match="injected commit failure"):
        _create(service, browser)

    assert backend.delegate.dump() == {}
