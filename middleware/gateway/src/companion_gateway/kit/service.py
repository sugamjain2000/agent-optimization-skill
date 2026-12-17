"""Authenticated application service for durable Companion Kit operations."""

from __future__ import annotations

import asyncio
import hashlib
import json
import secrets
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from typing import Never, Protocol, cast

from companion_gateway.cues.service import LiveCueService
from companion_gateway.cues.workflow_wire import WorkflowTransitionError
from companion_gateway.kit.models import (
    AuthorizedKitCall,
    KitError,
    KitFeedbackRequest,
    KitGateRequest,
    KitInquiryRequest,
    KitOperationResponse,
    KitSummaryRequest,
    KitWorkflowRequest,
    ProviderInquirySubmission,
    ProviderSummarySubmission,
)
from companion_gateway.kit.repository import (
    FeedbackResult,
    GateDispatch,
    InquiryDispatch,
    KitOperationRepository,
    SummaryDispatch,
)
from companion_gateway.provider.dialogflow import ProviderError
from companion_gateway.provider_events.models import PROVIDER_INQUIRY_FAILURE_MESSAGE
from companion_gateway.provider_events.normalizer import RESERVED_CONFIRM_KEYS, ToolGateRecord
from companion_gateway.provider_events.repository import (
    ProviderCorrelationConflict,
    ProviderCorrelationPending,
    ProviderEventRepository,
)
from companion_gateway.runtime.rate_limit import (
    OrdinaryMutationRateFence,
    RateLimitExceeded,
    RateLimitUnavailable,
)
from companion_gateway.runtime.store import CommittedEventPublisher, StoredEventRecord
from companion_gateway.runtime.submission_lock import ConversationSubmissionLocks

Clock = Callable[[], datetime]


def _clock() -> datetime:
    return datetime.now(tz=UTC)


class KitCallAuthority(Protocol):
    """Adapter over signed session, exact controller, Call, and Agent state."""

    def require_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall: ...

    def require_live_agent(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
    ) -> AuthorizedKitCall: ...


class KitInquiryProvider(Protocol):
    """Call-owned provider port; repeat ``request_id`` must reconcile."""

    async def submit_reactive_query(
        self,
        *,
        conversation_id: str,
        query: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderInquirySubmission: ...

    async def submit_summary(
        self,
        *,
        conversation_id: str,
        request_id: str,
    ) -> ProviderSummarySubmission: ...

    async def submit_suggestion_input(
        self,
        *,
        conversation_id: str,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str],
        request_id: str,
        message_send_time: datetime,
    ) -> None: ...


class KitProviderOutcomeUnknown(RuntimeError):
    """The provider may have accepted the exact durable request identity."""


BlockingOperation = Callable[[], object]
BlockingRunner = Callable[[BlockingOperation], Awaitable[object]]


async def _to_thread(operation: BlockingOperation) -> object:
    return await asyncio.to_thread(operation)


