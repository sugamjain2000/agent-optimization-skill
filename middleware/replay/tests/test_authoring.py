from pathlib import Path

import pytest

from companion_replay.authoring import check_story, story_beat_titles
from companion_replay.package import ReplayConfig

ROOT = Path(__file__).resolve().parents[3]


def test_reference_story_titles_match_without_grading_business_claims():
    assert check_story(ReplayConfig(pack=ROOT / "demo-build/demo-example/03-build/companion-replay/capture-reference")) == 7
    assert story_beat_titles("# Story\n## Shape\n## Beat 1 — Example\nAny human-approved prose.") == [
        "Example"
    ]


def test_cli_check_reports_immutable_identity_without_starting_uvicorn(capsys, monkeypatch):
    from companion_replay.cli import main

    def forbidden(*args, **kwargs):
        raise AssertionError("check mode started a server")

    monkeypatch.setattr("companion_replay.cli.uvicorn.run", forbidden)
    main(
        [
            "--pack",
            str(ROOT / "demo-build/demo-example/03-build/companion-replay/capture-reference"),
            "--catalog",
            str(ROOT / "middleware/replay/recording-shapes/catalog.json"),
            "--contract-root",
            str(ROOT / "middleware/gateway/src"),
            "--check",
            "--check-story",
        ]
    )
    assert '"checkpoints": 7' in capsys.readouterr().out


def test_cli_has_no_provider_configuration_options(capsys):
    from companion_replay.cli import main

    with pytest.raises(SystemExit) as stopped:
        main(["--help"])
    assert stopped.value.code == 0
    help_text = capsys.readouterr().out
    assert "--pack" in help_text
    assert "--contract-root" in help_text
    assert "--project-id" not in help_text
    assert "--conversation-profile" not in help_text


def test_cli_author_check_redacts_discriminator_values(tmp_path, capsys):
    import json

    from companion_replay.cli import main

    manifest = json.loads((ROOT / "demo-build/demo-example/03-build/companion-replay/capture-reference/manifest.json").read_bytes())
    manifest["source"]["kind"] = "SECRET-REVIEW-VALUE"
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(SystemExit) as stopped:
        main(["--pack", str(tmp_path), "--check-story", "--check"])
    assert stopped.value.code == 2
    error = capsys.readouterr().err
    assert "source" in error
    assert "SECRET-REVIEW-VALUE" not in error
