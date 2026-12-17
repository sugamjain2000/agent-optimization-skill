import json
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from companion_replay.app import create_app
from companion_replay.authoring import check_story
from companion_replay.package import ReplayConfig, ReplayConfigurationError, load_selected_pack

ROOT = Path(__file__).resolve().parents[3]


def config(pack: Path) -> ReplayConfig:
    return ReplayConfig(
        pack=pack,
        contract_root=ROOT / "middleware/gateway/src",
        catalog=ROOT / "middleware/replay/recording-shapes/catalog.json",
    )


@pytest.fixture
def authored_pack(tmp_path):
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "packageId": "test-story",
                "displayName": "Test story",
                "disclaimer": "Scripted demo",
                "customerCard": {"fields": [], "activity": []},
                "source": {"kind": "authored", "frames": "click-thru.json", "story": "companion-story.md"},
            }
        )
    )
    (tmp_path / "click-thru.json").write_text(
        json.dumps(
            {
                "schemaVersion": 2,
                "beats": [
                    {"title": "Opening", "highlight": "transcript", "caller": "Please help."},
                    {
                        "title": "Guidance",
                        "highlight": "guidance",
                        "guidance": {"title": "Review", "action": "Review the issue."},
                    },
                    {
                        "title": "Summary",
                        "highlight": "summary",
                        "summary": {"sections": {"situation": "The example issue."}},
                    },
                ],
            }
        )
    )
    return tmp_path


def test_pack_without_disclaimer_compiles(authored_pack):
    manifest_path = authored_pack / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["disclaimer"]
    manifest_path.write_text(json.dumps(manifest))

    artifact = load_selected_pack(config(authored_pack))
    assert json.loads(artifact.package_bytes)["disclaimer"] is None


def test_pack_without_narrative_compiles_and_checks_the_same_recording(authored_pack):
    original = load_selected_pack(config(authored_pack))
    manifest_path = authored_pack / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["source"]["story"]
    manifest_path.write_text(json.dumps(manifest))

    assert check_story(config(authored_pack)) == 3
    artifact = load_selected_pack(config(authored_pack))
    assert artifact.recording_bytes == original.recording_bytes
    with TestClient(create_app(config(authored_pack))) as client:
        assert client.get("/api/replay/recording").json() == json.loads(original.recording_bytes)


def test_declared_narrative_still_requires_matching_headings(authored_pack):
    (authored_pack / "companion-story.md").write_text("## Beat 1 — Wrong title\n")
    with pytest.raises(ReplayConfigurationError, match="headings must match"):
        check_story(config(authored_pack))


def test_pack_without_narrative_still_rejects_unused_sources(authored_pack):
    manifest_path = authored_pack / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    del manifest["source"]["story"]
    manifest_path.write_text(json.dumps(manifest))
    frames_path = authored_pack / "click-thru.json"
    frames = json.loads(frames_path.read_text())
    frames["sources"] = {"unused": {"title": "Unused policy", "snippet": "Unused explanation."}}
    frames_path.write_text(json.dumps(frames))
    with pytest.raises(ReplayConfigurationError, match="declared sources must be referenced"):
        check_story(config(authored_pack))


def test_startup_compiles_once_and_serves_immutable_canonical_artifact(authored_pack, monkeypatch):
    from companion_replay import package

    calls = 0
    original = package.compile_storyboard

    def counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(package, "compile_storyboard", counting)
    with TestClient(create_app(config(authored_pack))) as client:
        first = client.get("/api/replay/recording")
        assert first.status_code == 200
        assert first.json()["schemaVersion"] == "companion_recording_v1"
        descriptor = client.get("/api/replay/package").json()
        assert descriptor["packageId"] == "test-story"
        assert descriptor["sourceKind"] == "authored"
        assert descriptor["recordingUrl"] == "/api/replay/recording"
        assert first.headers["etag"] == f'"{descriptor["artifactId"]}"'
        assert first.headers["x-replay-artifact-id"] == descriptor["artifactId"]
        assert client.get("/healthz").json()["ready"] is True
        assert client.get("/readyz").status_code == 200
        (authored_pack / "click-thru.json").write_text("invalid after readiness")
        assert client.get("/api/replay/recording").content == first.content
        assert client.get("/api/replay/recording?package=another").content == first.content
        assert (
            client.get("/api/replay/recording", headers={"If-None-Match": first.headers["etag"]}).status_code
            == 304
        )
        assert client.get("/api/v1/calls").status_code == 404
    assert calls == 1


