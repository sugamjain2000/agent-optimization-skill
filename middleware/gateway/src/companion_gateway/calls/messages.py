"""Signed paired human-message mutation, durability, and provider dispatch."""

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
    ApiModel,
    AuthorizedActor,
    CallLifecycleError,
    CallRecord,
    ProviderBindingRecord,
    Role,
)
from companion_gateway.calls.repository import CallLifecycleRepository
from companion_gateway.calls.service import CallLifecycleService
from companion_gateway.events.models import CompanionEvent, HumanMessageEventPayload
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
from companion_gateway.runtime.store import CommittedEventPublisher, StoredEventRecord
from companion_gateway.runtime.submission_lock import ConversationSubmissionLocks

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")
_ERROR_CODE = re.compile(r"^[A-Z0-9_]{1,80}$")
_DIGEST = re.compile(r"^[0-9a-f]{64}$")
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
MessageState = Literal["pending", "submitted", "failed"]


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


def _safe_id(value: str, *, label: str) -> str:
    if _SAFE_ID.fullmatch(value) is None:
        raise CallLifecycleError(422, "INVALID_IDENTIFIER", f"Invalid {label}.")
    return value


class PairedMessageRequest(ApiModel):
    """Exact public message body; author role is deliberately absent."""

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


class _MessageMutation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["paired_human_message_v1"] = "paired_human_message_v1"
    conversation_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    participant_session_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    role: Role
    message_id: str = Field(min_length=8, max_length=128)
    text: str = Field(min_length=1, max_length=4_000)
    request_digest: str = Field(pattern=_DIGEST.pattern)
    request_id: str = Field(min_length=8, max_length=128, pattern=_SAFE_ID.pattern)
    message_send_time: datetime
    event_sequence: int = Field(ge=1)
    state: MessageState
    provider_message_digest: str | None = Field(default=None, pattern=_DIGEST.pattern)
    failure_status: int | None = None
    failure_code: str | None = Field(default=None, pattern=_ERROR_CODE.pattern)

    @model_validator(mode="after")
    def validate_state(self) -> _MessageMutation:
        if self.message_send_time.tzinfo is None or self.message_send_time.utcoffset() is None:
            raise ValueError("message send time must include a timezone")
        if self.state == "pending" and (
            self.provider_message_digest is not None
            or self.failure_status is not None
            or self.failure_code is not None
        ):
            raise ValueError("pending message state is invalid")
        if self.state == "submitted" and (
            self.provider_message_digest is None
            or self.failure_status is not None
            or self.failure_code is not None
        ):
            raise ValueError("submitted message state is invalid")
        if self.state == "failed" and (
            self.provider_message_digest is not None
            or self.failure_status not in {502, 503}
            or self.failure_code is None
        ):
            raise ValueError("failed message state is invalid")
        return self


@dataclass(frozen=True, slots=True)
class MessageDispatch:
    mutation_path: str
    conversation_id: str
    participant_session_id: str
    role: Role
    message_id: str
    text: str
    request_digest: str
    request_id: str
    message_send_time: datetime
    state: MessageState
    provider_binding: ProviderBindingRecord | None
    failure_status: int | None
    failure_code: str | None
    record: StoredEventRecord
    created: bool


@dataclass(frozen=True, slots=True)
class MessageSendResult:
    event: CompanionEvent
    created: bool


