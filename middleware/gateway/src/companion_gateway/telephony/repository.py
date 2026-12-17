"""Phone-leg durable state inside the same document-backend transaction domain.

The repository deliberately touches ``callLifecycle`` documents: binding a
phone leg to a call, claiming the device, and rechecking presenter authority
must happen in one transaction, the same way ``PresenterRepository`` already
reads call records while revoking a session.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from typing import TypeVar

from pydantic import ValidationError

from companion_gateway.calls.models import (
    CallLifecycleSettings,
    CallRecord,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.presenter.models import PresenterActor, PresenterError
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.runtime.documents import DocumentBackend, DocumentTransaction
from companion_gateway.telephony.models import (
    TERMINAL_CALL_STATUSES,
    EmbeddedPresenterActor,
    PhoneCallRecord,
    PhoneDeviceRecord,
    PhoneMediaGenerations,
    PhoneSetupFailure,
    TelephonyError,
)

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
T = TypeVar("T")


class TelephonyRepository:
    """Device reservation and per-call phone-leg documents in one domain."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        calls: CallLifecycleRepository,
        presenters: PresenterRepository,
    ) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid telephony namespace")
        if calls.backend is not backend or presenters.backend is not backend:
            raise ValueError("telephony shares the lifecycle document backend")
        self.backend = backend
        self._root = f"namespaces/{namespace}/components/telephony"
        self._calls = calls
        self.presenters = presenters

    @property
    def device_path(self) -> str:
        return f"{self._root}/state/device"

    def call_path(self, call_id: str) -> str:
        return f"{self._root}/calls/{call_id}"

    def get_device(self) -> PhoneDeviceRecord | None:
        value = self.backend.get(self.device_path)
        if value is None:
            return None
        try:
            return PhoneDeviceRecord.model_validate(value)
        except ValidationError:
            raise self._state_conflict() from None

    def get_phone_call(self, call_id: str) -> PhoneCallRecord | None:
        value = self.backend.get(self.call_path(call_id))
        if value is None:
            return None
        try:
            return PhoneCallRecord.model_validate(value)
        except ValidationError:
            raise self._state_conflict() from None

    def mutate_phone_call(
        self,
        call_id: str,
        mutate: Callable[[DocumentTransaction, PhoneCallRecord], None],
    ) -> PhoneCallRecord:
        """Apply one atomic mutation to the phone leg of exactly one call."""

        def update(transaction: DocumentTransaction) -> PhoneCallRecord:
            record = self._phone_in_transaction(transaction, call_id)
            mutate(transaction, record)
            transaction.set(self.call_path(call_id), record.model_dump(mode="python"))
            return record

        return self.backend.run_transaction(update)

    def mutate_bound_phone_call(
        self,
        call_id: str,
        mutate: Callable[[DocumentTransaction, CallRecord, PhoneCallRecord], None],
    ) -> tuple[CallRecord, PhoneCallRecord]:
        """Mutate a phone leg while holding its console call in the transaction."""

        def update(transaction: DocumentTransaction) -> tuple[CallRecord, PhoneCallRecord]:
            record = self._phone_in_transaction(transaction, call_id)
            call = self._call_in_transaction(transaction, call_id)
            if call is None or call.audio_transport != "twilio_phone":
                raise TelephonyError(403, "PHONE_CALL_MISMATCH", "This call is not a phone call.")
            mutate(transaction, call, record)
            transaction.set(self.call_path(call_id), record.model_dump(mode="python"))
            return call, record

        return self.backend.run_transaction(update)

    def require_call_authority(
        self,
        transaction: DocumentTransaction,
        *,
        actor: PresenterActor,
        now: datetime,
    ) -> None:
        """Recheck presenter session/controller truth inside one transaction."""

        try:
            self.presenters.require_actor_in_transaction(
                transaction,
                actor=actor,
                now=now,
            )
        except PresenterError as error:
            raise TelephonyError(error.status_code, error.code, error.message) from None

    def require_live_authority(self, *, actor: PresenterActor, now: datetime) -> None:
        """Recheck a stored presenter actor without mutating authority state."""

        self.backend.run_transaction(
            lambda transaction: self.require_call_authority(
                transaction,
                actor=actor,
                now=now,
            )
        )

    def reserve_device(
        self,
        *,
        actor: PresenterActor,
        identity_for: Callable[[int], str],
        lease_seconds: int,
        now: datetime,
    ) -> PhoneDeviceRecord:
        """Reserve the one phone device for a live presenter controller.

        ``identity_for`` derives the Twilio client identity from the epoch the
        transaction actually commits, so a contested device never mints an
        identity under the wrong epoch.
        """

        def reserve(transaction: DocumentTransaction) -> PhoneDeviceRecord:
            value = transaction.get(self.device_path)
            try:
                current = PhoneDeviceRecord.model_validate(value) if value is not None else None
            except ValidationError:
                raise self._state_conflict() from None
            if (
                current is not None
                and current.actor.controller_id != actor.controller_id
                and current.expires_at > now
            ):
                raise TelephonyError(
                    409,
                    "PHONE_DEVICE_CONTROLLED_ELSEWHERE",
                    "Another cockpit tab controls phone availability.",
                )
            epoch = current.epoch if current is not None else 0
            if (
                current is None
                or current.actor.controller_id != actor.controller_id
                or current.expires_at <= now
            ):
                epoch += 1
            record = PhoneDeviceRecord(
                actor=EmbeddedPresenterActor.from_actor(actor),
                identity=identity_for(epoch),
                epoch=epoch,
                expires_at=_add_seconds(now, lease_seconds),
                available=(
                    bool(current.available)
                    if current is not None and current.epoch == epoch
                    else False
                ),
                updated_at=now,
            )
            transaction.set(self.device_path, record.model_dump(mode="python"))
            return record

        return self.backend.run_transaction(reserve)

    def heartbeat_device(
        self,
        *,
        actor: PresenterActor,
        available: bool | None,
        lease_seconds: int,
        now: datetime,
        number_configured: bool,
    ) -> PhoneDeviceRecord:
        """Renew the device lease and flip availability under one check."""

        def heartbeat(transaction: DocumentTransaction) -> PhoneDeviceRecord:
            value = transaction.get(self.device_path)
            try:
                device = PhoneDeviceRecord.model_validate(value) if value is not None else None
            except ValidationError:
                raise self._state_conflict() from None
            if (
                device is None
                or device.actor.controller_id != actor.controller_id
                or device.actor.controller_epoch != actor.controller_epoch
                or device.actor.presenter_session_id != actor.presenter_session_id
                or device.expires_at <= now
            ):
                raise TelephonyError(
                    409,
                    "PHONE_CONTROLLER_STALE",
                    "Phone controller expired or belongs to another tab; reconnect.",
                )
            if available is True and not number_configured:
                raise TelephonyError(
                    503,
                    "PHONE_NUMBER_UNAVAILABLE",
                    "The dedicated phone number is not configured yet.",
                )
            if available is not None:
                device.available = available
            device.expires_at = _add_seconds(now, lease_seconds)
            device.actor = EmbeddedPresenterActor.from_actor(actor)
            device.updated_at = now
            transaction.set(self.device_path, device.model_dump(mode="python"))
            return device

        return self.backend.run_transaction(heartbeat)

    def bind_incoming(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        parent_sid: str,
        twiml_for: Callable[[PhoneDeviceRecord], str],
        offer_expires_at: datetime,
        now: datetime,
    ) -> tuple[PhoneCallRecord, bool]:
        """Claim the armed device and bind the phone leg to the current call.

        The signed webhook supplies no browser authority: the armed device
        record carries the presenter actor snapshot, which is rechecked live
        inside the same transaction. ``twiml_for`` builds the offer TwiML from
        the claimed device identity inside the transaction. Retries of the
        same signed webhook replay the stored record (``committed=False``).
        """

        def bind(transaction: DocumentTransaction) -> tuple[PhoneCallRecord, bool]:
            device_value = transaction.get(self.device_path)
            room_value = transaction.get(self._calls.room_path)
            call_value = transaction.get(self._calls.call_path(call_id))
            phone_value = transaction.get(self.call_path(call_id))
            try:
                device = (
                    PhoneDeviceRecord.model_validate(device_value) if device_value else None
                )
                room = (
                    RoomLifecycleRecord.model_validate(room_value) if room_value else None
                )
                stored_call = (
                    CallRecord.model_validate(call_value) if call_value else None
                )
            except ValidationError:
                raise self._state_conflict() from None
            if phone_value is not None:
                try:
                    existing = PhoneCallRecord.model_validate(phone_value)
                except ValidationError:
                    raise self._state_conflict() from None
                if existing.parent_sid != parent_sid:
                    raise TelephonyError(
                        409,
                        "PHONE_CALL_IN_PROGRESS",
                        "A different phone call already owns this room.",
                    )
                return existing, False
            if (
                device is None
                or not device.available
                or device.expires_at <= now
            ):
                raise TelephonyError(
                    409,
                    "PHONE_AGENT_UNAVAILABLE",
                    "The Agent is not available.",
                )
            actor = device.actor.to_actor()
            self.require_call_authority(transaction, actor=actor, now=now)
            if (
                room is None
                or stored_call is None
                or room.room_slug != settings.room_slug
                or room.room_generation != settings.room_generation
                or room.active_call_id != call_id
                or stored_call.audio_transport != "twilio_phone"
                or stored_call.owner_kind != "presenter"
                or stored_call.presenter_session_id != actor.presenter_session_id
                or stored_call.state != "connecting"
                or stored_call.terminal_intent is not None
            ):
                raise self._state_conflict()
            device.available = False
            device.updated_at = now
            record = PhoneCallRecord(
                call_id=call_id,
                parent_sid=parent_sid,
                identity=device.identity,
                twiml=twiml_for(device),
                actor=device.actor,
                offer_expires_at=offer_expires_at,
                created_at=now,
                updated_at=now,
            )
            transaction.set(self.device_path, device.model_dump(mode="python"))
            transaction.set(self.call_path(call_id), record.model_dump(mode="python"))
            return record, True

        return self.backend.run_transaction(bind)

    def bind_media(
        self,
        *,
        settings: CallLifecycleSettings,
        call_id: str,
        parent_sid: str,
        stream_sid: str,
        now: datetime,
    ) -> tuple[CallRecord, PhoneCallRecord]:
        """Bind the signed media stream start to the exact live phone call."""

        def bind(transaction: DocumentTransaction) -> tuple[CallRecord, PhoneCallRecord]:
            call = self._call_in_transaction(transaction, call_id)
            room_value = transaction.get(self._calls.room_path)
            phone_value = transaction.get(self.call_path(call_id))
            try:
                room = (
                    RoomLifecycleRecord.model_validate(room_value) if room_value else None
                )
                phone = (
                    PhoneCallRecord.model_validate(phone_value) if phone_value else None
                )
            except ValidationError:
                raise self._state_conflict() from None
            if (
                call is None
                or room is None
                or phone is None
                or room.room_slug != settings.room_slug
                or room.room_generation != settings.room_generation
                or room.active_call_id != call.id
                or call.room_slug != room.room_slug
                or call.room_generation != room.room_generation
                or call.audio_transport != "twilio_phone"
                or call.state not in {"connecting", "active"}
                or call.terminal_intent is not None
                or call.provider_setup_state != "ready"
                or call.provider_binding is None
                or phone.parent_sid != parent_sid
                or phone.stream_sid not in {None, stream_sid}
                or phone.media_started
                or phone.end_requested
                or phone.media_drained
            ):
                raise ValueError("Media Stream is not bound to this phone call")
            # The signed stream still requires live presenter authority: a dead
            # controller or revoked session must not bind new media.
            self.require_call_authority(
                transaction,
                actor=phone.actor.to_actor(),
                now=now,
            )
            phone.stream_sid = stream_sid
            phone.media_started = True
            phone.media_drained = False
            phone.updated_at = now
            transaction.set(self.call_path(call.id), phone.model_dump(mode="python"))
            return call, phone

        return self.backend.run_transaction(bind)

    def mark_media_generations(
        self,
        call_id: str,
        *,
        caller_generation: int,
        agent_generation: int,
    ) -> None:
        def record_generations(
            _transaction: DocumentTransaction, phone: PhoneCallRecord
        ) -> None:
            phone.media_generations = PhoneMediaGenerations(
                caller=caller_generation,
                agent=agent_generation,
            )

        self.mutate_phone_call(call_id, record_generations)

    def mark_media_error(
        self,
        call_id: str,
        *,
        message: str,
        now: datetime,
    ) -> PhoneCallRecord:
        """First error wins; repeats of one message never churn the document."""

        def mark(_transaction: DocumentTransaction, phone: PhoneCallRecord) -> None:
            phone.media_degraded = True
            if phone.media_error != message:
                phone.media_error = message[:240]
            phone.updated_at = now

        return self.mutate_phone_call(call_id, mark)

    def request_end(self, call_id: str) -> PhoneCallRecord:
        """Signal the media owner durably; it finishes the bounded drain."""

        def end(_transaction: DocumentTransaction, phone: PhoneCallRecord) -> None:
            phone.end_requested = True
            if not phone.media_started:
                phone.media_drained = True
            if phone.phone_status != "ended":
                phone.phone_status = "ended"

        return self.mutate_phone_call(call_id, end)

    def mark_media_drained(self, call_id: str, *, now: datetime) -> PhoneCallRecord:
        def drained(_transaction: DocumentTransaction, phone: PhoneCallRecord) -> None:
            phone.media_drained = True
            phone.updated_at = now

        return self.mutate_phone_call(call_id, drained)

    def claim_answer(
        self,
        call_id: str,
        *,
        actor: PresenterActor,
        child_sid: str,
        token: str,
        now: datetime,
    ) -> PhoneCallRecord:
        """One answer attempt at a time; reclaims only after a failed attempt."""

        def claim(
            transaction: DocumentTransaction,
            call: CallRecord,
            phone: PhoneCallRecord,
        ) -> None:
            self.require_call_authority(transaction, actor=actor, now=now)
            if (
                call.state != "connecting"
                or call.terminal_intent is not None
                or call.provider_setup_state != "ready"
                or call.provider_binding is None
            ):
                raise TelephonyError(
                    409,
                    "PHONE_CALL_NOT_READY",
                    "The call is not ready to answer; retry shortly.",
                )
            if phone.end_requested or phone.answer_ready or phone.phone_status == "ended":
                raise TelephonyError(409, "PHONE_NOT_RINGING", "Call is no longer ringing.")
            if phone.phone_status == "connecting" and phone.answer_attempt_token is not None:
                raise TelephonyError(
                    409,
                    "PHONE_ANSWER_IN_PROGRESS",
                    "An answer attempt is already in progress.",
                )
            phone.child_sid = child_sid
            phone.phone_status = "connecting"
            phone.answer_attempt_token = token
            phone.updated_at = now

        _call, phone = self.mutate_bound_phone_call(call_id, claim)
        return phone

    def answer_failed(
        self,
        call_id: str,
        *,
        token: str,
        failure: PhoneSetupFailure,
        now: datetime,
    ) -> PhoneCallRecord:
        """Record setup diagnostics and release the attempt; the call ends."""

        def failed(_transaction: DocumentTransaction, phone: PhoneCallRecord) -> None:
            phone.setup_failure = failure
            if phone.answer_attempt_token == token:
                phone.answer_attempt_token = None
            phone.end_requested = True
            phone.updated_at = now

        return self.mutate_phone_call(call_id, failed)

    def mark_answer_ready(
        self,
        call_id: str,
        *,
        token: str,
        stream_sid: str,
        now: datetime,
    ) -> tuple[CallRecord, PhoneCallRecord]:
        """Commit the verified media stream SID; gates call activation."""

        def ready(
            transaction: DocumentTransaction,
            call: CallRecord,
            phone: PhoneCallRecord,
        ) -> None:
            if (
                call.state != "connecting"
                or call.terminal_intent is not None
                or call.provider_setup_state != "ready"
                or call.provider_binding is None
                or phone.answer_attempt_token != token
                or phone.end_requested
                or phone.phone_status != "connecting"
            ):
                raise TelephonyError(
                    409,
                    "PHONE_ANSWER_EXPIRED",
                    "Call ended or changed during phone setup.",
                )
            if phone.stream_sid is not None and phone.stream_sid != stream_sid:
                raise TelephonyError(
                    409,
                    "PHONE_STREAM_CHANGED",
                    "Media stream identity changed during setup.",
                )
            phone.stream_sid = stream_sid
            phone.answer_ready = True
            phone.answer_ready_at = now
            phone.answer_attempt_token = None
            phone.updated_at = now

        return self.mutate_bound_phone_call(call_id, ready)

    def report_browser_accept(
        self,
        call_id: str,
        *,
        actor: PresenterActor,
        child_sid: str,
        now: datetime,
    ) -> PhoneCallRecord:
        """Buffering hint only; this cannot activate the call."""

        def reported(
            transaction: DocumentTransaction,
            _call: CallRecord,
            phone: PhoneCallRecord,
        ) -> None:
            self.require_call_authority(transaction, actor=actor, now=now)
            if phone.child_sid != child_sid:
                raise TelephonyError(
                    409, "PHONE_CHILD_MISMATCH", "Unexpected browser call leg."
                )
            if (
                phone.phone_status == "connecting"
                and phone.answer_ready
                and not phone.end_requested
            ):
                phone.browser_accept_reported = True
                phone.updated_at = now

        _call, phone = self.mutate_bound_phone_call(call_id, reported)
        return phone

    def confirm_answer(
        self,
        call_id: str,
        *,
        parent_sid: str,
        child_sid: str,
        now: datetime,
    ) -> tuple[CallRecord, PhoneCallRecord]:
        """Independent Twilio verification that the browser leg answered."""

        def confirm(
            transaction: DocumentTransaction,
            call: CallRecord,
            phone: PhoneCallRecord,
        ) -> None:
            # The stored actor snapshot is rechecked live: a revoked presenter
            # session can no longer confirm an answer.
            self.require_call_authority(
                transaction,
                actor=phone.actor.to_actor(),
                now=now,
            )
            if (
                phone.parent_sid != parent_sid
                or phone.child_sid != child_sid
            ):
                raise TelephonyError(
                    403, "PHONE_LEG_MISMATCH", "Unexpected browser call leg."
                )
            if (
                call.state == "connecting"
                and call.provider_binding is not None
                and phone.answer_ready
                and not phone.end_requested
            ):
                phone.answer_confirmed = True
                phone.call_status = "in-progress"
                phone.updated_at = now

        return self.mutate_bound_phone_call(call_id, confirm)

    def update_status(
        self,
        call_id: str,
        *,
        parent_sid: str,
        child_sid: str | None,
        status: str,
        now: datetime,
    ) -> PhoneCallRecord:
        """Signed callbacks still bind exact call legs within the transaction."""

        def update(_transaction: DocumentTransaction, phone: PhoneCallRecord) -> None:
            if phone.parent_sid != parent_sid:
                raise TelephonyError(
                    403, "PHONE_PARENT_MISMATCH", "Unexpected parent call."
                )
            if child_sid:
                if phone.child_sid is not None and phone.child_sid != child_sid:
                    raise TelephonyError(
                        403, "PHONE_CHILD_MISMATCH", "Unexpected child call."
                    )
                phone.child_sid = child_sid
            if phone.call_status in TERMINAL_CALL_STATUSES or phone.phone_status == "ended":
                return
            phone.call_status = status
            if status in TERMINAL_CALL_STATUSES:
                phone.end_requested = True
            phone.updated_at = now

        return self.mutate_phone_call(call_id, update)

    def reject_ringing(
        self,
        call_id: str,
        *,
        actor: PresenterActor,
        now: datetime,
    ) -> PhoneCallRecord:
        """Operator decline before answer; frees the room and device lease."""

        def reject(
            transaction: DocumentTransaction,
            _call: CallRecord,
            phone: PhoneCallRecord,
        ) -> None:
            self.require_call_authority(transaction, actor=actor, now=now)
            if phone.phone_status != "ringing" or phone.answer_ready:
                raise TelephonyError(409, "PHONE_NOT_RINGING", "Call is no longer ringing.")
            phone.end_requested = True
            phone.phone_status = "ended"
            phone.media_drained = True
            phone.updated_at = now

        _call, phone = self.mutate_bound_phone_call(call_id, reject)
        return phone

    def _phone_in_transaction(
        self,
        transaction: DocumentTransaction,
        call_id: str,
    ) -> PhoneCallRecord:
        value = transaction.get(self.call_path(call_id))
        if value is None:
            raise TelephonyError(404, "PHONE_CALL_NOT_FOUND", "Unknown phone call.")
        try:
            return PhoneCallRecord.model_validate(value)
        except ValidationError:
            raise self._state_conflict() from None

    def _call_in_transaction(
        self,
        transaction: DocumentTransaction,
        call_id: str,
    ) -> CallRecord | None:
        value = transaction.get(self._calls.call_path(call_id))
        if value is None:
            return None
        try:
            return CallRecord.model_validate(value)
        except ValidationError:
            raise self._state_conflict() from None

    @staticmethod
    def _state_conflict() -> TelephonyError:
        return TelephonyError(
            409,
            "LIFECYCLE_STATE_CONFLICT",
            "Call state could not be reconciled.",
        )


def _add_seconds(value: datetime, seconds: int) -> datetime:
    from datetime import timedelta

    return value + timedelta(seconds=seconds)


__all__ = ["TelephonyRepository"]
