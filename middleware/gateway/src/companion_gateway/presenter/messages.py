"""Durable standalone-presenter human messages and provider dispatch.

The HTTP adapter authenticates a presenter through ``PresenterService`` and
passes only the resulting ``PresenterActor`` here. This module never accepts a
paired cookie or manufactures Caller/Agent sessions. The actor's deliberate
transcript role selection becomes a provider participant role only after the
presenter authority, controller lease, exact call owner, live call state, and
provider binding are rechecked in the event/mutation transaction.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, Never

if TYPE_CHECKING:
    from companion_gateway.provider.translation import LiveTranslationService

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from companion_gateway.calls.models import (
    CallLifecycleError,
    CallRecord,
    ProviderBindingRecord,
    Role,
    RoomLifecycleRecord,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import (
    CompanionEvent,
    HostDeliveryFailureEventPayload,
    HumanMessageEventPayload,
)
from companion_gateway.presenter.models import PresenterActor, PresenterApiModel, PresenterError
from companion_gateway.presenter.repository import PresenterRepository
from companion_gateway.provider.dialogflow import ProviderError, ProviderOutcomeUnknown
from companion_gateway.provider.lifecycle_adapter import (
    DialogflowProviderLifecycleAdapter,
    ProviderLifecycleAdapterError,
)
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction
from companion_gateway.runtime.firestore_events import FirestoreEventRepository
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    RateLimitExceeded,
    RateLimitUnavailable,
)
from companion_gateway.runtime.store import CommittedEventPublisher, EventAudience, StoredEventRecord
from companion_gateway.runtime.submission_lock import ConversationSubmissionLocks

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_ERROR_CODE = re.compile(r"^[A-Z0-9_]{1,80}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
_AUDIENCE: frozenset[EventAudience] = frozenset({"caller", "agent"})
_PUBLIC_PROVIDER_FAILURES = frozenset(
    {
        "GENERATORS_NOT_CONFIGURED",
        "INVALID_PROVIDER_INPUT",
        "INVALID_PROVIDER_RESPONSE",
        "PROVIDER_ALREADY_COMPLETE",
        "PROVIDER_ALREADY_EXISTS",
        "PROVIDER_AUTHENTICATION_UNAVAILABLE",
        "PROVIDER_AUTHORIZATION_FAILED",
        "PROVIDER_ERROR",
        "PROVIDER_INVALID_ARGUMENT",
        "PROVIDER_MESSAGE_CORRELATION_CONFLICT",
        "PROVIDER_MESSAGE_CORRELATION_INVALID",
        "PROVIDER_NOT_FOUND",
        "PROVIDER_PARTICIPANT_ROLE_CONFLICT",
        "PROVIDER_RATE_LIMITED",
        "PROVIDER_RESOURCE_MISMATCH",
        "PROVIDER_UNAVAILABLE",
        "SUMMARIZATION_NOT_CONFIGURED",
    }
)

Clock = Callable[[], datetime]
PresenterAuthorRole = Literal["end_user", "human_agent"]
PresenterMessageState = Literal["pending", "submitted", "failed"]


def _clock() -> datetime:
    return datetime.now(tz=UTC)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _request_digest(value: object) -> str:
    return _digest(
        json.dumps(
            value,
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )
    )


def _binding_digest(value: ProviderBindingRecord) -> str:
    return _request_digest(value.model_dump(mode="json"))


def _mutation_digest(value: object) -> str:
    return _request_digest({"schema": "presenter_human_message_integrity_v1", "value": value})


def _safe_id(value: str, *, label: str) -> str:
    if _SAFE_ID.fullmatch(value) is None:
        raise CallLifecycleError(422, "INVALID_IDENTIFIER", f"Invalid {label}.")
    return value


class PresenterMessageRequest(PresenterApiModel):
    """Standalone-only message intent after presenter authentication."""

    author_role: PresenterAuthorRole
    message_id: str = Field(min_length=8, max_length=128)
    text: str = Field(min_length=1, max_length=4_000)
    idempotency_key: str = Field(min_length=8, max_length=128)
    last_sequence: int = Field(ge=0)

    @field_validator("text")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("message text must not be blank")
        return normalized


class _PresenterMessageMutation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["presenter_human_message_v1"] = "presenter_human_message_v1"
    conversation_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    presenter_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    controller_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    controller_epoch: int = Field(ge=1)
    author_role: PresenterAuthorRole
    message_id: str = Field(min_length=8, max_length=128)
    text: str = Field(min_length=1, max_length=4_000)
    idempotency_key_digest: str = Field(pattern=_DIGEST.pattern)
    request_digest: str = Field(pattern=_DIGEST.pattern)
    request_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    message_send_time: datetime
    event_sequence: int = Field(ge=1)
    provider_binding_digest: str = Field(pattern=_DIGEST.pattern)
    mutation_digest: str = Field(pattern=_DIGEST.pattern)
    state: PresenterMessageState
    provider_message_digest: str | None = Field(default=None, pattern=_DIGEST.pattern)
    failure_status: int | None = None
    failure_code: str | None = Field(default=None, pattern=_ERROR_CODE.pattern)

    @model_validator(mode="after")
    def validate_state(self) -> _PresenterMessageMutation:
        if self.message_send_time.tzinfo is None or self.message_send_time.utcoffset() is None:
            raise ValueError("message send time must include a timezone")
        if self.state == "pending" and (
            self.provider_message_digest is not None
            or self.failure_status is not None
            or self.failure_code is not None
        ):
            raise ValueError("pending presenter message state is invalid")
        if self.state == "submitted" and (
            self.provider_message_digest is None
            or self.failure_status is not None
            or self.failure_code is not None
        ):
            raise ValueError("submitted presenter message state is invalid")
        if self.state == "failed" and (
            self.provider_message_digest is not None
            or self.failure_status not in {502, 503}
            or self.failure_code is None
        ):
            raise ValueError("failed presenter message state is invalid")
        return self


@dataclass(frozen=True, slots=True)
class PresenterMessageDispatch:
    mutation_path: str
    conversation_id: str
    presenter_session_id: str
    controller_id: str
    controller_epoch: int
    author_role: PresenterAuthorRole
    provider_role: Role
    message_id: str
    text: str
    idempotency_key_digest: str
    request_digest: str
    request_id: str
    message_send_time: datetime
    state: PresenterMessageState
    provider_binding: ProviderBindingRecord | None
    failure_status: int | None
    failure_code: str | None
    record: StoredEventRecord
    created: bool


@dataclass(frozen=True, slots=True)
class PresenterMessageSendResult:
    event: CompanionEvent
    created: bool


class PresenterMessageRepository:
    """Commit presenter authority, transcript event, and mutation atomically."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        calls: CallLifecycleRepository,
        presenters: PresenterRepository,
        clock: Clock = _clock,
    ) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid presenter message namespace")
        root = f"namespaces/{namespace}"
        if calls.backend is not backend or presenters.backend is not backend:
            raise ValueError("presenter messages require one transaction backend")
        if presenters.root_path != root:
            raise ValueError("presenter messages require one presenter namespace")
        self._backend = backend
        self._namespace = namespace
        self._calls = calls
        self._presenters = presenters
        self._clock = clock
        self._root = f"{root}/components/presenterMessages"

    def begin(
        self,
        *,
        actor: PresenterActor,
        call_id: str,
        author_role: PresenterAuthorRole,
        message_id: str,
        text: str,
        idempotency_key: str,
        last_sequence: int,
    ) -> PresenterMessageDispatch:
        conversation = _safe_id(call_id, label="call ID")
        if not 8 <= len(message_id) <= 128 or not 8 <= len(idempotency_key) <= 128:
            raise CallLifecycleError(422, "INVALID_REQUEST", "The request is invalid.")
        key_digest = _digest(idempotency_key)
        digest = _request_digest(
            {
                "conversation_id": conversation,
                "presenter_session_id": actor.presenter_session_id,
                "controller_id": actor.controller_id,
                "controller_epoch": actor.controller_epoch,
                "author_role": author_role,
                "message_id": message_id,
                "text": text,
            }
        )
        mutation_path = self._mutation_path(
            conversation,
            actor.presenter_session_id,
            key_digest,
        )
        event_repository = FirestoreEventRepository(
            self._backend,
            namespace=self._namespace,
            conversation_id=conversation,
            clock=self._clock,
        )

        def prepare(transaction: DocumentTransaction) -> PresenterMessageDispatch:
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("presenter message clock must include a timezone")
            call_value = transaction.get(self._calls.call_path(conversation))
            room_value = transaction.get(self._calls.room_path)
            mutation_value = transaction.get(mutation_path)
            current_sequence = event_repository.latest_sequence_in_transaction(transaction)
            try:
                self._presenters.require_actor_in_transaction(
                    transaction,
                    actor=actor,
                    now=now,
                )
            except PresenterError as error:
                raise CallLifecycleError(error.status_code, error.code, error.message) from None
            call = self._call(call_value, actor=actor, call_id=conversation)

            if mutation_value is not None:
                mutation = self._read_mutation(
                    mutation_value,
                    conversation_id=conversation,
                    presenter_session_id=actor.presenter_session_id,
                    controller_id=actor.controller_id,
                    controller_epoch=actor.controller_epoch,
                    idempotency_key_digest=key_digest,
                    request_digest=digest,
                )
                record = event_repository.record_in_transaction(transaction, mutation.event_sequence)
                self._require_event(record, mutation)
                binding = None
                if mutation.state == "pending":
                    binding = self._require_live_call(call, room_value=room_value)
                    if mutation.provider_binding_digest != _binding_digest(binding):
                        raise self._state_conflict()
                return self._dispatch(
                    mutation,
                    mutation_path=mutation_path,
                    record=record,
                    binding=binding,
                    created=False,
                )

            binding = self._require_live_call(call, room_value=room_value)
            if last_sequence != current_sequence:
                raise CallLifecycleError(
                    409,
                    "EVENT_REPLAY_GAP",
                    "Replay the latest conversation events before continuing.",
                )
            request_id = (
                "presenter-message-"
                + uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    (f"{self._namespace}:{conversation}:{actor.presenter_session_id}:{key_digest}"),
                ).hex
            )
            record = event_repository.append_in_transaction(
                transaction,
                "message.upsert",
                HumanMessageEventPayload(
                    message_id=message_id,
                    author_role=author_role,
                    text=text,
                ),
                visible_to=_AUDIENCE,
            )
            immutable = {
                "conversation_id": conversation,
                "presenter_session_id": actor.presenter_session_id,
                "controller_id": actor.controller_id,
                "controller_epoch": actor.controller_epoch,
                "author_role": author_role,
                "message_id": message_id,
                "idempotency_key_digest": key_digest,
                "request_digest": digest,
                "request_id": request_id,
                "message_send_time": now.isoformat(),
                "event_sequence": record.sequence,
                "provider_binding_digest": _binding_digest(binding),
            }
            mutation = _PresenterMessageMutation(
                conversation_id=conversation,
                presenter_session_id=actor.presenter_session_id,
                controller_id=actor.controller_id,
                controller_epoch=actor.controller_epoch,
                author_role=author_role,
                message_id=message_id,
                text=text,
                idempotency_key_digest=key_digest,
                request_digest=digest,
                request_id=request_id,
                message_send_time=now,
                event_sequence=record.sequence,
                provider_binding_digest=_binding_digest(binding),
                mutation_digest=_mutation_digest(immutable),
                state="pending",
            )
            transaction.set(mutation_path, mutation.model_dump(mode="python"))
            return self._dispatch(
                mutation,
                mutation_path=mutation_path,
                record=record,
                binding=binding,
                created=True,
            )

        return self._backend.run_transaction(prepare)

    def mark_submitted(
        self,
        dispatch: PresenterMessageDispatch,
        *,
        provider_message_name: str,
    ) -> PresenterMessageDispatch:
        return self._transition(
            dispatch,
            state="submitted",
            provider_message_digest=_digest(provider_message_name),
            failure_status=None,
            failure_code=None,
        )

    def mark_failed(
        self,
        dispatch: PresenterMessageDispatch,
        *,
        failure_status: int,
        failure_code: str,
    ) -> PresenterMessageDispatch:
        if failure_status not in {502, 503} or _ERROR_CODE.fullmatch(failure_code) is None:
            raise ValueError("invalid presenter message failure")
        return self._transition(
            dispatch,
            state="failed",
            provider_message_digest=None,
            failure_status=failure_status,
            failure_code=failure_code,
        )

    def _transition(
        self,
        dispatch: PresenterMessageDispatch,
        *,
        state: Literal["submitted", "failed"],
        provider_message_digest: str | None,
        failure_status: int | None,
        failure_code: str | None,
    ) -> PresenterMessageDispatch:
        def transition(transaction: DocumentTransaction) -> PresenterMessageDispatch:
            stored_value = transaction.get(dispatch.mutation_path)
            if stored_value is None:
                raise self._conflict()
            stored = self._read_mutation(
                stored_value,
                conversation_id=dispatch.conversation_id,
                presenter_session_id=dispatch.presenter_session_id,
                controller_id=dispatch.controller_id,
                controller_epoch=dispatch.controller_epoch,
                idempotency_key_digest=dispatch.idempotency_key_digest,
                request_digest=dispatch.request_digest,
            )
            event_repository = FirestoreEventRepository(
                self._backend,
                namespace=self._namespace,
                conversation_id=dispatch.conversation_id,
                clock=self._clock,
            )
            record = event_repository.record_in_transaction(transaction, stored.event_sequence)
            self._require_event(record, stored)
            if stored.state == state:
                if (
                    stored.provider_message_digest != provider_message_digest
                    or stored.failure_status != failure_status
                    or stored.failure_code != failure_code
                ):
                    raise self._conflict()
                return self._dispatch(
                    stored,
                    mutation_path=dispatch.mutation_path,
                    record=record,
                    binding=None,
                    created=False,
                )
            if stored.state != "pending":
                raise self._conflict()
            failure_record: StoredEventRecord | None = None
            if state == "failed" and failure_status == 502:
                assert failure_code is not None
                failure_record = event_repository.append_in_transaction(
                    transaction,
                    "host.delivery_failure",
                    HostDeliveryFailureEventPayload(
                        message_id=stored.message_id,
                        failure_status=failure_status,
                        failure_code=failure_code,
                    ),
                    visible_to=_AUDIENCE,
                )
            changed = stored.model_copy(
                update={
                    "state": state,
                    "provider_message_digest": provider_message_digest,
                    "failure_status": failure_status,
                    "failure_code": failure_code,
                }
            )
            _PresenterMessageMutation.model_validate(changed)
            transaction.set(dispatch.mutation_path, changed.model_dump(mode="python"))
            return self._dispatch(
                changed,
                mutation_path=dispatch.mutation_path,
                record=failure_record or record,
                binding=None,
                created=False,
            )

        return self._backend.run_transaction(transition)

    @staticmethod
    def _call(
        value: Document | None,
        *,
        actor: PresenterActor,
        call_id: str,
    ) -> CallRecord:
        try:
            call = CallRecord.model_validate(value)
        except (TypeError, ValueError, ValidationError):
            raise CallLifecycleError(
                503,
                "CALL_STATE_CONFLICT",
                "The call state is inconsistent. Retry the action.",
            ) from None
        if (
            call.id != call_id
            or call.owner_kind != "presenter"
            or call.presenter_session_id != actor.presenter_session_id
            or call.room_slug != actor.room_slug
            or call.room_generation != actor.room_generation
        ):
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return call

    @staticmethod
    def _require_live_call(
        call: CallRecord,
        *,
        room_value: Document | None,
    ) -> ProviderBindingRecord:
        if call.modality == "voice":
            raise CallLifecycleError(
                409,
                "CALL_MODALITY_CONFLICT",
                "Voice calls do not accept typed turns.",
            )
        try:
            room = RoomLifecycleRecord.model_validate(room_value)
        except (TypeError, ValueError, ValidationError):
            raise CallLifecycleError(
                503,
                "CALL_STATE_CONFLICT",
                "The call state is inconsistent. Retry the action.",
            ) from None
        if (
            room.room_slug != call.room_slug
            or room.room_generation != call.room_generation
            or room.active_call_id != call.id
        ):
            raise CallLifecycleError(409, "CALL_NOT_ACTIVE", "Messages require an active call.")
        if (
            call.terminal_intent is not None
            or call.state not in {"active", "reconnecting"}
            or call.provider_setup_state != "ready"
            or call.provider_binding is None
        ):
            raise CallLifecycleError(409, "CALL_NOT_ACTIVE", "Messages require an active call.")
        return call.provider_binding

    def _dispatch(
        self,
        mutation: _PresenterMessageMutation,
        *,
        mutation_path: str,
        record: StoredEventRecord,
        binding: ProviderBindingRecord | None,
        created: bool,
    ) -> PresenterMessageDispatch:
        return PresenterMessageDispatch(
            mutation_path=mutation_path,
            conversation_id=mutation.conversation_id,
            presenter_session_id=mutation.presenter_session_id,
            controller_id=mutation.controller_id,
            controller_epoch=mutation.controller_epoch,
            author_role=mutation.author_role,
            provider_role=self._provider_role(mutation.author_role),
            message_id=mutation.message_id,
            text=mutation.text,
            idempotency_key_digest=mutation.idempotency_key_digest,
            request_digest=mutation.request_digest,
            request_id=mutation.request_id,
            message_send_time=mutation.message_send_time,
            state=mutation.state,
            provider_binding=binding,
            failure_status=mutation.failure_status,
            failure_code=mutation.failure_code,
            record=record,
            created=created,
        )

    def _mutation_path(self, conversation_id: str, session_id: str, key_digest: str) -> str:
        return (
            f"{self._root}/conversations/{_digest(conversation_id)}/mutations/"
            f"{_digest(session_id)}-{key_digest}"
        )

    def _read_mutation(
        self,
        value: Document,
        *,
        conversation_id: str,
        presenter_session_id: str,
        controller_id: str,
        controller_epoch: int,
        idempotency_key_digest: str,
        request_digest: str,
    ) -> _PresenterMessageMutation:
        try:
            mutation = _PresenterMessageMutation.model_validate(value)
        except ValidationError:
            raise self._conflict() from None
        if (
            mutation.conversation_id != conversation_id
            or mutation.presenter_session_id != presenter_session_id
            or mutation.controller_id != controller_id
            or mutation.controller_epoch != controller_epoch
            or mutation.idempotency_key_digest != idempotency_key_digest
            or mutation.request_digest != request_digest
            or mutation.request_digest != self._stored_request_digest(mutation)
            or mutation.mutation_digest != self._stored_mutation_digest(mutation)
        ):
            raise self._conflict()
        return mutation

    @staticmethod
    def _stored_request_digest(mutation: _PresenterMessageMutation) -> str:
        return _request_digest(
            {
                "conversation_id": mutation.conversation_id,
                "presenter_session_id": mutation.presenter_session_id,
                "controller_id": mutation.controller_id,
                "controller_epoch": mutation.controller_epoch,
                "author_role": mutation.author_role,
                "message_id": mutation.message_id,
                "text": mutation.text,
            }
        )

    @staticmethod
    def _stored_mutation_digest(mutation: _PresenterMessageMutation) -> str:
        return _mutation_digest(
            {
                "conversation_id": mutation.conversation_id,
                "presenter_session_id": mutation.presenter_session_id,
                "controller_id": mutation.controller_id,
                "controller_epoch": mutation.controller_epoch,
                "author_role": mutation.author_role,
                "message_id": mutation.message_id,
                "idempotency_key_digest": mutation.idempotency_key_digest,
                "request_digest": mutation.request_digest,
                "request_id": mutation.request_id,
                "message_send_time": mutation.message_send_time.isoformat(),
                "event_sequence": mutation.event_sequence,
                "provider_binding_digest": mutation.provider_binding_digest,
            }
        )

    @staticmethod
    def _require_event(record: StoredEventRecord, mutation: _PresenterMessageMutation) -> None:
        payload = record.envelope.payload
        if (
            record.sequence != mutation.event_sequence
            or record.visible_to != _AUDIENCE
            or not isinstance(payload, HumanMessageEventPayload)
            or payload.message_id != mutation.message_id
            or payload.author_role != mutation.author_role
            or payload.text != mutation.text
        ):
            raise CallLifecycleError(
                409,
                "EVENT_REPLAY_GAP",
                "The previous message is not available. Retry replay.",
            )

    @staticmethod
    def _provider_role(author_role: PresenterAuthorRole) -> Role:
        return "caller" if author_role == "end_user" else "agent"

    @staticmethod
    def _state_conflict() -> CallLifecycleError:
        return CallLifecycleError(
            503,
            "CALL_STATE_CONFLICT",
            "The call state is inconsistent. Retry the action.",
        )

    @staticmethod
    def _conflict() -> CallLifecycleError:
        return CallLifecycleError(
            409,
            "IDEMPOTENCY_CONFLICT",
            "This idempotency key was already used for another presenter message.",
        )


