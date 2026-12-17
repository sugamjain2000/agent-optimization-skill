"""Tests for repo-tooling/distribution/vendor.py.

Run from the repo root with a bare pytest, no project sync required:

    uv run --no-project --with pytest python -m pytest repo-tooling/distribution/tests -q

Every test builds a throwaway consumer under tmp_path and drives vendor.py's
CLI via subprocess, exactly as `make check` (or a real consumer) would --
this repo is never the thing under test, only the fixture it vendors from.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import tomllib

THIS_REPO = Path(__file__).resolve().parents[3]
VENDOR_PY = THIS_REPO / "repo-tooling/distribution/vendor.py"

EXCLUDED_DIR_NAMES = (
    "node_modules",
    ".venv",
    "__pycache__",
    "packages",
    "results",
    "test-results",
    ".cache",
)


def run_vendor(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(VENDOR_PY), *args],
        capture_output=True,
        text=True,
    )


def init_consumer(
    consumer: Path, units: str | None = None
) -> subprocess.CompletedProcess:
    args = ["init", "--consumer", str(consumer)]
    if units is not None:
        args += ["--units", units]
    result = run_vendor(*args)
    assert result.returncode == 0, result.stderr
    return result


def read_manifest(consumer: Path) -> dict:
    with (consumer / "aa-companion.toml").open("rb") as fh:
        return tomllib.load(fh)


def pinned_source_bytes(consumer: Path, path: str) -> bytes:
    """Compare vendored output to its archive, including with a dirty upstream."""
    revision = read_manifest(consumer)["aa-companion"]["commit"]
    if path.startswith("library/"):
        for root in ("demo-build/reusable-assets", "demo-build/library"):
            relocated = root + path.removeprefix("library")
            result = subprocess.run(
                ["git", "show", f"{revision}:{relocated}"], cwd=THIS_REPO, capture_output=True
            )
            if result.returncode == 0:
                return result.stdout
    return subprocess.check_output(
        ["git", "show", f"{revision}:{path}"], cwd=THIS_REPO
    )


def all_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [p for p in root.rglob("*") if p.is_file()]


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------


def test_init_writes_manifest_with_all_units_by_default(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer)
    manifest_path = consumer / "aa-companion.toml"
    assert manifest_path.exists()

    data = read_manifest(consumer)
    section = data["aa-companion"]
    assert sorted(section["units"]) == ["hosts", "library", "middleware"]
    assert section["package"] == ""
    assert len(section["commit"]) == 40
    assert section["upstream"]  # non-empty; came from `git remote get-url origin`

    paths = data["paths"]
    assert paths["middleware/gateway"] == "vendor/aa-companion/middleware/gateway"
    assert paths["middleware/client"] == "vendor/aa-companion/middleware/client"
    assert paths["library"] == "vendor/aa-companion/library"
    assert paths["frontend/src/cockpit"] == "vendor/aa-companion/hosts/cockpit"
    assert paths["frontend/src/hosts"] == "vendor/aa-companion/hosts/hosts"


def test_init_honors_units_flag(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    data = read_manifest(consumer)
    assert data["aa-companion"]["units"] == ["library"]
    assert set(data["paths"]) == {"library"}


def test_init_refuses_if_manifest_exists(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer)
    result = run_vendor("init", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "already exists" in result.stderr


def test_init_refuses_unknown_unit(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    result = run_vendor(
        "init", "--consumer", str(consumer), "--units", "carrier-pigeon"
    )
    assert result.returncode != 0
    assert "carrier-pigeon" in result.stderr


# --------------------------------------------------------------------------
# sync
# --------------------------------------------------------------------------


def test_sync_missing_manifest_fails_naming_it(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "aa-companion.toml" in result.stderr


def test_sync_unknown_unit_in_manifest_fails_naming_it(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    manifest_path = consumer / "aa-companion.toml"
    text = manifest_path.read_text()
    text = text.replace('units = ["library"]', 'units = ["library", "carrier-pigeon"]')
    manifest_path.write_text(text)

    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "carrier-pigeon" in result.stderr


def test_sync_unknown_path_in_manifest_fails_naming_it(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    manifest_path = consumer / "aa-companion.toml"
    text = manifest_path.read_text()
    text += '"frontend/src/cockpit" = "vendor/aa-companion/hosts/cockpit"\n'
    manifest_path.write_text(text)

    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "frontend/src/cockpit" in result.stderr


def test_sync_copies_library_unit_whole(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode == 0, result.stderr

    dest = consumer / "vendor/aa-companion/library"
    assert (dest / "README.md").is_file()
    assert (dest / "README.md").read_bytes() == pinned_source_bytes(
        consumer, "library/README.md"
    )
    # A nested file survives both legacy and current source layouts.
    nested = "instructions/README.md" if (dest / "instructions").is_dir() else "rules/facts-live-in-fixtures.md"
    assert (dest / nested).read_bytes() == pinned_source_bytes(consumer, "library/" + nested)

    # untouched units left alone
    assert not (consumer / "vendor/aa-companion/middleware").exists()
    assert not (consumer / "vendor/aa-companion/hosts").exists()


def test_sync_copies_middleware_unit_named_artifacts_only(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="middleware")
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode == 0, result.stderr

    gateway = consumer / "vendor/aa-companion/middleware/gateway"
    assert (gateway / "src").is_dir()
    assert (gateway / "tests").is_dir()
    assert (gateway / "pyproject.toml").is_file()
    assert (gateway / "uv.lock").is_file()
    # artifacts not in the allowlist never land (e.g. .venv, caches)
    assert not (gateway / ".venv").exists()
    assert not (gateway / ".pytest_cache").exists()

    client = consumer / "vendor/aa-companion/middleware/client"
    assert (client / "src").is_dir()
    assert (client / "tests").is_dir()
    assert (client / "package.json").is_file()
    assert (client / "tsconfig.json").is_file()
    assert not (client / "node_modules").exists()
    assert not (client / "template-ui").exists()  # not in the client artifact allowlist


def test_sync_copies_hosts_unit_under_basename_dest(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="hosts")
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode == 0, result.stderr

    hosts_root = consumer / "vendor/aa-companion/hosts"
    for name in (
        "cockpit",
        "hosts",
        "state",
        "media",
        "api",
        "baseline",
        "design-system-gecx",
        "styles",
    ):
        assert (hosts_root / name).is_dir(), f"missing hosts/{name}"


def test_sync_never_copies_excluded_dirs(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer)  # all units
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode == 0, result.stderr

    vendored = consumer / "vendor/aa-companion"
    offenders = [
        p for p in vendored.rglob("*") if p.is_dir() and p.name in EXCLUDED_DIR_NAMES
    ]
    assert offenders == []


def test_sync_records_head_commit(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0
    data = read_manifest(consumer)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(THIS_REPO), capture_output=True, text=True
    ).stdout.strip()
    assert data["aa-companion"]["commit"] == head


def test_sync_refuses_local_edits_without_force(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0

    edited = consumer / "vendor/aa-companion/library" / "README.md"
    edited.write_text(edited.read_text() + "\n# local edit\n")

    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "local edits" in result.stderr
    assert "vendor/aa-companion/library/README.md" in result.stderr

    # the edit is preserved; sync did not clobber it
    assert edited.read_text().endswith("# local edit\n")

    forced = run_vendor("sync", "--consumer", str(consumer), "--force")
    assert forced.returncode == 0, forced.stderr
    assert edited.read_bytes() == pinned_source_bytes(consumer, "library/README.md")


# --------------------------------------------------------------------------
# check
# --------------------------------------------------------------------------


def test_check_before_any_sync_reports_everything_missing(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    result = run_vendor("check", "--consumer", str(consumer))
    assert result.returncode == 1
    assert "missing: vendor/aa-companion/library" in result.stdout


def test_check_clean_right_after_sync(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0
    result = run_vendor("check", "--consumer", str(consumer))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "files edited in the consumer (drift): none" in result.stdout


def test_check_reports_and_fails_on_edited_file(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="library")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0

    edited = consumer / "vendor/aa-companion/library" / "README.md"
    edited.write_text(edited.read_text() + "\n# local edit\n")

    result = run_vendor("check", "--consumer", str(consumer))
    assert result.returncode == 1
    assert "differing: vendor/aa-companion/library/README.md" in result.stdout


def test_check_ignores_excluded_dirs_added_by_consumer(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="middleware")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0

    # simulate a consumer running `npm install` / `uv sync` locally
    node_modules = consumer / "vendor/aa-companion/middleware/client" / "node_modules"
    node_modules.mkdir(parents=True)
    (node_modules / "some-dep.js").write_text("// installed, not vendored\n")

    result = run_vendor("check", "--consumer", str(consumer))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "node_modules" not in result.stdout


def test_check_missing_manifest_fails_naming_it(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    result = run_vendor("check", "--consumer", str(consumer))
    assert result.returncode != 0
    assert "aa-companion.toml" in result.stderr


# Replay projections are tested against explicitly materialized source. These
# scratch consumers have no recorded pin and are never described as a sync.
def vendor_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location("companion_vendor", VENDOR_PY)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_replay_units_are_explicit_and_conflict_with_full_units(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="replay,replay-hosts,library")
    data = read_manifest(consumer)
    assert set(data["paths"]) == {
        "replay/client",
        "replay/models",
        "replay/service",
        "replay/hosts",
        "library",
    }
    for units in ("middleware,replay", "hosts,replay-hosts"):
        result = run_vendor(
            "init",
            "--consumer",
            str(tmp_path / units.replace(",", "-")),
            "--units",
            units,
        )
        assert result.returncode != 0
        assert "overlapping full/replay" in result.stderr


def test_vendor_destinations_cannot_overlap_or_escape(tmp_path: Path) -> None:
    import pytest

    module = vendor_module()
    for dest in ("../outside", "/tmp/outside", "vendor/replay/client"):
        paths = {"replay/client": "vendor/replay", "replay/models": dest}
        with pytest.raises(module.VendorError, match="unsafe|overlapping"):
            module.validate_manifest_paths({"units": ["replay"], "paths": paths})


def test_materialized_replay_client_and_models_have_no_live_dependencies(
    tmp_path: Path,
) -> None:
    import json

    module = vendor_module()
    module.copy_source(THIS_REPO, tmp_path, "replay/client", "client")
    module.copy_source(THIS_REPO, tmp_path, "replay/models", "models")
    package = json.loads((tmp_path / "client/package.json").read_text())
    assert set(package["exports"]) == {"./replay", "./uim", "./assistant-ui/state"}
    for entry in package["exports"].values():
        assert (tmp_path / "client" / entry).is_file()
    assert not (tmp_path / "client/src/core/client.ts").exists()
    assert sorted(path.name for path in (tmp_path / "client/src/assistant-ui").glob("*.ts")) == [
        "state.ts", "stream-adapter.ts",
    ]
    assert not (tmp_path / "client/src/react").exists()
    assert not (tmp_path / "models/src/companion_gateway/calls/routes.py").exists()
    assert len(all_files(tmp_path / "models/src")) == 5
    # Import in a fresh process (scrubbing host PYTHONPATH sitecustomize hooks)
    # so neither cached parent modules nor workstation startup hooks hide or
    # spuriously trigger eager-import checks.
    code = """
