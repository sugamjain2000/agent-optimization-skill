"""Application service for one-room browser entry and tab authority."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from companion_gateway.access.cookies import (
    CookiePolicy,
    DecodedBrowserCookie,
    DecodedSessionCookie,
    IssuedBrowserCookie,
    IssuedSessionCookie,
    SessionCookieCodec,
)
from companion_gateway.access.errors import AccessError
from companion_gateway.access.models import (
    AccessSettings,
    ControllerLease,
    ControllerStateResponse,
    PublicAccessResponse,
    PublicRoomResponse,
    PublicRoomsResponse,
    SessionCreateRequest,
    SessionRecord,
    SessionResponse,
    SessionRoomResponse,
)
from companion_gateway.access.repository import (
    AccessRepository,
    AccessRoomPair,
    PairedCallBinding,
    SessionState,
)
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    RateLimitExceeded,
    RateLimitUnavailable,
)

Clock = Callable[[], datetime]
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_TOKEN_DIGEST = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class PrimedBrowser:
    browser: DecodedBrowserCookie
    cookie: IssuedBrowserCookie | None


@dataclass(frozen=True, slots=True)
class CreatedSession:
    session: SessionRecord
    cookie: IssuedSessionCookie
    response: SessionResponse


class AccessService:
    def __init__(
        self,
        *,
        settings: AccessSettings,
        repository: AccessRepository,
        cookie_codec: SessionCookieCodec,
        cookie_policy: CookiePolicy,
        rate_fence: OrdinaryMutationRateFence | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        self.repository = repository
        self.cookie_codec = cookie_codec
        self.cookie_policy = cookie_policy
        self.rate_fence = rate_fence
        self.clock: Clock = clock or (lambda: datetime.now(UTC))

    def prime_browser_cookie(self, value: str | None) -> PrimedBrowser:
        if value:
            try:
                return PrimedBrowser(
                    browser=self.cookie_codec.decode_browser(value, now=self.clock()),
                    cookie=None,
                )
            except ValueError:
                pass
        issued = self.cookie_codec.issue_browser(
            now=self.clock(),
            lifetime=timedelta(seconds=self.settings.browser_cookie_lifetime_seconds),
        )
        return PrimedBrowser(browser=issued.decoded, cookie=issued)

    def create_session(
        self,
        *,
        request: SessionCreateRequest,
        browser_cookie: str | None,
        idempotency_key: str,
        user_email: str | None = None,
        tenant_role: str | None = None,
    ) -> CreatedSession:
        if tenant_role == "caller" and request.role == "agent":
            raise AccessError(
                403,
                "TENANT_ROLE_FORBIDDEN",
                "Caller role cannot claim the Agent seat.",
            )
        browser = self._decode_browser(browser_cookie)
        self._require_fixed_room(request.tenant_slug, request.instance_slug)
        self._validate_id(idempotency_key, label="idempotency key")
        browser_digest = self.cookie_codec.browser_claim_digest(browser.token)
        self._consume_session_rate(browser_digest)
        operation_digest = self._digest(
            b"session-create-operation-v1",
            idempotency_key.encode("utf-8"),
        )
        request_digest = self._digest(
            b"session-create-request-v1",
            json.dumps(
                {
                    "tenant": self.settings.tenant_slug,
                    "room": self.settings.room_slug,
                    "role": request.role,
                    "controller": request.controller_id,
                },
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8"),
        )
        session_id = self._digest(
            b"session-id-v1",
            f"{browser_digest}:{operation_digest}".encode("ascii"),
        )
        expires_at = self.clock() + timedelta(seconds=self.settings.session_lifetime_seconds)
        participant_cookie = self.cookie_codec.issue_session(
            session_id=session_id,
            browser_token=browser.token,
            expires_at=expires_at,
        )
        state = self.repository.claim_role(
            settings=self.settings,
            role=request.role,
            session_id=session_id,
            token_digest=participant_cookie.token_digest,
            browser_claim_digest=browser_digest,
            controller_id=request.controller_id,
            operation_digest=operation_digest,
            request_digest=request_digest,
            now=self.clock(),
            user_email=user_email,
            tenant_role=tenant_role,
        )
        # An idempotent replay uses the persisted expiry rather than extending
        # the credential simply because the browser retried its POST.
        participant_cookie = self.cookie_codec.issue_session(
            session_id=state.session.id,
            browser_token=browser.token,
            expires_at=state.session.expires_at,
        )
        if not hmac.compare_digest(participant_cookie.token_digest, state.session.token_digest):
            raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.")
        return CreatedSession(
            session=state.session,
            cookie=participant_cookie,
            response=self._session_response(
                state,
                requested_controller_id=request.controller_id,
            ),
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
            raise AccessError(
                error.status_code,
                error.code,
                error.message,
                retry_after_seconds=error.retry_after_seconds,
            ) from None
        except RateLimitUnavailable as error:
            raise AccessError(error.status_code, error.code, error.message) from None

    def recover_session(self, browser_cookie: str | None) -> CreatedSession:
        browser = self._decode_browser(browser_cookie)
        state = self.repository.recover(
            settings=self.settings,
            browser_claim_digest=self.cookie_codec.browser_claim_digest(browser.token),
            now=self.clock(),
        )
        if state is None:
            raise AccessError(404, "SESSION_REQUIRED", "Join the room to start a session.")
        participant_cookie = self.cookie_codec.issue_session(
            session_id=state.session.id,
            browser_token=browser.token,
            expires_at=state.session.expires_at,
        )
        if not hmac.compare_digest(participant_cookie.token_digest, state.session.token_digest):
            raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.")
        return CreatedSession(
            session=state.session,
            cookie=participant_cookie,
            response=self._session_response(state, requested_controller_id=None),
        )

    def current_session(
        self,
        session_cookie: str | None,
        *,
        controller_id: str | None = None,
    ) -> SessionResponse:
        state = self._resolve_session(session_cookie)
        return self._session_response(state, requested_controller_id=controller_id)

    def claim_controller(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        take_over: bool,
    ) -> ControllerLease:
        self._validate_id(controller_id, label="controller ID")
        decoded = self._decode_session(session_cookie)
        return self.repository.claim_controller(
            settings=self.settings,
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            take_over=take_over,
            now=self.clock(),
        )

    def require_controller(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str | None = None,
    ) -> SessionState:
        self._validate_id(controller_id, label="controller ID")
        if controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        if conversation_id is not None:
            self._validate_id(conversation_id, label="conversation ID")
        decoded = self._decode_session(session_cookie)
        return self.repository.require_controller(
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=conversation_id,
            now=self.clock(),
        )

    def require_continuous_controller(
        self,
        *,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> SessionState:
        """Recheck a signed admission proof against current durable authority.

        The caller supplies only the session identity and token digest obtained
        from an already verified signed cookie. No browser input reaches this
        continuation seam directly.
        """

        self._validate_id(session_id, label="session ID")
        self._validate_id(controller_id, label="controller ID")
        self._validate_id(conversation_id, label="conversation ID")
        if _TOKEN_DIGEST.fullmatch(token_digest) is None or controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller authority is invalid.")
        now = self.clock()
        try:
            return self.repository.require_controller(
                session_id=session_id,
                token_digest=token_digest,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=conversation_id,
                now=now,
            )
        except AccessError as error:
            if error.code not in {
                "STALE_CONTROLLER",
                "CALL_ACCESS_DENIED",
                "SESSION_REQUIRED",
                "SESSION_EXPIRED",
            }:
                raise
        try:
            current = self.repository.resolve(
                settings=self.settings,
                session_id=session_id,
                token_digest=token_digest,
                now=now,
            )
        except AccessError:
            current = None
        if current is None or current.session.active_call_id != conversation_id:
            raise AccessError(
                409,
                "MEDIA_AUTHORITY_REVOKED",
                "This media connection is no longer authorized.",
            )
        lease = current.controller
        if lease.controller_id is None:
            raise AccessError(
                409,
                "MEDIA_AUTHORITY_REVOKED",
                "This media connection is no longer authorized.",
            )
        if lease.controller_id != controller_id or lease.epoch != controller_epoch:
            raise AccessError(
                409,
                "CONTROLLER_TAKEN_OVER",
                "This media connection is no longer authorized.",
            )
        if lease.lease_expires_at <= now:
            raise AccessError(
                409,
                "CONTROLLER_LEASE_EXPIRED",
                "This media connection is no longer authorized.",
            )
        return current

    def require_room_pair(
        self,
        *,
        caller_session_id: str,
        caller_room_slug: str,
        caller_room_generation: int,
        caller_controller_id: str,
        caller_controller_epoch: int,
    ) -> AccessRoomPair:
        """Recheck an authenticated Caller proof against both live room seats."""

        self._validate_id(caller_session_id, label="session ID")
        self._validate_id(caller_controller_id, label="controller ID")
        if caller_controller_epoch < 1 or caller_room_generation < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller authority is invalid.")
        return self.repository.require_room_pair(
            settings=self.settings,
            caller_session_id=caller_session_id,
            caller_room_slug=caller_room_slug,
            caller_room_generation=caller_room_generation,
            caller_controller_id=caller_controller_id,
            caller_controller_epoch=caller_controller_epoch,
            now=self.clock(),
        )

    def release_controller(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> ControllerLease:
        self._validate_id(controller_id, label="controller ID")
        if controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        decoded = self._decode_session(session_cookie)
        return self.repository.release_controller(
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            now=self.clock(),
        )

    def bind_active_call(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> SessionRecord:
        """Bind one session only after an external routed-call decision.

        This is intentionally not an HTTP route and is insufficient to create
        a paired call. R3B call routing must atomically bind both assigned
        seats to one call; it must not invoke this method twice as a substitute.
        The narrow seam exists so the accepted stream authority can enforce a
        persisted call binding before that paired transaction lands.
        """

        self._validate_id(controller_id, label="controller ID")
        self._validate_id(conversation_id, label="conversation ID")
        if controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        decoded = self._decode_session(session_cookie)
        return self.repository.bind_active_call(
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=conversation_id,
            now=self.clock(),
        )

    def bind_paired_call(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> PairedCallBinding:
        """Bind both configured seats using only Agent browser authority."""

        self._validate_id(controller_id, label="controller ID")
        self._validate_id(conversation_id, label="conversation ID")
        if controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        decoded = self._decode_session(session_cookie)
        return self.repository.bind_paired_call(
            settings=self.settings,
            actor_session_id=decoded.session_id,
            actor_token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=conversation_id,
            now=self.clock(),
        )

    def unbind_paired_call(self, conversation_id: str) -> bool:
        """Internal cleanup seam fenced to one exact paired call binding."""

        self._validate_id(conversation_id, label="conversation ID")
        return self.repository.unbind_paired_call(
            settings=self.settings,
            conversation_id=conversation_id,
            now=self.clock(),
        )

    def end_session(
        self,
        session_cookie: str | None,
        *,
        controller_id: str,
        controller_epoch: int,
    ) -> None:
        self._validate_id(controller_id, label="controller ID")
        if controller_epoch < 1:
            raise AccessError(422, "INVALID_CONTROLLER", "Controller epoch must be positive.")
        decoded = self._decode_session(session_cookie)
        self.repository.end_session(
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            now=self.clock(),
        )

    def room_status(self) -> PublicAccessResponse:
        snapshot = self.repository.room_snapshot(settings=self.settings, now=self.clock())
        return PublicAccessResponse(
            tenant_slug=self.settings.tenant_slug,
            room_slug=self.settings.room_slug,
            runtime_revision=self.settings.runtime_revision,
            caller_status=snapshot.caller_status,
            agent_status=snapshot.agent_status,
        )

    def public_access(self, tenant_slug: str) -> PublicAccessResponse:
        if tenant_slug != self.settings.tenant_slug:
            raise AccessError(404, "ROOM_NOT_FOUND", "Room not found.")
        return self.room_status()

    def public_rooms(self, tenant_slug: str) -> PublicRoomsResponse:
        status = self.public_access(tenant_slug)
        return PublicRoomsResponse(
            instances=[
                PublicRoomResponse(
                    slug=status.room_slug,
                    generation=self.settings.room_generation,
                    caller_status=status.caller_status,
                    agent_status=status.agent_status,
                )
            ]
        )

    def _resolve_session(self, value: str | None) -> SessionState:
        decoded = self._decode_session(value)
        state = self.repository.resolve(
            settings=self.settings,
            session_id=decoded.session_id,
            token_digest=self.cookie_codec.token_digest(decoded.token),
            now=self.clock(),
        )
        if state is None:
            raise AccessError(404, "SESSION_REQUIRED", "Join the room to start a session.")
        return state

    def _decode_browser(self, value: str | None) -> DecodedBrowserCookie:
        if not value:
            raise AccessError(400, "COOKIES_REQUIRED", "Enable first-party cookies and try again.")
        try:
            return self.cookie_codec.decode_browser(value, now=self.clock())
        except ValueError as error:
            raise AccessError(
                400,
                "COOKIES_REQUIRED",
                "Enable first-party cookies and try again.",
            ) from error

    def _decode_session(self, value: str | None) -> DecodedSessionCookie:
        if not value:
            raise AccessError(404, "SESSION_REQUIRED", "Join the room to start a session.")
        try:
            return self.cookie_codec.decode_session(value, now=self.clock())
        except ValueError as error:
            raise AccessError(401, "SESSION_EXPIRED", "This participant session has ended.") from error

    def _require_fixed_room(self, tenant_slug: str, room_slug: str) -> None:
        if tenant_slug != self.settings.tenant_slug or room_slug != self.settings.room_slug:
            raise AccessError(404, "ROOM_NOT_FOUND", "Room not found.")

    def _digest(self, context: bytes, value: bytes) -> str:
        return hmac.new(self.cookie_codec.derive_key(context), value, hashlib.sha256).hexdigest()

    @staticmethod
    def _validate_id(value: str, *, label: str) -> None:
        if _SAFE_ID.fullmatch(value) is None:
            raise AccessError(422, "INVALID_IDENTIFIER", f"Invalid {label}.")

    def _session_response(
        self,
        state: SessionState,
        *,
        requested_controller_id: str | None,
    ) -> SessionResponse:
        return SessionResponse(
            tenant_slug=self.settings.tenant_slug,
            role=state.session.role,
            instance=SessionRoomResponse(
                slug=state.room.slug,
                generation=state.room.generation,
                caller_claimed=state.room.caller_session_id is not None,
                agent_claimed=state.room.agent_session_id is not None,
            ),
            runtime_revision=state.session.runtime_revision,
            active_call_id=state.session.active_call_id,
            controller=ControllerStateResponse(
                controlled_by_this_tab=(
                    requested_controller_id is not None
                    and state.controller.controller_id == requested_controller_id
                    and state.controller.lease_expires_at > self.clock()
                ),
                epoch=state.controller.epoch,
                lease_expires_at=state.controller.lease_expires_at,
            ),
        )
