"""Target-native adapter from call identity to Dialogflow reactive analyze and HITL input."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Any

from companion_gateway.kit.models import ProviderInquirySubmission, ProviderSummarySubmission
from companion_gateway.kit.service import KitProviderOutcomeUnknown
from companion_gateway.media.provider_stream import NormalizedBidiResponse
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderError, ProviderOutcomeUnknown
from companion_gateway.provider_events.normalizer import (
    normalize_provider_summary,
    provider_suggestion_results_report_error,
)
from companion_gateway.provider_events.repository import (
    ProviderCorrelationConflict,
    ProviderCorrelationPending,
    ProviderEventRepository,
)

if TYPE_CHECKING:
    from companion_gateway.provider.bidi_assist import BidiAssistManager
    from companion_gateway.provider_events.bidi import BidiProviderEventAdapter

_LOGGER = logging.getLogger(__name__)
VoiceSuggestionSender = Callable[..., Awaitable[bool]]


class DialogflowKitInquiryProvider:
    """Resolve server-owned resources for Kit inquiry, summary, and HITL tool confirmation."""

    def __init__(
        self,
        *,
        client: DialogflowClient,
        bindings: ProviderEventRepository,
        voice_suggestion_sender: VoiceSuggestionSender | None = None,
        bidi_assist: BidiAssistManager | None = None,
        bidi_events: BidiProviderEventAdapter | None = None,
    ) -> None:
        self._client = client
        self._bindings = bindings
        self._voice_suggestion_sender = voice_suggestion_sender
        self._bidi_assist = bidi_assist
        self._bidi_events = bidi_events
        self._background_tasks: set[asyncio.Task[None]] = set()

    def bind_streaming_assist(
        self,
        *,
        voice_suggestion_sender: VoiceSuggestionSender | None = None,
        bidi_assist: BidiAssistManager | None = None,
        bidi_events: BidiProviderEventAdapter | None = None,
    ) -> None:
        if voice_suggestion_sender is not None:
            self._voice_suggestion_sender = voice_suggestion_sender
        if bidi_assist is not None:
            self._bidi_assist = bidi_assist
        if bidi_events is not None:
            self._bidi_events = bidi_events

    async def submit_reactive_query(
        self,
        *,
        conversation_id: str,
        query: str,
        request_id: str,
        message_send_time: datetime,
    ) -> ProviderInquirySubmission:
        binding = await asyncio.to_thread(self._bindings.resolve_binding, conversation_id)
        try:
            submission = await self._client.reactive_query(
                binding.agent_participant_name,
                query,
                request_id=request_id,
                message_send_time=message_send_time,
            )
        except ProviderOutcomeUnknown:
            raise KitProviderOutcomeUnknown() from None

        reported_error = provider_suggestion_results_report_error(submission.suggestion_results)
        if (
            not reported_error
            and submission.suggestion_results
            and self._bidi_events is not None
        ):
            self._schedule_inline_reactive_ingest(
                conversation_id=conversation_id,
                provider_conversation_name=submission.provider_conversation_name,
                provider_message_name=submission.provider_message_name,
                suggestion_results=[dict(item) for item in submission.suggestion_results],
            )

        return ProviderInquirySubmission(
            provider_conversation_name=submission.provider_conversation_name,
            provider_message_name=submission.provider_message_name,
            reported_error=reported_error,
        )

    def _schedule_inline_reactive_ingest(
        self,
        *,
        conversation_id: str,
        provider_conversation_name: str,
        provider_message_name: str,
        suggestion_results: list[dict[str, Any]],
    ) -> None:
        async def _run() -> None:
            # Allow KitOperationService to finish registering message correlation
            # and marking the operation provider_submitted before inline delivery commits.
            await asyncio.sleep(0.02)
            if self._bidi_events is None:
                return
            try:
                await self._bidi_events.ingest(
                    application_conversation_id=conversation_id,
                    provider_conversation_name=provider_conversation_name,
                    participant_role="agent",
                    response=NormalizedBidiResponse(
                        suggestion_payload={
                            "latestMessage": provider_message_name,
                            "humanAgentSuggestionResults": suggestion_results,
                        }
                    ),
                )
            except Exception:
                _LOGGER.debug("Inline reactive BiDi ingest skipped", exc_info=True)

        task = asyncio.create_task(_run())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def submit_summary(
        self,
        *,
        conversation_id: str,
        request_id: str,
    ) -> ProviderSummarySubmission:
        """Run the configured MANUAL_CALL generator on the shared binding."""

        if not request_id.startswith("summary-") or len(request_id) > 128:
            raise ValueError("invalid summary request identity")
        try:
            binding = await asyncio.to_thread(self._bindings.resolve_binding, conversation_id)
        except ProviderCorrelationPending:
            raise ProviderError(503, "PROVIDER_BINDING_PENDING") from None
        except (ProviderCorrelationConflict, ValueError):
            raise ProviderError(502, "PROVIDER_BINDING_INVALID") from None
        try:
            response = await self._client.generate_summary(binding.conversation_name)
        except ProviderOutcomeUnknown:
            raise KitProviderOutcomeUnknown() from None
        summary = normalize_provider_summary(response)
        if summary is None:
            raise ProviderError(502, "INVALID_PROVIDER_RESPONSE")
        return ProviderSummarySubmission(summary=summary)

    async def submit_suggestion_input(
        self,
        *,
        conversation_id: str,
        action: str,
        answer_record: str,
        parameters: Mapping[str, str],
        request_id: str,
        message_send_time: datetime,
    ) -> None:
        """Confirm, revise, or cancel a pending tool on the call's HUMAN_AGENT."""

        binding = await asyncio.to_thread(self._bindings.resolve_binding, conversation_id)
        effective_params: dict[str, str] = dict(parameters)
        if action in {"CONFIRM", "REVISE"} and "X-CES-Session-Id" not in effective_params:
            effective_params["X-CES-Session-Id"] = binding.conversation_name

        if self._voice_suggestion_sender is not None:
            sent_voice = await self._voice_suggestion_sender(
                conversation_id,
                action=action,
                answer_record=answer_record,
                parameters=effective_params,
                send_time=message_send_time,
            )
            if sent_voice:
                return

        if self._bidi_assist is not None:
            sent_text = await self._bidi_assist.send_suggestion_input(
                call_id=conversation_id,
                participant_name=binding.agent_participant_name,
                action=action,
                answer_record=answer_record,
                parameters=effective_params,
                send_time=message_send_time,
            )
            if sent_text:
                return

        try:
            await self._client.submit_suggestion_input(
                binding.agent_participant_name,
                action=action,
                answer_record=answer_record,
                parameters=effective_params,
                request_id=request_id,
                message_send_time=message_send_time,
            )
        except ProviderOutcomeUnknown:
            raise KitProviderOutcomeUnknown() from None


__all__ = ["DialogflowKitInquiryProvider", "VoiceSuggestionSender"]
