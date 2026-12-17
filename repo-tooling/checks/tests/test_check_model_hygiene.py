from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

MODULE_PATH = Path(__file__).resolve().parents[1] / "check_model_hygiene.py"
SPEC = importlib.util.spec_from_file_location("check_model_hygiene", MODULE_PATH)
assert SPEC and SPEC.loader
hygiene = importlib.util.module_from_spec(SPEC)
sys.modules["check_model_hygiene"] = hygiene
SPEC.loader.exec_module(hygiene)


def test_blocks_legacy_gemini_1_2_0_and_2_5_literals() -> None:
    legacy_ids = [
        "gemini-1.0-pro",
        "gemini-1.5-flash",
        "gemini-1.5-pro-002",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-2.5-flash-lite",
    ]
    for model_id in legacy_ids:
        sample = f'DEFAULT_MODEL = "{model_id}"\n'
        failures = hygiene.scan_text(sample, path="middleware/gateway/src/example.py")
        assert len(failures) == 1, f"Expected failure for {model_id}"
        assert model_id in failures[0]


def test_allows_current_gemini_3_and_4_and_managed_saas_models() -> None:
    sample = (
        'JUDGE_MODEL = "gemini-3.8-flash"\n'
        'TRANSLATION_MODEL = "gemini-3.8-flash"\n'
        'TTS_CHAIN = ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts", "en-US-Chirp3-HD-Charon"]\n'
        'PRO_MODEL = "gemini-3.1-pro-preview"\n'
        'ARGON_MODEL = "gemini-4-argon"\n'
        'COMPOSITE_VOICE = "gemini-composite-v2"\n'
    )
    assert hygiene.scan_text(sample, path="middleware/gateway/src/example.py") == []


def test_scan_repository_blocks_tracked_and_untracked_legacy_models(tmp_path: Path) -> None:
    subprocess.run(["git", "-C", str(tmp_path), "init", "-q"], check=True)
    clean = tmp_path / "configs" / "clean.toml"
    clean.parent.mkdir(parents=True)
    clean.write_text('judge_model = "gemini-3.8-flash"\n', encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "configs/clean.toml"], check=True)
    assert hygiene.scan_repository(tmp_path) == []

    bad_spec = tmp_path / ".adlc" / "spec" / "judge.md"
    bad_spec.parent.mkdir(parents=True)
    bad_spec.write_text("Uses `gemini-2.5-flash` in us-central1.\n", encoding="utf-8")
    failures = hygiene.scan_repository(tmp_path)
    assert len(failures) == 1
    assert ".adlc/spec/judge.md:1" in failures[0]


def test_all_owned_dx_ops_paths_have_zero_legacy_gemini_models() -> None:
    repo_root = hygiene.REPO_ROOT
    owned_prefixes = (
        "companion-kit.toml",
        "middleware/client/",
        "Dockerfile",
        "Makefile",
        "cloudbuild.yaml",
        "configs/",
        "console.config.toml",
        "deployment/",
        "repo-tooling/",
        "testing/",
        "verify/",
        "evals/",
    )
    violations = [
        f
        for f in hygiene.scan_repository(repo_root)
        if any(f.startswith(prefix) for prefix in owned_prefixes)
    ]
    assert violations == [], f"Unexpected legacy model violation in owned paths: {violations}"
