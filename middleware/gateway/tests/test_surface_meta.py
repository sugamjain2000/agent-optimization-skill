"""[surface] composes the served pages: gecx:* metas inside <head>."""

from pathlib import Path

from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig, ServerConfig, SurfaceConfig
from companion_gateway.main import create_app

PAGE = (
    "<!doctype html><html><head><title>console</title></head>"
    "<body><div id='root'></div></body></html>"
)


def _site(root: Path, pages: tuple[str, ...] = ("index.html",)) -> Path:
    site = root / "site"
    site.mkdir()
    for name in pages:
        (site / name).write_text(PAGE)
    return site


def test_frontend_entrypoint_stamps_the_configured_surface(tmp_path: Path) -> None:
    site = _site(tmp_path)
    app = create_app(
        ConsoleConfig(
            server=ServerConfig(static_root=site),
            surface=SurfaceConfig(
                composers="none",
                transport="chooser",
                seating="single-player",
            ),
        )
    )

    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    head = response.text.split("</head>", 1)[0]
    for name, value in (
        ("gecx:composers", "none"),
        ("gecx:transport", "chooser"),
        ("gecx:seating", "single-player"),
        # demo-build/03-build's assist_view default is google-ui-modules.
        ("gecx:companion-ui", "uim"),
    ):
        assert f'<meta name="{name}" content="{value}">' in head


def test_every_top_level_page_carries_the_same_composition(tmp_path: Path) -> None:
    site = _site(tmp_path, ("index.html", "join.html", "replay.html"))
    app = create_app(
        ConsoleConfig(
            server=ServerConfig(static_root=site),
            surface=SurfaceConfig(seating="single-player"),
        )
    )

    with TestClient(app) as client:
        for path in ("/", "/index.html", "/join.html", "/replay.html"):
            body = client.get(path).text
            assert '<meta name="gecx:seating" content="single-player">' in body, path
            assert '<meta name="gecx:transport" content="browser">' in body, path


def test_default_surface_preserves_the_current_console(tmp_path: Path) -> None:
    site = _site(tmp_path)
    app = create_app(ConsoleConfig(server=ServerConfig(static_root=site)))

    with TestClient(app) as client:
        body = client.get("/").text

    for name, value in (
        ("gecx:composers", "both"),
        ("gecx:transport", "browser"),
        ("gecx:seating", "paired"),
    ):
        assert f'<meta name="{name}" content="{value}">' in body


def test_page_without_a_head_is_served_unchanged(tmp_path: Path) -> None:
    site = _site(tmp_path)
    (site / "index.html").write_text("<h1>headless fixture</h1>")
    app = create_app(ConsoleConfig(server=ServerConfig(static_root=site)))

    with TestClient(app) as client:
        assert client.get("/").text == "<h1>headless fixture</h1>"


def test_surface_metas_route_reports_the_resolved_composition() -> None:
    # The Vite dev server fetches this to stamp the same metas into its own
    # HTML pipeline; it must resolve without static_root (dev serves no dist).
    app = create_app(
        ConsoleConfig(
            surface=SurfaceConfig(
                composers="none",
                transport="chooser",
                seating="single-player",
            ),
        )
    )

    with TestClient(app) as client:
        response = client.get("/api/v1/surface/metas")

    assert response.status_code == 200
    assert response.json() == {
        "gecx:composers": "none",
        "gecx:transport": "chooser",
        "gecx:seating": "single-player",
        "gecx:companion-ui": "uim",
    }


def test_stamped_metas_do_not_shadow_api_routes(tmp_path: Path) -> None:
    site = _site(tmp_path)
    app = create_app(ConsoleConfig(server=ServerConfig(static_root=site)))

    with TestClient(app) as client:
        assert client.get("/api/healthz").json() == {"status": "ok", "revision": "local"}
        assert client.get("/assets/missing.js").status_code == 404