import sys
sys.path.insert(0, sys.argv[1])
baseline = set(sys.modules)
from companion_gateway.calls.recording import CompanionRecordingV1
assert CompanionRecordingV1.__module__ == 'companion_gateway.calls.recording'
imported = set(sys.modules) - baseline
assert not any(name.startswith(('fastapi', 'google.', 'companion_gateway.calls.routes')) for name in imported), sorted(imported)
"""
    clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "models/src")],
        cwd=tmp_path,
        env=clean_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "aa-companion.toml").exists()


def test_replay_client_projection_preserves_pins_before_shared_state_binding(
    tmp_path: Path,
) -> None:
    import json

    module = vendor_module()
    archive = tmp_path / "archive"
    shutil.copytree(THIS_REPO / "middleware/client/src", archive / "middleware/client/src")
    shutil.rmtree(archive / "middleware/client/src/assistant-ui")
    package = json.loads((THIS_REPO / "repo-tooling/distribution/replay-client-package.json").read_text())
    package["exports"] = {"./replay": "./src/replay/index.ts", "./uim": "./src/uim/index.ts"}
    manifest = archive / "repo-tooling/distribution/replay-client-package.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text(json.dumps(package))

    module.copy_source(archive, tmp_path, "replay/client", "consumer")
    assert json.loads((tmp_path / "consumer/package.json").read_text())["exports"] == package["exports"]
    assert not (tmp_path / "consumer/src/assistant-ui").exists()
    assert not (tmp_path / "consumer/src/core/client.ts").exists()


def test_replay_service_profile_preserves_dependencies_and_projects_canonical_sources(
    tmp_path: Path,
) -> None:
    module = vendor_module()
    module.copy_source(THIS_REPO, tmp_path, "replay/service", "service")
    root = tmp_path / "service"
    with (THIS_REPO / "middleware/replay/pyproject.toml").open("rb") as stream:
        original = tomllib.load(stream)
    with (root / "pyproject.toml").open("rb") as stream:
        projected = tomllib.load(stream)
    for key in ("project", "build-system", "dependency-groups"):
        assert projected[key] == original[key], f"Replay manifest drift: {key}"
    assert "force-include" not in projected["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert (root / "uv.lock").read_bytes() == (THIS_REPO / "middleware/replay/uv.lock").read_bytes()
    for model in ("events/models.py", "calls/recording.py"):
        assert (root / f"src/companion_replay/_canonical/companion_gateway/{model}").read_bytes() == (
            THIS_REPO / f"middleware/gateway/src/companion_gateway/{model}"
        ).read_bytes()
    assert not (root / "src/companion_gateway").exists()
    assert not list(root.rglob("provider"))
    assert (root / "src/companion_replay/_library/recording-shapes/catalog.json").read_bytes() == (
        THIS_REPO / "middleware/replay/recording-shapes/catalog.json"
    ).read_bytes()


def test_full_unit_upgrade_adds_replay_dependency_next_to_custom_gateway_path(
    tmp_path: Path, monkeypatch,
) -> None:
    import argparse

    module = vendor_module()
    consumer = tmp_path / "consumer"
    consumer.mkdir()
    manifest = {
        "upstream": "https://example.test/kit.git",
        "commit": "a" * 40,
        "units": ["middleware"],
        "package": "example",
        "paths": {"middleware/gateway": "custom/gateway", "middleware/client": "custom/client"},
    }
    module.write_manifest(consumer / "aa-companion.toml", manifest)

    def archive(_repo, _commit, target):
        service = target / "middleware/replay"
        service.mkdir(parents=True)
        (service / "pyproject.toml").write_text("[project]\nname='companion-replay'\n")

    copied = []
    monkeypatch.setattr(module, "archive_commit_into", archive)
    monkeypatch.setattr(module, "collect_local_edits", lambda *_: [])
    monkeypatch.setattr(module, "git_head", lambda *_: "b" * 40)
    monkeypatch.setattr(module, "copy_source", lambda _source, _consumer, source, dest: copied.append((source, dest)))
    assert module.cmd_sync(argparse.Namespace(consumer=str(consumer), force=False)) == 0
    assert ("replay/service", "custom/replay") in copied
    assert read_manifest(consumer)["paths"]["replay/service"] == "custom/replay"


def test_old_full_runtime_archive_does_not_require_nonexistent_replay(tmp_path: Path) -> None:
    module = vendor_module()
    assert module.required_unit_sources(tmp_path, "middleware") == ("middleware/gateway", "middleware/client")


def test_materialization_preflights_missing_source_before_replacing(
    tmp_path: Path,
) -> None:
    import pytest

    module = vendor_module()
    dest = tmp_path / "consumer/client"
    dest.mkdir(parents=True)
    (dest / "keep.txt").write_text("consumer content")
    with pytest.raises(module.VendorError, match="missing replay source"):
        module.copy_source(
            tmp_path / "missing-archive",
            tmp_path / "consumer",
            "replay/client",
            "client",
        )
    assert (dest / "keep.txt").read_text() == "consumer content"


def test_replay_projection_diff_detects_edits_and_extra_live_files(
    tmp_path: Path,
) -> None:
    module = vendor_module()
    module.copy_source(THIS_REPO, tmp_path, "replay/client", "consumer")
    expected = module.resolved_source(THIS_REPO, "replay/client", tmp_path / "expected")
    assert (
        module.diff_paths(expected, tmp_path / "consumer", "replay/client", "client")
        == []
    )
    (tmp_path / "consumer/src/core/client.ts").write_text("unexpected live code")
    (tmp_path / "consumer/package.json").write_text("{}")
    changes = module.diff_paths(
        expected, tmp_path / "consumer", "replay/client", "client"
    )
    assert ("client/src/core/client.ts", "extra") in changes
    assert ("client/package.json", "differing") in changes


def test_materialized_replay_hosts_typecheck_with_only_the_slim_kit(
    tmp_path: Path,
) -> None:
    import json

    module = vendor_module()
    module.copy_source(THIS_REPO, tmp_path, "replay/client", "client")
    module.copy_source(THIS_REPO, tmp_path, "replay/hosts", "hosts")
    manifest = json.loads((THIS_REPO / "repo-tooling/distribution/replay-hosts-files.json").read_text())
    assert len(all_files(tmp_path / "hosts")) == len(manifest["files"]) + len(manifest.get("docs", []))
    assert (tmp_path / "hosts/contract/consumer-contract.md").exists()
    assert not (tmp_path / "hosts/src/cockpit/CockpitGrid.tsx").exists()
    assert not (tmp_path / "hosts/src/api").exists()
    modules = tmp_path / "hosts/node_modules"
    modules.mkdir()
    for dependency in (THIS_REPO / "frontend/node_modules").iterdir():
        if dependency.name != "@gecx":
            (modules / dependency.name).symlink_to(
                dependency, target_is_directory=dependency.is_dir()
            )
    (modules / "@gecx").mkdir()
    (modules / "@gecx/companion-kit").symlink_to(
        tmp_path / "client", target_is_directory=True
    )
    config = {
        "compilerOptions": {
            "target": "ES2022",
            "lib": ["ES2022", "DOM", "DOM.Iterable"],
            "module": "ESNext",
            "moduleResolution": "Bundler",
            "jsx": "react-jsx",
            "strict": True,
            "skipLibCheck": True,
            "noEmit": True,
            "baseUrl": ".",
            "paths": {
                "@/*": ["src/*"],
                "@assistant-ui/react": ["node_modules/@assistant-ui/react"],
            },
        },
        "include": ["src"],
    }
    (tmp_path / "hosts/tsconfig.json").write_text(json.dumps(config))
    version = (THIS_REPO / ".node-version").read_text().strip()
    node_command = (
        ["fnm", "exec", "--using", version, "node"] if shutil.which("fnm") else ["node"]
    )
    pinned = subprocess.run(
        [*node_command, "-p", "process.versions.node"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert pinned.stdout.strip().split(".")[: len(version.split("."))] == version.split(
        "."
    )
    result = subprocess.run(
        [
            *node_command,
            str(THIS_REPO / "frontend/node_modules/typescript/bin/tsc"),
            "--project",
            str(tmp_path / "hosts/tsconfig.json"),
            "--pretty",
            "false",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("directory", ["demo-build/library", "demo-build/reusable-assets"])
def test_library_layout_upgrade_preserves_manifest_path_and_edit_detection(tmp_path: Path, directory: str) -> None:
    """A directory move must not strand existing consumer manifests or edits."""
    module = vendor_module()
    archive = tmp_path / "archive"
    legacy = archive / "library"
    legacy.mkdir(parents=True)
    (legacy / "README.md").write_text("library contents\n")
    consumer = tmp_path / "consumer"
    module.copy_source(archive, consumer, "library", "custom/library")

    relocated = archive / directory
    relocated.parent.mkdir()
    legacy.rename(relocated)
    expected = module.resolved_source(archive, "library", tmp_path / "scratch")
    assert module.diff_paths(expected, consumer / "custom/library", "library", "custom/library") == []
    (consumer / "custom/library/README.md").write_text("consumer edit\n")
    assert module.diff_paths(expected, consumer / "custom/library", "library", "custom/library") == [
        ("custom/library/README.md", "differing")
    ]
    module.copy_source(archive, consumer, "library", "fresh/library")
    assert (consumer / "fresh/library/README.md").read_text() == "library contents\n"


# --------------------------------------------------------------------------
# client unit: the Kit alone, for a consumer with its own backend
# --------------------------------------------------------------------------

CLIENT_ARTIFACTS = (
    "src",
    "tests",
    "testing",
    "package.json",
    "tsconfig.json",
    "README.md",
    ".node-version",
    "package-lock.json",
    "eslint.config.js",
    "tools",
    "companion-kit.source.json",
)

# A console-shaped source tree: everything `middleware/client` carries,
# including the neighbours that must stay upstream and the run output the
# portable replay suite leaves behind.
CLIENT_SOURCE_FIXTURE = {
    "middleware/client/src/index.ts": "export const kit = 1;\n",
    "middleware/client/src/uim/host.ts": "export const host = 1;\n",
    "middleware/client/tests/client.test.ts": "// kit test\n",
    # Console integration tests: they read this repository's files, never vendored.
    "middleware/client/tests/recording-schema.test.ts": "// reads middleware/gateway\n",
    "middleware/client/tests/recording.test.ts": "// reads demo-build\n",
    "middleware/client/tests/replay.test.ts": "// reads demo-build\n",
    "middleware/client/testing/uim/package.json": '{"name": "uim-replay-smoke"}\n',
    "middleware/client/testing/uim/tests/replay.pw.ts": "// playwright\n",
    "middleware/client/testing/uim/upstream/baseline.json": '{"assets": []}\n',
    "middleware/client/package.json": '{"name": "@gecx/companion-kit"}\n',
    "middleware/client/tsconfig.json": "{}\n",
    "middleware/client/README.md": "# Kit\n",
    "middleware/client/.node-version": "24\n",
    # Authoring-side neighbours: never vendored.
    "middleware/client/AGENTS.md": "authoring only\n",
    "middleware/client/Makefile": "check:\n",
    "middleware/client/docs/design.md": "notes\n",
    "middleware/client/examples/basic.ts": "example\n",
    "middleware/client/template-ui/App.tsx": "<App/>\n",
    "middleware/client/package-lock.json": '{"lockfileVersion": 3}\n',
    # Installs and run output: never vendored.
    "middleware/client/node_modules/dep/index.js": "installed\n",
    "middleware/client/testing/uim/node_modules/pw/index.js": "installed\n",
    "middleware/client/testing/uim/results/report.json": '{"ok": true}\n',
    "middleware/client/testing/uim/test-results/.last-run.json": "{}\n",
    "middleware/client/testing/uim/.cache/24091679.js": "cached bundle\n",
}

VENDORED_CLIENT_FILES = (
    ".node-version",
    "README.md",
    "package.json",
    "src/index.ts",
    "src/uim/host.ts",
    "testing/uim/package.json",
    "testing/uim/tests/replay.pw.ts",
    "testing/uim/upstream/baseline.json",
    "tests/client.test.ts",
    "tsconfig.json",
)


def write_files(root: Path, files: dict) -> None:
    for relpath, text in files.items():
        path = root / relpath
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def landed_under(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in all_files(root))


def test_init_writes_client_unit_at_its_own_destination(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="client")
    data = read_manifest(consumer)
    assert data["aa-companion"]["units"] == ["client"]
    assert data["paths"] == {"middleware/client": "vendor/aa-companion/client"}


def test_init_refuses_middleware_and_client_together(tmp_path: Path) -> None:
    result = run_vendor(
        "init", "--consumer", str(tmp_path / "consumer"), "--units", "middleware,client"
    )
    assert result.returncode != 0
    assert "middleware and client" in result.stderr


def test_sync_copies_client_unit_named_artifacts_only(tmp_path: Path) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="client")
    result = run_vendor("sync", "--consumer", str(consumer))
    assert result.returncode == 0, result.stderr

    dest = consumer / "vendor/aa-companion/client"
    assert (dest / "src/index.ts").read_bytes() == pinned_source_bytes(
        consumer, "middleware/client/src/index.ts"
    )
    assert (dest / "package.json").read_bytes() == pinned_source_bytes(
        consumer, "middleware/client/package.json"
    )
    for artifact in ("tests", "tsconfig.json", "README.md", ".node-version"):
        assert (dest / artifact).exists(), f"missing {artifact}"
    # Nothing outside the allowlist, and no gateway or Replay service.
    assert sorted(p.name for p in dest.iterdir()) == sorted(
        a for a in CLIENT_ARTIFACTS if (dest / a).exists()
    )
    assert not (consumer / "vendor/aa-companion/middleware").exists()


def test_client_unit_copies_the_testing_suite_and_never_its_run_output(
    tmp_path: Path,
) -> None:
    module = vendor_module()
    source = tmp_path / "archive"
    write_files(source, CLIENT_SOURCE_FIXTURE)
    consumer = tmp_path / "consumer"

    module.copy_source(source, consumer, "middleware/client", "companion-kit")

    assert landed_under(consumer) == sorted(
        f"companion-kit/{name}" for name in VENDORED_CLIENT_FILES
    )


def test_client_unit_tolerates_a_pin_without_the_optional_artifacts(
    tmp_path: Path,
) -> None:
    """`testing/` and `.node-version` arrive with a later pin, not every pin."""
    module = vendor_module()
    source = tmp_path / "archive"
    write_files(
        source,
        {
            "middleware/client/src/index.ts": "export const kit = 1;\n",
            "middleware/client/tests/client.test.ts": "// kit test\n",
    # Console integration tests: they read this repository's files, never vendored.
    "middleware/client/tests/recording-schema.test.ts": "// reads middleware/gateway\n",
    "middleware/client/tests/recording.test.ts": "// reads demo-build\n",
    "middleware/client/tests/replay.test.ts": "// reads demo-build\n",
            "middleware/client/package.json": '{"name": "@gecx/companion-kit"}\n',
            "middleware/client/tsconfig.json": "{}\n",
        },
    )
    consumer = tmp_path / "consumer"

    module.copy_source(source, consumer, "middleware/client", "companion-kit")

    assert landed_under(consumer) == [
        "companion-kit/package.json",
        "companion-kit/src/index.ts",
        "companion-kit/tests/client.test.ts",
        "companion-kit/tsconfig.json",
    ]
    # A required artifact is still required.
    (source / "middleware/client/package.json").unlink()
    with pytest.raises(module.VendorError, match="missing source artifact"):
        module.copy_source(source, consumer, "middleware/client", "companion-kit")


def test_client_unit_sync_drops_an_optional_artifact_the_pin_lost(
    tmp_path: Path,
) -> None:
    """A copy always matches its pin: a rolled-back pin loses `testing/` too."""
    module = vendor_module()
    source = tmp_path / "archive"
    write_files(source, CLIENT_SOURCE_FIXTURE)
    consumer = tmp_path / "consumer"
    module.copy_source(source, consumer, "middleware/client", "companion-kit")
    assert (consumer / "companion-kit/testing").is_dir()

    shutil.rmtree(source / "middleware/client/testing")
    (source / "middleware/client/.node-version").unlink()
    module.copy_source(source, consumer, "middleware/client", "companion-kit")

    assert not (consumer / "companion-kit/testing").exists()
    assert not (consumer / "companion-kit/.node-version").exists()


def test_check_reports_client_unit_drift_and_ignores_suite_run_output(
    tmp_path: Path,
) -> None:
    consumer = tmp_path / "consumer"
    init_consumer(consumer, units="client")
    assert run_vendor("sync", "--consumer", str(consumer)).returncode == 0
    dest = consumer / "vendor/aa-companion/client"

    # The consumer runs the replay suite locally: output is never drift.
    for directory in ("testing/uim/results", "testing/uim/test-results", "testing/uim/.cache"):
        run_output = dest / directory
        run_output.mkdir(parents=True, exist_ok=True)
        (run_output / "report.json").write_text('{"ok": true}\n')
    clean = run_vendor("check", "--consumer", str(consumer))
    assert clean.returncode == 0, clean.stdout + clean.stderr
    assert "files edited in the consumer (drift): none" in clean.stdout

    # A real edit under a vendored path is.
    edited = dest / "src/index.ts"
    edited.write_text(edited.read_text() + "\n// local fix\n")
    drifted = run_vendor("check", "--consumer", str(consumer))
    assert drifted.returncode == 1
    assert "differing: vendor/aa-companion/client/src/index.ts" in drifted.stdout


# --------------------------------------------------------------------------
# consumer-driven refresh: the tool runs from a depth-1 fetch of the pin,
# never from a sibling checkout of this repo
# --------------------------------------------------------------------------


def git_in(checkout: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(checkout), capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def fetch_pin(checkout: Path, url: str, commit: str) -> Path:
    """What a consumer's `make vendor-sync` does, against a local path."""
    checkout.mkdir(parents=True, exist_ok=True)
    git_in(checkout, "init", "-q")
    git_in(checkout, "remote", "add", "origin", url)
    git_in(checkout, "fetch", "-q", "--depth", "1", "origin", commit)
    git_in(checkout, "checkout", "-q", "FETCH_HEAD")
    tool = checkout / "repo-tooling/distribution/vendor.py"
    assert tool.is_file(), f"fetched pin has no vendor tool: {tool}"
    return tool


