"""``load_demo_build`` validation: the real package, and every fail-loud path.

Mirrors the composition module's own guard-testing style
(``test_companion_tools_runtime_composition.py``): every problem names the
offending file so a broken package never boots silently
(`fail-loud-over-silent-fallback`).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from companion_gateway.companion_tools.models import MemberDirectory
from companion_gateway.demo_build.loader import (
    DemoBuildError,
    build_root,
    load_demo_build,
)

_REAL_PACKAGES_ROOT = build_root()


def _copy_real_package(dest_root: Path) -> Path:
    shutil.copytree(_REAL_PACKAGES_ROOT, dest_root, dirs_exist_ok=True)
    return dest_root / "front-end"


def test_the_real_cymbal_health_package_loads_and_validates(tmp_path: Path) -> None:
    _copy_real_package(tmp_path)

    package = load_demo_build(root=tmp_path)

    assert package.id == "cymbal-health"
    assert package.manifest.display_name == "Cymbal Health"
    assert package.manifest.persona.member_id == "CH-40218"
    assert package.manifest.persona.plan == "Choice Plus HDHP with HSA"
    assert package.brand.display_name == "Cymbal Health"
    assert len(package.example_prompts) == 3
    assert all(0 < len(prompt) <= 80 for prompt in package.example_prompts)
    assert isinstance(package.directory, MemberDirectory)
    assert package.directory.for_member("CH-40218") is not None
    assert package.directory_path == tmp_path / "live-companion/configure/tools-app/fixtures" / "members.json"
    assert [character.id for character in package.caller_briefs.characters] == ["riley", "casey"]
    riley = package.caller_briefs.characters[0]
    assert riley.name == "Riley Okafor"
    assert [scenario.id for scenario in riley.scenarios] == [
        "declined-card",
        "card-status-reissue",
        "balance-and-deposits",
        "claim-documentation",
        "suspension-fraud",
    ]
    casey = package.caller_briefs.characters[1]
    assert casey.name == "Casey Whitfield"
    assert [scenario.id for scenario in casey.scenarios] == ["suspension-fraud"]


def test_missing_package_folder_names_the_folder(tmp_path: Path) -> None:
    with pytest.raises(DemoBuildError, match=r"front-end.*build folder is missing"):
        load_demo_build(root=tmp_path)


def test_missing_manifest_names_the_file(tmp_path: Path) -> None:
    package_dir = tmp_path / "front-end"
    package_dir.mkdir()

    with pytest.raises(DemoBuildError, match=r"demo\.toml: file is missing"):
        load_demo_build(root=tmp_path)


def test_demo_identity_is_independent_of_folder_name(tmp_path: Path) -> None:
    front = _copy_real_package(tmp_path)
    path = front / "demo.toml"
    path.write_text(path.read_text().replace('id = "cymbal-health"', 'id = "another-demo"'))
    assert load_demo_build(root=tmp_path).id == "another-demo"


def test_recording_path_cannot_escape_build(tmp_path: Path) -> None:
    front = _copy_real_package(tmp_path)
    path = front / "demo.toml"
    path.write_text(path.read_text().replace('golden = "declined-card.json"', 'golden = "../private.json"'))
    with pytest.raises(DemoBuildError, match="golden"):
        load_demo_build(root=tmp_path)


def test_google_assist_view_can_be_locked_for_the_build(tmp_path: Path) -> None:
    front = _copy_real_package(tmp_path)
    path = front / "demo.toml"
    path.write_text(path.read_text().replace('default = "custom"', 'default = "google-ui-modules"').replace("allow_switch = true", "allow_switch = false"))
    settings = load_demo_build(root=tmp_path).manifest.assist_view
    assert settings.default == "google-ui-modules"
    assert settings.allow_switch is False


@pytest.mark.parametrize("settings", ['default = "native"', 'allow_switch = "false"', 'typo = true'])
def test_invalid_assist_view_settings_fail_with_the_filename(tmp_path: Path, settings: str) -> None:
    front = _copy_real_package(tmp_path)
    path = front / "demo.toml"
    path.write_text(path.read_text().split("[assist_view]")[0] + "[assist_view]\n" + settings + "\n")
    with pytest.raises(DemoBuildError, match=r"demo\.toml: assist_view"):
        load_demo_build(root=tmp_path)


def test_manifest_missing_a_required_field_names_the_field(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    manifest_path = package_dir / "demo.toml"
    manifest_path.write_text(
        manifest_path.read_text().replace('display_name = "Cymbal Health"\n', "")
    )

    with pytest.raises(DemoBuildError, match=r"demo\.toml: display_name:"):
        load_demo_build(root=tmp_path)


def test_bad_example_prompt_count_names_the_file(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    prompts_path = package_dir / "example-prompts.json"
    prompts_path.write_text(json.dumps(["only one prompt"]))

    with pytest.raises(DemoBuildError, match=r"example-prompts\.json: <root>: must be a JSON array"):
        load_demo_build(root=tmp_path)


def test_example_prompt_over_the_character_limit_names_the_index(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    prompts_path = package_dir / "example-prompts.json"
    prompts_path.write_text(json.dumps(["a" * 81, "second prompt", "third prompt"]))

    with pytest.raises(DemoBuildError, match=r"example-prompts\.json: \[0\]:"):
        load_demo_build(root=tmp_path)


def test_missing_brand_file_names_the_file(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    (package_dir / "brand.json").unlink()

    with pytest.raises(DemoBuildError, match=r"brand\.json: file is missing"):
        load_demo_build(root=tmp_path)


def test_brand_missing_a_required_field_names_the_field(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    brand_path = package_dir / "brand.json"
    brand_path.write_text(json.dumps({"displayName": "Cymbal Health", "shortName": "Cymbal Health"}))

    with pytest.raises(DemoBuildError, match=r"brand\.json: disclaimer:"):
        load_demo_build(root=tmp_path)


def test_missing_customer_card_file_names_the_file(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    (package_dir / "customer-card.json").unlink()

    with pytest.raises(DemoBuildError, match=r"customer-card\.json: file is missing"):
        load_demo_build(root=tmp_path)


def test_missing_callers_file_names_the_file(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    (package_dir / "callers.json").unlink()

    with pytest.raises(DemoBuildError, match=r"callers\.json: file is missing"):
        load_demo_build(root=tmp_path)


def test_callers_missing_a_required_field_names_the_field(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    callers_path = package_dir / "callers.json"
    broken = json.loads(callers_path.read_text())
    del broken["characters"][0]["scenarios"][0]["opening"]
    callers_path.write_text(json.dumps(broken))

    with pytest.raises(DemoBuildError, match=r"callers\.json:.*opening"):
        load_demo_build(root=tmp_path)


def test_callers_character_with_no_scenarios_names_the_field(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    callers_path = package_dir / "callers.json"
    broken = json.loads(callers_path.read_text())
    broken["characters"][0]["scenarios"] = []
    callers_path.write_text(json.dumps(broken))

    with pytest.raises(DemoBuildError, match=r"callers\.json:.*scenarios"):
        load_demo_build(root=tmp_path)


def test_member_directory_fixture_validation_failure_names_the_file(tmp_path: Path) -> None:
    _copy_real_package(tmp_path)
    directory_path = tmp_path / "live-companion/configure/tools-app/fixtures/members.json"
    broken = json.loads(directory_path.read_text())
    del broken["members"][0]["account_type"]
    directory_path.write_text(json.dumps(broken))

    with pytest.raises(DemoBuildError, match=r"members\.json:.*account_type"):
        load_demo_build(root=tmp_path)


def test_invalid_toml_names_the_manifest(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    (package_dir / "demo.toml").write_text("this is not [ valid toml")

    with pytest.raises(DemoBuildError, match=r"demo\.toml: invalid TOML"):
        load_demo_build(root=tmp_path)


def test_invalid_json_names_the_file(tmp_path: Path) -> None:
    package_dir = _copy_real_package(tmp_path)
    (package_dir / "brand.json").write_text("{not valid json")

    with pytest.raises(DemoBuildError, match=r"brand\.json: invalid JSON"):
        load_demo_build(root=tmp_path)


def test_neutral_build_boots_without_customer_tool_data(monkeypatch) -> None:
    monkeypatch.delenv("CONSOLE_BUILD_DIR", raising=False)
    demo = load_demo_build()
    assert demo.id == "customer-demo"
    assert demo.manifest.golden is None
    assert demo.directory.members == []
