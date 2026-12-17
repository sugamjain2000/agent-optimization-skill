"""Transactional durable state for standalone presenter authority."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from companion_gateway.calls.models import CallRecord, RoomLifecycleRecord
from companion_gateway.presenter.models import (
    PresenterActor,
    PresenterBrowserClaimRecord,
    PresenterControllerLease,
    PresenterError,
    PresenterSessionRecord,
    PresenterSettings,
)
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction

ModelT = TypeVar("ModelT", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class PresenterState:
    session: PresenterSessionRecord
    controller: PresenterControllerLease


class PresenterRepository:
    """Store presenter identity and controller fencing in one transaction domain."""

    def __init__(self, backend: DocumentBackend, *, namespace: str) -> None:
        self.backend = backend
        self._root = f"namespaces/{namespace}"

    @property
    def root_path(self) -> str:
        return self._root

    def session_path(self, session_id: str) -> str:
        return f"{self._root}/presenterSessions/{session_id}"

    def controller_path(self, session_id: str) -> str:
        return f"{self._root}/presenterControllers/{session_id}"

    def browser_claim_path(self, browser_claim_digest: str) -> str:
        return f"{self._root}/presenterBrowserClaims/{browser_claim_digest}"

    def create_session(
        self,
        *,
        settings: PresenterSettings,
        session_id: str,
        token_digest: str,
        browser_claim_digest: str,
        controller_id: str,
        now: datetime,
    ) -> PresenterState:
        """Create once for a browser; concurrent tabs cannot silently take over."""

        def create(transaction: DocumentTransaction) -> PresenterState:
            next_controller_epoch = 1
            replace_expired = False
            claim_value = transaction.get(self.browser_claim_path(browser_claim_digest))
            target_session_value = transaction.get(self.session_path(session_id))
            target_controller_value = transaction.get(self.controller_path(session_id))

            if claim_value is not None:
                claim = self._parse(PresenterBrowserClaimRecord, claim_value)
                if claim.session_id != session_id:
                    raise self._state_unavailable()
                session = self._required_parse(PresenterSessionRecord, target_session_value)
                controller = self._required_parse(PresenterControllerLease, target_controller_value)
                self._require_session_binding(
                    settings,
                    session,
                    claim,
                    token_digest=token_digest,
                    browser_claim_digest=browser_claim_digest,
                )
                if controller.session_id != session.id:
                    raise self._state_unavailable()
                if session.expires_at > now:
                    if controller.controller_id != controller_id:
                        raise PresenterError(
                            409,
                            "PRESENTER_CONTROLLED_ELSEWHERE",
                            "This presenter session is already controlled by another tab.",
                        )
                    return PresenterState(session=session, controller=controller)
                replace_expired = True
                next_controller_epoch = controller.epoch + 1

            if target_session_value is not None and not replace_expired:
                existing = self._parse(PresenterSessionRecord, target_session_value)
                if existing.revoked_at is not None:
                    raise self._session_required()
                # A session without its browser claim is corrupt. Never repair
                # ownership from caller-controlled request material.
                raise self._state_unavailable()

            expires_at = now + timedelta(seconds=settings.session_lifetime_seconds)
            session = PresenterSessionRecord(
                id=session_id,
                token_digest=token_digest,
                browser_claim_digest=browser_claim_digest,
                tenant_slug=settings.tenant_slug,
                room_slug=settings.room_slug,
                room_generation=settings.room_generation,
                runtime_revision=settings.runtime_revision,
                created_at=now,
                expires_at=expires_at,
            )
            controller = PresenterControllerLease(
                session_id=session_id,
                controller_id=controller_id,
                epoch=next_controller_epoch,
                lease_expires_at=now + timedelta(seconds=settings.controller_lease_seconds),
            )
            claim = PresenterBrowserClaimRecord(session_id=session_id)
            transaction.set(self.session_path(session_id), session.model_dump(mode="python"))
            transaction.set(self.controller_path(session_id), controller.model_dump(mode="python"))
            transaction.set(
                self.browser_claim_path(browser_claim_digest),
                claim.model_dump(mode="python"),
            )
            return PresenterState(session=session, controller=controller)

        return self.backend.run_transaction(create)

    def recover(
        self,
        *,
        settings: PresenterSettings,
        browser_claim_digest: str,
        now: datetime,
    ) -> PresenterState:
        def recover(transaction: DocumentTransaction) -> PresenterState:
            claim_value = transaction.get(self.browser_claim_path(browser_claim_digest))
            if claim_value is None:
                raise self._session_required()
            claim = self._parse(PresenterBrowserClaimRecord, claim_value)
            session_value = transaction.get(self.session_path(claim.session_id))
            controller_value = transaction.get(self.controller_path(claim.session_id))
            session = self._required_parse(PresenterSessionRecord, session_value)
            controller = self._required_parse(PresenterControllerLease, controller_value)
            self._require_live_session(
                settings,
                session,
                claim,
                token_digest=None,
                browser_claim_digest=browser_claim_digest,
                now=now,
            )
            if controller.session_id != session.id:
                raise self._state_unavailable()
            return PresenterState(session=session, controller=controller)

        return self.backend.run_transaction(recover)

    def claim_controller(
        self,
        *,
        settings: PresenterSettings,
        session_id: str,
        token_digest: str,
        controller_id: str,
        take_over: bool,
        now: datetime,
    ) -> PresenterControllerLease:
        def claim_controller(transaction: DocumentTransaction) -> PresenterControllerLease:
            session, browser_claim, current = self._read_authority_state(
                transaction,
                session_id=session_id,
            )
            self._require_live_session(
                settings,
                session,
                browser_claim,
                token_digest=token_digest,
                browser_claim_digest=session.browser_claim_digest,
                now=now,
            )
            if current.session_id != session.id:
                raise self._state_unavailable()
            if current.controller_id != controller_id and not take_over:
                raise PresenterError(
                    409,
                    "PRESENTER_CONTROLLED_ELSEWHERE",
                    "This presenter session is already controlled by another tab.",
                )
            same_live_controller = current.controller_id == controller_id and current.lease_expires_at > now
            lease = PresenterControllerLease(
                session_id=session.id,
                controller_id=controller_id,
                epoch=current.epoch if same_live_controller else current.epoch + 1,
                lease_expires_at=now + timedelta(seconds=settings.controller_lease_seconds),
            )
            transaction.set(self.controller_path(session.id), lease.model_dump(mode="python"))
            return lease

        return self.backend.run_transaction(claim_controller)

    def require_controller(
        self,
        *,
        settings: PresenterSettings,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
    ) -> PresenterState:
        def require(transaction: DocumentTransaction) -> PresenterState:
            session, browser_claim, controller = self._read_authority_state(
                transaction,
                session_id=session_id,
            )
            self._require_live_session(
                settings,
                session,
                browser_claim,
                token_digest=token_digest,
                browser_claim_digest=session.browser_claim_digest,
                now=now,
            )
            if (
                controller.session_id != session.id
                or controller.controller_id != controller_id
                or controller.epoch != controller_epoch
                or controller.lease_expires_at <= now
            ):
                raise PresenterError(
                    409,
                    "STALE_PRESENTER_CONTROLLER",
                    "This tab no longer controls the presenter session.",
                )
            return PresenterState(session=session, controller=controller)

        return self.backend.run_transaction(require)

    def require_actor_in_transaction(
        self,
        transaction: DocumentTransaction,
        *,
        actor: PresenterActor,
        now: datetime,
    ) -> None:
        """Recheck a trusted actor in the transaction that claims call capacity."""

        session, browser_claim, controller = self._read_authority_state(
            transaction,
            session_id=actor.presenter_session_id,
        )
        if (
            session.revoked_at is not None
            or session.expires_at <= now
            or browser_claim.session_id != session.id
            or controller.session_id != session.id
            or controller.controller_id != actor.controller_id
            or controller.epoch != actor.controller_epoch
            or controller.lease_expires_at <= now
            or controller.lease_expires_at < actor.controller_lease_expires_at
            or session.tenant_slug != actor.tenant_slug
            or session.room_slug != actor.room_slug
            or session.room_generation != actor.room_generation
            or session.runtime_revision != actor.runtime_revision
            or session.expires_at != actor.session_expires_at
        ):
            if (
                controller.controller_id != actor.controller_id
                or controller.epoch != actor.controller_epoch
                or controller.lease_expires_at <= now
                or controller.lease_expires_at < actor.controller_lease_expires_at
            ):
                raise PresenterError(
                    409,
                    "STALE_PRESENTER_CONTROLLER",
                    "This tab no longer controls the presenter session.",
                )
            raise self._session_required()

    def require_actor(self, *, actor: PresenterActor, now: datetime) -> None:
        """Recheck a trusted actor without mutating presenter authority state."""

        self.backend.run_transaction(
            lambda transaction: self.require_actor_in_transaction(
                transaction,
                actor=actor,
                now=now,
            )
        )

    def revoke_session(
        self,
        *,
        settings: PresenterSettings,
        session_id: str,
        token_digest: str,
        controller_id: str,
        controller_epoch: int,
        now: datetime,
    ) -> None:
        def revoke(transaction: DocumentTransaction) -> None:
            session, browser_claim, controller = self._read_authority_state(
                transaction,
                session_id=session_id,
            )
            room_value = transaction.get(f"{self._root}/components/callLifecycle/state/room")
            room = self._parse(RoomLifecycleRecord, room_value) if room_value is not None else None
            if room is not None and (
                room.room_slug != settings.room_slug or room.room_generation != settings.room_generation
            ):
                raise PresenterError(
                    503,
                    "PRESENTER_STATE_UNAVAILABLE",
                    "Presenter authority is temporarily unavailable.",
                )
            call = None
            if room is not None and room.active_call_id is not None:
                call_value = transaction.get(
                    f"{self._root}/components/callLifecycle/calls/{room.active_call_id}"
                )
                call = self._required_parse(CallRecord, call_value)
            self._require_live_session(
                settings,
                session,
                browser_claim,
                token_digest=token_digest,
                browser_claim_digest=session.browser_claim_digest,
                now=now,
            )
            if (
                controller.session_id != session.id
                or controller.controller_id != controller_id
                or controller.epoch != controller_epoch
                or controller.lease_expires_at <= now
            ):
                raise PresenterError(
                    409,
                    "STALE_PRESENTER_CONTROLLER",
                    "This tab no longer controls the presenter session.",
                )
            if (
                call is not None
                and room is not None
                and call.id == room.active_call_id
                and call.owner_kind == "presenter"
                and call.presenter_session_id == session.id
            ):
                raise PresenterError(
                    409,
                    "PRESENTER_CALL_ACTIVE",
                    "End this presenter conversation before ending the session.",
                )
            revoked = session.model_copy(update={"revoked_at": now})
            transaction.set(self.session_path(session.id), revoked.model_dump(mode="python"))
            transaction.delete(self.controller_path(session.id))
            transaction.delete(self.browser_claim_path(session.browser_claim_digest))

        self.backend.run_transaction(revoke)

    def _read_authority_state(
        self,
        transaction: DocumentTransaction,
        *,
        session_id: str,
    ) -> tuple[
        PresenterSessionRecord,
        PresenterBrowserClaimRecord,
        PresenterControllerLease,
    ]:
        session_value = transaction.get(self.session_path(session_id))
        if session_value is None:
            raise self._session_required()
        session = self._parse(PresenterSessionRecord, session_value)
        claim_value = transaction.get(self.browser_claim_path(session.browser_claim_digest))
        controller_value = transaction.get(self.controller_path(session_id))
        if claim_value is None or controller_value is None:
            raise self._session_required()
        return (
            session,
            self._parse(PresenterBrowserClaimRecord, claim_value),
            self._parse(PresenterControllerLease, controller_value),
        )

    @classmethod
    def _require_live_session(
        cls,
        settings: PresenterSettings,
        session: PresenterSessionRecord,
        browser_claim: PresenterBrowserClaimRecord,
        *,
        token_digest: str | None,
        browser_claim_digest: str,
        now: datetime,
    ) -> None:
        cls._require_session_binding(
            settings,
            session,
            browser_claim,
            token_digest=token_digest,
            browser_claim_digest=browser_claim_digest,
        )
        if session.expires_at <= now:
            raise PresenterError(
                401,
                "PRESENTER_SESSION_EXPIRED",
                "This presenter session has ended.",
            )

    @classmethod
    def _require_session_binding(
        cls,
        settings: PresenterSettings,
        session: PresenterSessionRecord,
        browser_claim: PresenterBrowserClaimRecord,
        *,
        token_digest: str | None,
        browser_claim_digest: str,
    ) -> None:
        if (
            session.tenant_slug != settings.tenant_slug
            or session.room_slug != settings.room_slug
            or session.room_generation != settings.room_generation
            or session.runtime_revision != settings.runtime_revision
        ):
            raise cls._state_unavailable()
        if (
            session.revoked_at is not None
            or browser_claim.session_id != session.id
            or not hmac.compare_digest(session.browser_claim_digest, browser_claim_digest)
            or (token_digest is not None and not hmac.compare_digest(session.token_digest, token_digest))
        ):
            raise cls._session_required()

    @staticmethod
    def _parse(model: type[ModelT], value: Document) -> ModelT:
        try:
            return model.model_validate(value)
        except ValidationError:
            raise PresenterRepository._state_unavailable() from None

    @classmethod
    def _required_parse(cls, model: type[ModelT], value: Document | None) -> ModelT:
        if value is None:
            raise cls._state_unavailable()
        return cls._parse(model, value)

    @staticmethod
    def _session_required() -> PresenterError:
        return PresenterError(
            404,
            "PRESENTER_SESSION_REQUIRED",
            "Start or recover an authorized presenter session.",
        )

    @staticmethod
    def _state_unavailable() -> PresenterError:
        return PresenterError(
            503,
            "PRESENTER_STATE_UNAVAILABLE",
            "Presenter authority is temporarily unavailable.",
        )
