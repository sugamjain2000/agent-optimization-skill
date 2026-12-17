"""Application service for admitted standalone presenter sessions."""

from __future__ import annotations

import hashlib
import hmac
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from companion_gateway.presenter.cookies import (
    DecodedPresenterBrowserCookie,
    DecodedPresenterSessionCookie,
    IssuedPresenterBrowserCookie,
    IssuedPresenterSessionCookie,
    PresenterCookieCodec,
    PresenterCookiePolicy,
)
from companion_gateway.presenter.models import (
    PresenterActor,
    PresenterControllerLease,
    PresenterError,
    PresenterSessionRecord,
    PresenterSettings,
)
from companion_gateway.presenter.repository import PresenterRepository, PresenterState
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    RateLimitExceeded,
    RateLimitUnavailable,
)

Clock = Callable[[], datetime]
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")


class PresenterAdmissionPort(Protocol):
    """Request-scoped deployment admission, verified outside browser input."""

    def require_admitted(self) -> None: ...


class DenyPresenterAdmission:
    """Safe default until protected presenter admission is composed."""

    def require_admitted(self) -> None:
        raise PresenterError(
            403,
            "PRESENTER_ADMISSION_REQUIRED",
            "Presenter access is not authorized.",
        )


class LocalPresenterAdmission:
    """Admits the presenter when only this machine's browser reaches the gateway."""

    def require_admitted(self) -> None:
        return None


@dataclass(frozen=True, slots=True)
class PrimedPresenterBrowser:
    browser: DecodedPresenterBrowserCookie
    cookie: IssuedPresenterBrowserCookie | None


@dataclass(frozen=True, slots=True)
class CreatedPresenterSession:
    session: PresenterSessionRecord
    controller: PresenterControllerLease
    cookie: IssuedPresenterSessionCookie