def run_tool(tool: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(tool), *args], capture_output=True, text=True
    )


def commit_all(repo: Path, message: str) -> str:
    git_in(repo, "init", "-q", "-b", "main")
    git_in(repo, "add", "-A")
    git_in(
        repo,
        "-c",
        "user.name=vendor test",
        "-c",
        "user.email=vendor@test.invalid",
        "commit",
        "-q",
        "-m",
        message,
    )
    return git_in(repo, "rev-parse", "HEAD")


def test_consumer_refreshes_from_a_depth1_fetch_of_this_repo(tmp_path: Path) -> None:
    """No sibling checkout: the tool that runs is the one inside the pin."""
    pin = git_in(THIS_REPO, "rev-parse", "HEAD")
    tool = fetch_pin(tmp_path / "pin", str(THIS_REPO), pin)
    assert tool.is_relative_to(tmp_path)

    consumer = tmp_path / "consumer"
    assert (
        run_tool(tool, "init", "--consumer", str(consumer), "--units", "library").returncode
        == 0
    )
    url = read_manifest(consumer)["aa-companion"]["upstream"]

    synced = run_tool(tool, "sync", "--consumer", str(consumer))
    assert synced.returncode == 0, synced.stderr
    assert f"synced at {pin}" in synced.stdout
    section = read_manifest(consumer)["aa-companion"]
    assert section["commit"] == pin  # HEAD of the fetched checkout is the pin
    assert section["upstream"] == url  # sync keeps the URL it was given

    checked = run_tool(tool, "check", "--consumer", str(consumer))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert "files changed here since the pin: none" in checked.stdout
    assert "files edited in the consumer (drift): none" in checked.stdout


