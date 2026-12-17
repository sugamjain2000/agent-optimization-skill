"""Durable Kit operation identities and Agent-only event transactions."""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from companion_gateway.events.models import (
    CompanionEvent,
    HostFeedbackEventPayload,
    OperationUpdateEventPayload,
    OperatorInquiryEventPayload,
    ProactiveGuidanceEventPayload,
    SummaryEventPayload,
    ToolExecutionEventPayload,
    ToolExecutionRecordPayload,
)
from companion_gateway.kit.gate_completion import GATE_ACTION_INDEX_SCHEMA, gate_action_index_path
from companion_gateway.kit.models import FeedbackRating, FeedbackReason, KitError
from companion_gateway.provider_events.models import PROVIDER_INQUIRY_FAILURE_MESSAGE
from companion_gateway.runtime.documents import Document, DocumentBackend, DocumentTransaction
from companion_gateway.runtime.firestore_events import EventAppend, FirestoreEventRepository
from companion_gateway.runtime.store import StoredEventRecord

_NAMESPACE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_SCHEMA = "kit_inquiry_dispatch_v1"
_SUMMARY_SCHEMA = "kit_summary_dispatch_v1"
_MUTATION_SCHEMA = "kit_mutation_v1"
_SUMMARY_ACTION_SCHEMA = "kit_summary_action_v1"
_SUGGESTION_INDEX_SCHEMA = "kit_suggestion_index_v1"
_FEEDBACK_SCHEMA_V1 = "kit_feedback_v1"
_FEEDBACK_SCHEMA = "kit_feedback_v2"
_FEEDBACK_MUTATION_SCHEMA = "kit_feedback_mutation_v1"
_GATE_MUTATION_SCHEMA = "kit_gate_mutation_v1"
_SUMMARY_DEADLINE_SECONDS = 120
Clock = Callable[[], datetime]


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
        raise KitError(422, "INVALID_REQUEST", f"The {label} is invalid.")
    return value


@dataclass(frozen=True, slots=True)
class InquiryDispatch:
    conversation_id: str
    operation_id: str
    inquiry_id: str
    request_id: str
    query: str
    message_send_time: datetime
    request_digest: str
    state: str
    failure_status: int | None
    failure_code: str | None
    failure_retryable: bool | None
    provider_submitted: bool
    created: bool
    records: tuple[StoredEventRecord, ...]


@dataclass(frozen=True, slots=True)
class SummaryDispatch:
    conversation_id: str
    operation_id: str
    request_id: str
    request_digest: str
    state: Literal["submitted", "waiting", "completed", "failed"]
    dispatch_started: bool
    provider_submitted: bool
    failure_status: int | None
    failure_code: str | None
    created: bool
    records: tuple[StoredEventRecord, ...]
    started_at: datetime | None = None
    deadline_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FeedbackResult:
    event: CompanionEvent
    record: StoredEventRecord
    changed: bool


@dataclass(frozen=True, slots=True)
class GateDispatch:
    """One idempotent kit-gate dispatch, keyed by (call, tool_call_id, action)."""

    conversation_id: str
    operation_id: str
    tool_call_id: str
    action: str
    already_dispatched: bool
    records: tuple[StoredEventRecord, ...]
    failure_status: int | None = None
    failure_code: str | None = None


@dataclass(frozen=True, slots=True)
class _SuggestionIndexUpdate:
    path: str
    suggestion_id: str
    content_id: str | None
    event_position: int


@dataclass(frozen=True, slots=True)
class _KitProviderEventPlan:
    events: tuple[EventAppend, ...]
    suggestion_updates: tuple[_SuggestionIndexUpdate, ...]
    summary_operation_path: str | None = None
    summary_operation_value: Document | None = None
    gate_action_deletions: tuple[str, ...] = ()

    def apply(
        self,
        transaction: DocumentTransaction,
        records: tuple[StoredEventRecord, ...],
    ) -> None:
        if len(records) != len(self.events):
            raise ValueError("Kit provider event plan is inconsistent")
        for update in self.suggestion_updates:
            record = records[update.event_position]
            transaction.set(
                update.path,
                {
                    "schema_version": _SUGGESTION_INDEX_SCHEMA,
                    "conversation_id": record.envelope.conversation_id,
                    "suggestion_id": update.suggestion_id,
                    "content_id": update.content_id,
                    "suggestion_event_sequence": record.sequence,
                },
            )
        if self.summary_operation_path is not None:
            if self.summary_operation_value is None:
                raise ValueError("summary completion plan is inconsistent")
            transaction.set(self.summary_operation_path, self.summary_operation_value)
        for path in self.gate_action_deletions:
            transaction.delete(path)


