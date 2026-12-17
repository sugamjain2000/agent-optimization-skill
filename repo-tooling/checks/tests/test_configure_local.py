from __future__ import annotations

import importlib.util
import stat
import sys
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[2] / "deployment" / "configure_local.py"
SPEC = importlib.util.spec_from_file_location("configure_local", MODULE_PATH)
assert SPEC and SPEC.loader
cfg_mod = importlib.util.module_from_spec(SPEC)
sys.modules["configure_local"] = cfg_mod
SPEC.loader.exec_module(cfg_mod)


def test_configure_local_writes_private_files_and_preserves_checked_in_toml(tmp_path: Path) -> None:
    checked_in = tmp_path / "console.config.toml"
    checked_in.write_text('[storage]\nmode = "memory"\nfirestore_project = ""\n', encoding="utf-8")

    configs_dir = tmp_path / "configs"
    configs_dir.mkdir(parents=True)
    (configs_dir / "local-dev.example.toml").write_text(
        '[provider]\nproject = ""\nlocation = "us"\nconversation_profile_id = ""\n',
        encoding="utf-8",
    )

    toml_path, env_path = cfg_mod.configure_local(
        root=tmp_path,
        project="cymbal-sandbox-01",
        location="global",
        conversation_profile_id="cymbal-profile",
    )

    assert checked_in.read_text(encoding="utf-8") == '[storage]\nmode = "memory"\nfirestore_project = ""\n'
    assert stat.S_IMODE(toml_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600

    toml_body = toml_path.read_text(encoding="utf-8")
    assert 'project = "cymbal-sandbox-01"' in toml_body
    assert 'location = "global"' in toml_body
    assert 'conversation_profile_id = "cymbal-profile"' in toml_body

    env_body = env_path.read_text(encoding="utf-8")
    assert "GOOGLE_CLOUD_PROJECT=cymbal-sandbox-01" in env_body
    assert "GOOGLE_CLOUD_LOCATION=global" in env_body
    assert "CONSOLE_SESSION_SIGNING_KEY=" in env_body
    assert "UIM_NOTIFIER_SECRET=" in env_body

    with pytest.raises(FileExistsError):
        cfg_mod.configure_local(root=tmp_path, project="cymbal-sandbox-01")


def test_configure_local_rejects_invalid_project_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid Google Cloud project ID"):
        cfg_mod.configure_local(root=tmp_path, project="NOT VALID!!")