def test_client_unit_refreshes_from_a_depth1_fetch_of_its_pin(tmp_path: Path) -> None:
    """The whole consumer flow, against a pin carrying this tool and the Kit."""
    upstream = tmp_path / "upstream"
    write_files(upstream, CLIENT_SOURCE_FIXTURE)
    (upstream / "repo-tooling/distribution").mkdir(parents=True)
    shutil.copy2(VENDOR_PY, upstream / "repo-tooling/distribution/vendor.py")
    pin = commit_all(upstream, "kit at its pin")

    tool = fetch_pin(tmp_path / "pin", str(upstream), pin)
    consumer = tmp_path / "consumer"
    assert (
        run_tool(tool, "init", "--consumer", str(consumer), "--units", "client").returncode
        == 0
    )
    # The pilot's one hand edit: land the copy where its imports already point.
    manifest_path = consumer / "aa-companion.toml"
    manifest_path.write_text(
        manifest_path.read_text().replace(
            '"middleware/client" = "vendor/aa-companion/client"',
            '"middleware/client" = "companion-kit"',
        )
    )

    synced = run_tool(tool, "sync", "--consumer", str(consumer))
    assert synced.returncode == 0, synced.stderr
    assert f"synced at {pin}" in synced.stdout
    assert landed_under(consumer / "companion-kit") == sorted(VENDORED_CLIENT_FILES)
    section = read_manifest(consumer)["aa-companion"]
    assert section["commit"] == pin
    assert section["upstream"] == str(upstream)

    checked = run_tool(tool, "check", "--consumer", str(consumer))
    assert checked.returncode == 0, checked.stdout + checked.stderr
    assert f"check: pinned {pin}, upstream HEAD {pin}" in checked.stdout
    assert "files edited in the consumer (drift): none" in checked.stdout

    # A consumer fix in the copy shows as drift against that same pin.
    (consumer / "companion-kit/src/index.ts").write_text("export const kit = 2;\n")
    drifted = run_tool(tool, "check", "--consumer", str(consumer))
    assert drifted.returncode == 1
    assert "differing: companion-kit/src/index.ts" in drifted.stdout


