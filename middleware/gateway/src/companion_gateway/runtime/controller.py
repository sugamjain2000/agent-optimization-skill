"""The single-operator conversation controller.

One live conversation at a time; every provider interaction lands on the
event log as ``companion_event_v1``. Provider failures become typed
events or typed HTTP errors — never provider messages or resource names.

Reactive answers: the synchronous ``analyzeContent`` path returned an
empty companion suggestion for ``HUMAN_AGENT_INQUIRY`` in the live probe
(2026-08-27); asynchronous delivery rides the profile's Pub/Sub topic,
which this slice does not consume yet. An inquiry therefore moves
submitted → waiting, and fails honestly at the timeout unless the
synchronous response carried an answer."""

from __future__ import annotations

import asyncio
import secrets
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal

from companion_gateway.config import ConsoleConfig
from companion_gateway.events.models import (
    CompanionMessageEventPayload,
    CompanionStatusEventPayload,
    ConversationStage,
    ConversationStateEventPayload,
    HumanMessageEventPayload,
    OperationUpdateEventPayload,
    OperatorInquiryEventPayload,
    Speaker,
    SummaryEventPayload,
)
from companion_gateway.provider.dialogflow import DialogflowClient, ProviderError
from companion_gateway.provider.normalizer import normalize_analyze_response, opaque_tail
from companion_gateway.runtime.store import EventLog

_REACTIVE_TIMEOUT_SECONDS = 25.0
OperationState = Literal["submitted", "waiting", "completed", "failed", "timed_out"]


class ConversationNotFound(Exception):
    pass


