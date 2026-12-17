"""Compose provider normalization, durable receipt, and live delivery.

The durable event log is the recovery authority. Records are broadcast only
after their receipt and event batch commit. If broadcasting fails—or a request
is cancelled while an off-loop commit finishes—the provider delivery is still
acknowledged (or safely deduplicated on retry), and SSE replay recovers the
committed sequence. The repository reads server-owned call state in that same
transaction so a terminal transition and a delivery cannot pass one another.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal, Never, Protocol, cast

from companion_gateway.calls.provider_ingress import ProviderCallStatePending
from companion_gateway.events.models import HumanMessageEventPayload, Speaker
from companion_gateway.provider_events.models import (
    DecodedProviderEvent,
    InternalBidiProviderDelivery,
    ProviderIngressDispositionResult,
    ProviderIngressRetryableError,
    bidi_transcript_delivery_id,
    bidi_transcript_id,
)
from companion_gateway.provider_events.normalizer import (
    ProviderNormalizationConfiguration,
    ProviderNormalizationError,
    ProviderNormalizationResult,
    normalize_provider_delivery,
)
from companion_gateway.provider_events.relay_ledger import RelayLedger
from companion_gateway.provider_events.repository import (
    BidiTranscriptDedup,
    ProviderCorrelationConflict,
    ProviderCorrelationPending,
    ProviderEventCommitResult,
    ProviderEventRepository,
)
from companion_gateway.runtime.firestore_events import EventAppend
from companion_gateway.runtime.store import CommittedEventPublisher
from companion_gateway.uim.sanitize import inject_active_workflow_guidances

ProviderIngressOutcome = Literal[
    "committed",
    "duplicate",
    "no_op",
    "rejected",
    "retry_required",
    "publish_failed",
    "expired",
]
ProviderIngressReason = Literal[
    "normalization_rejected",
    "normalization_failure",
    "correlation_pending",
    "call_not_ready",
    "correlation_conflict",
    "repository_rejected",
    "repository_failure",
    "publisher_failure",
    "ephemeral_state_absent",
]
BlockingOperation = Callable[[], object]
BlockingRunner = Callable[[BlockingOperation], Awaitable[object]]
Normalizer = Callable[
    [DecodedProviderEvent, ProviderNormalizationConfiguration],
    ProviderNormalizationResult,
]
BidiNormalizer = Callable[
    [InternalBidiProviderDelivery, ProviderNormalizationConfiguration],
    ProviderNormalizationResult,
]
ObservationHook = Callable[["ProviderIngressObservation"], None]
PendingDeliveryAuthority = Callable[[], bool]
ActiveWorkflowsLookup = Callable[[str], list[dict[str, object]]]
HoldConversationFinishedLookup = Callable[[str], bool]

_OBSOLETE_RELEASED = object()

LOG = logging.getLogger(__name__)

# The notifier consumes the same decoded event after the durable commit — the
# pilot's ``push.deliver()`` split. Event names mirror Google's ui-connector
# topic conventions; internal transcript deliveries are not provider events
# and are never relayed.
_UIM_DATA_TYPES: dict[str, str] = {
    "suggestion": "human-agent-assistant-event",
    "conversation": "conversation-lifecycle-event",
}


class ProviderEventNotifier(Protocol):
    """Second delivery tail: one raw provider payload into a socket room.

    ``UimNotifier`` satisfies this protocol; the application never sees the
    socket layer. Delivery is best-effort — the durable event log remains the
    recovery authority, matching the publisher's own failure policy.
    """

    async def relay(
        self,
        data_type: str,
        *,
        conversation: str,
        data: str,
        publish_time: str | None,
        message_id: str,
    ) -> None: ...


class UpstreamSuggestionFilter(Protocol):
    """Port for runtime cue services that drop upstream suggestion deliveries."""

    def should_suppress_upstream_suggestion(self) -> bool: ...


@dataclass(frozen=True, slots=True)
class ProviderIngressObservation:
    """Bounded, content-free result for injected counters or structured logs."""

    outcome: ProviderIngressOutcome
    event_count: int
    published_count: int
    reason: ProviderIngressReason | None


class InternalProviderDeliveryRejected(RuntimeError):
    """Fixed, content-free failure for a rejected app-owned provider delivery."""

    def __init__(self) -> None:
        super().__init__("internal provider delivery was rejected")


async def _to_thread(operation: BlockingOperation) -> object:
    return await asyncio.to_thread(operation)


def _ignore_observation(observation: ProviderIngressObservation) -> None:
    del observation


class ProviderEventApplication:
    """Application service satisfying the authenticated ingress port.

    Runtime composition must create one app-scoped instance per repository
    namespace; its critical section preserves commit-to-broadcast ordering.
    """

    def __init__(
        self,
        *,
        repository: ProviderEventRepository,
        normalization_configuration: ProviderNormalizationConfiguration,
        publisher: CommittedEventPublisher,
        normalizer: Normalizer = normalize_provider_delivery,
        bidi_normalizer: BidiNormalizer = normalize_provider_delivery,
        run_blocking: BlockingRunner = _to_thread,
        observe: ObservationHook = _ignore_observation,
        pending_delivery_has_live_authority: PendingDeliveryAuthority | None = None,
        notifier: ProviderEventNotifier | None = None,
        cue_service: UpstreamSuggestionFilter | None = None,
        active_workflows_lookup: ActiveWorkflowsLookup | None = None,
        relay_ledger: RelayLedger | None = None,
        hold_conversation_finished: HoldConversationFinishedLookup | None = None,
    ) -> None:
        self._repository = repository
        self._normalization_configuration = normalization_configuration
        self._publisher = publisher
        self._normalizer = normalizer
        self._bidi_normalizer = bidi_normalizer
        self._run_blocking = run_blocking
        self._observe_hook = observe
        self._pending_delivery_has_live_authority = pending_delivery_has_live_authority
        self._notifier = notifier
        self._cue_service = cue_service
        self._active_workflows_lookup = active_workflows_lookup
        self._relay_ledger = relay_ledger if relay_ledger is not None else RelayLedger()
        self._hold_conversation_finished = hold_conversation_finished
        self._commit_lock = asyncio.Lock()

    @property
    def relay_ledger(self) -> RelayLedger:
        return self._relay_ledger

    def _is_suppressed_suggestion(self, kind: str) -> bool:
        return (
            kind == "suggestion"
            and self._cue_service is not None
            and self._cue_service.should_suppress_upstream_suggestion()
        )

    async def ingest(self, event: DecodedProviderEvent) -> ProviderIngressDispositionResult:
        """Acknowledge only a committed, duplicate, or permanent delivery."""

        if self._is_suppressed_suggestion(event.kind):
            self._observe("no_op", reason=None)
            return "delivered"

        try:
            normalized = cast(
                ProviderNormalizationResult,
                await self._run_blocking(lambda: self._normalizer(event, self._normalization_configuration)),
            )
        except ProviderNormalizationError:
            self._observe("rejected", reason="normalization_rejected")
            return "released"
        except Exception:
            self._retry(reason="normalization_failure")

        result = await self._commit_and_publish(
            lambda: self._commit(event, normalized), event=event
        )
        if result is _OBSOLETE_RELEASED:
            return "released"
        await self._relay_raw(
            event,
            normalized,
            cast(ProviderEventCommitResult | None, result),
        )
        return "delivered"

    async def ingest_bidi(
        self,
        event: InternalBidiProviderDelivery,
        *,
        application_conversation_id: str,
    ) -> None:
        """Normalize one internal BiDi delivery without impersonating push auth."""

        if self._is_suppressed_suggestion(event.kind):
            self._observe("no_op", reason=None)
            return

        try:
            normalized = cast(
                ProviderNormalizationResult,
                await self._run_blocking(
                    lambda: self._bidi_normalizer(event, self._normalization_configuration)
                ),
            )
        except ProviderNormalizationError:
            self._observe("rejected", reason="normalization_rejected")
            raise InternalProviderDeliveryRejected() from None
        except Exception:
            self._retry(reason="normalization_failure")

        def commit() -> ProviderEventCommitResult:
            latest_message_name = normalized.correlation.latest_message_name
            if latest_message_name is not None:
                self._repository.register_message_correlation(
                    application_conversation_id=application_conversation_id,
                    provider_conversation_name=normalized.correlation.provider_conversation_name,
                    provider_message_name=latest_message_name,
                    operation_id=None,
                    inquiry_id=None,
                    preserve_existing=True,
                )
            return self._commit(
                event,
                normalized,
                application_conversation_id=application_conversation_id,
            )

        result = await self._commit_and_publish(commit, reject_permanently=True, event=event)
        if result is _OBSOLETE_RELEASED:
            return
        await self._relay_raw(
            event,
            normalized,
            cast(ProviderEventCommitResult | None, result),
        )

    async def ingest_bidi_transcript(
        self,
        *,
        application_conversation_id: str,
        provider_conversation_name: str,
        author_role: Speaker,
        text: str,
        stream_generation: int,
        call_end_sample_index: int,
        overlap_replayed: bool,
    ) -> str:
        """Commit a final transcript through the shared ordering fence."""

        normalized_text = text.strip()
        if not normalized_text or len(normalized_text) > 4_000:
            raise ValueError("BiDi transcript text is invalid")
        transcript_id = bidi_transcript_id(
            application_conversation_id,
            author_role,
            call_end_sample_index,
        )
        content_digest = hashlib.sha256(normalized_text.encode()).hexdigest()
        delivery = InternalBidiProviderDelivery(
            kind="transcript",
            delivery_id=bidi_transcript_delivery_id(
                application_conversation_id,
                author_role,
                stream_generation,
                call_end_sample_index,
                content_digest,
            ),
            payload={
                "authorRole": author_role,
                "contentDigest": content_digest,
                "streamGeneration": stream_generation,
                "callEndSampleIndex": call_end_sample_index,
                "overlapReplayed": overlap_replayed,
            },
        )
        append = EventAppend(
            kind="message.upsert",
            payload=HumanMessageEventPayload(
                message_id=transcript_id,
                author_role=author_role,
                text=normalized_text,
            ),
            visible_to=frozenset({"caller", "agent"}),
        )
        dedup = BidiTranscriptDedup(
            author_role=author_role,
            content_digest=content_digest,
            stream_generation=stream_generation,
            call_end_sample_index=call_end_sample_index,
            overlap_replayed=overlap_replayed,
        )

        result = await self._commit_and_publish(
            lambda: self._repository.commit_internal_bidi(
                delivery,
                application_conversation_id=application_conversation_id,
                provider_conversation_name=provider_conversation_name,
                latest_message_name=None,
                events=(append,),
                transcript_dedup=dedup,
            ),
            reject_permanently=True,
            event=delivery,
        )
        if (
            result is None
            or result is _OBSOLETE_RELEASED
            or cast(ProviderEventCommitResult, result).transcript_message_id is None
        ):
            raise InternalProviderDeliveryRejected()
        return cast(str, cast(ProviderEventCommitResult, result).transcript_message_id)

    async def _commit_and_publish(
        self,
        operation: BlockingOperation,
        *,
        reject_permanently: bool = False,
        event: DecodedProviderEvent | InternalBidiProviderDelivery | None = None,
    ) -> ProviderEventCommitResult | object | None:
        """Commit under the shared ordering fence, then best-effort broadcast."""

        async with self._commit_lock:
            try:
                result = cast(
                    ProviderEventCommitResult,
                    await self._run_commit_to_completion(operation),
                )
            except ProviderCorrelationPending:
                if self._pending_delivery_is_obsolete():
                    if event is not None:
                        self._repository.discard_pending_delivery(event)
                    self._observe("no_op", reason="ephemeral_state_absent")
                    return _OBSOLETE_RELEASED
                self._retry(reason="correlation_pending")
            except ProviderCallStatePending:
                if self._pending_delivery_is_obsolete():
                    if event is not None:
                        self._repository.discard_pending_delivery(event)
                    self._observe("no_op", reason="ephemeral_state_absent")
                    return _OBSOLETE_RELEASED
                self._retry(reason="call_not_ready")
            except ProviderCorrelationConflict:
                self._observe("rejected", reason="correlation_conflict")
                if reject_permanently:
                    raise InternalProviderDeliveryRejected() from None
                return None
            except ValueError:
                self._observe("rejected", reason="repository_rejected")
                if reject_permanently:
                    raise InternalProviderDeliveryRejected() from None
                return None
            except Exception:
                self._retry(reason="repository_failure")
            self._publish(result)
            return result

    async def _relay_raw(
        self,
        event: DecodedProviderEvent | InternalBidiProviderDelivery,
        normalized: ProviderNormalizationResult,
        result: ProviderEventCommitResult | None,
    ) -> None:
        """Relay the raw payload to the bound conversation's UIM room.

        Runs only after a durable commit (or its exact duplicate) resolved,
        so the module's event and the event-log record share one ordering.
        The raw payload — never a normalized record — is what UIM renders;
        when nothing is bound, commit failed earlier and no room exists, so
        an absent result skips the relay silently. Like the broadcaster, the
        socket tail is best-effort: a failed emit cannot rewrite the commit.
        """
        notifier = self._notifier
        if notifier is None or result is None:
            return
        data_type = _UIM_DATA_TYPES.get(event.kind)
        if data_type is None:
            return
        conversation_name = normalized.correlation.provider_conversation_name
        try:
            relay_payload = event.payload
            if (
                event.kind == "conversation"
                and isinstance(relay_payload, dict)
                and relay_payload.get("type") == "CONVERSATION_FINISHED"
                and self._should_hold_conversation_finished(conversation_name)
            ):
                return
            if event.kind == "suggestion" and isinstance(relay_payload, dict):
                record_reactive = getattr(notifier, "record_reactive_push", None)
                if callable(record_reactive):
                    record_reactive(conversation_name, relay_payload)
                source: Literal["inline", "pubsub"] = (
                    "pubsub" if isinstance(event, DecodedProviderEvent) else "inline"
                )
                if not self._relay_ledger.claim_payload(conversation_name, relay_payload, source):
                    LOG.info(
                        "Not relaying %s suggestion %s again: opposite channel already relayed its answerRecord",
                        source,
                        event.message_id if isinstance(event, DecodedProviderEvent) else event.delivery_id,
                    )
                    return
                active_guidances = (
                    self._active_workflows_lookup(conversation_name)
                    if self._active_workflows_lookup is not None
                    else []
                )
                relay_payload = inject_active_workflow_guidances(
                    dict(relay_payload),
                    active_guidances,
                    preserve_on_topic_pivot=False,
                )
            await notifier.relay(
                data_type,
                conversation=conversation_name,
                data=json.dumps(relay_payload),
                publish_time=(
                    event.publish_time if isinstance(event, DecodedProviderEvent) else None
                ),
                message_id=(
                    event.message_id
                    if isinstance(event, DecodedProviderEvent)
                    else event.delivery_id
                ),
            )
        except Exception:
            LOG.warning("UIM notifier relay failed", exc_info=True)

    def _should_hold_conversation_finished(self, conversation_name: str) -> bool:
        """Hold ``CONVERSATION_FINISHED`` from UIM while the call/wrap-up is still open."""

        if self._hold_conversation_finished is not None:
            try:
                return bool(self._hold_conversation_finished(conversation_name))
            except Exception:
                return True
        return not self._relay_ledger.is_wrap_up_completed(conversation_name)

    def _pending_delivery_is_obsolete(self) -> bool:
        authority = self._pending_delivery_has_live_authority
        if authority is None:
            return False
        try:
            return not authority()
        except Exception:
            # Unknown local authority keeps retry semantics. Only a definite
            # empty ephemeral room can acknowledge a callback after restart.
            return False

    def _publish(self, result: ProviderEventCommitResult) -> None:
        if result.duplicate:
            self._observe("duplicate")
            return
        if result.outcome == "no_op":
            self._observe("no_op")
            return
        published = 0
        for record in result.records:
            try:
                self._publisher.publish(record)
            except Exception:
                self._observe(
                    "publish_failed",
                    event_count=len(result.records),
                    published_count=published,
                    reason="publisher_failure",
                )
                return
            published += 1
        if result.outcome == "expired":
            # REQ 20: the terminal disposition is durable; any audit record is
            # broadcast like other committed events, and the delivery is done.
            self._observe(
                "expired",
                event_count=len(result.records),
                published_count=published,
            )
            return
        self._observe(
            "committed",
            event_count=len(result.records),
            published_count=published,
        )

    async def _run_commit_to_completion(self, operation: BlockingOperation) -> object:
        """Keep the ordering fence until an already-started commit finishes."""

        task = asyncio.ensure_future(self._run_blocking(operation))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            try:
                await task
            except Exception:
                # The cancelled request cannot answer; redelivery will retry
                # or reconcile the completed durable transaction.
                pass
            raise

    def _commit(
        self,
        event: DecodedProviderEvent | InternalBidiProviderDelivery,
        normalized: ProviderNormalizationResult,
        *,
        application_conversation_id: str | None = None,
    ) -> ProviderEventCommitResult:
        if isinstance(event, InternalBidiProviderDelivery):
            if application_conversation_id is None:
                raise ValueError("internal BiDi application identity is missing")
            result = self._repository.commit_internal_bidi(
                event,
                application_conversation_id=application_conversation_id,
                provider_conversation_name=normalized.correlation.provider_conversation_name,
                latest_message_name=normalized.correlation.latest_message_name,
                events=normalized.events,
            )
        elif normalized.outcome == "no_op":
            result = self._repository.commit_ingress_no_op(
                event,
                provider_conversation_name=normalized.correlation.provider_conversation_name,
                latest_message_name=normalized.correlation.latest_message_name,
            )
        else:
            result = self._repository.commit_ingress(
                event,
                provider_conversation_name=normalized.correlation.provider_conversation_name,
                latest_message_name=normalized.correlation.latest_message_name,
                events=normalized.events,
            )

        if not result.duplicate and normalized.correlation.tool_answer_records:
            # Kit gate (C6): keep the provider's answerRecord for every tool
            # execution this delivery surfaced, scoped to the call bound to
            # this provider conversation. Runs inside the same retry envelope
            # as the receipt commit above, but only after duplicate checks pass.
            self._repository.register_tool_gate_answer_records(
                provider_conversation_name=normalized.correlation.provider_conversation_name,
                answer_records=normalized.correlation.tool_answer_records,
            )

        return result

    def _retry(self, *, reason: ProviderIngressReason) -> Never:
        self._observe("retry_required", reason=reason)
        raise ProviderIngressRetryableError(reason=reason) from None

    def _observe(
        self,
        outcome: ProviderIngressOutcome,
        *,
        event_count: int = 0,
        published_count: int = 0,
        reason: ProviderIngressReason | None = None,
    ) -> None:
        observation = ProviderIngressObservation(
            outcome=outcome,
            event_count=event_count,
            published_count=published_count,
            reason=reason,
        )
        try:
            self._observe_hook(observation)
        except Exception:
            # Diagnostics cannot alter the durable delivery policy.
            return


__all__ = [
    "InternalProviderDeliveryRejected",
    "ProviderEventApplication",
    "ProviderEventNotifier",
    "ProviderIngressObservation",
]