def test_invalid_final_beat_prevents_readiness_and_redacts_input(authored_pack):
    frames = json.loads((authored_pack / "click-thru.json").read_bytes())
    frames["beats"][-1]["rawSecret"] = "never-include-this-value"
    (authored_pack / "click-thru.json").write_text(json.dumps(frames))
    with pytest.raises(ReplayConfigurationError) as caught:
        with TestClient(create_app(config(authored_pack))):
            pass
    assert "beats.2.rawSecret" in str(caught.value)
    assert "never-include-this-value" not in str(caught.value)


def test_story_prose_is_not_opened_at_startup(authored_pack):
    # The declared prose file intentionally does not exist. Human/structural
    # review is a separate author check, never a startup narrative gate.
    artifact = load_selected_pack(config(authored_pack))
    assert artifact.artifact_id


def test_identity_changes_for_exact_authored_bytes_and_contract_catalog_revisions(authored_pack):
    first = load_selected_pack(config(authored_pack))
    frames = authored_pack / "click-thru.json"
    frames.write_bytes(frames.read_bytes() + b"\n")
    changed_bytes = load_selected_pack(config(authored_pack))
    assert changed_bytes.artifact_id != first.artifact_id
    assert load_selected_pack(config(authored_pack)).artifact_id == changed_bytes.artifact_id


def test_imported_recording_preserves_original_bytes_and_rejects_missing_coverage(tmp_path):
    raw = (ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json").read_bytes()
    (tmp_path / "recording.json").write_bytes(raw)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "packageId": "cymbal-health",
                "displayName": "Recorded example",
                "disclaimer": "Recorded demo",
                "customerCard": {"fields": [], "activity": []},
                "source": {"kind": "recording", "recording": "recording.json"},
            }
        )
    )
    with TestClient(create_app(config(tmp_path))) as client:
        assert client.get("/api/replay/recording").content == raw
    parsed = json.loads(raw)
    parsed["checkpoints"].pop()
    (tmp_path / "recording.json").write_text(json.dumps(parsed))
    with pytest.raises(ReplayConfigurationError, match="cover every event"):
        load_selected_pack(config(tmp_path))


def test_pack_paths_cannot_escape_selected_root(authored_pack):
    manifest = json.loads((authored_pack / "manifest.json").read_bytes())
    manifest["source"]["frames"] = "../outside.json"
    (authored_pack / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ReplayConfigurationError, match="unsafe"):
        load_selected_pack(config(authored_pack))


def test_artifact_identity_includes_canonical_contract_and_catalog_revisions(authored_pack, monkeypatch):
    from companion_replay import package

    first = load_selected_pack(config(authored_pack))
    original_contract = package.load_contract
    original_catalog = package.load_catalog
    monkeypatch.setattr(
        package,
        "load_contract",
        lambda **kwargs: replace(original_contract(**kwargs), revision="different-contract-revision"),
    )
    changed_contract = load_selected_pack(config(authored_pack))
    assert changed_contract.artifact_id != first.artifact_id
    assert changed_contract.recording_bytes != first.recording_bytes
    monkeypatch.setattr(package, "load_contract", original_contract)
    monkeypatch.setattr(
        package,
        "load_catalog",
        lambda *args, **kwargs: replace(
            original_catalog(*args, **kwargs), revision="different-catalog-revision"
        ),
    )
    changed_catalog = load_selected_pack(config(authored_pack))
    assert changed_catalog.artifact_id != first.artifact_id
    assert changed_catalog.recording_bytes != first.recording_bytes


def test_actual_authored_pack_serves_all_seven_checkpoints():
    with TestClient(create_app(config(ROOT / "demo-build/demo-example/03-build/companion-replay/capture-reference"))) as client:
        descriptor = client.get("/api/replay/package").json()
        recording = client.get("/api/replay/recording").json()
        assert descriptor["sourceKind"] == "authored"
        assert descriptor["packageId"] == "companion-replay"
        assert len(recording["events"]) == 13
        assert len(recording["checkpoints"]) == 7
        assert recording["checkpoints"][-1]["afterSequence"] == 13
        assert {event["payload"]["type"] for event in recording["events"]} == {
            "human_message",
            "proactive_guidance",
            "tool_execution",
            "gate_pending",
            "workflow_state",
            "summary",
        }