class ConversationController:
    def __init__(
        self,
        config: ConsoleConfig,
        *,
        event_log_factory: Callable[[str], EventLog] | None = None,
        cue_service: Any | None = None,
        archive_service: Any | None = None,
        evaluator: Any | None = None,
        translation_service: Any | None = None,
    ) -> None:
        self._config = config
        self._event_log_factory = event_log_factory or EventLog
        self._cue_service = cue_service
        self._archive_service = archive_service
        self._evaluator = evaluator
        self._translation_service = translation_service
        self._provider: DialogflowClient | None = None
        self._lock = asyncio.Lock()
        self._pending_reactive: dict[str, asyncio.Task[None]] = {}
        self.conversation_id: str | None = None
        self.stage: ConversationStage | None = None
        self.modality: Literal["text", "voice"] | None = None
        self.log: EventLog | None = None
        self._conversation_name = ""
        self._participants: dict[str, str] = {}
        self._idempotency_seen: set[str] = set()

    def require_log(self, conversation_id: str) -> EventLog:
        if self.conversation_id != conversation_id or self.log is None:
            raise ConversationNotFound(conversation_id)
        return self.log

    def _provider_client(self) -> DialogflowClient:
        provider = self._config.provider
        if not provider.configured:
            raise ProviderError(503, "PROVIDER_NOT_CONFIGURED")
        if self._provider is None:
            self._provider = DialogflowClient(
                provider.project, provider.location, provider.conversation_profile_id
            )
        return self._provider

    def seen_idempotency_key(self, key: str) -> bool:
        if key in self._idempotency_seen:
            return True
        self._idempotency_seen.add(key)
        return False

    async def start(self, modality: Literal["text", "voice"]) -> None:
        async with self._lock:
            if self.stage in {"active_text", "active_voice", "starting"}:
                raise ProviderError(409, "CONVERSATION_ALREADY_ACTIVE")
            conversation_id = f"conv_{secrets.token_urlsafe(9)}"
            log = self._event_log_factory(conversation_id)
            if not self._config.provider.configured and self._cue_service is not None and self._cue_service.enabled:
                client = None
                name = f"local/conversations/{conversation_id}"
                caller = {"name": f"{name}/participants/end_user"}
                agent = {"name": f"{name}/participants/human_agent"}
            else:
                client = self._provider_client()
                conversation = await client.create_conversation()
                name = str(conversation.get("name", ""))
                try:
                    caller = await client.create_participant(name, "END_USER")
                    agent = await client.create_participant(name, "HUMAN_AGENT")
                except ProviderError:
                    # Setup failure creates no active local call (runtime spec);
                    # best-effort provider cleanup, typed error to the caller.
                    try:
                        await client.complete_conversation(name)
                    except ProviderError:
                        pass
                    raise
            stage: ConversationStage = "active_text" if modality == "text" else "active_voice"
            try:
                log.append(
                    "conversation.state",
                    ConversationStateEventPayload(stage=stage, modality=modality),
                )
            except Exception:
                if client is not None:
                    try:
                        await client.complete_conversation(name)
                    except ProviderError:
                        pass
                raise
            self._conversation_name = name
            self._participants = {
                "end_user": str(caller.get("name", "")),
                "human_agent": str(agent.get("name", "")),
            }
            self.conversation_id = conversation_id
            self.modality = modality
            self.stage = stage
            self.log = log

    async def send_turn(self, conversation_id: str, message_id: str, author_role: Speaker, text: str) -> None:
        log = self.require_log(conversation_id)
        log.append(
            "message.upsert",
            HumanMessageEventPayload(message_id=message_id, author_role=author_role, text=text),
        )
        role_alias: Literal["caller", "agent"] = "caller" if author_role == "end_user" else "agent"
        wire_text = text
        wire_lang = "en-US"
        pre_translated: dict[str, str] | None = None
        if self._translation_service is not None and self._translation_service.is_enabled(conversation_id):
            wire_text, wire_lang, pre_translated = self._translation_service.prepare_wire_turn(
                call_id=conversation_id,
                role=role_alias,
                text=text,
            )
            self._translation_service.emit_turn_translation(
                call_id=conversation_id,
                message_id=message_id,
                role=role_alias,
                text=text,
                pre_translated=pre_translated,
            )
        if self._cue_service is not None and self._cue_service.should_suppress_upstream_suggestion():
            self._cue_service.on_transcript(
                conversation_id=conversation_id,
                speaker=author_role,
                text=wire_text,
            )
            return
        try:
            client = self._provider_client()
            if wire_lang != "en-US":
                response = await client.analyze_content(
                    self._participants[author_role], wire_text, language_code=wire_lang
                )
            else:
                response = await client.analyze_content(self._participants[author_role], wire_text)
        except ProviderError as error:
            log.append(
                "companion.surface.upsert",
                CompanionStatusEventPayload(stage="proactive", state="failed", code=error.code),
            )
            return
        for payload in normalize_analyze_response(response):
            log.append(self._kind_for(payload), payload)

    async def reactive_query(
        self,
        conversation_id: str,
        operation_id: str,
        question: str,
        inquiry_id: str | None = None,
    ) -> OperationState:
        log = self.require_log(conversation_id)
        # G15-R1a: the client generates the inquiryId and this echo
        # carries it verbatim, so the optimistic message reconciles by
        # exact id.
        inquiry_id = inquiry_id or f"inq_{opaque_tail(operation_id)}"
        log.append(
            "operator.inquiry",
            OperatorInquiryEventPayload(inquiry_id=inquiry_id, question=question, operation_id=operation_id),
        )
        log.append(
            "operation.update",
            OperationUpdateEventPayload(operation_id=operation_id, state="submitted"),
        )
        if self._cue_service is not None:
            emitted = self._cue_service.on_reactive_inquiry(
                conversation_id=conversation_id,
                question=question,
                operation_id=operation_id,
            )
            if emitted:
                return "completed"
        try:
            provider = self._provider_client()
            if hasattr(provider, "reactive_query"):
                submission = await provider.reactive_query(
                    self._participants["human_agent"],
                    question,
                    request_id=operation_id if len(operation_id) >= 8 else f"op-{operation_id}-{secrets.token_hex(4)}",
                    message_send_time=datetime.now(UTC),
                )
                response = {
                    "message": {"name": submission.provider_message_name, "content": question},
                    "humanAgentSuggestionResults": [dict(item) for item in submission.suggestion_results],
                }
            else:
                response = await provider.analyze_content(
                    self._participants["human_agent"], f"HUMAN_AGENT_INQUIRY: {question}"
                )
        except ProviderError as error:
            log.append(
                "operation.update",
                OperationUpdateEventPayload(
                    operation_id=operation_id, state="failed", error_message=error.code
                ),
            )
            return "failed"

        answered = False
        for payload in normalize_analyze_response(response):
            if isinstance(payload, CompanionMessageEventPayload):
                payload = payload.model_copy(update={"operation_id": operation_id})
                answered = True
            log.append(self._kind_for(payload), payload)

        if answered:
            log.append(
                "operation.update",
                OperationUpdateEventPayload(operation_id=operation_id, state="completed"),
            )
            return "completed"

        log.append(
            "operation.update",
            OperationUpdateEventPayload(operation_id=operation_id, state="waiting"),
        )
        self._pending_reactive[operation_id] = asyncio.create_task(self._reactive_timeout(log, operation_id))
        return "waiting"

    async def _reactive_timeout(self, log: EventLog, operation_id: str) -> None:
        await asyncio.sleep(_REACTIVE_TIMEOUT_SECONDS)
        if self._pending_reactive.pop(operation_id, None) is not None:
            log.append(
                "operation.update",
                OperationUpdateEventPayload(
                    operation_id=operation_id,
                    state="failed",
                    error_message="REACTIVE_ANSWER_TRANSPORT_PENDING",
                ),
            )

    async def summary(self, conversation_id: str, operation_id: str) -> OperationState:
        log = self.require_log(conversation_id)
        log.append(
            "operation.update",
            OperationUpdateEventPayload(operation_id=operation_id, state="submitted"),
        )
        try:
            response = await self._provider_client().suggest_conversation_summary(self._conversation_name)
        except ProviderError as error:
            state: Literal["unsupported", "failed"] = (
                "unsupported" if error.code == "SUMMARIZATION_NOT_CONFIGURED" else "failed"
            )
            log.append(
                "companion.surface.upsert",
                CompanionStatusEventPayload(stage="summary", state=state, code=error.code),
            )
            log.append(
                "operation.update",
                OperationUpdateEventPayload(
                    operation_id=operation_id, state="failed", error_message=error.code
                ),
            )
            return "failed"
        summary = response.get("summary") or {}
        raw_sections = summary.get("textSections")
        sections: dict[str, str] = (
            {str(key): str(value) for key, value in raw_sections.items() if str(value)}
            if isinstance(raw_sections, dict)
            else {}
        )
        if not sections:
            sections = {"SUMMARY": str(summary.get("text") or "") or "(empty summary)"}
        log.append(
            "companion.surface.upsert",
            SummaryEventPayload(summary_id=f"sum_{opaque_tail(operation_id)}", sections=sections),
        )
        log.append(
            "operation.update",
            OperationUpdateEventPayload(operation_id=operation_id, state="completed"),
        )
        return "completed"

    async def end(self, conversation_id: str) -> None:
        log = self.require_log(conversation_id)
        for task in self._pending_reactive.values():
            task.cancel()
        self._pending_reactive.clear()
        try:
            await self._provider_client().complete_conversation(self._conversation_name)
        except ProviderError:
            # Late/duplicate completion is a terminal diagnostic, not a
            # failure the operator can act on.
            pass
        self.stage = "ended"
        log.append(
            "conversation.state",
            ConversationStateEventPayload(stage="ended", modality=self.modality),
        )
        if self._archive_service is not None:
            try:
                modality_val: Literal["chat", "voice"] = (
                    "voice" if self.modality == "voice" else "chat"
                )
                await asyncio.to_thread(
                    self._archive_service.archive_from_event_log,
                    call_id=conversation_id,
                    log=log,
                    modality=modality_val,
                )
                if self._evaluator is not None and getattr(self._evaluator, "enabled", False):
                    asyncio.create_task(self._evaluator.evaluate_and_persist(conversation_id))
            except Exception:
                pass

    async def reset(self) -> None:
        async with self._lock:
            for task in self._pending_reactive.values():
                task.cancel()
            self._pending_reactive.clear()
            if self.stage in {"active_text", "active_voice"} and self._conversation_name:
                try:
                    await self._provider_client().complete_conversation(self._conversation_name)
                except ProviderError:
                    pass
            self.conversation_id = None
            self.stage = None
            self.modality = None
            self.log = None
            self._conversation_name = ""
            self._participants = {}
            self._idempotency_seen.clear()

    @staticmethod
    def _kind_for(payload: object) -> str:
        payload_type = getattr(payload, "type", "")
        return {
            "proactive_guidance": "companion.surface.upsert",
            "companion_status": "companion.surface.upsert",
            "smart_reply": "companion.surface.upsert",
            "sentiment": "companion.surface.upsert",
            "summary": "companion.surface.upsert",
            "blackboard_update": "companion.surface.upsert",
            "companion_message": "message.upsert",
            "human_message": "message.upsert",
            "tool_execution": "tool.execution",
            "translation": "translation",
            "workflow_state": "workflow.update",
            "gate_pending": "gate.pending",
            "operator_inquiry": "operator.inquiry",
            "operation_update": "operation.update",
            "conversation_state": "conversation.state",
            "participant_media": "participant.media",
        }.get(str(payload_type), "companion.surface.upsert")