class PresenterMessageService:
    """Persist and publish before dispatching one stable provider request."""

    def __init__(
        self,
        *,
        repository: PresenterMessageRepository,
        provider: DialogflowProviderLifecycleAdapter,
        publisher: CommittedEventPublisher,
        max_turn_chars: int = 4_000,
        authority: CallLifecycleService | None = None,
        rate_fence: OrdinaryMutationRateFence | None = None,
        clock: Clock = _clock,
        submission_locks: ConversationSubmissionLocks | None = None,
        translation_service: LiveTranslationService | None = None,
    ) -> None:
        if not 1 <= max_turn_chars <= 4_000:
            raise ValueError("invalid turn text limit")
        self.repository = repository
        self.provider = provider
        self.publisher = publisher
        self.authority = authority
        self.rate_fence = rate_fence
        self._clock = clock
        self._max_turn_chars = max_turn_chars
        self.submission_locks = submission_locks or ConversationSubmissionLocks()
        self.translation_service = translation_service

    def bind_translation_service(self, translation_service: LiveTranslationService | None) -> None:
        self.translation_service = translation_service

    def send(
        self,
        actor: PresenterActor,
        *,
        call_id: str,
        request: PresenterMessageRequest,
    ) -> PresenterMessageSendResult:
        with self.submission_locks.hold(call_id):
            if len(request.text) > self._max_turn_chars:
                raise CallLifecycleError(
                    422,
                    "TURN_TEXT_TOO_LONG",
                    "The message exceeds the configured turn limit.",
                )
            if self.authority is not None:
                call = self.authority.require_live_presenter_call(actor, call_id=call_id)
                if call.modality == "voice":
                    raise CallLifecycleError(
                        409,
                        "CALL_MODALITY_CONFLICT",
                        "Voice calls do not accept typed turns.",
                    )
            self._consume_rate(
                actor_id=f"presenter:{actor.presenter_session_id}",
                call_id=call_id,
            )
            try:
                dispatch = self.repository.begin(
                    actor=actor,
                    call_id=call_id,
                    author_role=request.author_role,
                    message_id=request.message_id,
                    text=request.text,
                    idempotency_key=request.idempotency_key,
                    last_sequence=request.last_sequence,
                )
            except (CallLifecycleError, PresenterError):
                raise
            except Exception:
                raise CallLifecycleError(
                    503,
                    "MESSAGE_PERSISTENCE_UNAVAILABLE",
                    "The message could not be persisted. Retry the same message.",
                ) from None

            if dispatch.created:
                try:
                    self.publisher.publish(dispatch.record)
                except Exception:
                    # Replay owns truth when process-local fan-out misses a commit.
                    pass
            if dispatch.state == "failed":
                raise CallLifecycleError(
                    dispatch.failure_status or 502,
                    dispatch.failure_code or "PROVIDER_MESSAGE_FAILED",
                    "The message could not be delivered.",
                )
            if dispatch.state == "submitted":
                return PresenterMessageSendResult(event=dispatch.record.envelope, created=False)
            binding = dispatch.provider_binding
            if binding is None:
                raise self._outcome_unknown()
            wire_text = dispatch.text
            wire_lang = "en-US"
            pre_translated: dict[str, str] | None = None
            xlate = self.translation_service
            if xlate is not None and xlate.is_enabled(dispatch.conversation_id):
                wire_text, wire_lang, pre_translated = xlate.prepare_wire_turn(
                    call_id=dispatch.conversation_id,
                    role=dispatch.provider_role,
                    text=dispatch.text,
                )
            try:
                send_kwargs: dict[str, object] = {}
                if wire_lang != "en-US":
                    send_kwargs["language_code"] = wire_lang
                submission = self.provider.send_human_message(
                    call_id=dispatch.conversation_id,
                    binding=binding,
                    role=dispatch.provider_role,
                    text=wire_text,
                    request_id=dispatch.request_id,
                    message_send_time=dispatch.message_send_time,
                    **send_kwargs,  # type: ignore[arg-type]
                )
            except ProviderOutcomeUnknown:
                raise self._outcome_unknown() from None
            except ProviderError as error:
                status = 503 if error.status in {429, 503} else 502
                self._record_known_failure(dispatch, status=status, code=error.code)
            except ProviderLifecycleAdapterError as error:
                if error.code in {
                    "PROVIDER_BINDING_CONFLICT",
                    "PROVIDER_MESSAGE_CORRELATION_CONFLICT",
                    "PROVIDER_MESSAGE_CORRELATION_INVALID",
                    "PROVIDER_MESSAGE_RESOURCE_CONFLICT",
                    "PROVIDER_MESSAGE_ROLE_INVALID",
                }:
                    self._record_known_failure(dispatch, status=502, code=error.code)
                raise self._outcome_unknown() from None
            except Exception:
                raise self._outcome_unknown() from None

            try:
                self.repository.mark_submitted(
                    dispatch,
                    provider_message_name=submission.provider_message_name,
                )
            except Exception:
                raise self._outcome_unknown() from None
            if xlate is not None:
                try:
                    xlate.emit_turn_translation(
                        call_id=dispatch.conversation_id,
                        message_id=dispatch.message_id,
                        role=dispatch.provider_role,
                        text=dispatch.text,
                        pre_translated=pre_translated,
                        suggestion_results=getattr(submission, "suggestion_results", ()),
                    )
                except Exception:
                    pass
            return PresenterMessageSendResult(
                event=dispatch.record.envelope,
                created=dispatch.created,
            )

    def _consume_rate(self, *, actor_id: str, call_id: str) -> None:
        if self.rate_fence is None:
            return
        try:
            self.rate_fence.message(actor=actor_id, call_id=call_id, now=self._clock())
        except RateLimitExceeded as error:
            raise CallLifecycleError(
                429,
                error.code,
                "Too many message requests. Try again shortly.",
                retry_after_seconds=error.retry_after_seconds,
            ) from None
        except RateLimitUnavailable:
            raise CallLifecycleError(
                503,
                "RATE_LIMIT_UNAVAILABLE",
                "The request could not be admitted. Try again.",
            ) from None

    def _record_known_failure(
        self,
        dispatch: PresenterMessageDispatch,
        *,
        status: int,
        code: str,
    ) -> Never:
        safe_code = code if code in _PUBLIC_PROVIDER_FAILURES else "PROVIDER_MESSAGE_FAILED"
        try:
            failed_dispatch = self.repository.mark_failed(
                dispatch,
                failure_status=status,
                failure_code=safe_code,
            )
        except Exception:
            raise CallLifecycleError(
                503,
                "MESSAGE_PERSISTENCE_UNAVAILABLE",
                "The message outcome could not be persisted. Retry the same message.",
            ) from None
        if failed_dispatch is not None and failed_dispatch.record is not None:
            try:
                self.publisher.publish(failed_dispatch.record)
            except Exception:
                pass
        raise CallLifecycleError(status, safe_code, "The message could not be delivered.")

    @staticmethod
    def _outcome_unknown() -> CallLifecycleError:
        return CallLifecycleError(
            503,
            "PROVIDER_MESSAGE_OUTCOME_UNKNOWN",
            "The provider outcome is unknown. Retry the same message.",
        )


__all__ = [
    "PresenterAuthorRole",
    "PresenterMessageRepository",
    "PresenterMessageRequest",
    "PresenterMessageSendResult",
    "PresenterMessageService",
]
