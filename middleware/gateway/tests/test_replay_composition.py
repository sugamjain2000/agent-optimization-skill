"""Full Console composes the same Replay service without borrowing live sessions."""

import pytest
from fastapi.testclient import TestClient

from companion_gateway.config import ConsoleConfig, ReplayHostConfig
from companion_gateway.main import create_app


def test_replay_is_explicit_and_does_not_replace_live_package() -> None:
    config = ConsoleConfig(replay=ReplayHostConfig(enabled=True, selected="capture-reference"))
    with TestClient(create_app(config)) as client:
        live = client.get("/api/v1/demo")
        descriptor = client.get("/api/replay/package")
        recording = client.get("/api/replay/recording")
        assert live.status_code == descriptor.status_code == recording.status_code == 200
        assert descriptor.json()["packageId"] == "companion-replay"
        assert recording.json()["package"] == "companion-replay"
        assert live.json()["id"] == "cymbal-health"
        assert descriptor.headers["x-replay-artifact-id"] == recording.headers["x-replay-artifact-id"]
        assert recording.headers["cache-control"] == "no-cache"
        assert (
            client.get(
                "/api/replay/recording", headers={"If-None-Match": recording.headers["etag"]}
            ).status_code
            == 304
        )
        assert client.get("/api/replay/recording").content == recording.content
        assert client.post("/api/replay/recording").status_code == 405
        assert client.get("/api/healthz").status_code == 200


def test_default_replay_resolves_the_flat_customer_scaffold(monkeypatch) -> None:
    monkeypatch.setenv("CONSOLE_BUILD_DIR", "demo-build/03-build")
    with TestClient(create_app(ConsoleConfig(replay=ReplayHostConfig(enabled=True)))) as client:
        assert client.get("/api/replay/package").json()["packageId"] == "customer-demo"
        assert client.get("/api/replay/recording").status_code == 200


def test_disabled_replay_leaves_existing_console_available() -> None:
    with TestClient(create_app(ConsoleConfig())) as client:
        assert client.get("/api/replay/package").status_code == 404
        assert client.get("/api/v1/demo").status_code == 200


def test_bad_replay_pack_fails_before_live_provider_composition() -> None:
    invoked = False

    def provider_factory(_config: object) -> object:
        nonlocal invoked
        invoked = True
        raise AssertionError("Invalid Replay must fail before provider construction")

    with pytest.raises(ValueError, match="required pack file is missing"):
        create_app(
            ConsoleConfig(replay=ReplayHostConfig(enabled=True, selected="missing-replay-pack")),
            provider_client_factory=provider_factory,  # type: ignore[arg-type]
        )
    assert not invoked


def test_library_composition_keeps_live_and_replay_identities_separate(tmp_path, monkeypatch) -> None:
    import json
    from pathlib import Path
    from shutil import copytree

    from companion_replay import package

    root = Path(__file__).resolve().parents[3]
    ids = ["8f9602ba-2c36-4f7d-bb86-83abc6b5fb9e", "c873213f-0d9a-43fa-a8e0-9ad326de82e7"]
    for number, replay_id in enumerate(ids):
        target = tmp_path / f"demo-{number}"
        copytree(root / "demo-build/demo-example/03-build/companion-replay/capture-reference", target)
        manifest_path = target / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest.update(replayId=replay_id, packageId=f"demo-{number}")
        manifest_path.write_text(json.dumps(manifest))
    library_path = tmp_path / "replays.json"
    library_path.write_text(
        json.dumps({"schemaVersion": 1, "defaultReplayId": ids[0], "packs": ["demo-0", "demo-1"]})
    )
    original_loader = package.load_replay_library

    def load_local(config):
        from dataclasses import replace

        assert config.pack is None
        assert config.library == root / "demo-build/demo-example/03-build/companion-replay/replays.json"
        return original_loader(replace(config, library=library_path))

    monkeypatch.setattr(package, "load_replay_library", load_local)
    with TestClient(
        create_app(ConsoleConfig(replay=ReplayHostConfig(enabled=True, library="replays.json")))
    ) as client:
        assert len(client.get("/api/replay/library").json()["demos"]) == 2
        assert client.get(f"/api/replay/demos/{ids[1]}/package").json()["packageId"] == "demo-1"
        assert client.get("/api/replay/package").json()["packageId"] == "demo-0"
        assert client.get("/api/v1/demo").json()["id"] == "cymbal-health"


def test_library_filename_cannot_escape_packages() -> None:
    with pytest.raises(ValueError):
        ReplayHostConfig(enabled=True, library="../private/replays.json")
