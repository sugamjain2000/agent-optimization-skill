import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from shutil import copytree

import pytest
from fastapi.testclient import TestClient
from test_service import ROOT, config
from test_service import authored_pack as make_authored_pack

from companion_replay.app import create_app
from companion_replay.package import ReplayConfigurationError, load_replay_library, load_selected_pack
from companion_replay.presentation import PresentationSource, compile_presentation

ID = "8f9602ba-2c36-4f7d-bb86-83abc6b5fb9e"
OTHER_ID = "c873213f-0d9a-43fa-a8e0-9ad326de82e7"


@pytest.fixture
def authored_pack(tmp_path):
    return make_authored_pack.__wrapped__(tmp_path)


def edit(path, **values):
    data = json.loads(path.read_bytes())
    data.update(values)
    path.write_text(json.dumps(data))


def present(pack, **values):
    edit(pack / "manifest.json", replayId=ID, presentation="presentation.json")
    (pack / "presentation.json").write_text(json.dumps({"schemaVersion": 1, **values}))


def test_draft_send_reveal_is_explicit_and_recording_unchanged(authored_pack):
    frames_path = authored_pack / "click-thru.json"
    frames = json.loads(frames_path.read_bytes())
    frames["beats"][0]["agent"] = "I can help."
    frames_path.write_text(json.dumps(frames))
    baseline = load_selected_pack(config(authored_pack))
    present(authored_pack)
    artifact = load_selected_pack(config(authored_pack))
    assert artifact.recording_bytes == baseline.recording_bytes
    descriptor = json.loads(artifact.package_bytes)
    assert descriptor["replayId"] == ID
    assert descriptor["recordingUrl"] == f"/api/replay/demos/{ID}/recording"
    cues = descriptor["presentation"]["beats"][0]["cues"]
    assert [(cue["kind"], cue["atMs"]) for cue in cues] == [
        ("reveal", 500),
        ("draft", 1000),
        ("send", 1800),
        ("reveal", 2050),
    ]
    assert cues[1]["text"] == "I can help."
    assert cues[1]["messageId"] == cues[2]["messageId"]
    assert load_selected_pack(config(authored_pack)).package_bytes == artifact.package_bytes
    edit(authored_pack / "presentation.json", draftMs=1000)
    changed = load_selected_pack(config(authored_pack))
    assert changed.artifact_id != artifact.artifact_id
    assert changed.recording_bytes == artifact.recording_bytes


@pytest.mark.parametrize(
    "changes,match",
    [
        ({"beats": [{"beat": 1, "durationMs": 2}]}, "duration"),
        ({"beats": [{"beat": 4}]}, "exceeds"),
        ({"beats": [{"beat": 1}, {"beat": 1}]}, "duplicate"),
        (
            {"beats": [{"beat": 1, "actions": [{"atMs": 0, "kind": "expand", "target": "guidance"}]}]},
            "unavailable",
        ),
        (
            {"beats": [{"beat": 2, "actions": [{"atMs": 499, "kind": "expand", "target": "guidance"}]}]},
            "unavailable",
        ),
        (
            {"beats": [{"beat": 1, "actions": [{"atMs": 0, "kind": "tab", "target": "reactive"}]}]},
            "unavailable",
        ),
        (
            {"beats": [{"beat": 1, "actions": [{"atMs": 500, "kind": "click", "target": "SECRET"}]}]},
            "union_tag_invalid",
        ),
        ({"eventDelayMs": 0}, "eventDelayMs"),
    ],
)
def test_bad_timing_and_unavailable_actions_fail_readiness(authored_pack, changes, match):
    present(authored_pack, **changes)
    with pytest.raises(ReplayConfigurationError, match=match) as caught:
        with TestClient(create_app(config(authored_pack))):
            pass
    assert "SECRET" not in str(caught.value)


def test_actions_resolve_after_same_time_reveal(authored_pack):
    present(
        authored_pack, beats=[{"beat": 2, "actions": [{"atMs": 500, "kind": "expand", "target": "guidance"}]}]
    )
    artifact = load_selected_pack(config(authored_pack))
    cues = json.loads(artifact.package_bytes)["presentation"]["beats"][1]["cues"]
    assert [cue["kind"] for cue in cues] == ["reveal", "action"]
    assert cues[-1]["action"] == {"kind": "expand", "target": "guidance"}


