"""Application factory for the demo console backend.

Run locally with:
    uvicorn companion_gateway.main:create_app --factory --host 127.0.0.1 --port 8181
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, cast

from fastapi import FastAPI, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from companion_gateway.access.routes import build_access_router
from companion_gateway.access.tenant import (
    TenantAuthService,
    build_tenant_router,
    validate_tenant_isolation,
)
from companion_gateway.api import build_router
from companion_gateway.backplane.routes import build_backplane_router
from companion_gateway.backplane.runtime_profile import RuntimeProfileStore
from companion_gateway.calls.agent_seat import AgentSeatStore, build_agent_seat_router
from companion_gateway.calls.models import CallAudioTransport
from companion_gateway.calls.routes import build_call_router
from companion_gateway.companion_tools.auth import CompanionToolAuthenticator
from companion_gateway.companion_tools.routes import build_companion_tools_router
from companion_gateway.config import ConsoleConfig, ProviderConfig, get_config
from companion_gateway.cues.routes import build_cues_router
from companion_gateway.demo_build.loader import build_root
from companion_gateway.demo_build.routes import build_demo_router
from companion_gateway.handoff import HandoffBoard, build_handoff_router
from companion_gateway.kit.presenter_routes import build_presenter_kit_router
from companion_gateway.kit.routes import build_kit_router
from companion_gateway.media.caller_turn_audio import build_caller_turn_audio_router
from companion_gateway.media.presenter_routes import build_presenter_media_router
from companion_gateway.media.routes import router as media_router
from companion_gateway.presenter.routes import (
    build_presenter_call_router,
    build_presenter_event_router,
    build_presenter_message_router,
    build_presenter_router,
)
from companion_gateway.presenter.service import LocalPresenterAdmission, PresenterAdmissionPort
from companion_gateway.provider.bidi_assist import BidiClientFactory
from companion_gateway.provider.dialogflow import DialogflowClient
from companion_gateway.provider.translation import LiveTranslationService, build_translation_router
from companion_gateway.runtime.composition import (
    FirestoreClientFactory,
    ProviderClientFactory,
    RuntimeSecrets,
    compose_runtime,
)
from companion_gateway.runtime.controller import ConversationController
from companion_gateway.runtime.documents import DocumentBackend
from companion_gateway.runtime.sqlite_documents import SqliteDocumentBackend
from companion_gateway.runtime.store import EventLog
from companion_gateway.surface import stamp_surface_metas, surface_metas
from companion_gateway.telephony.routes import (
    build_telephony_router,
    build_twilio_media_router,
    build_twilio_webhook_router,
)
from companion_gateway.uim.authority import UimSessionAuthority, bound_conversation_lookup
from companion_gateway.uim.proxy import RequestFn, UimTokenSource, build_uim_proxy_router
from companion_gateway.uim.token import build_uim_token_router

_log = logging.getLogger(__name__)

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_SAFE_CORRELATION_ID = re.compile(r"^[0-9a-f]{32,64}$")
# The one API route that is meant to be cached by the browser: the selected
# package's public descriptor carries no secret or per-request state.
_PUBLIC_CACHEABLE_PATHS = frozenset({"/api/v1/demo", "/api/replay/package", "/api/replay/recording"})


def _correlation_id(request: Request) -> str:
    supplied = request.headers.get("X-Correlation-ID")
    if supplied is not None and _SAFE_CORRELATION_ID.fullmatch(supplied):
        return supplied
    return secrets.token_hex(16)


def create_app(
    config: ConsoleConfig | None = None,
    *,
    event_log_factory: Callable[[str], EventLog] | None = None,
    runtime_secrets: RuntimeSecrets | None = None,
    document_backend: DocumentBackend | None = None,
    firestore_client_factory: FirestoreClientFactory | None = None,
    provider_client: DialogflowClient | None = None,
    provider_client_factory: ProviderClientFactory | None = None,
    bidi_client_factory: BidiClientFactory | None = None,
    presenter_admission: PresenterAdmissionPort | None = None,
    companion_tool_authenticator: CompanionToolAuthenticator | None = None,
    uim_request_fn: RequestFn | None = None,
    uim_token_source: UimTokenSource | None = None,
) -> FastAPI:
    effective = config or get_config()
    validate_tenant_isolation(effective)
    if presenter_admission is None and effective.presenter.local_admission:
        presenter_admission = LocalPresenterAdmission()
    # The console composes Replay at the application boundary. Replay's own
    # factory never imports this live runtime, and neither side shares sessions.
    replay_router = None
    if effective.replay.enabled:
        from companion_replay.app import build_router as build_replay_router
        from companion_replay.package import ReplayConfig, load_replay_library

        repo_root = Path(__file__).resolve().parents[4]
        replay_artifact = load_replay_library(
            ReplayConfig(
                pack=None if effective.replay.library else build_root() / "companion-replay" / effective.replay.selected,
                library=build_root() / "companion-replay" / effective.replay.library
                if effective.replay.library
                else None,
                contract_root=Path(__file__).resolve().parents[1],
                catalog=repo_root / "middleware/replay/recording-shapes/catalog.json",
            )
        )
        replay_router = build_replay_router(lambda: replay_artifact)
    if event_log_factory is not None and effective.paired.enabled:
        raise ValueError("paired runtime owns its event log factory")
    owns_sqlite_backend = document_backend is None and effective.storage.mode == "sqlite"
    runtime = compose_runtime(
        effective,
        secrets=runtime_secrets,
        document_backend=document_backend,
        firestore_client_factory=firestore_client_factory,
        provider_client=provider_client,
        provider_client_factory=provider_client_factory,
        bidi_client_factory=bidi_client_factory,
        presenter_admission=presenter_admission,
        companion_tool_authenticator=companion_tool_authenticator,
    )
    demo_log_factory = event_log_factory or runtime.event_log_factory

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        provider_lifecycle = runtime.provider_lifecycle
        media_lifecycle = runtime.media_lifecycle
        provider_pull_ingress = runtime.provider_pull_ingress
        call_service = runtime.call_service
        lifecycle = runtime.lifecycle
        deadline_monitor = runtime.deadline_monitor
        provider_started = False
        media_started = False
        monitor_started = False
        pull_started = False
        try:
            if isinstance(runtime.document_backend, SqliteDocumentBackend):
                await asyncio.to_thread(
                    runtime.document_backend.recover_interrupted_documents,
                    effective.storage.namespace,
                )
            if provider_lifecycle is not None:
                await provider_lifecycle.start()
                provider_started = True
            if media_lifecycle is not None:
                await media_lifecycle.start()
                media_started = True
            try:
                if call_service is not None:
                    reconciliation = await asyncio.to_thread(call_service.reconcile)
                else:
                    reconciliation = "complete"
                if reconciliation == "complete":
                    lifecycle.mark_reconciled()
                else:
                    lifecycle.mark_reconciliation_incomplete()
            except Exception:
                lifecycle.mark_reconciliation_failed()
            if deadline_monitor is not None:
                await deadline_monitor.start()
                monitor_started = True
            # Only start pulling once the runtime is otherwise ready — a
            # message pulled before reconciliation would have nowhere durable
            # to land.
            if provider_pull_ingress is not None and lifecycle.snapshot().state == "ready":
                await provider_pull_ingress.start()
                pull_started = True
            yield
        finally:
            drained = await asyncio.to_thread(lifecycle.begin_drain)
            shutdown_error: BaseException | None = (
                None if drained else RuntimeError("runtime drain did not complete")
            )
            try:
                if pull_started and provider_pull_ingress is not None:
                    await provider_pull_ingress.aclose()
            except BaseException as error:
                shutdown_error = shutdown_error or error
            try:
                if monitor_started and deadline_monitor is not None:
                    await deadline_monitor.aclose()
            except BaseException as error:
                shutdown_error = shutdown_error or error
            try:
                if media_started and media_lifecycle is not None:
                    await media_lifecycle.aclose()
            except BaseException as error:
                shutdown_error = shutdown_error or error
            try:
                if provider_started and provider_lifecycle is not None:
                    await provider_lifecycle.aclose()
            except BaseException as error:
                shutdown_error = shutdown_error or error
            if drained:
                try:
                    lifecycle.finish_shutdown()
                except BaseException as error:
                    shutdown_error = shutdown_error or error
            if owns_sqlite_backend and isinstance(runtime.document_backend, SqliteDocumentBackend):
                try:
                    await asyncio.to_thread(runtime.document_backend.close)
                except BaseException as error:
                    shutdown_error = shutdown_error or error
            if shutdown_error is not None:
                raise shutdown_error

    app = FastAPI(
        title="Agent Assist Demo Console",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.state.runtime = runtime
    tenant_service = TenantAuthService(
        runtime.document_backend,
        default_tenant_id=effective.paired.tenant_slug,
    )
    app.state.tenant_service = tenant_service
    default_companion_ui: Literal["uim", "react"] = (
        "uim"
        if runtime.package.manifest.assist_view.default == "google-ui-modules"
        else "react"
    )
    default_profile_path = (
        f"projects/{effective.provider.project}/locations/{effective.provider.location}/conversationProfiles/{effective.provider.conversation_profile_id}"
        if effective.provider.configured
        else ""
    )
    runtime_profile_store = RuntimeProfileStore(
        runtime.document_backend,
        default_surface=effective.surface,
        default_companion_ui=default_companion_ui,
        default_conversation_profile=default_profile_path,
    )
    app.state.runtime_profile_store = runtime_profile_store
    if replay_router is not None:
        app.include_router(replay_router)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, error: RequestValidationError) -> Response:
        # A companion tool call that fails validation is CES's request shape
        # disagreeing with ours — the toolset schema and the Pydantic model
        # drifted. The caller is a machine that will never show us its 422, so
        # say what was wrong from this side (a live 422 on start-workflow was
        # otherwise opaque; see docs/reference/qa-log.md UIM-62).
        if request.url.path.startswith("/api/v1/companion-tools/"):
            _log.warning(
                "companion tool request rejected (422) %s %s: %s",
                request.method,
                request.url.path,
                [
                    {"loc": list(item.get("loc", ())), "type": item.get("type"), "msg": item.get("msg")}
                    for item in error.errors()
                ],
            )
        return await request_validation_exception_handler(request, error)

    from companion_gateway.judge import (
        CallArchiveService,
        GeminiCallEvaluator,
        build_judge_router,
    )

    call_archive = CallArchiveService(
        runtime.document_backend,
        namespace=effective.storage.namespace,
    )
    call_evaluator = GeminiCallEvaluator(
        call_archive,
        enabled=os.environ.get("JUDGE_ENABLED", "").lower() in {"1", "true", "yes"},
        project_id=os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
    )
    agent_seat_store = AgentSeatStore(
        runtime.document_backend,
        namespace=effective.storage.namespace,
    )
    handoff_board = HandoffBoard(
        runtime.document_backend,
        namespace=effective.storage.namespace,
    )
    translation_service = LiveTranslationService(
        runtime.document_backend,
        event_log_factory=demo_log_factory,
        namespace=effective.storage.namespace,
        project_id=effective.provider.project or os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
        voice_language_setter=(
            runtime.media_service.set_caller_language if runtime.media_service is not None else None
        ),
    )
    app.state.agent_seat_store = agent_seat_store
    app.state.handoff_board = handoff_board
    app.state.translation_service = translation_service
    if runtime.message_service is not None:
        runtime.message_service.bind_translation_service(translation_service)
    if runtime.presenter_message_service is not None:
        runtime.presenter_message_service.bind_translation_service(translation_service)
    if runtime.media_service is not None:
        runtime.media_service.on_final_transcript = translation_service.on_voice_final_transcript

    # The fixture/demo surface cannot inherit live provider resources. It
    # remains useful for UI development without becoming an anonymous cloud
    # operation route.
    demo_config = effective.model_copy(update={"provider": ProviderConfig()})
    app.include_router(
        build_router(
            ConversationController(
                demo_config,
                event_log_factory=demo_log_factory,
                cue_service=runtime.cue_service,
                archive_service=call_archive,
                evaluator=call_evaluator,
                translation_service=translation_service,
            )
        )
    )
    app.include_router(
        build_judge_router(
            call_archive,
            call_evaluator,
            tenant_service=tenant_service,
        )
    )
    app.include_router(build_tenant_router(tenant_service))
    app.include_router(
        build_backplane_router(
            tenant_service=tenant_service,
            profile_store=runtime_profile_store,
        )
    )
    app.include_router(build_agent_seat_router(agent_seat_store))
    app.include_router(
        build_handoff_router(
            handoff_board,
            provider_client=runtime.provider_client,
            provider_repository=runtime.provider_repository,
        )
    )
    app.include_router(build_translation_router(translation_service))
    app.include_router(
        build_caller_turn_audio_router(
            media_service=runtime.media_service,
            presenter_service=runtime.presenter_service,
            translation_service=translation_service,
            project_id=effective.provider.project or os.environ.get("GOOGLE_CLOUD_PROJECT") or None,
        )
    )
    if runtime.cue_service is not None:
        app.include_router(build_cues_router(runtime.cue_service))
    # The selected package's public descriptor: always mounted, independent
    # of every other feature flag — the hosts read brand, customer card, and
    # example prompts from it regardless of which runtime is configured.
    app.include_router(build_demo_router(runtime.package))

    if runtime.paired_ready:
        assert runtime.access_service is not None
        assert runtime.call_service is not None
        app.include_router(
            build_access_router(
                runtime.access_service,
                tenant_service=tenant_service,
            )
        )
        app.include_router(
            build_call_router(
                runtime.call_service,
                access_service=runtime.access_service,
                message_service=runtime.message_service,
                event_log_factory=runtime.event_log_factory,
                selected_package_id=runtime.package.id,
            )
        )
    if runtime.presenter_ready:
        assert runtime.presenter_service is not None
        assert runtime.call_service is not None
        app.include_router(
            build_presenter_router(
                runtime.presenter_service,
                allowed_origin=effective.server.allowed_origin,
            )
        )
        app.include_router(
            build_presenter_call_router(
                runtime.presenter_service,
                call_service=runtime.call_service,
                allowed_origin=effective.server.allowed_origin,
                allowed_modalities=frozenset(
                    modality
                    for modality, available in (
                        ("chat", runtime.presenter_text_ready),
                        ("voice", runtime.presenter_voice_ready),
                    )
                    if available
                ),
                allowed_transports=frozenset(
                    cast(CallAudioTransport, transport)
                    for transport, available in (
                        ("browser_microphone", True),
                        ("twilio_phone", runtime.telephony_ready),
                    )
                    if available
                ),
            )
        )
        app.include_router(
            build_presenter_event_router(
                runtime.presenter_service,
                call_service=runtime.call_service,
                event_log_factory=runtime.event_log_factory,
                allowed_origin=effective.server.allowed_origin,
            )
        )
        if runtime.presenter_text_ready:
            assert runtime.presenter_message_service is not None
            app.include_router(
                build_presenter_message_router(
                    runtime.presenter_service,
                    call_service=runtime.call_service,
                    message_service=runtime.presenter_message_service,
                    event_log_factory=runtime.event_log_factory,
                    allowed_origin=effective.server.allowed_origin,
                )
            )
        if runtime.presenter_kit_ready:
            assert runtime.presenter_kit_service is not None
            app.include_router(
                build_presenter_kit_router(
                    runtime.presenter_service,
                    call_service=runtime.call_service,
                    service=runtime.presenter_kit_service,
                    event_log_factory=runtime.event_log_factory,
                    allowed_origin=effective.server.allowed_origin,
                )
            )
        if runtime.presenter_voice_ready:
            assert runtime.media_service is not None
            app.include_router(
                build_presenter_media_router(
                    runtime.media_service,
                    presenter_service=runtime.presenter_service,
                    call_service=runtime.call_service,
                    allowed_origin=effective.server.allowed_origin,
                )
            )
    if runtime.live_text_ready:
        assert runtime.kit_service is not None
        assert runtime.access_service is not None
        app.include_router(
            build_kit_router(
                runtime.kit_service,
                session_cookie_name=runtime.access_service.cookie_policy.session_name,
                event_log_factory=runtime.event_log_factory,
                stream_access_service=runtime.access_service,
            )
        )
    if runtime.live_voice_ready:
        assert runtime.media_service is not None
        app.state.media_service = runtime.media_service
        app.include_router(media_router)
    if runtime.companion_tools_ready:
        assert runtime.companion_tools_service is not None
        assert runtime.companion_tools_authenticator is not None
        app.include_router(
            build_companion_tools_router(
                runtime.companion_tools_service,
                authenticator=runtime.companion_tools_authenticator,
            )
        )
    if runtime.uim_ready:
        assert runtime.uim_notifier is not None
        assert runtime.uim_conversation_profile is not None
        assert runtime.call_repository is not None
        uim_authority = UimSessionAuthority(
            access_adapter=runtime.access_adapter,
            presenter_service=runtime.presenter_service,
        )
        conversation_lookup = bound_conversation_lookup(runtime.call_repository)
        app.include_router(
            build_uim_token_router(
                uim_authority,
                notifier=runtime.uim_notifier,
                conversation_profile=runtime.uim_conversation_profile,
                conversation_lookup=conversation_lookup,
            )
        )
        async def _uim_bidi_suggestion_sender(
            provider_conversation: str,
            suggestion_input: dict[str, object],
        ) -> bool:
            if runtime.call_repository is None:
                return False
            active_call = await asyncio.to_thread(runtime.call_repository.current_call)
            if (
                active_call is None
                or active_call.provider_binding is None
                or active_call.provider_binding.conversation_name != provider_conversation
            ):
                return False
            action = str(suggestion_input.get("action") or "CONFIRM")
            answer_record = str(suggestion_input.get("answerRecord") or "")
            if not answer_record:
                return False
            raw_params = suggestion_input.get("parameters")
            params = (
                {str(k): str(v) for k, v in raw_params.items() if v is not None}
                if isinstance(raw_params, dict)
                else None
            )
            if runtime.media_service is not None:
                sent_voice = await runtime.media_service.send_agent_suggestion_input(
                    active_call.id,
                    action=action,
                    answer_record=answer_record,
                    parameters=params,
                )
                if sent_voice:
                    return True
            if runtime.bidi_assist is not None:
                return await runtime.bidi_assist.send_suggestion_input(
                    call_id=active_call.id,
                    participant_name=active_call.provider_binding.agent_participant_name,
                    action=action,
                    answer_record=answer_record,
                    parameters=params,
                )
            return False

        app.include_router(
            build_uim_proxy_router(
                uim_authority,
                conversation_profile=runtime.uim_conversation_profile,
                conversation_lookup=conversation_lookup,
                notifier=runtime.uim_notifier,
                token_source=uim_token_source,
                request_fn=uim_request_fn,
                # Native stepper requests are answered from the same
                # workflow state machine the Kit and the companion's own
                # tool routes share — browser-authored provider JSON never
                # goes upstream. Committed transitions fan out on the
                # durable event stream like every other mutation.
                workflows=(
                    runtime.companion_tools_service
                    if runtime.companion_tools_ready
                    else None
                ),
                publish=runtime.event_log_factory.broadcaster.publish,
                bidi_suggestion_sender=_uim_bidi_suggestion_sender,
            )
        )
        # Engine.IO owns api/v1/uim/socket.io. The mount is registered after
        # the token and proxy routes (which stay reachable at their exact
        # paths) and long before the greedy SPA static mount at "/".
        app.mount("/api/v1/uim", runtime.uim_notifier.app, name="uim-notifier")
    if runtime.telephony_ready:
        assert runtime.telephony_service is not None
        assert runtime.telephony_bridge is not None
        assert runtime.telephony_settings is not None
        assert runtime.presenter_service is not None
        app.include_router(
            build_telephony_router(
                runtime.telephony_service,
                runtime.presenter_service,
                allowed_origin=effective.server.allowed_origin,
            )
        )
        app.include_router(build_twilio_webhook_router(runtime.telephony_service))
        app.include_router(
            build_twilio_media_router(
                runtime.telephony_settings,
                runtime.telephony_bridge,
            )
        )

    @app.middleware("http")
    async def security_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        correlation_id = _correlation_id(request)
        request.state.correlation_id = correlation_id
        is_browser_mutation = (
            request.method in _UNSAFE_METHODS
            and request.url.path.startswith("/api/v1/")
            and not request.url.path.startswith("/api/v1/companion-tools/")
        )
        origin = request.headers.get("Origin")
        fetch_site = request.headers.get("Sec-Fetch-Site", "").lower()
        if is_browser_mutation and (
            fetch_site == "cross-site" or (origin is not None and origin != effective.server.allowed_origin)
        ):
            response: Response = JSONResponse(
                status_code=403,
                content={
                    "error": {
                        "code": "CROSS_SITE_REQUEST_DENIED",
                        "correlationId": correlation_id,
                        "message": "The request origin is not allowed.",
                    }
                },
            )
        else:
            response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            if request.url.path not in _PUBLIC_CACHEABLE_PATHS:
                response.headers["Cache-Control"] = "no-store"
            response.headers.setdefault("X-Correlation-ID", correlation_id)
        return response

    @app.get("/api/healthz")
    async def healthz() -> dict[str, str]:
        # Cloud Run stamps K_REVISION; "local" is the explicit development
        # fallback so the console header can tell a deployed serving revision
        # from a dev process. The field stays optional on the wire — older
        # deployments may not send it.
        return {"status": "ok", "revision": os.environ.get("K_REVISION", "local")}

    @app.get("/api/readyz")
    async def readyz(response: Response) -> dict[str, object]:
        # Categories only; never tenant, room, provider, storage, or secret IDs.
        lifecycle = runtime.lifecycle.snapshot()
        if effective.storage.mode == "memory":
            persistence = {
                "profile": "ephemeral_process",
                "restart_behavior": "resets_room",
            }
        elif effective.storage.mode == "sqlite":
            persistence = {
                "profile": "durable_sqlite",
                "restart_behavior": "recovers_state",
            }
        else:
            persistence = {
                "profile": "durable_firestore",
                "restart_behavior": "recovers_state",
            }
        response.status_code = 200 if lifecycle.state == "ready" else 503
        return {
            "status": "ok" if lifecycle.state == "ready" else "not_ready",
            "lifecycle": {
                "state": lifecycle.state,
                "reconciliation": lifecycle.reconciliation,
                "admission": lifecycle.admission,
            },
            "provider_configured": effective.provider.configured,
            "features": {"text": effective.features.text, "voice": effective.features.voice},
            "storage_mode": effective.storage.mode,
            "persistence": persistence,
            "live_fanout": "single_process",
            "capabilities": {
                "demo": "fixture_only",
                "paired_runtime": "ready" if runtime.paired_ready else "disabled",
                "presenter_runtime": "ready" if runtime.presenter_ready else "disabled",
                "presenter_text": "configured" if runtime.presenter_text_ready else "unavailable",
                "presenter_voice": "configured" if runtime.presenter_voice_ready else "unavailable",
                "paired_text": "configured" if runtime.live_text_ready else "unavailable",
                "paired_voice": "configured" if runtime.live_voice_ready else "unavailable",
                "provider_pull": "ready" if runtime.provider_pull_ready else "disabled",
                "companion_tools": "ready" if runtime.companion_tools_ready else "disabled",
                "uim_connector": "ready" if runtime.uim_ready else "disabled",
                "telephony": "ready" if runtime.telephony_ready else "disabled",
            },
        }

    def _current_surface_metas() -> dict[str, str]:
        active_profile = runtime_profile_store.get_active()
        return surface_metas(
            active_profile.to_surface_config(),
            companion_ui=active_profile.companion_ui,
        )

    @app.get("/api/v1/surface/metas")
    async def surface_meta_values() -> dict[str, str]:
        # The gecx:* composition a served page carries. The Vite dev server
        # stamps these into its own HTML pipeline so `make dev` resolves the
        # same surface flags as the deployment — without it dev pages fall
        # back to flag defaults regardless of console.config.toml.
        return _current_surface_metas()

    if effective.server.static_root is not None:
        static_root = effective.server.static_root.resolve()
        entrypoint = static_root / effective.server.static_entrypoint
        if not entrypoint.is_file():
            raise ValueError(f"built frontend entrypoint is missing: {entrypoint}")

        def serve_page(path: Path) -> Response:
            return Response(
                stamp_surface_metas(path.read_text(encoding="utf-8"), _current_surface_metas()),
                headers={"Cache-Control": "no-cache"},
                media_type="text/html",
            )

        def page_handler(path: Path) -> Callable[[], Awaitable[Response]]:
            async def serve() -> Response:
                return serve_page(path)

            return serve

        @app.get("/", include_in_schema=False)
        async def frontend_entrypoint() -> Response:
            return serve_page(entrypoint)

        # Every top-level page carries the same composition — a host at
        # /join.html or /replay.html resolves identical flags to "/".
        for page in sorted(static_root.glob("*.html")):
            app.get(f"/{page.name}", include_in_schema=False)(page_handler(page))

        # Register last: API routes retain their own responses and errors.
        app.mount("/", StaticFiles(directory=static_root, html=True), name="frontend")

    return app