class KitOperationRepository:
    """Persist mutation identity before an idempotent provider side effect."""

    def __init__(
        self,
        backend: DocumentBackend,
        *,
        namespace: str,
        clock: Clock = _clock,
    ) -> None:
        if _NAMESPACE.fullmatch(namespace) is None:
            raise ValueError("invalid Kit namespace")
        self._backend = backend
        self._namespace = namespace
        self._clock = clock
        self._root = f"namespaces/{namespace}/components/kit"

    def begin_inquiry(
        self,
        *,
        conversation_id: str,
        operation_id: str,
        inquiry_id: str,
        idempotency_key: str,
        query: str,
        last_sequence: int | None,
    ) -> InquiryDispatch:
        conversation = _safe_id(conversation_id, label="conversation")
        operation = _safe_id(operation_id, label="operation")
        inquiry = _safe_id(inquiry_id, label="inquiry")
        mutation = _safe_id(idempotency_key, label="idempotency key")
        digest = _request_digest(
            {
                "conversation_id": conversation,
                "operation_id": operation,
                "inquiry_id": inquiry,
                "idempotency_key": mutation,
                "query": query,
            }
        )
        mutation_path = self._mutation_path(conversation, mutation)
        operation_path = self._operation_path(conversation, operation)

        def begin(transaction: DocumentTransaction) -> InquiryDispatch:
            mutation_value = transaction.get(mutation_path)
            operation_value = transaction.get(operation_path)
            if mutation_value is not None or operation_value is not None:
                if mutation_value is None or operation_value is None:
                    raise self._conflict()
                return self._existing(
                    mutation_value,
                    operation_value,
                    conversation_id=conversation,
                    operation_id=operation,
                    inquiry_id=inquiry,
                    request_digest=digest,
                    query=query,
                )

            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("Kit clock must include a timezone")
            request_id = f"kit-{uuid.uuid5(uuid.NAMESPACE_URL, f'{self._namespace}:{digest}').hex}"
            event_repository = FirestoreEventRepository(
                self._backend,
                namespace=self._namespace,
                conversation_id=conversation,
                clock=lambda: now,
            )
            current_sequence = event_repository.latest_sequence_in_transaction(transaction)
            if last_sequence is not None and last_sequence != current_sequence:
                raise KitError(
                    409,
                    "EVENT_REPLAY_GAP",
                    "Replay the latest conversation events before continuing.",
                )
            records = event_repository.append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="operator.inquiry",
                        payload=OperatorInquiryEventPayload(
                            inquiry_id=inquiry,
                            question=query,
                            operation_id=operation,
                            occurred_at=now,
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=operation,
                            state="submitted",
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    "schema_version": _SCHEMA,
                    "conversation_id": conversation,
                    "operation_id": operation,
                    "inquiry_id": inquiry,
                    "request_id": request_id,
                    "request_digest": digest,
                    "query": query,
                    "message_send_time": now.isoformat(),
                    "state": "submitted",
                    "failure_status": None,
                    "failure_code": None,
                    "failure_retryable": None,
                    "provider_submitted": False,
                },
            )
            transaction.set(
                mutation_path,
                {
                    "schema_version": _MUTATION_SCHEMA,
                    "operation_id": operation,
                    "request_digest": digest,
                },
            )
            return InquiryDispatch(
                conversation_id=conversation,
                operation_id=operation,
                inquiry_id=inquiry,
                request_id=request_id,
                query=query,
                message_send_time=now,
                request_digest=digest,
                state="submitted",
                failure_status=None,
                failure_code=None,
                failure_retryable=None,
                provider_submitted=False,
                created=True,
                records=records,
            )

        return self._backend.run_transaction(begin)

    def mark_provider_submitted(self, dispatch: InquiryDispatch) -> InquiryDispatch:
        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def mark(transaction: DocumentTransaction) -> InquiryDispatch:
            value = transaction.get(operation_path)
            if value is None:
                raise self._conflict()
            existing = self._read_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                inquiry_id=dispatch.inquiry_id,
                request_digest=dispatch.request_digest,
                query=dispatch.query,
            )
            if existing.provider_submitted:
                return existing
            if existing.state != "submitted":
                raise self._conflict()
            transaction.set(operation_path, {**value, "provider_submitted": True})
            return replace(existing, provider_submitted=True)

        return self._backend.run_transaction(mark)

    def fail_inquiry(
        self,
        dispatch: InquiryDispatch,
        *,
        failure_status: int,
    ) -> InquiryDispatch:
        """Commit one safe terminal failure event for a known provider rejection."""

        if failure_status not in {502, 503}:
            raise ValueError("invalid Kit failure status")
        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def fail(transaction: DocumentTransaction) -> InquiryDispatch:
            value = transaction.get(operation_path)
            if value is None:
                raise self._conflict()
            existing = self._read_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                inquiry_id=dispatch.inquiry_id,
                request_digest=dispatch.request_digest,
                query=dispatch.query,
            )
            if existing.state == "failed":
                if existing.failure_status != failure_status:
                    raise self._conflict()
                return existing
            if existing.state != "submitted" or existing.provider_submitted:
                raise self._conflict()
            event_repository = FirestoreEventRepository(
                self._backend,
                namespace=self._namespace,
                conversation_id=dispatch.conversation_id,
                clock=self._clock,
            )
            records = event_repository.append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=dispatch.operation_id,
                            state="failed",
                            error_message="Companion could not start the request.",
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    **value,
                    "state": "failed",
                    "failure_status": failure_status,
                    "failure_code": "COMPANION_REQUEST_FAILED",
                    "failure_retryable": failure_status == 503,
                },
            )
            return replace(
                existing,
                state="failed",
                failure_status=failure_status,
                failure_code="COMPANION_REQUEST_FAILED",
                failure_retryable=failure_status == 503,
                records=records,
            )

        return self._backend.run_transaction(fail)

    def fail_inquiry_answer(
        self,
        dispatch: InquiryDispatch,
    ) -> InquiryDispatch:
        """Fail an inquiry the provider answered with an error result.

        Distinct from ``fail_inquiry``: the provider accepted the request and
        its inline response carried the error, so the operation fails with
        ``PROVIDER_INQUIRY_FAILED`` and the fixed safe message rather than a
        dispatch failure. The provider message correlation is registered
        separately with ``resolution="failed"`` so a pushed copy of the same
        error can never emit a second terminal update (REQ 19).
        """

        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def fail(transaction: DocumentTransaction) -> InquiryDispatch:
            value = transaction.get(operation_path)
            if value is None:
                raise self._conflict()
            existing = self._read_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                inquiry_id=dispatch.inquiry_id,
                request_digest=dispatch.request_digest,
                query=dispatch.query,
            )
            if existing.state == "failed":
                if existing.failure_code != "PROVIDER_INQUIRY_FAILED":
                    raise self._conflict()
                return existing
            if existing.state != "submitted" or existing.provider_submitted:
                raise self._conflict()
            event_repository = FirestoreEventRepository(
                self._backend,
                namespace=self._namespace,
                conversation_id=dispatch.conversation_id,
                clock=self._clock,
            )
            records = event_repository.append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=dispatch.operation_id,
                            state="failed",
                            error_message=PROVIDER_INQUIRY_FAILURE_MESSAGE,
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    **value,
                    "state": "failed",
                    "failure_status": 502,
                    "failure_code": "PROVIDER_INQUIRY_FAILED",
                    "failure_retryable": False,
                },
            )
            return replace(
                existing,
                state="failed",
                failure_status=502,
                failure_code="PROVIDER_INQUIRY_FAILED",
                failure_retryable=False,
                records=records,
            )

        return self._backend.run_transaction(fail)

    def begin_summary(
        self,
        *,
        conversation_id: str,
        operation_id: str,
        idempotency_key: str,
        sections: Sequence[str] | None,
        last_sequence: int | None,
    ) -> SummaryDispatch:
        """Create the call's one durable summary action before provider I/O."""

        conversation = _safe_id(conversation_id, label="conversation")
        operation = _safe_id(operation_id, label="operation")
        mutation = _safe_id(idempotency_key, label="idempotency key")
        digest = _request_digest(
            {
                "conversation_id": conversation,
                "operation_id": operation,
                "idempotency_key": mutation,
                # Accepted for Kit compatibility. Provider configuration owns
                # actual sections, but changed input still conflicts exactly.
                "sections": list(sections) if sections is not None else None,
            }
        )
        mutation_path = self._mutation_path(conversation, mutation)
        operation_path = self._operation_path(conversation, operation)
        action_path = self._summary_action_path(conversation)

        def begin(transaction: DocumentTransaction) -> SummaryDispatch:
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("Kit clock must include a timezone")
            mutation_value = transaction.get(mutation_path)
            operation_value = transaction.get(operation_path)
            action_value = transaction.get(action_path)
            if mutation_value is not None or operation_value is not None:
                if mutation_value is None or operation_value is None:
                    raise self._conflict()
                dispatch = self._existing_summary(
                    mutation_value,
                    operation_value,
                    conversation_id=conversation,
                    operation_id=operation,
                    request_digest=digest,
                )
                effective_deadline = (
                    dispatch.deadline_at
                    if dispatch.deadline_at is not None
                    else (dispatch.started_at + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS) if dispatch.started_at else None)
                )
                if dispatch.state in {"waiting", "submitted"} and effective_deadline is not None and now >= effective_deadline:
                    records = self._event_repository(conversation, clock=lambda: now).append_many_in_transaction(
                        transaction,
                        (
                            EventAppend(
                                kind="operation.update",
                                payload=OperationUpdateEventPayload(
                                    operation_id=operation,
                                    state="failed",
                                    error_message="Companion summary request timed out.",
                                ),
                                visible_to=frozenset({"agent"}),
                            ),
                        ),
                    )
                    updated_op = {
                        **operation_value,
                        "state": "failed",
                        "failure_status": 504,
                        "failure_code": "SUMMARY_REQUEST_TIMEOUT",
                    }
                    transaction.set(operation_path, updated_op)
                    dispatch = replace(
                        dispatch,
                        state="failed",
                        failure_status=504,
                        failure_code="SUMMARY_REQUEST_TIMEOUT",
                        records=records,
                    )

                if dispatch.state != "failed":
                    self._require_summary_action(action_value, dispatch)
                return dispatch

            event_repository = self._event_repository(conversation, clock=lambda: now)
            current_sequence = event_repository.latest_sequence_in_transaction(transaction)
            if last_sequence is not None and last_sequence != current_sequence:
                raise KitError(
                    409,
                    "EVENT_REPLAY_GAP",
                    "Replay the latest conversation events before continuing.",
                )

            events_to_append: list[EventAppend] = []
            updated_prev: Document | None = None
            prev_operation_path: str | None = None
            if action_value is not None:
                prev_operation_id = action_value.get("operation_id")
                if (
                    set(action_value) != {"schema_version", "conversation_id", "operation_id"}
                    or action_value.get("schema_version") != _SUMMARY_ACTION_SCHEMA
                    or action_value.get("conversation_id") != conversation
                    or not isinstance(prev_operation_id, str)
                ):
                    raise self._conflict()
                prev_operation_path = self._operation_path(conversation, prev_operation_id)
                prev_op_value = transaction.get(prev_operation_path)
                if prev_op_value is None:
                    raise self._conflict()
                prev_dispatch = self._read_summary_operation(
                    prev_op_value,
                    conversation_id=conversation,
                    operation_id=prev_operation_id,
                )
                prev_deadline = (
                    prev_dispatch.deadline_at
                    if prev_dispatch.deadline_at is not None
                    else (prev_dispatch.started_at + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS) if prev_dispatch.started_at else None)
                )
                if prev_dispatch.state in {"waiting", "submitted"} and prev_deadline is not None and now >= prev_deadline:
                    events_to_append.append(
                        EventAppend(
                            kind="operation.update",
                            payload=OperationUpdateEventPayload(
                                operation_id=prev_operation_id,
                                state="failed",
                                error_message="Companion summary request timed out.",
                            ),
                            visible_to=frozenset({"agent"}),
                        )
                    )
                    updated_prev = {
                        **prev_op_value,
                        "state": "failed",
                        "failure_status": 504,
                        "failure_code": "SUMMARY_REQUEST_TIMEOUT",
                    }
                    prev_dispatch = replace(
                        prev_dispatch,
                        state="failed",
                        failure_status=504,
                        failure_code="SUMMARY_REQUEST_TIMEOUT",
                    )

                if prev_dispatch.state != "failed":
                    raise KitError(
                        409,
                        "SUMMARY_ALREADY_REQUESTED",
                        "This call already has a summary action.",
                    )

            request_id = f"summary-{uuid.uuid5(uuid.NAMESPACE_URL, f'{self._namespace}:{digest}').hex}"
            events_to_append.append(
                EventAppend(
                    kind="operation.update",
                    payload=OperationUpdateEventPayload(
                        operation_id=operation,
                        state="submitted",
                    ),
                    visible_to=frozenset({"agent"}),
                )
            )
            records = event_repository.append_many_in_transaction(
                transaction,
                events_to_append,
            )
            if updated_prev is not None and prev_operation_path is not None:
                transaction.set(prev_operation_path, updated_prev)
            deadline_at = now + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS)
            operation_document: Document = {
                "schema_version": _SUMMARY_SCHEMA,
                "conversation_id": conversation,
                "operation_id": operation,
                "request_id": request_id,
                "request_digest": digest,
                "started_at": now.isoformat(),
                "deadline_at": deadline_at.isoformat(),
                "state": "submitted",
                "dispatch_started": False,
                "provider_submitted": False,
                "failure_status": None,
                "failure_code": None,
            }
            transaction.set(operation_path, operation_document)
            transaction.set(
                mutation_path,
                {
                    "schema_version": _MUTATION_SCHEMA,
                    "operation_id": operation,
                    "request_digest": digest,
                },
            )
            transaction.set(
                action_path,
                {
                    "schema_version": _SUMMARY_ACTION_SCHEMA,
                    "conversation_id": conversation,
                    "operation_id": operation,
                },
            )
            return self._read_summary_operation(
                operation_document,
                conversation_id=conversation,
                operation_id=operation,
                request_digest=digest,
                created=True,
                records=records,
            )

        return self._backend.run_transaction(begin)

    def claim_summary_dispatch(self, dispatch: SummaryDispatch) -> tuple[SummaryDispatch, bool]:
        """Persist dispatch intent first; an exact retry never duplicates it."""

        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def claim(transaction: DocumentTransaction) -> tuple[SummaryDispatch, bool]:
            value = transaction.get(operation_path)
            current = self._read_summary_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                request_digest=dispatch.request_digest,
            )
            if current.dispatch_started or current.state != "submitted":
                return current, False
            updated = {**cast(Document, value), "dispatch_started": True}
            transaction.set(operation_path, updated)
            return replace(current, dispatch_started=True), True

        return self._backend.run_transaction(claim)

    def retry_summary(self, dispatch: SummaryDispatch) -> SummaryDispatch:
        """Re-arm an exact request after a known retryable provider rejection."""

        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def retry(transaction: DocumentTransaction) -> SummaryDispatch:
            value = transaction.get(operation_path)
            current = self._read_summary_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                request_digest=dispatch.request_digest,
            )
            if current.state != "failed":
                return current
            if current.failure_status != 503 or current.failure_code != "SUMMARY_REQUEST_FAILED":
                return current
            records = self._event_repository(dispatch.conversation_id).append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=dispatch.operation_id,
                            state="submitted",
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    **cast(Document, value),
                    "state": "submitted",
                    "dispatch_started": False,
                    "provider_submitted": False,
                    "failure_status": None,
                    "failure_code": None,
                },
            )
            return replace(
                current,
                state="submitted",
                dispatch_started=False,
                provider_submitted=False,
                failure_status=None,
                failure_code=None,
                records=records,
            )

        return self._backend.run_transaction(retry)

    def complete_summary(
        self,
        dispatch: SummaryDispatch,
        *,
        summary: SummaryEventPayload,
    ) -> SummaryDispatch:
        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def complete(transaction: DocumentTransaction) -> SummaryDispatch:
            now = self._clock()
            value = transaction.get(operation_path)
            current = self._read_summary_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                request_digest=dispatch.request_digest,
            )
            if current.state == "completed":
                return current
            if current.state == "failed" or not current.dispatch_started:
                raise self._conflict()
            deadline = (
                current.deadline_at
                if current.deadline_at is not None
                else (current.started_at + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS) if current.started_at else None)
            )
            if deadline is not None and now >= deadline:
                raise self._conflict()
            action = transaction.get(self._summary_action_path(dispatch.conversation_id))
            if action is None or action.get("operation_id") != dispatch.operation_id:
                raise self._conflict()
            records = self._event_repository(dispatch.conversation_id).append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="companion.surface.upsert",
                        payload=summary,
                        visible_to=frozenset({"agent"}),
                    ),
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=dispatch.operation_id,
                            state="completed",
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    **cast(Document, value),
                    "state": "completed",
                    "provider_submitted": True,
                    "failure_status": None,
                    "failure_code": None,
                },
            )
            return replace(
                current,
                state="completed",
                provider_submitted=True,
                records=records,
            )

        return self._backend.run_transaction(complete)

    def wait_summary(self, dispatch: SummaryDispatch) -> SummaryDispatch:
        return self._transition_summary_failure(
            dispatch,
            state="waiting",
            failure_status=503,
            failure_code="SUMMARY_REQUEST_OUTCOME_UNKNOWN",
            message="Companion may have received the summary request.",
        )

    def fail_summary(self, dispatch: SummaryDispatch, *, failure_status: int) -> SummaryDispatch:
        if failure_status not in {502, 503, 504}:
            raise ValueError("invalid summary failure status")
        return self._transition_summary_failure(
            dispatch,
            state="failed",
            failure_status=failure_status,
            failure_code="SUMMARY_REQUEST_FAILED",
            message="Companion could not generate the summary.",
        )

    def timeout_summary(self, dispatch: SummaryDispatch) -> SummaryDispatch:
        return self._transition_summary_failure(
            dispatch,
            state="failed",
            failure_status=504,
            failure_code="SUMMARY_REQUEST_TIMEOUT",
            message="Companion summary request timed out.",
        )

    def expire_summary_deadline(
        self,
        *,
        conversation_id: str,
        operation_id: str | None = None,
    ) -> SummaryDispatch | None:
        conversation = _safe_id(conversation_id, label="conversation")
        action_path = self._summary_action_path(conversation)

        def expire(transaction: DocumentTransaction) -> SummaryDispatch | None:
            now = self._clock()
            target_op_id = operation_id
            if target_op_id is None:
                action = transaction.get(action_path)
                if action is None:
                    return None
                raw_op_id = action.get("operation_id")
                if not isinstance(raw_op_id, str):
                    return None
                target_op_id = raw_op_id
            op_path = self._operation_path(conversation, target_op_id)
            op_val = transaction.get(op_path)
            if op_val is None:
                return None
            dispatch = self._read_summary_operation(
                op_val,
                conversation_id=conversation,
                operation_id=target_op_id,
            )
            deadline = (
                dispatch.deadline_at
                if dispatch.deadline_at is not None
                else (dispatch.started_at + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS) if dispatch.started_at else None)
            )
            if dispatch.state in {"submitted", "waiting"} and deadline is not None and now >= deadline:
                records = self._event_repository(conversation, clock=lambda: now).append_many_in_transaction(
                    transaction,
                    (
                        EventAppend(
                            kind="operation.update",
                            payload=OperationUpdateEventPayload(
                                operation_id=target_op_id,
                                state="failed",
                                error_message="Companion summary request timed out.",
                            ),
                            visible_to=frozenset({"agent"}),
                        ),
                    ),
                )
                updated = {
                    **op_val,
                    "state": "failed",
                    "failure_status": 504,
                    "failure_code": "SUMMARY_REQUEST_TIMEOUT",
                }
                transaction.set(op_path, updated)
                return replace(
                    dispatch,
                    state="failed",
                    failure_status=504,
                    failure_code="SUMMARY_REQUEST_TIMEOUT",
                    records=records,
                )
            return None

        return self._backend.run_transaction(expire)

    def _transition_summary_failure(
        self,
        dispatch: SummaryDispatch,
        *,
        state: Literal["waiting", "failed"],
        failure_status: int,
        failure_code: str,
        message: str,
    ) -> SummaryDispatch:
        operation_path = self._operation_path(dispatch.conversation_id, dispatch.operation_id)

        def transition(transaction: DocumentTransaction) -> SummaryDispatch:
            value = transaction.get(operation_path)
            current = self._read_summary_operation(
                value,
                conversation_id=dispatch.conversation_id,
                operation_id=dispatch.operation_id,
                request_digest=dispatch.request_digest,
            )
            if current.state == state:
                if current.failure_status != failure_status or current.failure_code != failure_code:
                    raise self._conflict()
                return current
            if current.state == "completed" or current.state == "failed" or not current.dispatch_started:
                raise self._conflict()
            records = self._event_repository(dispatch.conversation_id).append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="operation.update",
                        payload=OperationUpdateEventPayload(
                            operation_id=dispatch.operation_id,
                            state=state,
                            error_message=message,
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                operation_path,
                {
                    **cast(Document, value),
                    "state": state,
                    "failure_status": failure_status,
                    "failure_code": failure_code,
                },
            )
            return replace(
                current,
                state=state,
                failure_status=failure_status,
                failure_code=failure_code,
                records=records,
            )

        return self._backend.run_transaction(transition)

    def prepare_provider_events(
        self,
        transaction: DocumentTransaction,
        *,
        conversation_id: str,
        events: Sequence[EventAppend],
    ) -> _KitProviderEventPlan:
        """Plan safe suggestion indexing and exact delayed-summary completion."""

        conversation = _safe_id(conversation_id, label="conversation")
        planned = tuple(events)
        suggestion_updates: list[_SuggestionIndexUpdate] = []
        for position, event in enumerate(planned):
            if not isinstance(event.payload, ProactiveGuidanceEventPayload):
                continue
            path = self._suggestion_index_path(conversation, event.payload.guidance_id)
            current = transaction.get(path)
            if current is not None and (
                current.get("schema_version") != _SUGGESTION_INDEX_SCHEMA
                or current.get("conversation_id") != conversation
                or current.get("suggestion_id") != event.payload.guidance_id
                or isinstance(current.get("suggestion_event_sequence"), bool)
                or not isinstance(current.get("suggestion_event_sequence"), int)
            ):
                raise ValueError("suggestion index is incompatible")
            suggestion_updates.append(
                _SuggestionIndexUpdate(
                    path=path,
                    suggestion_id=event.payload.guidance_id,
                    content_id=event.payload.content_id,
                    event_position=position,
                )
            )

        summaries = [event for event in planned if isinstance(event.payload, SummaryEventPayload)]
        if len(summaries) > 1:
            raise ValueError("provider delivery contains multiple summaries")
        operation_path: str | None = None
        operation_value: Document | None = None
        if summaries:
            action = transaction.get(self._summary_action_path(conversation))
            if action is not None:
                operation_id = action.get("operation_id")
                if (
                    set(action) != {"schema_version", "conversation_id", "operation_id"}
                    or action.get("schema_version") != _SUMMARY_ACTION_SCHEMA
                    or action.get("conversation_id") != conversation
                    or not isinstance(operation_id, str)
                ):
                    raise ValueError("summary action is incompatible")
                operation_path = self._operation_path(conversation, operation_id)
                current_value = transaction.get(operation_path)
                summary_dispatch = self._read_summary_operation(
                    current_value,
                    conversation_id=conversation,
                    operation_id=operation_id,
                )
                now = self._clock()
                deadline = (
                    summary_dispatch.deadline_at
                    if summary_dispatch.deadline_at is not None
                    else (summary_dispatch.started_at + timedelta(seconds=_SUMMARY_DEADLINE_SECONDS) if summary_dispatch.started_at else None)
                )
                expired = deadline is not None and now >= deadline
                if (
                    summary_dispatch.state in {"submitted", "waiting"}
                    and summary_dispatch.dispatch_started
                    and not expired
                ):
                    planned = (
                        *planned,
                        EventAppend(
                            kind="operation.update",
                            payload=OperationUpdateEventPayload(
                                operation_id=operation_id,
                                state="completed",
                            ),
                            visible_to=frozenset({"agent"}),
                        ),
                    )
                    operation_value = {
                        **cast(Document, current_value),
                        "state": "completed",
                        "provider_submitted": True,
                        "failure_status": None,
                        "failure_code": None,
                    }
                else:
                    operation_path = None

        gate_action_deletions: list[str] = []
        for event in planned:
            if isinstance(event.payload, ToolExecutionEventPayload):
                execution = event.payload.execution
                if execution.state in {"FAILED", "CANCELLED"}:
                    action_path = gate_action_index_path(self._namespace, conversation, execution.action)
                    if transaction.get(action_path) is not None:
                        gate_action_deletions.append(action_path)

        return _KitProviderEventPlan(
            events=planned,
            suggestion_updates=tuple(suggestion_updates),
            summary_operation_path=operation_path,
            summary_operation_value=operation_value,
            gate_action_deletions=tuple(gate_action_deletions),
        )

    def rate_feedback(
        self,
        *,
        conversation_id: str,
        feedback_principal_id: str,
        idempotency_key: str,
        request_digest: str,
        suggestion_id: str,
        rating: FeedbackRating,
        reason_code: FeedbackReason | None,
        last_sequence: int,
    ) -> FeedbackResult:
        """Persist one current verdict and privacy-safe Agent-only echo."""

        conversation = _safe_id(conversation_id, label="conversation")
        principal = _safe_id(feedback_principal_id, label="feedback principal")
        mutation = _safe_id(idempotency_key, label="idempotency key")
        suggestion = _safe_id(suggestion_id, label="suggestion")
        mutation_path = self._feedback_mutation_path(conversation, mutation)
        feedback_path = self._feedback_path(conversation, principal, suggestion)
        suggestion_path = self._suggestion_index_path(conversation, suggestion)

        def rate(transaction: DocumentTransaction) -> FeedbackResult:
            mutation_value = transaction.get(mutation_path)
            feedback_value = transaction.get(feedback_path)
            suggestion_value = transaction.get(suggestion_path)
            event_repository = self._event_repository(conversation)
            current_sequence = event_repository.latest_sequence_in_transaction(transaction)

            if mutation_value is not None:
                if (
                    set(mutation_value) != {"schema_version", "request_digest", "feedback_event_sequence"}
                    or mutation_value.get("schema_version") != _FEEDBACK_MUTATION_SCHEMA
                    or mutation_value.get("request_digest") != request_digest
                    or isinstance(mutation_value.get("feedback_event_sequence"), bool)
                    or not isinstance(mutation_value.get("feedback_event_sequence"), int)
                ):
                    raise self._conflict()
                record = event_repository.record_in_transaction(
                    transaction,
                    cast(int, mutation_value["feedback_event_sequence"]),
                )
                self._require_feedback_record(record, suggestion_id=suggestion)
                return FeedbackResult(record.envelope, record, False)

            if last_sequence != current_sequence:
                raise KitError(
                    409,
                    "EVENT_REPLAY_GAP",
                    "Replay the latest conversation events before continuing.",
                )
            suggestion_sequence, content_id = self._read_suggestion_index(
                suggestion_value,
                conversation_id=conversation,
                suggestion_id=suggestion,
            )
            suggestion_record = event_repository.record_in_transaction(
                transaction,
                suggestion_sequence,
            )
            if (
                suggestion_record.visible_to != frozenset({"agent"})
                or not isinstance(suggestion_record.envelope.payload, ProactiveGuidanceEventPayload)
                or suggestion_record.envelope.payload.guidance_id != suggestion
                or suggestion_record.envelope.payload.content_id != content_id
            ):
                raise KitError(404, "SUGGESTION_NOT_FOUND", "Suggestion not found.")

            current_feedback = self._read_feedback_document(
                feedback_value,
                conversation_id=conversation,
                feedback_principal_id=principal,
                suggestion_id=suggestion,
            )
            if current_feedback is not None and (
                current_feedback["rating"],
                current_feedback["reason_code"],
            ) == (rating, reason_code):
                record = event_repository.record_in_transaction(
                    transaction,
                    cast(int, current_feedback["feedback_event_sequence"]),
                )
                self._require_feedback_record(record, suggestion_id=suggestion)
                transaction.set(
                    mutation_path,
                    {
                        "schema_version": _FEEDBACK_MUTATION_SCHEMA,
                        "request_digest": request_digest,
                        "feedback_event_sequence": record.sequence,
                    },
                )
                return FeedbackResult(record.envelope, record, False)

            feedback_id = f"sfb_{_digest(f'{principal}:{suggestion}')[:24]}"
            feedback_record = event_repository.append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="host.feedback",
                        payload=HostFeedbackEventPayload(
                            feedback_id=feedback_id,
                            suggestion_id=suggestion,
                            rating=rating,
                            reason_code=reason_code,
                            sequence=suggestion_sequence,
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )[0]
            now = self._clock()
            if now.tzinfo is None or now.utcoffset() is None:
                raise ValueError("Kit clock must include a timezone")
            transaction.set(
                feedback_path,
                {
                    "schema_version": _FEEDBACK_SCHEMA,
                    "conversation_id": conversation,
                    "feedback_principal_digest": _digest(principal),
                    "suggestion_id": suggestion,
                    "content_id": content_id,
                    "suggestion_event_sequence": suggestion_sequence,
                    "feedback_id": feedback_id,
                    "rating": rating,
                    "reason_code": reason_code,
                    # No retention policy is configured, so free text is not stored.
                    "edited_text_retained": False,
                    "feedback_event_sequence": feedback_record.sequence,
                    "created_at": (
                        current_feedback["created_at"] if current_feedback is not None else now.isoformat()
                    ),
                    "updated_at": now.isoformat(),
                },
            )
            transaction.set(
                mutation_path,
                {
                    "schema_version": _FEEDBACK_MUTATION_SCHEMA,
                    "request_digest": request_digest,
                    "feedback_event_sequence": feedback_record.sequence,
                },
            )
            return FeedbackResult(feedback_record.envelope, feedback_record, True)

        return self._backend.run_transaction(rate)

    def begin_gate(
        self,
        *,
        conversation_id: str,
        tool_call_id: str,
        action: str,
        display_name: str,
        tool: str,
        tool_action: str,
        overrides: Mapping[str, str] | None = None,
        pending: bool = True,
        approval_reference: str | None = None,
        approved_parameters: Mapping[str, str] | None = None,
    ) -> GateDispatch:
        """One durable decision per execution; retries retain the first edits.

        Read the old per-action identity for existing deployments. New decisions
        bind the action and edited values together before any provider dispatch.
        """

        conversation = _safe_id(conversation_id, label="conversation")
        execution = _safe_id(tool_call_id, label="tool call")
        if action not in {"CONFIRM", "REJECT"}:
            raise KitError(422, "INVALID_REQUEST", "The request is invalid.")
        identity = {"conversation_id": conversation, "tool_call_id": execution, "action": action}
        edits = dict(overrides or {})
        digest = _request_digest({**identity, "overrides": edits})
        legacy_digest = _request_digest(identity)
        operation_id = f"gate-operation-{digest[:24]}"
        mutation_path = self._gate_mutation_path(conversation, execution)
        legacy_path = self._gate_mutation_path(conversation, f"{execution}:{action}")
        opposite_action = "REJECT" if action == "CONFIRM" else "CONFIRM"
        opposite_path = self._gate_mutation_path(conversation, f"{execution}:{opposite_action}")
        action_path = gate_action_index_path(self._namespace, conversation, tool_action)

        def begin(transaction: DocumentTransaction) -> GateDispatch:
            event_repository = self._event_repository(conversation)
            mutation_value = transaction.get(mutation_path)
            legacy_value = transaction.get(legacy_path)
            opposite_value = transaction.get(opposite_path)
            action_value = transaction.get(action_path)
            expected_digest = digest
            if opposite_value is not None:
                raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal already has a decision.")
            if mutation_value is None and legacy_value is not None:
                if edits:
                    raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal already has a decision.")
                mutation_value = legacy_value
                expected_digest = legacy_digest
            if mutation_value is not None:
                if (
                    set(mutation_value) - {"failure_status", "failure_code"}
                    != {"schema_version", "operation_id", "request_digest", "event_sequence"}
                    or mutation_value.get("schema_version") != _GATE_MUTATION_SCHEMA
                    or mutation_value.get("request_digest") != expected_digest
                    or isinstance(mutation_value.get("event_sequence"), bool)
                    or not isinstance(mutation_value.get("event_sequence"), int)
                ):
                    raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal already has a decision.")
                record = event_repository.record_in_transaction(
                    transaction,
                    cast(int, mutation_value["event_sequence"]),
                )
                return GateDispatch(
                    conversation_id=conversation,
                    operation_id=cast(str, mutation_value["operation_id"]),
                    tool_call_id=execution,
                    action=action,
                    already_dispatched=True,
                    records=(record,),
                    failure_status=cast(int | None, mutation_value.get("failure_status")),
                    failure_code=cast(str | None, mutation_value.get("failure_code")),
                )

            if not pending:
                raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal is no longer pending.")
            if action == "CONFIRM" and action_value is not None:
                # Existing callbacks identify the action, not the execution. Do
                # not overwrite another proposal's receipt destination.
                raise KitError(
                    409, "GATE_ACTION_PENDING", "Wait for this tool's current execution to finish."
                )

            records = event_repository.append_many_in_transaction(
                transaction,
                (
                    EventAppend(
                        kind="tool.execution",
                        payload=ToolExecutionEventPayload(
                            execution=ToolExecutionRecordPayload(
                                execution_id=execution,
                                display_name=display_name,
                                tool=tool,
                                action=tool_action,
                                state="CANCELLED" if action == "REJECT" else "RUNNING",
                            )
                        ),
                        visible_to=frozenset({"agent"}),
                    ),
                ),
            )
            transaction.set(
                mutation_path,
                {
                    "schema_version": _GATE_MUTATION_SCHEMA,
                    "operation_id": operation_id,
                    "request_digest": digest,
                    "event_sequence": records[0].sequence,
                },
            )
            if action == "CONFIRM":
                # Index the RUNNING placeholder by (conversation, tool_action)
                # so the companion-tool route that serves this action can
                # find and complete it later (UIM-72) -- see
                # companion_gateway.kit.gate_completion.GateCompletion.
                action_index: dict[str, Any] = {
                    "schema_version": GATE_ACTION_INDEX_SCHEMA,
                    "tool_call_id": execution,
                    "operation_id": operation_id,
                    "display_name": display_name,
                    "tool": tool,
                }
                if approval_reference is not None:
                    action_index["approval_reference"] = approval_reference
                if approved_parameters is not None:
                    action_index["approved_parameters"] = dict(approved_parameters)
                transaction.set(action_path, action_index)
            return GateDispatch(
                conversation_id=conversation,
                operation_id=operation_id,
                tool_call_id=execution,
                action=action,
                already_dispatched=False,
                records=records,
            )

        return self._backend.run_transaction(begin)

    def get_gate_decision(
        self,
        *,
        conversation_id: str,
        tool_call_id: str,
    ) -> str | None:
        """Check whether this gate already has a decision recorded."""
        conversation = _safe_id(conversation_id, label="conversation")
        execution = _safe_id(tool_call_id, label="tool call")
        mutation_path = self._gate_mutation_path(conversation, execution)
        legacy_confirm = self._gate_mutation_path(conversation, f"{execution}:CONFIRM")
        legacy_reject = self._gate_mutation_path(conversation, f"{execution}:REJECT")

        def check(transaction: DocumentTransaction) -> str | None:
            doc = transaction.get(mutation_path)
            if doc is not None:
                seq = doc.get("event_sequence")
                if isinstance(seq, int) and not isinstance(seq, bool):
                    record = self._event_repository(conversation).record_in_transaction(transaction, seq)
                    if record and isinstance(record.envelope.payload, ToolExecutionEventPayload):
                        return record.envelope.payload.execution.state
                return "DECIDED"
            if transaction.get(legacy_confirm) is not None:
                return "CONFIRM"
            if transaction.get(legacy_reject) is not None:
                return "REJECT"
            return None

        return self._backend.run_transaction(check)

    def fail_gate_dispatch(
        self,
        dispatch: GateDispatch,
        *,
        status: int,
        code: str,
        outcome_unknown: bool,
    ) -> tuple[StoredEventRecord, ...]:
        """Retain an honest HTTP outcome; never treat a later retry as acceptance."""
        path = self._gate_mutation_path(dispatch.conversation_id, dispatch.tool_call_id)
        payload = dispatch.records[0].envelope.payload
        if not isinstance(payload, ToolExecutionEventPayload):
            raise ValueError("gate dispatch has no tool execution")
        action_path = gate_action_index_path(
            self._namespace,
            dispatch.conversation_id,
            payload.execution.action,
        )

        def fail(transaction: DocumentTransaction) -> tuple[StoredEventRecord, ...]:
            value = transaction.get(path)
            action_index = transaction.get(action_path)
            if value is None or value.get("operation_id") != dispatch.operation_id:
                raise self._conflict()
            # A callback may already have completed while HTTP was in flight.
            # Its observed result wins over an HTTP failure or timeout.
            if action_index is None:
                return ()
            if action_index.get("tool_call_id") != dispatch.tool_call_id:
                raise self._conflict()
            records: tuple[StoredEventRecord, ...] = ()
            if not outcome_unknown:
                failed = payload.execution.model_copy(
                    update={
                        "state": "FAILED",
                        "error": "Companion could not process the confirmation.",
                        "result_receipt": "Companion could not process the confirmation.",
                        "retryable": False,
                    }
                )
                records = self._event_repository(dispatch.conversation_id).append_many_in_transaction(
                    transaction,
                    (
                        EventAppend(
                            "tool.execution",
                            ToolExecutionEventPayload(execution=failed),
                            visible_to=frozenset({"agent"}),
                        ),
                    ),
                )
            transaction.set(path, {**value, "failure_status": status, "failure_code": code})
            if not outcome_unknown:
                transaction.delete(action_path)
            return records

        return self._backend.run_transaction(fail)

    def _existing(
        self,
        mutation: Document,
        operation: Document,
        *,
        conversation_id: str,
        operation_id: str,
        inquiry_id: str,
        request_digest: str,
        query: str,
    ) -> InquiryDispatch:
        if (
            set(mutation) != {"schema_version", "operation_id", "request_digest"}
            or mutation.get("schema_version") != _MUTATION_SCHEMA
            or mutation.get("operation_id") != operation_id
            or mutation.get("request_digest") != request_digest
        ):
            raise self._conflict()
        return self._read_operation(
            operation,
            conversation_id=conversation_id,
            operation_id=operation_id,
            inquiry_id=inquiry_id,
            request_digest=request_digest,
            query=query,
        )

    def _read_operation(
        self,
        value: Document,
        *,
        conversation_id: str,
        operation_id: str,
        inquiry_id: str,
        request_digest: str,
        query: str,
    ) -> InquiryDispatch:
        expected_fields = {
            "schema_version",
            "conversation_id",
            "operation_id",
            "inquiry_id",
            "request_id",
            "request_digest",
            "query",
            "message_send_time",
            "state",
            "failure_status",
            "failure_code",
            "failure_retryable",
            "provider_submitted",
        }
        send_time = value.get("message_send_time")
        try:
            parsed_time = datetime.fromisoformat(send_time) if isinstance(send_time, str) else None
        except ValueError:
            parsed_time = None
        if (
            set(value) != expected_fields
            or value.get("schema_version") != _SCHEMA
            or value.get("conversation_id") != conversation_id
            or value.get("operation_id") != operation_id
            or value.get("inquiry_id") != inquiry_id
            or value.get("request_digest") != request_digest
            or value.get("query") != query
            or not isinstance(value.get("request_id"), str)
            or value.get("state") not in {"submitted", "failed"}
            or (value.get("failure_status") is not None and value.get("failure_status") not in {502, 503})
            or (value.get("state") == "submitted" and value.get("failure_status") is not None)
            or (value.get("state") == "failed" and value.get("failure_status") is None)
            or (
                value.get("state") == "submitted"
                and (value.get("failure_code") is not None or value.get("failure_retryable") is not None)
            )
            or (
                value.get("state") == "failed"
                and (
                    value.get("failure_code")
                    not in {"COMPANION_REQUEST_FAILED", "PROVIDER_INQUIRY_FAILED"}
                    or not isinstance(value.get("failure_retryable"), bool)
                    or value.get("failure_retryable") != (value.get("failure_status") == 503)
                )
            )
            or not isinstance(value.get("provider_submitted"), bool)
            or (value.get("state") == "failed" and value.get("provider_submitted") is True)
            or parsed_time is None
            or parsed_time.tzinfo is None
            or parsed_time.utcoffset() is None
        ):
            raise self._conflict()
        return InquiryDispatch(
            conversation_id=conversation_id,
            operation_id=operation_id,
            inquiry_id=inquiry_id,
            request_id=str(value["request_id"]),
            query=query,
            message_send_time=parsed_time,
            request_digest=request_digest,
            state=str(value["state"]),
            failure_status=(
                cast(int, value["failure_status"]) if isinstance(value.get("failure_status"), int) else None
            ),
            failure_code=(
                cast(str, value["failure_code"]) if isinstance(value.get("failure_code"), str) else None
            ),
            failure_retryable=(
                cast(bool, value["failure_retryable"])
                if isinstance(value.get("failure_retryable"), bool)
                else None
            ),
            provider_submitted=bool(value["provider_submitted"]),
            created=False,
            records=(),
        )

    def _existing_summary(
        self,
        mutation: Document,
        operation: Document,
        *,
        conversation_id: str,
        operation_id: str,
        request_digest: str,
    ) -> SummaryDispatch:
        if (
            set(mutation) != {"schema_version", "operation_id", "request_digest"}
            or mutation.get("schema_version") != _MUTATION_SCHEMA
            or mutation.get("operation_id") != operation_id
            or mutation.get("request_digest") != request_digest
        ):
            raise self._conflict()
        return self._read_summary_operation(
            operation,
            conversation_id=conversation_id,
            operation_id=operation_id,
            request_digest=request_digest,
        )

    def _read_summary_operation(
        self,
        value: Document | None,
        *,
        conversation_id: str,
        operation_id: str,
        request_digest: str | None = None,
        created: bool = False,
        records: tuple[StoredEventRecord, ...] = (),
    ) -> SummaryDispatch:
        base_expected_fields = {
            "schema_version",
            "conversation_id",
            "operation_id",
            "request_id",
            "request_digest",
            "started_at",
            "state",
            "dispatch_started",
            "provider_submitted",
            "failure_status",
            "failure_code",
        }
        if value is None:
            raise self._conflict()
        keys = set(value)
        if not (keys == base_expected_fields or keys == base_expected_fields | {"deadline_at"}):
            raise self._conflict()
        started_at = value.get("started_at")
        try:
            parsed_time = datetime.fromisoformat(started_at) if isinstance(started_at, str) else None
        except ValueError:
            parsed_time = None
        deadline_at_raw = value.get("deadline_at")
        try:
            parsed_deadline = (
                datetime.fromisoformat(deadline_at_raw) if isinstance(deadline_at_raw, str) else None
            )
        except ValueError:
            parsed_deadline = None
        state = value.get("state")
        failure_status = value.get("failure_status")
        failure_code = value.get("failure_code")
        if (
            value.get("schema_version") != _SUMMARY_SCHEMA
            or value.get("conversation_id") != conversation_id
            or value.get("operation_id") != operation_id
            or not isinstance(value.get("request_id"), str)
            or not isinstance(value.get("request_digest"), str)
            or (request_digest is not None and value.get("request_digest") != request_digest)
            or state not in {"submitted", "waiting", "completed", "failed"}
            or not isinstance(value.get("dispatch_started"), bool)
            or not isinstance(value.get("provider_submitted"), bool)
            or (state == "submitted" and (failure_status is not None or failure_code is not None))
            or (state == "completed" and (failure_status is not None or failure_code is not None))
            or (
                state in {"waiting", "failed"}
                and (failure_status not in {502, 503, 504} or not isinstance(failure_code, str))
            )
            or (state == "completed" and value.get("provider_submitted") is not True)
            or (state != "submitted" and value.get("dispatch_started") is not True)
            or parsed_time is None
            or parsed_time.tzinfo is None
            or parsed_time.utcoffset() is None
            or (
                deadline_at_raw is not None
                and (
                    parsed_deadline is None
                    or parsed_deadline.tzinfo is None
                    or parsed_deadline.utcoffset() is None
                )
            )
        ):
            raise self._conflict()
        return SummaryDispatch(
            conversation_id=conversation_id,
            operation_id=operation_id,
            request_id=cast(str, value["request_id"]),
            request_digest=cast(str, value["request_digest"]),
            state=state,
            dispatch_started=cast(bool, value["dispatch_started"]),
            provider_submitted=cast(bool, value["provider_submitted"]),
            failure_status=cast(int | None, failure_status),
            failure_code=cast(str | None, failure_code),
            created=created,
            records=records,
            started_at=parsed_time,
            deadline_at=parsed_deadline,
        )

    @staticmethod
    def _require_summary_action(value: Document | None, dispatch: SummaryDispatch) -> None:
        if value != {
            "schema_version": _SUMMARY_ACTION_SCHEMA,
            "conversation_id": dispatch.conversation_id,
            "operation_id": dispatch.operation_id,
        }:
            raise KitOperationRepository._conflict()

    @staticmethod
    def _read_suggestion_index(
        value: Document | None,
        *,
        conversation_id: str,
        suggestion_id: str,
    ) -> tuple[int, str | None]:
        if value is None:
            raise KitError(404, "SUGGESTION_NOT_FOUND", "Suggestion not found.")
        sequence = value.get("suggestion_event_sequence")
        content_id = value.get("content_id")
        if (
            set(value)
            != {
                "schema_version",
                "conversation_id",
                "suggestion_id",
                "content_id",
                "suggestion_event_sequence",
            }
            or value.get("schema_version") != _SUGGESTION_INDEX_SCHEMA
            or value.get("conversation_id") != conversation_id
            or value.get("suggestion_id") != suggestion_id
            or (content_id is not None and not isinstance(content_id, str))
            or isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence < 1
        ):
            raise KitError(404, "SUGGESTION_NOT_FOUND", "Suggestion not found.")
        return sequence, content_id

    @staticmethod
    def _read_feedback_document(
        value: Document | None,
        *,
        conversation_id: str,
        feedback_principal_id: str,
        suggestion_id: str,
    ) -> Document | None:
        if value is None:
            return None
        created_at: datetime | None
        updated_at: datetime | None
        try:
            created_at = datetime.fromisoformat(cast(str, value.get("created_at")))
            updated_at = datetime.fromisoformat(cast(str, value.get("updated_at")))
        except (TypeError, ValueError):
            created_at = updated_at = None
        common_fields = {
            "schema_version",
            "conversation_id",
            "suggestion_id",
            "content_id",
            "suggestion_event_sequence",
            "feedback_id",
            "rating",
            "reason_code",
            "edited_text_retained",
            "feedback_event_sequence",
            "created_at",
            "updated_at",
        }
        schema = value.get("schema_version")
        principal_digest_field = (
            "agent_session_digest" if schema == _FEEDBACK_SCHEMA_V1 else "feedback_principal_digest"
        )
        if (
            set(value) != common_fields | {principal_digest_field}
            or schema not in {_FEEDBACK_SCHEMA_V1, _FEEDBACK_SCHEMA}
            or value.get("conversation_id") != conversation_id
            or value.get(principal_digest_field) != _digest(feedback_principal_id)
            or value.get("suggestion_id") != suggestion_id
            or (value.get("content_id") is not None and not isinstance(value.get("content_id"), str))
            or value.get("rating") not in {"HELPFUL", "UNHELPFUL", "CLICKED_AND_COPIED", "DISMISSED"}
            or (
                value.get("reason_code") is not None
                and value.get("reason_code")
                not in {
                    "INCORRECT_POLICY",
                    "OUTDATED_INFO",
                    "IRRELEVANT",
                    "INAPPROPRIATE",
                    "TOO_SLOW",
                    "WRONG_SOP_STEP",
                }
            )
            or (value.get("reason_code") is not None and value.get("rating") != "UNHELPFUL")
            or value.get("edited_text_retained") is not False
            or any(
                isinstance(value.get(field), bool) or not isinstance(value.get(field), int)
                for field in ("suggestion_event_sequence", "feedback_event_sequence")
            )
            or any(
                cast(int, value[field]) < 1
                for field in ("suggestion_event_sequence", "feedback_event_sequence")
            )
            or not isinstance(value.get("feedback_id"), str)
            or created_at is None
            or created_at.tzinfo is None
            or created_at.utcoffset() is None
            or updated_at is None
            or updated_at.tzinfo is None
            or updated_at.utcoffset() is None
            or updated_at < created_at
        ):
            raise KitOperationRepository._conflict()
        return value

    @staticmethod
    def _require_feedback_record(record: StoredEventRecord, *, suggestion_id: str) -> None:
        payload = record.envelope.payload
        if (
            record.visible_to != frozenset({"agent"})
            or record.envelope.kind != "host.feedback"
            or not isinstance(payload, HostFeedbackEventPayload)
            or payload.suggestion_id != suggestion_id
        ):
            raise KitOperationRepository._conflict()

    def _event_repository(
        self,
        conversation_id: str,
        *,
        clock: Clock | None = None,
    ) -> FirestoreEventRepository:
        return FirestoreEventRepository(
            self._backend,
            namespace=self._namespace,
            conversation_id=conversation_id,
            clock=clock or self._clock,
        )

    def _mutation_path(self, conversation_id: str, key: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/mutations/{_digest(key)}"

    def _operation_path(self, conversation_id: str, operation_id: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/operations/{_digest(operation_id)}"

    def _summary_action_path(self, conversation_id: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/actions/summary"

    def _suggestion_index_path(self, conversation_id: str, suggestion_id: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/suggestions/{_digest(suggestion_id)}"

    def _feedback_path(
        self,
        conversation_id: str,
        feedback_principal_id: str,
        suggestion_id: str,
    ) -> str:
        identity = _digest(f"{feedback_principal_id}:{suggestion_id}")
        return f"{self._root}/conversations/{_digest(conversation_id)}/feedback/{identity}"

    def _feedback_mutation_path(self, conversation_id: str, key: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/feedbackMutations/{_digest(key)}"

    def _gate_mutation_path(self, conversation_id: str, key: str) -> str:
        return f"{self._root}/conversations/{_digest(conversation_id)}/gateMutations/{_digest(key)}"

    @staticmethod
    def _conflict() -> KitError:
        return KitError(
            409,
            "IDEMPOTENCY_CONFLICT",
            "This request identity belongs to a different Kit operation.",
        )


__all__ = [
    "FeedbackResult",
    "GateDispatch",
    "InquiryDispatch",
    "KitOperationRepository",
    "SummaryDispatch",
]