def test_missing_evidence_fails_before_readiness(authored_pack, monkeypatch):
    from companion_replay import package

    original = package.load_catalog
    monkeypatch.setattr(
        package,
        "load_catalog",
        lambda *args, **kwargs: replace(original(*args, **kwargs), contract_admissions=()),
    )
    frames = json.loads((authored_pack / "click-thru.json").read_bytes())
    frames["beats"][-1] = {
        "title": "Unproven",
        "highlight": "sentiment",
        "sentiment": {"score": 0.2, "label": "positive"},
    }
    (authored_pack / "click-thru.json").write_text(json.dumps(frames))
    with pytest.raises(ReplayConfigurationError, match="beat 3.*evidence"):
        with TestClient(create_app(config(authored_pack))):
            pass


def test_replay_page_stamps_its_own_surface_metas(authored_pack, tmp_path):
    from companion_replay.package import ReplaySurface

    static = tmp_path / "dist"
    static.mkdir()
    page = (
        "<!doctype html><html><head><title>Replay</title></head>"
        "<body><div id='root'></div></body></html>"
    )
    (static / "replay.html").write_text(page)
    (static / "companion-replay-uim.html").write_text(page)
    configured = replace(
        config(authored_pack),
        static_dir=static,
        surface=ReplaySurface(composers="both", seating="paired"),
    )
    with TestClient(create_app(configured)) as client:
        for path in ("/", "/replay.html", "/companion-replay-uim.html"):
            body = client.get(path).text
            head = body.split("</head>", 1)[0]
            for name, value in (
                ("gecx:composers", "both"),
                ("gecx:transport", "browser"),
                ("gecx:seating", "paired"),
                ("gecx:companion-ui", "uim"),
            ):
                assert f'<meta name="{name}" content="{value}">' in head, path


def test_replay_surface_defaults_describe_the_playback_surface(authored_pack, tmp_path):
    static = tmp_path / "dist"
    static.mkdir()
    (static / "replay.html").write_text(
        "<!doctype html><html><head><title>Replay</title></head><body></body></html>"
    )
    with TestClient(create_app(replace(config(authored_pack), static_dir=static))) as client:
        head = client.get("/").text.split("</head>", 1)[0]
        for name, value in (
            ("gecx:composers", "none"),
            ("gecx:transport", "browser"),
            ("gecx:seating", "single-player"),
            ("gecx:companion-ui", "uim"),
        ):
            assert f'<meta name="{name}" content="{value}">' in head


def test_same_origin_static_delivery_does_not_hide_missing_api_routes(authored_pack, tmp_path):
    static = tmp_path / "dist"
    static.mkdir()
    (static / "replay.html").write_text("<title>Replay page</title>")
    (static / "companion-replay-uim.html").write_text("<title>Module replay</title>")
    with TestClient(create_app(replace(config(authored_pack), static_dir=static))) as client:
        assert client.get("/").text == "<title>Replay page</title>"
        assert client.get("/companion-replay-uim.html").status_code == 200
        assert client.post("/api/replay/approve", json={"id": "anything"}).status_code in {404, 405}
        assert client.get("/api/v1/calls").status_code == 404
        assert client.get("/api/replay/recording").status_code == 200


@pytest.mark.parametrize(
    "source_field,value",
    [
        ("kind", "SECRET-REVIEW-VALUE"),
        ("story", "https://user:SECRET-REVIEW-VALUE@example.test/story.md"),
        ("frames", "https://user:SECRET-REVIEW-VALUE@example.test/frames.json"),
    ],
)
def test_invalid_source_diagnostics_do_not_echo_values(authored_pack, source_field, value):
    import traceback

    path = authored_pack / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["source"][source_field] = value
    path.write_text(json.dumps(manifest))
    with pytest.raises(ReplayConfigurationError) as caught:
        load_selected_pack(config(authored_pack))
    assert "SECRET-REVIEW-VALUE" not in "".join(traceback.format_exception(caught.value))


def test_imported_discriminator_error_does_not_echo_value(authored_pack):
    raw = json.loads(load_selected_pack(config(authored_pack)).recording_bytes)
    raw["events"][0]["payload"]["type"] = "SECRET-REVIEW-VALUE"
    (authored_pack / "recording.json").write_text(json.dumps(raw))
    path = authored_pack / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["source"] = {"kind": "recording", "recording": "recording.json"}
    path.write_text(json.dumps(manifest))
    with pytest.raises(ReplayConfigurationError) as caught:
        load_selected_pack(config(authored_pack))
    assert "events.0.payload" in str(caught.value)
    assert "SECRET-REVIEW-VALUE" not in str(caught.value)