def test_approval_requires_exact_next_recorded_window():
    recording = json.loads(load_selected_pack(config(ROOT / "demo-build/demo-example/03-build/companion-replay/capture-reference")).recording_bytes)
    gate = next(event for event in recording["events"] if event["payload"]["type"] == "gate_pending")
    gate_id = gate["payload"]["gate"]["executionId"]
    completion_beat = next(
        index + 2
        for index, checkpoint in enumerate(recording["checkpoints"])
        if checkpoint["afterSequence"] == gate["sequence"]
    )
    raw = {
        "schemaVersion": 1,
        "beats": [
            {"beat": completion_beat, "actions": [{"atMs": 0, "kind": "approve", "executionId": gate_id}]}
        ],
    }
    track = compile_presentation(PresentationSource.model_validate_json(json.dumps(raw)), recording)
    assert track["beats"][completion_beat - 1]["cues"][0]["action"]["executionId"] == gate_id
    raw["beats"][0]["actions"][0]["atMs"] = 1
    with pytest.raises(ValueError, match="pending execution"):
        compile_presentation(PresentationSource.model_validate_json(json.dumps(raw)), recording)
    raw["beats"][0]["actions"][0].update(atMs=0, executionId="wrong-execution")
    with pytest.raises(ValueError, match="pending execution"):
        compile_presentation(PresentationSource.model_validate_json(json.dumps(raw)), recording)


@pytest.fixture
def library_config(authored_pack, tmp_path):
    # Copy the first pack below a distinct library directory to keep confinement meaningful.
    root = tmp_path / "library"
    root.mkdir()
    copytree(authored_pack, root / "one", ignore=lambda path, names: {"library"})
    copytree(root / "one", root / "two")
    edit(root / "one/manifest.json", replayId=ID)
    edit(root / "two/manifest.json", replayId=OTHER_ID, packageId="second-story", displayName="Second story")
    path = root / "library.json"
    path.write_text(json.dumps({"schemaVersion": 1, "defaultReplayId": ID, "packs": ["one", "two"]}))
    return replace(config(root), pack=None, library=path)


def test_library_is_immutable_with_no_global_active_pack(library_config):
    first = load_replay_library(library_config)
    assert load_replay_library(library_config).library_bytes == first.library_bytes
    with TestClient(create_app(library_config)) as client:
        index = client.get("/api/replay/library")
        assert index.json()["defaultReplayId"] == ID
        assert len(index.json()["demos"]) == 2
        assert (
            client.get("/api/replay/library", headers={"If-None-Match": index.headers["etag"]}).status_code
            == 304
        )
        paths = [f"/api/replay/demos/{key}/package" for key in [ID, OTHER_ID] * 15]
        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(client.get, paths))
        assert [response.json()["replayId"] for response in responses] == [ID, OTHER_ID] * 15
        assert client.get("/api/replay/package").json()["replayId"] == ID
        assert client.get("/api/replay/recording").content == first.default.recording_bytes
        assert client.get("/api/replay/demos/not-included/package").status_code == 404
        assert client.post(f"/api/replay/demos/{ID}/package").status_code == 405
        (library_config.library.parent / "two/click-thru.json").write_text("invalid after ready")
        assert client.get(f"/api/replay/demos/{OTHER_ID}/recording").status_code == 200


@pytest.mark.parametrize(
    "case",
    [
        "duplicate-id",
        "duplicate-package",
        "missing-id",
        "unknown-default",
        "unsafe",
        "symlink",
        "invalid-last",
    ],
)
def test_entire_library_rejects_invalid_configuration(library_config, case, tmp_path):
    root = library_config.library.parent
    if case == "duplicate-id":
        edit(root / "two/manifest.json", replayId=ID)
    elif case == "duplicate-package":
        edit(root / "two/manifest.json", packageId="test-story")
    elif case == "missing-id":
        edit(root / "two/manifest.json", replayId=None)
    elif case == "unknown-default":
        edit(library_config.library, defaultReplayId="68967e74-eefd-44cb-897b-3a876aa9c395")
    elif case == "unsafe":
        edit(library_config.library, packs=["../outside"])
    elif case == "symlink":
        (root / "outside").symlink_to(tmp_path)
        edit(library_config.library, packs=["outside"])
    else:
        (root / "two/click-thru.json").write_text("invalid")
    with pytest.raises(ReplayConfigurationError):
        with TestClient(create_app(library_config)):
            pass


