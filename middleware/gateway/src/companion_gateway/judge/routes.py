"""HTTP routes for inspecting archived call bundles and triggering post-call QA evaluation."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from companion_gateway.access.tenant import (
    TenantAuthService,
    is_tenant_mode,
    resolve_authenticated_user,
)
from companion_gateway.judge.archive import CallArchiveService
from companion_gateway.judge.evaluator import GeminiCallEvaluator


def _enforce_admin_access(
    request: Request,
    tenant_service: TenantAuthService | None,
) -> JSONResponse | None:
    active_service = tenant_service or getattr(request.app.state, "tenant_service", None)
    user = resolve_authenticated_user(request, active_service)
    if user is not None and user.role != "admin":
        return JSONResponse(
            status_code=403,
            content={
                "code": "TENANT_ROLE_FORBIDDEN",
                "message": "Admin role is required to access call archives.",
                "detail": {
                    "code": "TENANT_ROLE_FORBIDDEN",
                    "message": "Admin role is required to access call archives.",
                },
            },
        )
    if is_tenant_mode() and user is None:
        return JSONResponse(
            status_code=401,
            content={
                "code": "TENANT_AUTH_REQUIRED",
                "message": "Admin authentication is required to access call archives.",
                "detail": {
                    "code": "TENANT_AUTH_REQUIRED",
                    "message": "Admin authentication is required to access call archives.",
                },
            },
        )
    return None


def build_judge_router(
    archive: CallArchiveService,
    evaluator: GeminiCallEvaluator,
    *,
    tenant_service: TenantAuthService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/call-archives", tags=["calls-archive"])

    @router.get("", response_model=None)
    async def list_archived_calls(request: Request, limit: int = 50) -> dict[str, Any] | JSONResponse:
        denied = _enforce_admin_access(request, tenant_service)
        if denied is not None:
            return denied
        bundles = await asyncio.to_thread(archive.list_calls, limit=limit)
        return {"calls": [bundle.model_dump(mode="json") for bundle in bundles]}

    @router.get("/{call_id}", response_model=None)
    async def get_archived_call(call_id: str, request: Request) -> dict[str, Any] | JSONResponse:
        denied = _enforce_admin_access(request, tenant_service)
        if denied is not None:
            return denied
        bundle = await asyncio.to_thread(archive.get_call, call_id)
        if bundle is None:
            raise HTTPException(status_code=404, detail={"code": "CALL_ARCHIVE_NOT_FOUND"})
        return bundle.model_dump(mode="json")

    @router.post("/{call_id}/evaluate", response_model=None)
    async def evaluate_archived_call(call_id: str, request: Request) -> dict[str, Any] | JSONResponse:
        denied = _enforce_admin_access(request, tenant_service)
        if denied is not None:
            return denied
        bundle = await asyncio.to_thread(archive.get_call, call_id)
        if bundle is None:
            raise HTTPException(status_code=404, detail={"code": "CALL_ARCHIVE_NOT_FOUND"})
        evaluation = await evaluator.evaluate_and_persist(call_id)
        updated = await asyncio.to_thread(archive.get_call, call_id)
        return (updated or bundle).model_dump(mode="json") if evaluation is not None else bundle.model_dump(mode="json")

    return router
