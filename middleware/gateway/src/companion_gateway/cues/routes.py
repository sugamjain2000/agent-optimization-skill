"""FastAPI routes for the Live Keyword Cue Service (``/api/v1/cues``)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from companion_gateway.cues.models import (
    CueServiceStateResponse,
    UpdateCueServiceStateRequest,
    WorkflowActionRequest,
)
from companion_gateway.cues.service import LiveCueService
from companion_gateway.cues.workflow_wire import WorkflowTransitionError


def build_cues_router(service: LiveCueService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/cues", tags=["cues"])

    @router.get("/state", response_model=CueServiceStateResponse)
    async def get_state(
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> CueServiceStateResponse:
        return service.get_state(active_call_id=call_id)

    @router.put("/state", response_model=CueServiceStateResponse)
    async def update_state(
        request: UpdateCueServiceStateRequest,
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> CueServiceStateResponse:
        try:
            return service.update_state(request, active_call_id=call_id)
        except KeyError as error:
            raise HTTPException(
                status_code=404,
                detail={"code": "BUNDLE_NOT_FOUND", "message": str(error)},
            ) from None

    @router.post("/reset", response_model=CueServiceStateResponse)
    async def reset_state(
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> CueServiceStateResponse:
        return service.reset(active_call_id=call_id)

    @router.post("/trigger/{rule_id}", response_model=CueServiceStateResponse)
    async def trigger_rule(
        rule_id: str,
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> CueServiceStateResponse:
        try:
            service.trigger_rule(rule_id, conversation_id=call_id)
        except KeyError as error:
            raise HTTPException(
                status_code=404,
                detail={"code": "RULE_NOT_FOUND", "message": str(error)},
            ) from None
        return service.get_state(active_call_id=call_id)

    @router.post("/workflow-action")
    async def workflow_action(
        request: WorkflowActionRequest,
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> dict[str, Any]:
        payload = request.model_dump(exclude_none=True, by_alias=False)
        try:
            return service.apply_workflow_action(call_id, payload)
        except WorkflowTransitionError as error:
            raise HTTPException(
                status_code=409,
                detail={"code": "WORKFLOW_TRANSITION_ERROR", "message": str(error)},
            ) from None

    @router.post("/analyze-content")
    async def analyze_content(
        request: dict[str, Any],
        call_id: str | None = Query(default=None, alias="callId"),
    ) -> dict[str, Any]:
        try:
            return service.local_analyze_content(call_id, request)
        except WorkflowTransitionError as error:
            raise HTTPException(
                status_code=409,
                detail={"code": "WORKFLOW_TRANSITION_ERROR", "message": str(error)},
            ) from None

    return router