class PresenterService:
    def __init__(
        self,
        *,
        settings: PresenterSettings,
        repository: PresenterRepository,
        cookie_codec: PresenterCookieCodec,
        cookie_policy: PresenterCookiePolicy,
        admission: PresenterAdmissionPort | None = None,
        rate_fence: OrdinaryMutationRateFence | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.cookie_codec = cookie_codec
        self.cookie_policy = cookie_policy
        self.admission = admission or DenyPresenterAdmission()
        self.rate_fence = rate_fence
        self.clock: Clock = clock or (lambda: datetime.now(UTC))

    def prime_browser_cookie(self, value: str | None) -> PrimedPresenterBrowser:
        self.admission.require_admitted()
        now = self.clock()
        if value:
            try:
                return PrimedPresenterBrowser(
                    browser=self.cookie_codec.decode_browser(value, now=now),
                    cookie=None,
                )
            except ValueError:
                pass
        issued = self.cookie_codec.issue_browser(
            now=now,
            lifetime=timedelta(seconds=self.settings.browser_cookie_lifetime_seconds),
        )
        return PrimedPresenterBrowser(browser=issued.decoded, cookie=issued)

    def create_session(
        self,
        browser_cookie: str | None,
        *,
        controller_id: str,
    ) -> CreatedPresenterSession:
        self.admission.require_admitted()
        self._validate_id(controller_id, label="presenter controller ID")
        now = self.clock()
        browser = self._decode_browser(browser_cookie, now=now)
        browser_digest = self.cookie_codec.browser_claim_digest(browser.token)
        self._consume_session_rate(browser_digest)
        session_id = self._digest(
            b"presenter-session-id-v1",
            browser_digest.encode("ascii"),
        )
        provisional_cookie = self.cookie_codec.issue_session(
            session_id=session_id,
            browser_token=browser.token,
            expires_at=now + timedelta(seconds=self.settings.session_lifetime_seconds),
        )
        state = self.repository.create_session(
            settings=self.settings,
            session_id=session_id,
            token_digest=provisional_cookie.token_digest,
            browser_claim_digest=browser_digest,
            controller_id=controller_id,
            now=now,
        )
        cookie = self.cookie_codec.issue_session(
            session_id=state.session.id,
            browser_token=browser.token,
            expires_at=state.session.expires_at,
        )
        self._require_matching_token(cookie.token_digest, state.session.token_digest)
        return CreatedPresenterSession(
            session=state.session,
            controller=state.controller,
            cookie=cookie,
        )

    def _consume_session_rate(self, browser_claim_digest: str) -> None:
        if self.rate_fence is None:
            return
        try:
            self.rate_fence.session(
                browser_claim_digest=browser_claim_digest,
                room=(f"{self.settings.namespace}:{self.settings.room_slug}:{self.settings.room_generation}"),
                now=self.clock(),
            )
        except RateLimitExceeded as error:
            raise PresenterError(
                error.status_code,
                error.code,
                error.message,
                retry_after_seconds=error.retry_after_seconds,
            ) from None
        except RateLimitUnavailable as error:
            raise PresenterError(error.status_code, error.code, error.message) from None

    def recover_session(self, browser_cookie: str | None) -> CreatedPresenterSession:
        self.admission.require_admitted()
        now = self.clock()
        browser = self._decode_browser(browser_cookie, now=now)
        state = self.repository.recover(
            settings=self.settings,
            browser_claim_digest=self.cookie_codec.browser_claim_digest(browser.token),
            now=now,
        )
        cookie = self.cookie_codec.issue_session(
            session_id=state.session.id,
            browser_token=browser.token,
            expires_at=state.session.expires_at,
        )
        self._require_matching_token(cookie.token_digest, state.session.token_digest)
        return CreatedPresenterSession(
            session=state.session,
            controller=state.controller,
            cookie=cookie,
        )

    def claim_controller(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        take_over: bool,
    ) -> PresenterControllerLease:
        self.admission.require_admitted()
        self._validate_id(controller_id, label="presenter controller ID")
        now = self.clock()
        session = self._decode_session(session_cookie, now=now)
        return self.repository.claim_controller(
            settings=self.settings,
            session_id=session.session_id,
            token_digest=self.cookie_codec.token_digest(session.token),
            controller_id=controller_id,
            take_over=take_over,
            now=now,
        )

    def require_controller(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> PresenterActor:
        self.admission.require_admitted()
        self._validate_id(controller_id, label="presenter controller ID")
        if controller_epoch < 1:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_CONTROLLER",
                "Presenter controller epoch must be positive.",
            )
        now = self.clock()
        session = self._decode_session(session_cookie, now=now)
        state = self.repository.require_controller(
            settings=self.settings,
            session_id=session.session_id,
            token_digest=self.cookie_codec.token_digest(session.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            now=now,
        )
        return self._actor(state)

    def revoke_session(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> None:
        self.admission.require_admitted()
        self._validate_id(controller_id, label="presenter controller ID")
        if controller_epoch < 1:
            raise PresenterError(
                422,
                "INVALID_PRESENTER_CONTROLLER",
                "Presenter controller epoch must be positive.",
            )
        now = self.clock()
        session = self._decode_session(session_cookie, now=now)
        self.repository.revoke_session(
            settings=self.settings,
            session_id=session.session_id,
            token_digest=self.cookie_codec.token_digest(session.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            now=now,
        )

    def _decode_browser(
        self,
        value: str | None,
        *,
        now: datetime,
    ) -> DecodedPresenterBrowserCookie:
        if not value:
            raise PresenterError(
                400,
                "PRESENTER_COOKIES_REQUIRED",
                "Enable first-party cookies and try again.",
            )
        try:
            return self.cookie_codec.decode_browser(value, now=now)
        except ValueError as error:
            raise PresenterError(
                400,
                "PRESENTER_COOKIES_REQUIRED",
                "Enable first-party cookies and try again.",
            ) from error

    def _decode_session(
        self,
        value: str | None,
        *,
        now: datetime,
    ) -> DecodedPresenterSessionCookie:
        if not value:
            raise PresenterError(
                404,
                "PRESENTER_SESSION_REQUIRED",
                "Start or recover an authorized presenter session.",
            )
        try:
            return self.cookie_codec.decode_session(value, now=now)
        except ValueError as error:
            raise PresenterError(
                401,
                "PRESENTER_SESSION_EXPIRED",
                "This presenter session has ended.",
            ) from error

    def _digest(self, context: bytes, value: bytes) -> str:
        return hmac.new(self.cookie_codec.derive_key(context), value, hashlib.sha256).hexdigest()

    @staticmethod
    def _validate_id(value: str, *, label: str) -> None:
        if _SAFE_ID.fullmatch(value) is None:
            raise PresenterError(422, "INVALID_IDENTIFIER", f"Invalid {label}.")

    @staticmethod
    def _require_matching_token(actual: str, expected: str) -> None:
        if not hmac.compare_digest(actual, expected):
            raise PresenterError(
                503,
                "PRESENTER_STATE_UNAVAILABLE",
                "Presenter authority is temporarily unavailable.",
            )

    @staticmethod
    def _actor(state: PresenterState) -> PresenterActor:
        return PresenterActor(
            presenter_session_id=state.session.id,
            controller_id=state.controller.controller_id,
            controller_epoch=state.controller.epoch,
            tenant_slug=state.session.tenant_slug,
            room_slug=state.session.room_slug,
            room_generation=state.session.room_generation,
            runtime_revision=state.session.runtime_revision,
            session_expires_at=state.session.expires_at,
            controller_lease_expires_at=state.controller.lease_expires_at,
        )