def test_legacy_library_discovery_and_missing_presentation_uuid(authored_pack):
    with TestClient(create_app(config(authored_pack))) as client:
        descriptor = client.get("/api/replay/library").json()
        assert descriptor["defaultReplayId"] is None
        assert descriptor["demos"][0]["packageUrl"] == "/api/replay/package"
    edit(authored_pack / "manifest.json", presentation="presentation.json")
    with pytest.raises(ReplayConfigurationError, match="saved replayId"):
        load_selected_pack(config(authored_pack))


def test_approval_infers_one_execution_and_rejects_ambiguity():
    def execution(sequence, identity, state):
        return {
            "sequence": sequence,
            "payload": {"type": "tool_execution", "execution": {"executionId": identity, "state": state}},
        }

    events = [
        execution(1, "first", "NEEDS_CONFIRMATION"),
        {"sequence": 2, "payload": {"type": "gate_pending", "gate": {"executionId": "first"}}},
        execution(3, "first", "RUNNING"),
        execution(4, "first", "COMPLETED"),
    ]
    recording = {
        "events": events,
        "checkpoints": [{"id": "pending", "afterSequence": 2}, {"id": "done", "afterSequence": 4}],
    }
    source = PresentationSource.model_validate_json(
        json.dumps({"schemaVersion": 1, "beats": [{"beat": 2, "actions": [{"atMs": 0, "kind": "approve"}]}]})
    )
    track = compile_presentation(source, recording)
    assert track["beats"][1]["cues"][0]["action"]["executionId"] == "first"
    events.insert(2, execution(2, "second", "NEEDS_CONFIRMATION"))
    events.insert(3, {"sequence": 2, "payload": {"type": "gate_pending", "gate": {"executionId": "second"}}})
    events.extend([execution(3, "second", "RUNNING"), execution(4, "second", "COMPLETED")])
    with pytest.raises(ValueError, match="exactly one eligible"):
        compile_presentation(source, recording)
    events[0]["payload"]["execution"]["state"] = "COMPLETED"
    track = compile_presentation(source, recording)
    assert track["beats"][1]["cues"][0]["action"]["executionId"] == "second"


def test_cli_checks_every_authored_library_story(library_config, capsys):
    from companion_replay.cli import main

    for name in ["one", "two"]:
        (library_config.library.parent / name / "companion-story.md").write_text(
            "## Beat 1 — Opening\n\n## Beat 2 — Guidance\n\n## Beat 3 — Summary\n"
        )
    main(
        [
            "--library",
            str(library_config.library),
            "--catalog",
            str(library_config.catalog),
            "--contract-root",
            str(library_config.contract_root),
            "--check",
            "--check-story",
        ]
    )
    assert json.loads(capsys.readouterr().out)["demos"] == 2
    (library_config.library.parent / "two/companion-story.md").write_text("## Beat 1 — Incorrect\n")
    with pytest.raises(SystemExit):
        main(
            [
                "--library",
                str(library_config.library),
                "--catalog",
                str(library_config.catalog),
                "--contract-root",
                str(library_config.contract_root),
                "--check",
                "--check-story",
            ]
        )


def test_create_summary_precedes_result_and_empty_workspace_is_available(authored_pack):
    present(authored_pack)
    artifact = load_selected_pack(config(authored_pack))
    recording = json.loads(artifact.recording_bytes)
    track = json.loads(artifact.package_bytes)["presentation"]
    summary_event = next(event for event in recording["events"] if event["payload"]["type"] == "summary")
    index = next(i for i, cp in enumerate(recording["checkpoints"]) if cp["afterSequence"] >= summary_event["sequence"])
    reveal = next(cue["atMs"] for cue in track["beats"][index]["cues"] if cue["kind"] == "reveal" and cue["throughSequence"] == summary_event["sequence"])
    source = {"schemaVersion": 1, "beats": [
        {"beat": 1, "actions": [{"kind": "tab", "target": "summary", "atMs": 0}]},
        {"beat": index + 1, "actions": [{"kind": "create-summary", "atMs": reveal - 1}]},
    ]}
    compiled = compile_presentation(PresentationSource.model_validate(source), recording)
    assert any(cue.get("action", {}).get("kind") == "create-summary" for cue in compiled["beats"][index]["cues"])
    source["beats"][-1]["actions"][0]["atMs"] = reveal
    with pytest.raises(ValueError, match="later summary"):
        compile_presentation(PresentationSource.model_validate(source), recording)
    source["beats"] = [{"beat": 1, "actions": [{"kind": "create-summary", "atMs": 0}]}]
    with pytest.raises(ValueError, match="later summary"):
        compile_presentation(PresentationSource.model_validate(source), recording)