class PairedMessageRepository:
    """Atomically own one mutation identity and its human transcript event."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        calls: CallLifecycleRepository,
        clock: Clock = _clock,
    ) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid paired message namespace")
        if calls.backend is not backend:
            raise ValueError("paired messages require the call lifecycle backend")
        self._backend = backend
        self._namespace = namespace
        self._calls = calls
        self._clock = clock
        self._root = f"namespaces/{namespace}/components/pairedMessages"

    def begin(
        self,
        *,
        actor: AuthorizedActor,
        call_id: str,
        message_id: str,
        text: str,
        idempotency_key: str,
        last_sequence: int,
    ) -> MessageDispatch:
        conversation = _safe_id(call_id, label="call ID")
        if not 8 <= len(message_id) <= 128 or not 8 <= len(idempotency_key) <= 128:
            raise CallLifecycleError(422, "INVALID_REQUEST", "The request is invalid.")
        message = message_id
        mutation_key = idempotency_key
        digest = _request_digest(
            {
                "conversation_id": conversation,
                "participant_session_id": actor.session_id,
                "role": actor.role,
                "message_id": message,
                "text": text,
            }
        )
        mutation_path = self._mutation_path(conversation, actor.session_id, mutation_key)
        event_repository = FirestoreEventRepository(
            self._backend,
            namespace=self._namespace,
            conversation_id=conversation,
            clock=self._clock,
        )

        def prepare(transaction: DocumentTransaction) -> MessageDispatch:
            call_value = transaction.get(self._calls.call_path(conversation))
            mutation_value = transaction.get(mutation_path)
            current_sequence = event_repository.latest_sequence_in_transaction(transaction)
            call = self._call(call_value, actor=actor, call_id=conversation)

            if mutation_value is not None:
                mutation = self._read_mutation(
                    mutation_value,
                    conversation_id=conversation,
                    participant_session_id=actor.session_id,
                    request_digest=digest,
                )
                record = event_repository.record_in_transaction(
                    transaction,
                    mutation.event_sequence,
                )
                self._require_event(record, mutation)
                binding = None
                if mutation.state == "pending":
                    binding = self._require_live_call(call, actor=actor)
                return self._dispatch(
                    mutation,
                    mutation_path=mutation_path,
                    record=record,
                    binding=binding,
                    created=False,
                )

            binding = self._require_live_call(call, actor=actor)
            if last_sequence != current_sequence:
                raise CallLifecycleError(
                    409,
                    "EVENT_REPLAY_GAP",
                    "Replay the latest conversation events before continuing.",
                )
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("paired message clock must include a timezone")
            request_id = (
                "message-"
                + uuid.uuid5(
                    uuid.NAMESPACE_URL,
                    f"{self._namespace}:{conversation}:{actor.session_id}:{_digest(mutation_key)}",
                ).hex
            )
            record = event_repository.append_in_transaction(
                transaction,
                "message.upsert",
                HumanMessageEventPayload(
                    message_id=message,
                    author_role="end_user" if actor.role == "caller" else "human_agent",
                    text=text,
                ),
                visible_to=frozenset({"caller", "agent"}),
            )
            mutation = _MessageMutation(
                conversation_id=conversation,
                participant_session_id=actor.session_id,
                role=actor.role,
                message_id=message,
                text=text,
                request_digest=digest,
                request_id=request_id,
                message_send_time=now,
                event_sequence=record.sequence,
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
        dispatch: MessageDispatch,
        *,
        provider_message_name: str,
    ) -> MessageDispatch:
        provider_digest = _digest(provider_message_name)
        return self._transition(
            dispatch,
            state="submitted",
            provider_message_digest=provider_digest,
            failure_status=None,
            failure_code=None,
        )

    def mark_failed(
        self,
        dispatch: MessageDispatch,
        *,
        failure_status: int,
        failure_code: str,
    ) -> MessageDispatch:
        if failure_status not in {502, 503} or _ERROR_CODE.fullmatch(failure_code) is None:
            raise ValueError("invalid paired message failure")
        return self._transition(
            dispatch,
            state="failed",
            provider_message_digest=None,
            failure_status=failure_status,
            failure_code=failure_code,
        )

    def _transition(
        self,
        dispatch: MessageDispatch,
        *,
        state: Literal["submitted", "failed"],
        provider_message_digest: str | None,
        failure_status: int | None,
        failure_code: str | None,
    ) -> MessageDispatch:
        def transition(transaction: DocumentTransaction) -> MessageDispatch:
            stored_value = transaction.get(dispatch.mutation_path)
            if stored_value is None:
                raise self._conflict()
            stored = self._read_mutation(
                stored_value,
                conversation_id=dispatch.conversation_id,
                participant_session_id=dispatch.participant_session_id,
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
            changed = stored.model_copy(
                update={
                    "state": state,
                    "provider_message_digest": provider_message_digest,
                    "failure_status": failure_status,
                    "failure_code": failure_code,
                }
            )
            _MessageMutation.model_validate(changed)
            transaction.set(dispatch.mutation_path, changed.model_dump(mode="python"))
            return self._dispatch(
                changed,
                mutation_path=dispatch.mutation_path,
                record=record,
                binding=None,
                created=False,
            )

        return self._backend.run_transaction(transition)

    def _dispatch(
        self,
        mutation: _MessageMutation,
        *,
        mutation_path: str,
        record: StoredEventRecord,
        binding: ProviderBindingRecord | None,
        created: bool,
    ) -> MessageDispatch:
        return MessageDispatch(
            mutation_path=mutation_path,
            conversation_id=mutation.conversation_id,
            participant_session_id=mutation.participant_session_id,
            role=mutation.role,
            message_id=mutation.message_id,
            text=mutation.text,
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

    def _mutation_path(
        self,
        conversation_id: str,
        session_id: str,
        key: str,
    ) -> str:
        return (
            f"{self._root}/conversations/{_digest(conversation_id)}/mutations/"
            f"{_digest(session_id)}-{_digest(key)}"
        )

    def _read_mutation(
        self,
        value: Document,
        *,
        conversation_id: str,
        participant_session_id: str,
        request_digest: str,
    ) -> _MessageMutation:
        try:
            mutation = _MessageMutation.model_validate(value)
        except ValidationError:
            raise self._conflict() from None
        if (
            mutation.conversation_id != conversation_id
            or mutation.participant_session_id != participant_session_id
            or mutation.request_digest != request_digest
        ):
            raise self._conflict()
        return mutation

    @staticmethod
    def _call(
        value: Document | None,
        *,
        actor: AuthorizedActor,
        call_id: str,
    ) -> CallRecord:
        try:
            call = CallRecord.model_validate(value)
        except (TypeError, ValueError, ValidationError):
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.") from None
        assigned = call.caller_session_id if actor.role == "caller" else call.agent_session_id
        if (
            call.id != call_id
            or assigned != actor.session_id
            or call.room_slug != actor.room_slug
            or call.room_generation != actor.room_generation
            or actor.active_call_id != call.id
        ):
            raise CallLifecycleError(404, "CALL_NOT_ASSIGNED", "This call is not assigned.")
        return call

    @staticmethod
    def _require_live_call(call: CallRecord, *, actor: AuthorizedActor) -> ProviderBindingRecord:
        del actor
        if call.modality == "voice":
            raise CallLifecycleError(
                409,
                "CALL_MODALITY_CONFLICT",
                "Voice calls do not accept typed turns.",
            )
        if (
            call.terminal_intent is not None
            or call.state not in {"active", "reconnecting"}
            or call.provider_setup_state != "ready"
            or call.provider_binding is None
        ):
            raise CallLifecycleError(
                409,
                "CALL_NOT_ACTIVE",
                "Messages are available only while the call is active.",
            )
        return call.provider_binding

    @staticmethod
    def _require_event(record: StoredEventRecord, mutation: _MessageMutation) -> None:
        payload = record.envelope.payload
        expected_role = "end_user" if mutation.role == "caller" else "human_agent"
        if (
            record.sequence != mutation.event_sequence
            or record.visible_to != frozenset({"caller", "agent"})
            or not isinstance(payload, HumanMessageEventPayload)
            or payload.message_id != mutation.message_id
            or payload.author_role != expected_role
            or payload.text != mutation.text
        ):
            raise CallLifecycleError(
                409,
                "EVENT_REPLAY_GAP",
                "The previous message is not available. Retry replay.",
            )

    @staticmethod
    def _conflict() -> CallLifecycleError:
        return CallLifecycleError(
            409,
            "IDEMPOTENCY_CONFLICT",
            "This idempotency key was already used for another message.",
        )


class PairedMessageService:
    """Authorize, persist, publish, then dispatch one exact provider request."""

    def __init__(
        self,
        *,
        authority: CallLifecycleService,
        repository: PairedMessageRepository,
        provider: DialogflowProviderLifecycleAdapter,
        publisher: CommittedEventPublisher,
        max_turn_chars: int = 4_000,
        rate_fence: OrdinaryMutationRateFence | None = None,
        clock: Clock = _clock,
        submission_locks: ConversationSubmissionLocks | None = None,
        translation_service: LiveTranslationService | None = None,
    ) -> None:
        if not 1 <= max_turn_chars <= 4_000:
            raise ValueError("invalid turn text limit")
        self.authority = authority
        self.repository = repository
        self.provider = provider
        self.publisher = publisher
        self.rate_fence = rate_fence
        self._clock = clock
        self._max_turn_chars = max_turn_chars
        self.submission_locks = submission_locks or ConversationSubmissionLocks()
        self.translation_service = translation_service

    def bind_translation_service(self, translation_service: LiveTranslationService | None) -> None:
        self.translation_service = translation_service

    def send(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        call_id: str,
        request: PairedMessageRequest,
    ) -> MessageSendResult:
        with self.submission_locks.hold(call_id):
            if len(request.text) > self._max_turn_chars:
                raise CallLifecycleError(
                    422,
                    "TURN_TEXT_TOO_LONG",
                    "The message exceeds the configured turn limit.",
                )
            actor, call = self.authority.require_live_assigned_participant(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                call_id=call_id,
            )
            if call.modality == "voice":
                raise CallLifecycleError(
                    409,
                    "CALL_MODALITY_CONFLICT",
                    "Voice calls do not accept typed turns.",
                )
            self._consume_rate(actor_id=f"paired:{actor.session_id}", call_id=call_id)
            try:
                dispatch = self.repository.begin(
                    actor=actor,
                    call_id=call_id,
                    message_id=request.message_id,
                    text=request.text,
                    idempotency_key=request.idempotency_key,
                    last_sequence=request.last_sequence,
                )
            except CallLifecycleError:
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
                    # Durable replay remains authoritative after a missed live publish.
                    pass
            if dispatch.state == "failed":
                raise CallLifecycleError(
                    dispatch.failure_status or 502,
                    dispatch.failure_code or "PROVIDER_MESSAGE_FAILED",
                    "The message could not be delivered.",
                )
            if dispatch.state == "submitted":
                return MessageSendResult(event=dispatch.record.envelope, created=False)
            binding = dispatch.provider_binding
            if binding is None:
                raise CallLifecycleError(
                    503,
                    "PROVIDER_MESSAGE_OUTCOME_UNKNOWN",
                    "The provider outcome is unknown. Retry the same message.",
                )
            wire_text = dispatch.text
            wire_lang = "en-US"
            pre_translated: dict[str, str] | None = None
            xlate = self.translation_service
            if xlate is not None and xlate.is_enabled(dispatch.conversation_id):
                wire_text, wire_lang, pre_translated = xlate.prepare_wire_turn(
                    call_id=dispatch.conversation_id,
                    role=dispatch.role,
                    text=dispatch.text,
                )
            try:
                send_kwargs: dict[str, object] = {}
                if wire_lang != "en-US":
                    send_kwargs["language_code"] = wire_lang
                submission = self.provider.send_human_message(
                    call_id=dispatch.conversation_id,
                    binding=binding,
                    role=dispatch.role,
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
                # The provider may have accepted the stable request; exact retry
                # safely resubmits it and reconciles the same provider identity.
                raise self._outcome_unknown() from None
            if xlate is not None:
                try:
                    xlate.emit_turn_translation(
                        call_id=dispatch.conversation_id,
                        message_id=dispatch.message_id,
                        role=dispatch.role,
                        text=dispatch.text,
                        pre_translated=pre_translated,
                        suggestion_results=getattr(submission, "suggestion_results", ()),
                    )
                except Exception:
                    pass
            return MessageSendResult(event=dispatch.record.envelope, created=dispatch.created)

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
        dispatch: MessageDispatch,
        *,
        status: int,
        code: str,
    ) -> Never:
        safe_code = code if code in _PUBLIC_PROVIDER_FAILURES else "PROVIDER_MESSAGE_FAILED"
        try:
            self.repository.mark_failed(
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
        raise CallLifecycleError(
            status,
            safe_code,
            "The message could not be delivered.",
        )

    @staticmethod
    def _outcome_unknown() -> CallLifecycleError:
        return CallLifecycleError(
            503,
            "PROVIDER_MESSAGE_OUTCOME_UNKNOWN",
            "The provider outcome is unknown. Retry the same message.",
        )


__all__ = [
    "MessageSendResult",
    "PairedMessageRepository",
    "PairedMessageRequest",
    "PairedMessageService",
]