def test_artifact_identity_changes_when_compiler_output_changes(authored_pack, monkeypatch):
    from companion_replay import package

    first = load_selected_pack(config(authored_pack))
    original = package.compile_storyboard

    def changed(*args, **kwargs):
        recording = original(*args, **kwargs)
        recording.events[0].payload.text = "Updated compiler output."
        return recording

    monkeypatch.setattr(package, "compile_storyboard", changed)
    second = load_selected_pack(config(authored_pack))
    assert second.recording_bytes != first.recording_bytes
    assert second.artifact_id != first.artifact_id


@pytest.fixture
def imported_tool_pack(tmp_path):
    recording = json.loads((ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json").read_bytes())
    execution_event = recording["events"][2]
    recording["events"] = [execution_event]
    recording["checkpoints"] = [
        {
            "id": "tool",
            "title": "Recorded masked lookup",
            "afterSequence": execution_event["sequence"],
            "target": {
                "surface": "tools",
                "entityId": execution_event["payload"]["execution"]["executionId"],
            },
        }
    ]
    (tmp_path / "recording.json").write_text(json.dumps(recording))
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "packageId": "cymbal-health",
                "displayName": "Imported masked lookup",
                "disclaimer": "Recorded demo",
                "customerCard": {"fields": [], "activity": []},
                "source": {"kind": "recording", "recording": "recording.json"},
            }
        )
    )
    return tmp_path


def test_new_capture_requires_review_even_when_tool_projection_matches(imported_tool_pack):
    with pytest.raises(ReplayConfigurationError, match="requires reviewed recording admission"):
        load_selected_pack(config(imported_tool_pack))


@pytest.mark.parametrize(
    "mutation", ["unmasked", "raw-argument", "outcome", "resource", "nested", "credential"]
)
def test_imported_unreviewed_tool_projection_fails_before_readiness(imported_tool_pack, mutation):
    path = imported_tool_pack / "recording.json"
    recording = json.loads(path.read_bytes())
    execution = recording["events"][0]["payload"]["execution"]
    if mutation == "unmasked":
        execution["parameterSummary"]["member_id"] = "SECRET-REVIEW-VALUE"
    elif mutation == "raw-argument":
        execution["parameterSummary"]["raw_arguments"] = '{"token":"SECRET-REVIEW-VALUE"}'
    elif mutation == "outcome":
        execution["resultPreview"] = '{"raw_result":"SECRET-REVIEW-VALUE"}'
    elif mutation == "resource":
        execution["tool"] = "projects/SECRET-REVIEW-VALUE/locations/us/agents/private/tools/private"
    elif mutation == "credential":
        execution["parameterSummary"]["token"] = "SECRET-REVIEW-VALUE"
    else:
        # Attached tool histories are just as sensitive as standalone telemetry.
        guidance = json.loads((ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json").read_bytes())[
            "events"
        ][1]
        guidance["payload"]["toolExecutions"][0]["parameterSummary"]["member_id"] = "SECRET-REVIEW-VALUE"
        recording["events"].insert(0, guidance)
    path.write_text(json.dumps(recording))
    with pytest.raises(ReplayConfigurationError, match="requires reviewed recording admission") as caught:
        with TestClient(create_app(config(imported_tool_pack))):
            pass
    assert "SECRET-REVIEW-VALUE" not in str(caught.value)


@pytest.mark.parametrize("change", ["projection", "formatting"])
def test_modifying_reviewed_capture_requires_new_admission(tmp_path, change):
    raw = (ROOT / "demo-build/demo-example/03-build/companion-replay/recordings/declined-card.json").read_bytes()
    if change == "projection":
        recording = json.loads(raw)
        recording["events"][2]["payload"]["execution"]["parameterSummary"]["member_id"] = (
            "SECRET-REVIEW-VALUE"
        )
        raw = json.dumps(recording).encode()
    else:
        raw += b"\n"
    (tmp_path / "recording.json").write_bytes(raw)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "packageId": "cymbal-health",
                "displayName": "Changed capture",
                "disclaimer": "Recorded demo",
                "customerCard": {"fields": [], "activity": []},
                "source": {"kind": "recording", "recording": "recording.json"},
            }
        )
    )
    with pytest.raises(ReplayConfigurationError, match="requires reviewed recording admission") as caught:
        load_selected_pack(config(tmp_path))
    assert "SECRET-REVIEW-VALUE" not in str(caught.value)
