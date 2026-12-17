"""The shipped frontend and APIs share one origin without exposing source files."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig, ServerConfig
from companion_gateway.main import create_app


def test_hosted_frontend_keeps_api_routes_and_limits_static_files(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "demo.html").write_text("<h1>Default cockpit</h1>")
    (site / "replay.html").write_text("<h1>Replay cockpit</h1>")
    (site / "assets").mkdir()
    (site / "assets/app.js").write_text("console.log('app')")
    (tmp_path / "console.config.toml").write_text("private source")
    app = create_app(ConsoleConfig(server=ServerConfig(static_root=site, static_entrypoint="demo.html")))

    with TestClient(app) as client:
        assert client.get("/").text == "<h1>Default cockpit</h1>"
        assert client.get("/").headers["cache-control"] == "no-cache"
        assert client.get("/replay.html").text == "<h1>Replay cockpit</h1>"
        assert client.get("/assets/app.js").status_code == 200
        assert client.get("/api/healthz").json() == {"status": "ok", "revision": "local"}
        assert client.get("/api/readyz").json()["provider_configured"] is False
        for path in ("/api/unknown", "/console.config.toml", "/%2e%2e/console.config.toml"):
            assert client.get(path).status_code == 404


def test_hosted_frontend_refuses_missing_build(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="built frontend entrypoint is missing"):
        create_app(ConsoleConfig(server=ServerConfig(static_root=tmp_path)))
