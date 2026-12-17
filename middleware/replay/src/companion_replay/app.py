"""Same-origin immutable Replay delivery plus the replay UIM transport.

The standalone app serves the immutable package/recording endpoints unchanged
and composes the replay-through-notifier runtime: a Socket.IO notifier at
``/api/v1/uim``, the connector's token route, the local-only Dialogflow
proxy, and ``/api/replay/uim`` controls the host page drives. The served page
is stamped with the replay surface's ``gecx:*`` metadata so surface readers
resolve this host's seating, composers, transport and default companion UI.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from companion_replay.package import (
    ReplayArtifact,
    ReplayConfig,
    ReplayConfigurationError,
    ReplayLibrary,
    library_from_artifacts,
    load_replay_library,
)
from companion_replay.surface import replay_surface_metas, stamp_surface_metas
from companion_replay.uim_runtime.proxy import build_proxy_router
from companion_replay.uim_runtime.runtime import (
    ReplayUimRuntime,
    build_control_router,
    build_token_router,
)


def build_router(
    get_artifact: Callable[[], ReplayArtifact | ReplayLibrary | None],
    *,
    uim_runtime: ReplayUimRuntime | None = None,
) -> APIRouter:
    """The same immutable endpoints can be seated in the full Console host."""
    router = APIRouter(prefix="/api/replay")

    def library() -> ReplayLibrary | None:
        selected = get_artifact()
        return (
            library_from_artifacts((selected,), selected)
            if isinstance(selected, ReplayArtifact)
            else selected
        )

    def serve_bytes(request: Request, content: bytes, identity: str) -> Response:
        etag = f'"{identity}"'
        headers = {"ETag": etag, "X-Replay-Artifact-Id": identity, "Cache-Control": "no-cache"}
        candidates = {
            part.strip().removeprefix("W/") for part in request.headers.get("if-none-match", "").split(",")
        }
        if etag in candidates or "*" in candidates:
            return Response(status_code=304, headers=headers)
        return Response(content=content, media_type="application/json", headers=headers)

    def serve(request: Request, *, package: bool, replay_id: str | None = None) -> Response:
        selected = library()
        if selected is None:
            return JSONResponse(
                {"detail": "Selected replay pack is not ready. Restart after correcting configuration."},
                status_code=503,
            )
        artifact = (
            selected.default
            if replay_id is None
            else next((item for item in selected.artifacts if item.replay_id == replay_id), None)
        )
        if artifact is None:
            return JSONResponse({"detail": "Replay demo is not included in this build."}, status_code=404)
        return serve_bytes(
            request, artifact.package_bytes if package else artifact.recording_bytes, artifact.artifact_id
        )

    @router.get("/library")
    async def index(request: Request) -> Response:
        selected = library()
        if selected is None:
            return JSONResponse({"detail": "Replay library is not ready."}, status_code=503)
        return serve_bytes(request, selected.library_bytes, selected.library_id)

    @router.get("/demos/{replay_id}/package")
    async def demo_package(request: Request, replay_id: str) -> Response:
        return serve(request, package=True, replay_id=replay_id)

    @router.get("/demos/{replay_id}/recording")
    async def demo_recording(request: Request, replay_id: str) -> Response:
        return serve(request, package=False, replay_id=replay_id)

    @router.get("/recording")
    async def recording(request: Request) -> Response:
        return serve(request, package=False)

    @router.get("/package")
    async def package(request: Request) -> Response:
        return serve(request, package=True)

    if uim_runtime is not None:
        # The transport routes only exist where the replay runtime is composed;
        # a shell embedding these artifact routes alone keeps 404s honest.
        router.include_router(build_control_router(uim_runtime))

    return router


def create_app(config: ReplayConfig) -> FastAPI:
    artifact: ReplayLibrary | None = None
    runtime = ReplayUimRuntime(lambda: artifact)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        nonlocal artifact
        artifact = load_replay_library(config)
        yield
        await runtime.aclose()
        artifact = None

    app = FastAPI(
        title="Companion Replay", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.include_router(build_router(lambda: artifact, uim_runtime=runtime))
    # Connector HTTP routes register before the notifier mount so their exact
    # paths win; the mount owns the socket.io subtree beneath them.
    app.include_router(build_token_router(runtime))
    app.include_router(build_proxy_router(runtime))
    app.mount("/api/v1/uim", runtime.notifier.app, name="replay-uim-notifier")

    @app.get("/healthz")
    @app.get("/readyz")
    async def health() -> JSONResponse:
        return JSONResponse(
            {"status": "ok" if artifact else "starting", "mode": "replay", "ready": artifact is not None},
            status_code=200 if artifact else 503,
        )

    if config.static_dir is not None:
        static = config.static_dir.resolve()
        if not (static / "replay.html").is_file():
            raise ReplayConfigurationError(
                "static-dir: built replay.html is missing; build the Replay frontend first"
            )

        replay_metas = replay_surface_metas(config.surface)

        def serve_page(path: Path) -> Response:
            # The served page stamps its own composition metas so downstream
            # consumers inherit the surface primitive through vendor-sync.
            return Response(
                stamp_surface_metas(path.read_text(encoding="utf-8"), replay_metas),
                headers={"Cache-Control": "no-cache"},
                media_type="text/html",
            )

        def page_handler(path: Path) -> Callable[[], Awaitable[Response]]:
            async def serve() -> Response:
                return serve_page(path)

            return serve

        @app.get("/", include_in_schema=False)
        async def replay_page() -> Response:
            return serve_page(static / "replay.html")

        for page in sorted(static.glob("*.html")):
            app.get(f"/{page.name}", include_in_schema=False)(page_handler(page))

        app.mount("/", StaticFiles(directory=static), name="replay-assets")
    return app
