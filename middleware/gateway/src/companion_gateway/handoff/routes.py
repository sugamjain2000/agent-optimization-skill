"""HTTP routes for standalone Agent Assist handoff intake and whisper cards."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from companion_gateway.handoff.board import HandoffBoard, HandoffOrigin, HandoffSource
from companion_gateway.provider.dialogflow import DialogflowClient
from companion_gateway.provider.warm_handoff import WarmHandoffContext
from companion_gateway.provider_events.repository import ProviderEventRepository

_LOGGER = logging.getLogger(__name__)


class HandoffEnqueueRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str | None = Field(default=None, max_length=128)
    source: HandoffSource = "live"
    origin: HandoffOrigin = "va"
    reason: str = Field(default="", max_length=500)
    summary: str = Field(default="", max_length=2000)
    customer_id: str | None = Field(
        default=None,
        max_length=128,
        validation_alias=AliasChoices("customer_id", "customerId"),
    )
    customer_name: str | None = Field(
        default=None,
        max_length=256,
        validation_alias=AliasChoices("customer_name", "customerName"),
    )
    verified: bool = False
    upstream_session_id: str | None = Field(
        default=None,
        max_length=256,
        validation_alias=AliasChoices("upstream_session_id", "upstreamSessionId"),
    )
    va_turns: list[dict[str, Any]] = Field(
        default_factory=list,
        max_length=200,
        validation_alias=AliasChoices("va_turns", "vaTurns"),
    )
    context_references: dict[str, Any] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("context_references", "contextReferences"),
    )
    details: dict[str, Any] = Field(default_factory=dict)


class HandoffClaimRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    conversation_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("conversation_id", "conversationId"),
    )
    call_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("call_id", "callId"),
    )
    seed_warm_handoff: bool = Field(
        default=True,
        validation_alias=AliasChoices("seed_warm_handoff", "seedWarmHandoff"),
    )
    warm_handoff_mode: str = Field(
        default="batch_plus_consolidated",
        max_length=64,
        validation_alias=AliasChoices("warm_handoff_mode", "warmHandoffMode"),
    )

    def resolved_conversation_id(self) -> str:
        return (self.conversation_id or self.call_id).strip()


class HandoffEndSessionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    handoff_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("handoff_id", "handoffId"),
    )
    conversation_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("conversation_id", "conversationId"),
    )
    call_id: str = Field(
        default="",
        max_length=128,
        validation_alias=AliasChoices("call_id", "callId"),
    )


def _attach_handoff_endpoints(
    router: APIRouter,
    board: HandoffBoard,
    *,
    provider_client: DialogflowClient | None = None,
    provider_repository: ProviderEventRepository | None = None,
) -> None:
    @router.get("")
    async def list_handoffs(
        conversationId: str | None = None,
        includeCompleted: bool = False,
    ) -> dict[str, Any]:
        records = board.list_handoffs(
            include_completed=includeCompleted,
            conversation_id=conversationId,
        )
        items = [r.to_whisper_payload() for r in records]
        return {
            "handoffs": items,
            "current": items[0] if items else None,
        }

    async def _handle_enqueue(body: HandoffEnqueueRequest) -> dict[str, Any]:
        record = board.enqueue(
            handoff_id=body.id,
            source=body.source,
            origin=body.origin,
            reason=body.reason,
            summary=body.summary,
            customer_id=body.customer_id,
            customer_name=body.customer_name,
            verified=body.verified,
            upstream_session_id=body.upstream_session_id,
            va_turns=body.va_turns,
            context_references=body.context_references,
            details=body.details,
        )
        return {"ok": True, "handoff": record.to_whisper_payload()}

    @router.post("")
    async def enqueue_handoff(body: HandoffEnqueueRequest) -> dict[str, Any]:
        return await _handle_enqueue(body)

    @router.post("/session_start")
    async def session_start_handoff(body: HandoffEnqueueRequest) -> dict[str, Any]:
        return await _handle_enqueue(body)

    @router.get("/{handoff_id}")
    async def get_handoff(handoff_id: str) -> Any:
        record = board.get(handoff_id)
        if record is None:
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "HANDOFF_NOT_FOUND", "message": "Handoff record not found."}},
            )
        return {"handoff": record.to_whisper_payload()}

    @router.post("/{handoff_id}/claim")
    async def claim_handoff(handoff_id: str, body: HandoffClaimRequest) -> Any:
        target_conv = body.resolved_conversation_id()
        if not target_conv:
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "INVALID_HANDOFF_CLAIM",
                        "message": "conversation_id or call_id is required to claim a handoff.",
                    }
                },
            )
        claimed = board.claim(handoff_id, conversation_id=target_conv)
        if claimed is None:
            return JSONResponse(
                status_code=409,
                content={
                    "error": {
                        "code": "HANDOFF_UNAVAILABLE",
                        "message": "Handoff is missing, expired, or already claimed by another call.",
                    }
                },
            )

        seeded_result: Mapping[str, Any] | None = None
        if (
            body.seed_warm_handoff
            and (claimed.va_turns or claimed.summary or claimed.context_references)
            and provider_client is not None
            and provider_repository is not None
        ):
            try:
                binding = provider_repository.resolve_binding(target_conv)
            except Exception:
                binding = None
            if binding is not None:
                try:
                    from companion_gateway.provider.warm_handoff import normalize_warm_handoff_turns

                    consolidate = body.warm_handoff_mode != "batch_only"
                    context = WarmHandoffContext(
                        va_turns=normalize_warm_handoff_turns(claimed.va_turns),
                        context_references=dict(claimed.context_references),
                        summary=claimed.summary,
                    )
                    seeded_result = await provider_client.seed_warm_handoff(
                        binding.conversation_name,
                        context,
                        end_user_participant_name=binding.caller_participant_name,
                        human_agent_participant_name=binding.agent_participant_name,
                        consolidate=consolidate,
                        summary=claimed.summary,
                    )
                except Exception:
                    _LOGGER.warning("Warm handoff seeding failed for %s", handoff_id, exc_info=True)

        return {
            "ok": True,
            "handoff": claimed.to_whisper_payload(),
            "warmHandoffSeeded": seeded_result is not None,
            "warmHandoffResult": dict(seeded_result) if seeded_result is not None else None,
        }

    @router.post("/{handoff_id}/complete")
    async def complete_handoff(handoff_id: str) -> Any:
        completed = board.complete(handoff_id)
        if completed is None:
            return JSONResponse(
                status_code=404,
                content={"error": {"code": "HANDOFF_NOT_FOUND", "message": "Handoff record not found."}},
            )
        return {"ok": True, "handoff": completed.to_whisper_payload()}

    @router.post("/end_session")
    async def end_session_handoff(body: HandoffEndSessionRequest) -> Any:
        if body.handoff_id.strip():
            completed = board.complete(body.handoff_id.strip())
            if completed is None:
                return JSONResponse(
                    status_code=404,
                    content={"error": {"code": "HANDOFF_NOT_FOUND", "message": "Handoff record not found."}},
                )
            return {"ok": True, "completedCount": 1, "handoff": completed.to_whisper_payload()}
        target_conv = (body.conversation_id or body.call_id).strip()
        if not target_conv:
            return JSONResponse(
                status_code=422,
                content={
                    "error": {
                        "code": "INVALID_HANDOFF_END_SESSION",
                        "message": "handoff_id or conversation_id is required.",
                    }
                },
            )
        count = board.complete_for_conversation(target_conv)
        return {"ok": True, "completedCount": count}


def build_handoff_router(
    board: HandoffBoard,
    *,
    provider_client: DialogflowClient | None = None,
    provider_repository: ProviderEventRepository | None = None,
) -> APIRouter:
    parent = APIRouter()
    for prefix in ("/api/v1/handoff", "/api/v1/handoffs", "/api/v1/backplane/handoff"):
        sub = APIRouter(prefix=prefix, tags=["handoff"])
        _attach_handoff_endpoints(
            sub,
            board,
            provider_client=provider_client,
            provider_repository=provider_repository,
        )
        parent.include_router(sub)
    return parent
