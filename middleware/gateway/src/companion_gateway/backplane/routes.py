"""FastAPI routes for Backplane Companion binding, A1–A10 readiness, runtime profile, and journey readiness."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from companion_gateway.access.tenant import (
    TenantAuthService,
    resolve_authenticated_user,
)
from companion_gateway.backplane.assist_checks import (
    ReadinessReport,
    evaluate_assist_readiness,
)
from companion_gateway.backplane.assist_facts import (
    SameProjectViolationError,
    validate_same_project_pair,
)
from companion_gateway.backplane.companion_binding import (
    CompanionBindingResolution,
    resolve_companion_binding,
)
from companion_gateway.backplane.journey_readiness import (
    ALL_JOURNEYS,
    JourneyReadinessCache,
    evaluate_journey_readiness,
)
from companion_gateway.backplane.readiness_models import (
    JourneyReadiness,
    JourneyReadinessRequest,
    JourneyType,
)
from companion_gateway.backplane.runtime_profile import (
    MODALITY_PRESETS,
    RuntimeProfileRecord,
    RuntimeProfileStore,
    RuntimeProfileUpdateRequest,
    StaleRuntimeProfileError,
    TenantAuthModeLockError,
)


class CompanionBindingResolveRequest(BaseModel):
    companion_agent_name: str = ""
    companion_agent: str = ""
    conversation_profile: str = ""
    profiles: list[dict[str, Any] | str] | None = None


class AssistReadinessRequest(BaseModel):
    conversation_profile: str = ""
    companion_agent_name: str = ""
    companion_agent: str = ""
    profile_data: dict[str, Any] | None = None
    app_data: dict[str, Any] | None = None
    profile_reachable: bool = True
    companion_enabled: bool = True
    agent_reachable: bool = True
    trigger_event: str = "END_OF_UTTERANCE"
    tools_bound: bool = True
    pubsub_enabled: bool = True
    summarization_enabled: bool = True
    transport_ready: bool = True
    companion_tools_enabled: bool | None = None
    bidi_streaming_assist: bool = False


def _same_project_422(exc: SameProjectViolationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={
            "code": "SAME_PROJECT_REQUIRED",
            "field": exc.field_name,
            "resource_name": exc.resource_name,
            "resource_project": exc.resource_project,
            "expected_project": exc.expected_project,
            "message": str(exc),
            "detail": {
                "code": "SAME_PROJECT_REQUIRED",
                "field": exc.field_name,
                "message": str(exc),
            },
        },
    )


def _check_backplane_role(
    request: Request,
    tenant_service: TenantAuthService | None,
    *,
    require_admin_in_tenant: bool = False,
) -> JSONResponse | None:
    active_service = tenant_service or getattr(request.app.state, "tenant_service", None)
    user = resolve_authenticated_user(request, active_service)
    if user is not None and user.role == "caller":
        return JSONResponse(
            status_code=403,
            content={
                "code": "TENANT_ROLE_FORBIDDEN",
                "message": "Caller role cannot access Backplane diagnostics.",
                "detail": {
                    "code": "TENANT_ROLE_FORBIDDEN",
                    "message": "Caller role cannot access Backplane diagnostics.",
                },
            },
        )
    if (
        require_admin_in_tenant
        and active_service is not None
        and active_service.tenant_mode
        and user is not None
        and user.role != "admin"
    ):
        return JSONResponse(
            status_code=403,
            content={
                "code": "TENANT_ROLE_FORBIDDEN",
                "message": "Administrator role is required to modify the tenant runtime profile.",
                "detail": {
                    "code": "TENANT_ROLE_FORBIDDEN",
                    "message": "Administrator role is required to modify the tenant runtime profile.",
                },
            },
        )
    return None


def _resolve_profile_store(
    request: Request,
    profile_store: RuntimeProfileStore | None,
) -> RuntimeProfileStore:
    if profile_store is not None:
        return profile_store
    state_store = getattr(request.app.state, "runtime_profile_store", None)
    if isinstance(state_store, RuntimeProfileStore):
        return state_store
    fallback = RuntimeProfileStore()
    request.app.state.runtime_profile_store = fallback
    return fallback


def build_backplane_router(
    *,
    tenant_service: TenantAuthService | None = None,
    profile_store: RuntimeProfileStore | None = None,
    readiness_cache: JourneyReadinessCache | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1/backplane", tags=["backplane"])
    cache = readiness_cache or JourneyReadinessCache()

    @router.get("/presets", response_model=None)
    async def list_presets_endpoint(
        request: Request,
    ) -> dict[str, Any] | JSONResponse:
        denied = _check_backplane_role(request, tenant_service)
        if denied is not None:
            return denied
        return {"presets": [p.model_dump() for p in MODALITY_PRESETS]}

    @router.get("/runtime-profile", response_model=None)
    async def get_runtime_profile_endpoint(
        request: Request,
    ) -> RuntimeProfileRecord:
        store = _resolve_profile_store(request, profile_store)
        return store.get_active()

    @router.put("/runtime-profile", response_model=None)
    async def put_runtime_profile_endpoint(
        body: RuntimeProfileUpdateRequest,
        request: Request,
    ) -> RuntimeProfileRecord | JSONResponse:
        denied = _check_backplane_role(
            request,
            tenant_service,
            require_admin_in_tenant=True,
        )
        if denied is not None:
            return denied
        store = _resolve_profile_store(request, profile_store)
        try:
            return store.update(body)
        except SameProjectViolationError as exc:
            return _same_project_422(exc)
        except StaleRuntimeProfileError as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "code": "STALE_RUNTIME_PROFILE",
                    "message": str(exc),
                    "current_version": exc.current_version,
                    "detail": str(exc),
                },
            )
        except TenantAuthModeLockError as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "code": "TENANT_AUTH_MODE_LOCKED",
                    "message": str(exc),
                    "detail": str(exc),
                },
            )

    @router.get("/journeys/readiness", response_model=None)
    async def get_journeys_readiness_endpoint(
        request: Request,
        journey: JourneyType | None = None,
    ) -> dict[str, Any] | JourneyReadiness | JSONResponse:
        denied = _check_backplane_role(request, tenant_service)
        if denied is not None:
            return denied
        store = _resolve_profile_store(request, profile_store)
        record = store.get_active()
        if journey is not None:
            return cache.get("default", journey, record.version)
        return {
            "demo_slug": "default",
            "version": record.version,
            "workspace_version": record.version,
            "journeys": [
                cache.get("default", j, record.version).model_dump()
                for j in ALL_JOURNEYS
            ],
        }

    @router.post("/journeys/readiness", response_model=None)
    async def post_journeys_readiness_endpoint(
        body: JourneyReadinessRequest,
        request: Request,
    ) -> JourneyReadiness | JSONResponse:
        denied = _check_backplane_role(request, tenant_service)
        if denied is not None:
            return denied
        store = _resolve_profile_store(request, profile_store)
        try:
            result = evaluate_journey_readiness(
                body.journey,
                body.expected_version,
                store,
                check_providers=body.check_providers,
                ttl_seconds=cache.ttl_seconds,
            )
        except StaleRuntimeProfileError as exc:
            return JSONResponse(
                status_code=409,
                content={
                    "code": "STALE_RUNTIME_PROFILE",
                    "message": str(exc),
                    "current_version": exc.current_version,
                    "detail": str(exc),
                },
            )
        cache.put(result)
        return result

    @router.post("/companion-binding/resolve", response_model=None)
    async def resolve_binding_endpoint(
        body: CompanionBindingResolveRequest,
        request: Request,
    ) -> CompanionBindingResolution | JSONResponse:
        denied = _check_backplane_role(request, tenant_service)
        if denied is not None:
            return denied
        agent_name = body.companion_agent_name or body.companion_agent
        try:
            return await resolve_companion_binding(
                companion_agent_name=agent_name,
                conversation_profile=body.conversation_profile,
                profiles=body.profiles,
            )
        except SameProjectViolationError as exc:
            return _same_project_422(exc)

    @router.post("/readiness", response_model=None)
    async def readiness_endpoint(
        body: AssistReadinessRequest,
        request: Request,
    ) -> ReadinessReport | JSONResponse:
        denied = _check_backplane_role(request, tenant_service)
        if denied is not None:
            return denied
        agent_name = body.companion_agent_name or body.companion_agent
        try:
            validate_same_project_pair(
                companion_agent_name=agent_name,
                conversation_profile=body.conversation_profile,
            )
        except SameProjectViolationError as exc:
            return _same_project_422(exc)
        runtime = getattr(request.app.state, "runtime", None)
        tools_enabled = (
            body.companion_tools_enabled
            if body.companion_tools_enabled is not None
            else bool(getattr(runtime, "companion_tools_ready", False))
        )
        return evaluate_assist_readiness(
            conversation_profile=body.conversation_profile,
            companion_agent_name=agent_name,
            profile_data=body.profile_data,
            app_data=body.app_data,
            profile_reachable=body.profile_reachable,
            companion_enabled=body.companion_enabled,
            agent_reachable=body.agent_reachable,
            trigger_event=body.trigger_event,
            tools_bound=body.tools_bound,
            pubsub_enabled=body.pubsub_enabled,
            summarization_enabled=body.summarization_enabled,
            transport_ready=body.transport_ready,
            companion_tools_enabled=tools_enabled,
            bidi_streaming_assist=body.bidi_streaming_assist,
        )

    return router