class KitOperationService:
    """One app-scoped operation service with a bounded dispatch fence."""

    def __init__(
        self,
        *,
        authority: KitCallAuthority,
        repository: KitOperationRepository,
        correlations: ProviderEventRepository,
        provider: KitInquiryProvider,
        publisher: CommittedEventPublisher,
        run_blocking: BlockingRunner = _to_thread,
        max_turn_chars: int = 4_000,
        rate_fence: OrdinaryMutationRateFence | None = None,
        reviewable_tool_parameters: Mapping[str, tuple[str, ...]] | None = None,
        clock: Clock = _clock,
        submission_locks: ConversationSubmissionLocks | None = None,
        cue_service: LiveCueService | None = None,
    ) -> None:
        if not 1 <= max_turn_chars <= 4_000:
            raise ValueError("invalid turn text limit")
        self._authority = authority
        self._repository = repository
        self._correlations = correlations
        self._provider = provider
        self._publisher = publisher
        self._run_blocking = run_blocking
        self._max_turn_chars = max_turn_chars
        self._rate_fence = rate_fence
        self._clock = clock
        self._cue_service = cue_service
        self.submission_locks = submission_locks or ConversationSubmissionLocks()
        self._reviewable_tool_parameters = {
            action: frozenset(keys) for action, keys in (reviewable_tool_parameters or {}).items()
        }
        # One bounded lock prevents duplicate provider dispatch inside this
        # process. Cross-process retries remain safe by the provider port's
        # deterministic request-id reconciliation contract.
        self._dispatch_lock = asyncio.Lock()

    async def inquiry(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitInquiryRequest,
    ) -> KitOperationResponse:
        if len(request.query) > self._max_turn_chars:
            raise KitError(
                422,
                "TURN_TEXT_TOO_LONG",
                "The question exceeds the configured turn limit.",
            )
        await self._authorize(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=request.conversation,
            allow_post_call=False,
            enforce_deadline=True,
        )
        operation_id, inquiry_id, mutation_key = self._identities(request)
        async with self._dispatch_lock, self.submission_locks.hold_async(request.conversation):
            authorized = await self._authorize(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=request.conversation,
                allow_post_call=False,
                enforce_deadline=True,
            )
            await self._consume_rate("companion", authorized, request.conversation)
            try:
                dispatch = cast(
                    InquiryDispatch,
                    await self._run_mutation_to_completion(
                        lambda: self._repository.begin_inquiry(
                            conversation_id=request.conversation,
                            operation_id=operation_id,
                            inquiry_id=inquiry_id,
                            idempotency_key=mutation_key,
                            query=request.query,
                            last_sequence=request.last_sequence,
                        )
                    ),
                )
            except KitError:
                raise
            except ValueError:
                raise KitError(422, "INVALID_REQUEST", "The request is invalid.") from None
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The Kit request could not be persisted. Try again.",
                ) from None

            self._publish_committed(dispatch)
            if dispatch.state == "failed":
                raise KitError(
                    dispatch.failure_status or 502,
                    dispatch.failure_code or "COMPANION_REQUEST_FAILED",
                    PROVIDER_INQUIRY_FAILURE_MESSAGE
                    if dispatch.failure_code == "PROVIDER_INQUIRY_FAILED"
                    else "Companion could not start the request. Try again.",
                )
            if dispatch.provider_submitted:
                return KitOperationResponse(operation_id=dispatch.operation_id)

            if self._cue_service is not None:
                emitted = self._cue_service.on_reactive_inquiry(
                    conversation_id=dispatch.conversation_id,
                    question=dispatch.query,
                    operation_id=dispatch.operation_id,
                )
                if emitted:
                    await self._run_mutation_to_completion(
                        lambda: self._repository.mark_provider_submitted(dispatch)
                    )
                    return KitOperationResponse(operation_id=dispatch.operation_id)

            try:
                submission = await self._provider.submit_reactive_query(
                    conversation_id=dispatch.conversation_id,
                    query=dispatch.query,
                    request_id=dispatch.request_id,
                    message_send_time=dispatch.message_send_time,
                )
            except KitProviderOutcomeUnknown:
                raise KitError(
                    503,
                    "COMPANION_REQUEST_OUTCOME_UNKNOWN",
                    "Companion may have received the request. Retry the same question.",
                ) from None
            except ProviderError as error:
                status = 503 if error.status in {429, 503} else 502
                await self._record_known_failure(dispatch, status=status)
            except Exception:
                await self._record_known_failure(dispatch, status=502)

            try:
                # When the provider's own response reported the inquiry as an
                # error result, the correlation is registered already
                # resolved so the pushed copy of that error can neither
                # re-fail the operation nor resurrect it (REQ 19).
                await self._run_mutation_to_completion(
                    lambda: self._correlations.register_message_correlation(
                        application_conversation_id=dispatch.conversation_id,
                        provider_conversation_name=submission.provider_conversation_name,
                        provider_message_name=submission.provider_message_name,
                        operation_id=dispatch.operation_id,
                        inquiry_id=dispatch.inquiry_id,
                        resolution="failed" if submission.reported_error else None,
                    )
                )
                if not submission.reported_error:
                    await self._run_mutation_to_completion(
                        lambda: self._repository.mark_provider_submitted(dispatch)
                    )
            except ProviderCorrelationPending:
                raise KitError(
                    503,
                    "COMPANION_CORRELATION_PENDING",
                    "Companion request correlation is pending. Retry the same question.",
                ) from None
            except ProviderCorrelationConflict:
                raise KitError(
                    409,
                    "COMPANION_CORRELATION_CONFLICT",
                    "Companion request correlation conflicts with stored state.",
                ) from None
            except ValueError:
                raise KitError(
                    502,
                    "INVALID_PROVIDER_RESPONSE",
                    "Companion returned an invalid response.",
                ) from None
            except Exception:
                # The exact provider request identity remains replayable. If
                # correlation committed before this failure, registration is
                # idempotent on retry; otherwise provider callbacks return 503
                # until the retry durably registers the exact message.
                raise KitError(
                    503,
                    "COMPANION_CORRELATION_PENDING",
                    "Companion request correlation is pending. Retry the same question.",
                ) from None
            if submission.reported_error:
                # The provider reported this inquiry as an error result, so
                # the operation fails terminally now instead of waiting for a
                # pushed answer that will never come (REQ 19).
                try:
                    failed = cast(
                        InquiryDispatch,
                        await self._run_mutation_to_completion(
                            lambda: self._repository.fail_inquiry_answer(dispatch)
                        ),
                    )
                except KitError:
                    raise
                except Exception:
                    raise KitError(
                        503,
                        "KIT_PERSISTENCE_UNAVAILABLE",
                        "The Kit request could not be persisted. Try again.",
                    ) from None
                self._publish_committed(failed)
                return KitOperationResponse(
                    operation_id=dispatch.operation_id,
                    state="failed",
                )
            return KitOperationResponse(operation_id=dispatch.operation_id)

    async def summary(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitSummaryRequest,
    ) -> KitOperationResponse:
        await self._authorize(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=request.conversation,
            allow_post_call=True,
            enforce_deadline=True,
        )
        operation_id, mutation_key = self._summary_identities(request)
        async with self._dispatch_lock:
            authorized = await self._authorize(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=request.conversation,
                allow_post_call=True,
                enforce_deadline=True,
            )
            await self._consume_rate("companion", authorized, request.conversation)
            try:
                dispatch = cast(
                    SummaryDispatch,
                    await self._run_mutation_to_completion(
                        lambda: self._repository.begin_summary(
                            conversation_id=request.conversation,
                            operation_id=operation_id,
                            idempotency_key=mutation_key,
                            sections=request.sections,
                            last_sequence=request.last_sequence,
                        )
                    ),
                )
            except KitError:
                raise
            except ValueError:
                raise KitError(422, "INVALID_REQUEST", "The request is invalid.") from None
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The Kit request could not be persisted. Try again.",
                ) from None

            self._publish_committed(dispatch)
            if dispatch.state == "completed":
                return KitOperationResponse(operation_id=dispatch.operation_id, state="completed")
            if dispatch.state == "failed":
                if dispatch.failure_status != 503:
                    raise KitError(
                        dispatch.failure_status or 502,
                        dispatch.failure_code or "SUMMARY_REQUEST_FAILED",
                        "Companion could not generate the summary.",
                    )
                try:
                    dispatch = cast(
                        SummaryDispatch,
                        await self._run_mutation_to_completion(
                            lambda: self._repository.retry_summary(dispatch)
                        ),
                    )
                except Exception:
                    raise KitError(
                        503,
                        "KIT_PERSISTENCE_UNAVAILABLE",
                        "The Kit request could not be persisted. Try again.",
                    ) from None
                self._publish_committed(dispatch)
                if dispatch.state == "completed":
                    return KitOperationResponse(
                        operation_id=dispatch.operation_id,
                        state="completed",
                    )
                if dispatch.state == "waiting":
                    raise self._summary_unknown()
                if dispatch.state == "failed":
                    raise KitError(
                        dispatch.failure_status or 502,
                        dispatch.failure_code or "SUMMARY_REQUEST_FAILED",
                        "Companion could not generate the summary.",
                    )
            if dispatch.state == "waiting":
                raise self._summary_unknown()

            try:
                dispatch, claimed = cast(
                    tuple[SummaryDispatch, bool],
                    await self._run_mutation_to_completion(
                        lambda: self._repository.claim_summary_dispatch(dispatch)
                    ),
                )
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The Kit request could not be persisted. Try again.",
                ) from None
            if not claimed:
                if dispatch.state == "completed":
                    return KitOperationResponse(operation_id=dispatch.operation_id, state="completed")
                if dispatch.state == "failed":
                    raise KitError(
                        dispatch.failure_status or 502,
                        dispatch.failure_code or "SUMMARY_REQUEST_FAILED",
                        "Companion could not generate the summary.",
                    )
                raise self._summary_unknown()

            try:
                submission = await self._provider.submit_summary(
                    conversation_id=dispatch.conversation_id,
                    request_id=dispatch.request_id,
                )
            except ProviderError as error:
                status = 503 if error.status in {429, 503} else 502
                await self._record_summary_failure(dispatch, status=status)
            except KitProviderOutcomeUnknown:
                await self._record_summary_unknown(dispatch)
            except Exception:
                # An unexpected transport exit cannot prove that the provider
                # rejected the request. Preserve the intent and await ingress.
                await self._record_summary_unknown(dispatch)

            try:
                completed = cast(
                    SummaryDispatch,
                    await self._run_mutation_to_completion(
                        lambda: self._repository.complete_summary(
                            dispatch,
                            summary=submission.summary,
                        )
                    ),
                )
            except KitError:
                raise
            except Exception:
                raise KitError(
                    503,
                    "SUMMARY_PERSISTENCE_PENDING",
                    "The summary may be ready. Retry the same request.",
                ) from None
            self._publish_committed(completed)
            return KitOperationResponse(operation_id=completed.operation_id, state="completed")

    async def feedback(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitFeedbackRequest,
    ) -> FeedbackResult:
        authorized = await self._authorize(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=request.conversation,
            allow_post_call=True,
        )
        if not authorized.feedback_principal_id:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        if request.edited_text is not None:
            raise KitError(
                422,
                "EDITED_TEXT_UNSUPPORTED",
                "Edited feedback text is not retained by this service.",
            )
        canonical = {
            "conversation": request.conversation,
            "rating": request.rating,
            "reasonCode": request.reason_code,
            "sequence": request.sequence,
            "suggestionId": request.suggestion_id,
        }
        encoded = json.dumps(
            canonical,
            ensure_ascii=True,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        request_digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
        mutation_key = f"feedback-{request_digest[:32]}"
        async with self._dispatch_lock:
            authorized = await self._authorize(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=request.conversation,
                allow_post_call=True,
            )
            if not authorized.feedback_principal_id:
                raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
            await self._consume_rate("feedback", authorized, request.conversation)
            try:
                result = cast(
                    FeedbackResult,
                    await self._run_mutation_to_completion(
                        lambda: self._repository.rate_feedback(
                            conversation_id=request.conversation,
                            feedback_principal_id=authorized.feedback_principal_id or "",
                            idempotency_key=mutation_key,
                            request_digest=request_digest,
                            suggestion_id=request.suggestion_id,
                            rating=request.rating,
                            reason_code=request.reason_code,
                            last_sequence=request.sequence,
                        )
                    ),
                )
            except KitError:
                raise
            except ValueError:
                raise KitError(422, "INVALID_REQUEST", "The request is invalid.") from None
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The feedback verdict could not be persisted. Try again.",
                ) from None
        if result.changed:
            try:
                self._publisher.publish(result.record)
            except Exception:
                pass
        return result

    async def gate(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitGateRequest,
    ) -> KitOperationResponse:
        await self._authorize(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=request.conversation,
            allow_post_call=False,
            require_live_state=False,
        )
        if request.action == "REJECT" and request.overrides:
            raise KitError(
                422,
                "GATE_OVERRIDE_NOT_ALLOWED",
                "Declining a tool confirmation does not accept overrides.",
            )
        async with self._dispatch_lock:
            await self._authorize(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=request.conversation,
                allow_post_call=False,
                enforce_deadline=True,
            )
            try:
                gate_record = cast(
                    ToolGateRecord | None,
                    await self._run_mutation_to_completion(
                        lambda: self._correlations.resolve_tool_gate_answer_record(
                            application_conversation_id=request.conversation,
                            execution_id=request.tool_call_id,
                        )
                    ),
                )
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The Kit request could not be persisted. Try again.",
                ) from None
            if gate_record is None:
                raise KitError(
                    404,
                    "GATE_UNKNOWN_TOOL_CALL",
                    "This tool call is not known for the current call.",
                )

            if request.action == "REJECT":
                prior_decision = await self._run_mutation_to_completion(
                    lambda: self._repository.get_gate_decision(
                        conversation_id=request.conversation,
                        tool_call_id=request.tool_call_id,
                    )
                )
                if prior_decision is not None:
                    if prior_decision not in {"CANCELLED", "REJECT"}:
                        raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal already has a decision.")
                else:
                    if gate_record.state != "NEEDS_CONFIRMATION":
                        raise KitError(409, "GATE_ALREADY_DECIDED", "This tool proposal is no longer pending.")

                    request_id = f"gate-reject-{hashlib.sha256(f'{request.conversation}:{request.tool_call_id}'.encode()).hexdigest()[:24]}"
                    try:
                        await self._provider.submit_suggestion_input(
                            conversation_id=request.conversation,
                            action="CANCEL",
                            answer_record=gate_record.answer_record,
                            parameters={},
                            request_id=request_id,
                            message_send_time=self._clock(),
                        )
                    except KitProviderOutcomeUnknown:
                        raise KitError(
                            503,
                            "COMPANION_REQUEST_OUTCOME_UNKNOWN",
                            "Companion may have received the decline. Wait for the tool status.",
                        ) from None
                    except ProviderError as error:
                        status = 503 if error.status in {429, 503} else 502
                        raise KitError(
                            status,
                            "GATE_PROVIDER_ERROR",
                            "Companion could not decline the tool confirmation. The tool proposal remains pending.",
                        ) from None
                    except Exception as error:
                        raise KitError(
                            502,
                            "GATE_PROVIDER_ERROR",
                            "Companion could not decline the tool confirmation. The tool proposal remains pending.",
                        ) from error

                try:
                    dispatch = cast(
                        GateDispatch,
                        await self._run_mutation_to_completion(
                            lambda: self._repository.begin_gate(
                                conversation_id=request.conversation,
                                tool_call_id=request.tool_call_id,
                                action="REJECT",
                                display_name=gate_record.display_name,
                                tool=gate_record.tool,
                                tool_action=gate_record.action,
                                overrides={},
                                pending=True,
                                approval_reference=None,
                                approved_parameters={},
                            )
                        ),
                    )
                except KitError:
                    raise
                except Exception:
                    raise KitError(
                        503,
                        "KIT_PERSISTENCE_UNAVAILABLE",
                        "The Kit request could not be persisted. Try again.",
                    ) from None

                if not dispatch.already_dispatched:
                    self._publish_committed(dispatch)
                return KitOperationResponse(operation_id=dispatch.operation_id, state="submitted")

            overrides = request.overrides or {}
            allowed_keys = self._reviewable_tool_parameters.get(gate_record.action, frozenset())
            if any(key not in allowed_keys or key not in gate_record.input_parameters for key in overrides):
                raise KitError(422, "GATE_OVERRIDE_NOT_ALLOWED", "This tool parameter cannot be edited.")

            merged_parameters = {**gate_record.input_parameters, **overrides}
            cleaned_parameters = {
                k: v
                for k, v in merged_parameters.items()
                if k.strip().casefold() not in RESERVED_CONFIRM_KEYS
            }
            approval_reference = f"appr_{secrets.token_urlsafe(24)}"

            try:
                dispatch = cast(
                    GateDispatch,
                    await self._run_mutation_to_completion(
                        lambda: self._repository.begin_gate(
                            conversation_id=request.conversation,
                            tool_call_id=request.tool_call_id,
                            action=request.action,
                            display_name=gate_record.display_name,
                            tool=gate_record.tool,
                            tool_action=gate_record.action,
                            overrides=overrides,
                            pending=gate_record.state == "NEEDS_CONFIRMATION",
                            approval_reference=approval_reference,
                            approved_parameters=cleaned_parameters,
                        )
                    ),
                )
            except KitError:
                raise
            except Exception:
                raise KitError(
                    503,
                    "KIT_PERSISTENCE_UNAVAILABLE",
                    "The Kit request could not be persisted. Try again.",
                ) from None

            if dispatch.failure_code is not None:
                raise KitError(
                    dispatch.failure_status or 503,
                    dispatch.failure_code,
                    "The confirmation has not been acknowledged. Review the tool status.",
                )
            if dispatch.already_dispatched:
                return KitOperationResponse(operation_id=dispatch.operation_id, state="submitted")
            self._publish_committed(dispatch)

            request_id = f"gate-{hashlib.sha256(dispatch.operation_id.encode('utf-8')).hexdigest()[:24]}"
            confirm_parameters = dict(cleaned_parameters)
            confirm_parameters["approval_reference"] = approval_reference
            try:
                await self._provider.submit_suggestion_input(
                    conversation_id=request.conversation,
                    action=request.action,
                    answer_record=gate_record.answer_record,
                    # The provider expects the tool call's own inputParameters
                    # back on CONFIRM (UIM-45); the agent's overrides win per
                    # key. Both stay server-side — the browser only ever saw
                    # the masked summary.
                    parameters=confirm_parameters,
                    request_id=request_id,
                    message_send_time=self._clock(),
                )
            except KitProviderOutcomeUnknown:
                await self._record_gate_failure(
                    dispatch, status=503, code="COMPANION_REQUEST_OUTCOME_UNKNOWN", outcome_unknown=True
                )
                raise KitError(
                    503,
                    "COMPANION_REQUEST_OUTCOME_UNKNOWN",
                    "Companion may have received the confirmation. Wait for the tool status.",
                ) from None
            except ProviderError as error:
                status = 503 if error.status in {429, 503} else 502
                await self._record_gate_failure(
                    dispatch, status=status, code="GATE_PROVIDER_ERROR", outcome_unknown=False
                )
                raise KitError(
                    status,
                    "GATE_PROVIDER_ERROR",
                    "Companion could not process the confirmation. Request a new proposal.",
                ) from None
            except Exception as error:
                status = 502
                code = "GATE_PROVIDER_ERROR"
                await self._record_gate_failure(
                    dispatch, status=status, code=code, outcome_unknown=False
                )
                raise KitError(
                    status,
                    code,
                    "Companion could not process the confirmation. Request a new proposal.",
                ) from error
            return KitOperationResponse(operation_id=dispatch.operation_id, state="submitted")

    async def workflow(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        request: KitWorkflowRequest,
    ) -> KitOperationResponse:
        await self._authorize(
            session_cookie,
            controller_id=controller_id,
            controller_epoch=controller_epoch,
            conversation_id=request.conversation,
            allow_post_call=False,
            enforce_deadline=True,
        )
        if self._cue_service is None:
            raise KitError(
                501,
                "WORKFLOW_UNAVAILABLE",
                "Interactive workflow actions are not available on this runtime.",
            )
        cue_service = self._cue_service
        async with self._dispatch_lock, self.submission_locks.hold_async(request.conversation):
            await self._authorize(
                session_cookie,
                controller_id=controller_id,
                controller_epoch=controller_epoch,
                conversation_id=request.conversation,
                allow_post_call=False,
                enforce_deadline=True,
            )
            action_payload: dict[str, object] = {
                "action": request.action,
                "workflow_id": request.workflow_id,
            }
            if request.step_id is not None:
                action_payload["step_id"] = request.step_id
            if request.variables is not None:
                action_payload["variables"] = dict(request.variables)
            try:
                await self._run_mutation_to_completion(
                    lambda: cue_service.apply_workflow_action(
                        request.conversation,
                        action_payload,
                    )
                )
            except WorkflowTransitionError as error:
                raise KitError(409, "WORKFLOW_TRANSITION_ERROR", str(error)) from None
            except KitError:
                raise
            except Exception as error:
                raise KitError(
                    502,
                    "WORKFLOW_ACTION_FAILED",
                    "Companion could not apply the workflow action.",
                ) from error
            seed = f"{request.conversation}:{request.workflow_id}:{request.action}:{request.step_id or ''}"
            digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
            return KitOperationResponse(operation_id=f"workflow-{digest}", state="completed")

    async def _record_gate_failure(
        self,
        dispatch: GateDispatch,
        *,
        status: int,
        code: str,
        outcome_unknown: bool,
    ) -> None:
        try:
            records = await self._run_mutation_to_completion(
                lambda: self._repository.fail_gate_dispatch(
                    dispatch,
                    status=status,
                    code=code,
                    outcome_unknown=outcome_unknown,
                )
            )
        except Exception:
            raise KitError(
                503,
                "KIT_PERSISTENCE_UNAVAILABLE",
                "The confirmation outcome could not be saved. Review the tool status.",
            ) from None
        for record in cast(tuple[StoredEventRecord, ...], records):
            try:
                self._publisher.publish(record)
            except Exception:
                pass  # The durable event stream remains authoritative.

    async def _authorize(
        self,
        session_cookie: str,
        *,
        controller_id: str,
        controller_epoch: int,
        conversation_id: str,
        allow_post_call: bool,
        enforce_deadline: bool = False,
        require_live_state: bool = True,
    ) -> AuthorizedKitCall:
        if not session_cookie:
            raise KitError(401, "SESSION_REQUIRED", "Join the room first.")
        try:
            authorized = cast(
                AuthorizedKitCall,
                await self._run_blocking(
                    lambda: (
                        self._authority.require_live_agent
                        if enforce_deadline
                        else self._authority.require_agent
                    )(
                        session_cookie,
                        controller_id=controller_id,
                        controller_epoch=controller_epoch,
                        conversation_id=conversation_id,
                    )
                ),
            )
        except KitError:
            raise
        except Exception:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.") from None
        if authorized.role != "agent" or authorized.conversation_id != conversation_id:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        if not require_live_state:
            return authorized
        accepted_states = {"active", "reconnecting"}
        if allow_post_call:
            accepted_states.add("complete")
        if authorized.state not in accepted_states:
            raise KitError(409, "COMPANION_NOT_AVAILABLE", "Companion is not available for this call.")
        return authorized

    async def _consume_rate(
        self,
        operation: str,
        authorized: AuthorizedKitCall,
        conversation_id: str,
    ) -> None:
        fence = self._rate_fence
        if fence is None:
            return
        principal = authorized.rate_principal_id
        if principal is None:
            raise KitError(403, "AUTHORITY_DENIED", "Kit authority was denied.")
        try:
            if operation == "companion":
                await self._run_mutation_to_completion(
                    lambda: fence.companion(
                        actor=principal,
                        call_id=conversation_id,
                        now=self._clock(),
                    )
                )
            else:
                await self._run_mutation_to_completion(
                    lambda: fence.feedback(
                        actor=principal,
                        call_id=conversation_id,
                        now=self._clock(),
                    )
                )
        except RateLimitExceeded as error:
            raise KitError(
                429,
                error.code,
                "Too many Companion requests. Try again shortly.",
                retry_after_seconds=error.retry_after_seconds,
            ) from None
        except RateLimitUnavailable:
            raise KitError(
                503,
                "RATE_LIMIT_UNAVAILABLE",
                "The request could not be admitted. Try again.",
            ) from None

    def _publish_committed(self, dispatch: InquiryDispatch | SummaryDispatch | GateDispatch) -> None:
        for record in dispatch.records:
            try:
                self._publisher.publish(record)
            except Exception:
                # Durable replay is authoritative; diagnostics can be layered
                # into runtime composition without changing mutation outcome.
                return

    async def _record_known_failure(self, dispatch: InquiryDispatch, *, status: int) -> Never:
        try:
            failed = cast(
                InquiryDispatch,
                await self._run_mutation_to_completion(
                    lambda: self._repository.fail_inquiry(
                        dispatch,
                        failure_status=status,
                    )
                ),
            )
        except Exception:
            raise KitError(
                503,
                "KIT_PERSISTENCE_UNAVAILABLE",
                "The Kit request could not be persisted. Try again.",
            ) from None
        self._publish_committed(failed)
        raise KitError(
            status,
            "COMPANION_REQUEST_FAILED",
            "Companion could not start the request. Try again.",
        ) from None

    async def _record_summary_failure(self, dispatch: SummaryDispatch, *, status: int) -> Never:
        try:
            failed = cast(
                SummaryDispatch,
                await self._run_mutation_to_completion(
                    lambda: self._repository.fail_summary(dispatch, failure_status=status)
                ),
            )
        except Exception:
            raise KitError(
                503,
                "KIT_PERSISTENCE_UNAVAILABLE",
                "The Kit request could not be persisted. Try again.",
            ) from None
        self._publish_committed(failed)
        raise KitError(
            status,
            "SUMMARY_REQUEST_FAILED",
            "Companion could not generate the summary.",
        ) from None

    async def _record_summary_unknown(self, dispatch: SummaryDispatch) -> Never:
        try:
            waiting = cast(
                SummaryDispatch,
                await self._run_mutation_to_completion(lambda: self._repository.wait_summary(dispatch)),
            )
        except Exception:
            raise KitError(
                503,
                "KIT_PERSISTENCE_UNAVAILABLE",
                "The Kit request could not be persisted. Try again.",
            ) from None
        self._publish_committed(waiting)
        raise self._summary_unknown()

    async def reconcile_summary_deadline(self, conversation_id: str) -> SummaryDispatch | None:
        result = cast(
            SummaryDispatch | None,
            await self._run_mutation_to_completion(
                lambda: self._repository.expire_summary_deadline(conversation_id=conversation_id)
            ),
        )
        if result is not None and result.records:
            for record in result.records:
                try:
                    self._publisher.publish(record)
                except Exception:
                    pass
        return result

    async def _run_mutation_to_completion(self, operation: BlockingOperation) -> object:
        """Do not release the dispatch fence while a document commit continues."""

        task = asyncio.ensure_future(self._run_blocking(operation))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await task
            except Exception:
                pass
            raise

    @staticmethod
    def _identities(request: KitInquiryRequest) -> tuple[str, str, str]:
        seed = request.idempotency_key or request.operation_id or request.inquiry_id
        if seed is None:
            raise KitError(422, "MUTATION_IDENTITY_REQUIRED", "A stable mutation identity is required.")
        digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24]
        operation_id = request.operation_id or f"operation-{digest}"
        inquiry_id = request.inquiry_id or f"inquiry-{digest}"
        mutation_key = request.idempotency_key or operation_id
        return operation_id, inquiry_id, mutation_key

    @staticmethod
    def _summary_identities(request: KitSummaryRequest) -> tuple[str, str]:
        mutation_key = request.idempotency_key
        if mutation_key is None:
            conversation_digest = hashlib.sha256(request.conversation.encode("utf-8")).hexdigest()[:24]
            mutation_key = f"summary-default-{conversation_digest}"
        digest = hashlib.sha256(mutation_key.encode("utf-8")).hexdigest()[:24]
        return f"summary-operation-{digest}", mutation_key

    @staticmethod
    def _summary_unknown() -> KitError:
        return KitError(
            503,
            "SUMMARY_REQUEST_OUTCOME_UNKNOWN",
            "Companion may have received the summary request. Retry the same request.",
        )


__all__ = [
    "KitCallAuthority",
    "KitInquiryProvider",
    "KitOperationService",
    "KitProviderOutcomeUnknown",
]