def test_kit_tests_that_read_this_repository_never_ship() -> None:
    """Every Kit test reaching outside its package is listed, and nothing else."""
    module = vendor_module()
    kit = THIS_REPO / "middleware/client"
    reaching = {
        str(path.relative_to(kit))
        for path in (kit / "tests").rglob("*.ts")
        if "../../../" in (text := path.read_text()) or "middleware/gateway" in text
    }
    assert reaching == module.console_only_files(kit, "middleware/client")


def test_client_unit_check_ignores_console_only_tests_a_consumer_lacks(
    tmp_path: Path,
) -> None:
    module = vendor_module()
    source = tmp_path / "archive"
    write_files(source, CLIENT_SOURCE_FIXTURE)
    consumer = tmp_path / "consumer"
    module.copy_source(source, consumer, "middleware/client", "companion-kit")

    assert not (consumer / "companion-kit/tests/replay.test.ts").exists()
    assert module.diff_paths(
        source / "middleware/client", consumer / "companion-kit", "middleware/client", "companion-kit"
    ) == []


def test_gecx_client_exports_keep_portable_tests_and_source_provenance(tmp_path: Path) -> None:
    module = vendor_module()
    source = tmp_path / "archive"
    write_files(source, CLIENT_SOURCE_FIXTURE | {
        "middleware/client/companion-kit.source.json": '{"upstream":"https://example.invalid/gecx.git","commit":"' + "a" * 40 + '","version":"0.2.0"}',
        "middleware/client/tools/distribution.py": "# portable checker\n",
        "middleware/client/eslint.config.js": "export default [];\n",
    })
    consumer = tmp_path / "consumer"
    module.copy_source(source, consumer, "middleware/client", "companion-kit")
    dest = consumer / "companion-kit"
    assert (dest / "tests/recording.test.ts").is_file()
    assert (dest / "tools/distribution.py").is_file()
    assert (dest / "companion-kit.source.json").read_bytes() == (source / "middleware/client/companion-kit.source.json").read_bytes()
    assert module.diff_paths(source / "middleware/client", dest, "middleware/client", "companion-kit") == []
    (dest / "companion-kit.source.json").write_text("changed provenance")
    assert ("companion-kit/companion-kit.source.json", "differing") in module.diff_paths(source / "middleware/client", dest, "middleware/client", "companion-kit")
